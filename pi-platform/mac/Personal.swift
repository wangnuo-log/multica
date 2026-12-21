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
}

struct Personal: Codable {
    struct Run: Codable, Identifiable {
        var id = UUID()
        let routine: UUID
        let date: Date
        let ids: [String]
        let error: String?
    }
    var rules = [Routine]()
    var runs = [Run]()
    var traits = [Trait]()
    var learning = false
    var hidden = Set<String>()

    mutating func clearProfile() {
        traits = []
        learning = false
        hidden = []
    }

    mutating func infer(_ chats: [AnalysisChat], names: [String:String]) {
        guard learning else { return }
        let active = chats.filter { !$0.turns.isEmpty }
        func mostUsed(_ values: [String]) -> (String,Int)? {
            let counts = Dictionary(grouping:values,by: { $0 }).mapValues { $0.count }
            guard let key = counts.keys.sorted().max(by:{ counts[$0]! < counts[$1]! }) else { return nil }
            return (key,counts[key]!)
        }
        let suggestions = [
            ("常用项目",mostUsed(active.compactMap { names[$0.projectID ?? ""] })),
            ("常用工具",mostUsed(active.map { $0.engine.rawValue }))
        ]
        for (field,result) in suggestions where !hidden.contains(field) {
            guard let (value,count) = result, !traits.contains(where:{ $0.field == field && $0.confirmed }) else { continue }
            let reason = "本机对话统计 · \(active.count) 个非空会话中使用 \(count) 次"
            if let i = traits.firstIndex(where:{ $0.field == field }) {
                if traits[i].value != value || traits[i].evidence != reason {
                    traits[i] = Trait(field:field,value:value,evidence:reason,confirmed:false)
                }
            } else { traits.append(Trait(field:field,value:value,evidence:reason,confirmed:false)) }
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
        guard !personal.runs.contains(where:{ $0.routine == rule.id && cal.isDate($0.date,inSameDayAs:now) }) else {
            notice = "今天已运行过，未重复创建。"
            return
        }
        var ids = [String]()
        var failure: String?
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
                var report = Record(review ? .tasks : .results,rule.name + " · " + now.formatted(date:.numeric,time:.omitted))
                report.note = "任务快照 · 共 \(list.count) 项\n" + list.map { "【\($0.state)】\($0.title)" }.joined(separator:"\n")
                if !review { report.state = "其他" }
                output = [report]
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
        updatePersonal { $0.runs.insert(.init(routine:rule.id,date:now,ids:ids,error:failure),at:0) }
    }
}
