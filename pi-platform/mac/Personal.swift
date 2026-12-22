import Foundation

struct Routine: Codable, Identifiable {
    enum Action: String, Codable, CaseIterable {
        case summary = "工作摘要", review = "项目进度检查", meeting = "会议待办", reminder = "自定义待办"
    }
    enum Frequency: String, Codable, CaseIterable {
        case daily = "每天", weekly = "每周", manual = "仅手动"
    }
    var id = UUID()
    var action = Action.summary
    var title = ""
    var frequency = Frequency.daily
    var weekday = 2
    var time = Calendar.current.date(bySettingHour:18,minute:0,second:0,of:Date()) ?? Date()
    var project = ""
    var enabled = true
    var details = ""
    var name: String { title.isEmpty ? action.rawValue : title }

    func nextScheduled(after now: Date, attemptedToday: Bool) -> Date? {
        guard enabled, frequency != .manual else { return nil }
        if !attemptedToday && due(now) { return now }
        let cal = Calendar.current
        var parts = cal.dateComponents([.hour,.minute],from:time)
        if frequency == .weekly { parts.weekday = weekday }
        let start = attemptedToday ? (cal.date(byAdding:.day,value:1,to:cal.startOfDay(for:now)) ?? now).addingTimeInterval(-1) : now
        return cal.nextDate(after:start,matching:parts,matchingPolicy:.nextTime)
    }

    func due(_ now: Date) -> Bool {
        let cal = Calendar.current
        guard enabled, frequency != .manual,
              frequency != .weekly || cal.component(.weekday,from:now) == weekday else { return false }
        func minutes(_ date: Date) -> Int {
            cal.component(.hour,from:date)*60 + cal.component(.minute,from:date)
        }
        return minutes(now) >= minutes(time)
    }
}

struct Trait: Identifiable, Codable {
    var id = UUID()
    var field: String
    var value: String
    var evidence = "手动填写"
    var confirmed = true
    var date = Date()
    var source: UUID?
}

struct Personal: Codable {
    struct Run: Codable, Identifiable {
        var id = UUID()
        let routine: UUID
        let date: Date
        let ids: [String]
        let error: String?
        var summary: String?
    }
    var rules = [Routine]()
    var runs = [Run]()
    var traits = [Trait]()
    var learning = true
    var positions: [String:CGPoint]?
    var analyzed: [String:Date]?

    var hidden = Set<String>()

    mutating func clearProfile() {
        traits = []
        positions = positions?.filter { $0.key.hasPrefix("knowledge/") }
        analyzed = nil
        learning = false
        hidden = []
    }

    mutating func infer(_ chats: [AnalysisChat], names: [String:String]) {
        guard learning else { return }
        let active = chats.filter { !$0.turns.isEmpty && $0.imported != true }
        for item in active where analyzed?[item.id.uuidString] != item.updated {
            analyze(item,projectName:names[item.projectID ?? ""])
        }

    }
}

extension Desk {
    func updatePersonal(_ edit: (inout Personal) -> Void) {
        var next = personal
        edit(&next)
        do {
            let encoder = JSONEncoder()
            encoder.outputFormatting = .sortedKeys
            let data = try encoder.encode(next)
            if try encoder.encode(personal) == data { return }
            try data.write(to:personalURL,options:.atomic)
            personal = next
        } catch { self.error = "本机自动化与画像保存失败，请检查磁盘权限。" }
    }

    // The timer gets one attempt per day. Only success consumes the manual retry.
    func tick(_ now: Date) {
        for rule in personal.rules where rule.due(now) {
            if !personal.runs.contains(where:{ $0.routine == rule.id && Calendar.current.isDate($0.date,inSameDayAs:now) }) {
                execute(rule,at:now)
            }
        }
    }

    func execute(_ rule: Routine, at now: Date) {
        let cal = Calendar.current
        guard rule.enabled else { return }
        guard !personal.runs.contains(where:{ $0.routine == rule.id && $0.error == nil && cal.isDate($0.date,inSameDayAs:now) }) else {
            notice = "今天已成功运行，未重复创建。"
            return
        }
        error = ""
        notice = ""
        var ids = [String]()
        var failure: String?
        var summary: String?
        do {
            guard rule.project.isEmpty || projects.contains(where:{ $0.id == rule.project }) else {
                throw Problem("关联项目已归档，请更换项目。")
            }
            let tasks = rows.filter { $0.kind == .tasks && !$0.archived && $0.automation == nil &&
                (rule.project.isEmpty || $0.project == rule.project) }
            var output = [Record]()
            switch rule.action {
            case .summary, .review:
                let review = rule.action == .review
                let list = review ? tasks.filter { !["已完成","已取消"].contains($0.state) } : tasks
                var report = Record(.tasks,rule.name + " · " + now.formatted(date:.numeric,time:.omitted))
                report.note = "任务快照 · 共 \(list.count) 项\n" + list.map { "【\($0.state)】\($0.title)" }.joined(separator:"\n")
                if review { output = [report] } else { summary = report.note }
            case .meeting:
                var turn = AnalysisChat.Turn(question:"")
                turn.answer = rule.details
                output = turn.suggestions.map { Record(.tasks,$0) }
                guard !output.isEmpty else { throw Problem("未找到 - [ ] 开头的待办行。") }
            case .reminder:
                var task = Record(.tasks,rule.name)
                task.note = rule.details
                output = [task]
            }
            for (index,var row) in output.enumerated() {
                row.automation = rule.id
                row.project = rule.project
                row.day = now
                let key = "\(rule.id)-\(Int(cal.startOfDay(for:now).timeIntervalSince1970))-\(index)"
                row.runKey = key
                if let prior = rows.first(where:{ $0.runKey == key }) { ids.append(prior.id) }
                else { try save(row); ids.append(row.id) }
            }
        } catch { failure = error.localizedDescription; self.error = failure! }
        updatePersonal { $0.runs.insert(.init(routine:rule.id,date:now,ids:ids,error:failure,summary:summary),at:0) }
    }
}

extension Personal {
    mutating func analyze(_ item: AnalysisChat, projectName: String?) {
        let key = item.id
        if analyzed == nil { analyzed = [:] }
        analyzed?[key.uuidString] = item.updated
        let prior = traits.filter { $0.source == key && !$0.confirmed }
        traits.removeAll { $0.source == key && !$0.confirmed }
        let evidence = "\(item.engine.rawValue) · \(item.turns.count) 轮 · \(item.folder.lastPathComponent)"
        func suggest(_ field: String, _ value: String, _ why: String) {
            let value = String(value.prefix(120))
            guard !value.isEmpty, !hidden.contains(field), !hidden.contains(field + "/" + value),
                  !traits.contains(where:{ $0.source == key && $0.field == field && ($0.confirmed || $0.value == value) }) else { return }
            let reason = evidence + " · " + why
            var trait = prior.first { $0.field == field && $0.value == value } ?? Trait(field:field,value:value,confirmed:false,source:key)
            if trait.evidence != reason { trait.evidence = reason; trait.date = Date() }
            traits.append(trait)
        }
        if let name = projectName { suggest("参与项目",name,"归属项目") }
        else if item.imported == true { suggest("参与项目",item.folder.lastPathComponent,"工作目录") }
        suggest("执行工具",item.engine.rawValue,"会话来源")
        if let model = item.model { suggest("会话模型",model,"最后记录的模型") }
        let text = item.turns.map(\.question).joined(separator:"\n")
        for (category,words) in [("开发与调试",["修复","代码","编译","bug","测试"]),("文献整理",["文献","论文","综述"]),
                                 ("项目规划",["计划","进度","排期"]),("数据分析",["统计","数据分析","绘图"]),
                                 ("会议整理",["组会","会议","纪要"]),("写作",["润色","撰写","改写"])] {
            if let match = words.first(where:{ text.localizedCaseInsensitiveContains($0) }) {
                suggest("任务类型",category,"问题包含「\(match)」")
            }
        }
        for topic in ["人工智能","机器学习","知识图谱","统计建模","数据可视化","软件工程","文献计量"] {
            let mentions = item.turns.filter { $0.question.contains(topic) }.count
            if mentions >= 2 { suggest("研究方向",topic,"有 \(mentions) 轮问题提及该主题") }
        }
        let listCount = item.turns.filter { $0.question.contains("清单") }.count
        if listCount >= 2 { suggest("工作习惯","偏好清单","有 \(listCount) 轮问题要求清单") }
        for turn in item.turns.suffix(3) {
            for task in turn.suggestions.prefix(5) {
                let safe = task.replacingOccurrences(of:#"[0-9]{7,}"#,with:"…",options:.regularExpression)
                suggest("待办线索",safe,"回复中的未勾选清单，需核对")
            }
        }
    }
}

extension Trait {
    var topicKey: String { field + "/" + value }
}

extension Personal {
    var summary: String {
        func top(_ fields: [String]) -> String {
            let values = traits.filter { fields.contains($0.field) }.map(\.value)
            let counts = Dictionary(grouping:values,by:{ $0 }).mapValues { $0.count }
            return counts.keys.sorted { a,b in
                counts[a] == counts[b] ? a < b : counts[a]! > counts[b]!
            }.prefix(3).joined(separator:"、")
        }
        var parts = [String]()
        for (label,fields) in [("主要参与",["参与项目","常用项目"]),("经常处理",["任务类型"]),
                               ("关注",["研究方向"]),("常用工具是",["执行工具","常用工具"]),
                               ("工作偏好为",["工作习惯","输出偏好"])] {
            let value = top(fields)
            if !value.isEmpty { parts.append(label + "「" + value + "」") }
        }
        if parts.isEmpty, !traits.isEmpty {
            return traits.prefix(3).map { $0.field + " · " + $0.value }.joined(separator:"，")
        }
        if parts.isEmpty { return "暂无足够信息。开始本机对话，或在导入时勾选提取任务画像。" }
        return "你" + parts.joined(separator:"，") + "。"
    }
}
