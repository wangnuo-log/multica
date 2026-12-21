import SwiftUI

struct PersonalView: View {
    @ObservedObject var desk: Desk
    @State private var editingRule: Routine?
    @State private var editingTrait: Trait?
    @State private var clear = false
    @State private var removing: Trait?
    @State private var filter = 0
    @State private var graph = true
    @State private var selectedTrait: UUID?
    var profile: Bool { desk.pane == .profile }

    var visibleRules: [Routine] {
        desk.personal.rules.filter { filter == 0 || $0.enabled == (filter == 1) }
    }
    var visibleTraits: [Trait] {
        desk.personal.traits.filter { trait in
            (filter == 0 || trait.confirmed == (filter == 1)) &&
            (!graph || selectedTrait == nil || trait.topicKey == desk.personal.traits.first { $0.id == selectedTrait }?.topicKey)
        }
    }

    var body: some View {
        VStack(alignment:.leading,spacing:18) {
            HStack {
                Text(profile ? "我的画像" : "自动化").font(.title.bold())
                Spacer()
                if profile {
                    Button("清空画像…") { clear = true }
                    Button("添加偏好") { editingTrait = Trait(field:"研究方向",value:"") }
                        .buttonStyle(.borderedProminent)
                } else {
                    Button("查看任务") { desk.switchTo(.personal,.tasks) }
                    Button("新建自动化") { editingRule = Routine() }.buttonStyle(.borderedProminent)
                }
            }
            if profile {
                Toggle("自动积累本机对话词条",isOn:Binding(get:{ desk.personal.learning },set:{ value in
                    desk.updatePersonal {
                        $0.learning = value
                        $0.infer(desk.chat.chats,names:desk.projectNames)
                    }
                })).toggleStyle(.switch)
                Text("仅在本机分析。导入历史需勾选提取画像，内容不会发送给模型或团队。").foregroundColor(muted)
            } else {
                Text("按本机时间运行，每条规则每天最多一次，手动运行也计入。退出后暂停，当天重开会补跑。").foregroundColor(muted)
            }
            if !profile { automationSummary }
            HStack {
            Picker("筛选",selection:$filter) {
                Text("全部").tag(0)
                Text(profile ? "手动偏好" : "已启用").tag(1)
                Text(profile ? "自动积累" : "已暂停").tag(2)
            }.labelsHidden().pickerStyle(.segmented).frame(width:300)
                .onChange(of:desk.pane) { _ in filter = 0; selectedTrait = nil }
                .onChange(of:filter) { _ in selectedTrait = nil }
            Spacer()
            if profile {
                Picker("视图",selection:$graph) {
                    Text("图谱").tag(true)
                    Text("列表").tag(false)
                }.pickerStyle(.segmented).frame(width:130)
            }
            }
            Divider()
            ScrollView {
                LazyVStack(alignment:.leading,spacing:14) {
                    if profile {
                        VStack(alignment:.leading,spacing:8) {
                            Label("画像概括",systemImage:"person.text.rectangle").font(.headline).foregroundColor(ink)
                            Text(desk.personal.summary).font(.body).lineSpacing(4).textSelection(.enabled)
                            Text("来自 \(Set(desk.personal.traits.compactMap(\.source)).count) 个会话 · \(Set(desk.personal.traits.map(\.topicKey)).count) 个词条 · \(desk.personal.traits.filter(\.confirmed).count) 条手动偏好")
                                .font(.caption).foregroundColor(muted)
                        }.padding(16).frame(maxWidth:.infinity,alignment:.leading).background(ink.opacity(0.06)).cornerRadius(12)
                        if graph, !desk.personal.traits.isEmpty {
                            ProfileGraph(desk:desk,traits:desk.personal.traits.filter { filter == 0 || $0.confirmed == (filter == 1) },selection:$selectedTrait)
                            if selectedTrait != nil {
                                Button("显示全部词条") { selectedTrait = nil }
                            }
                        }
                        if !desk.personal.traits.isEmpty && visibleTraits.isEmpty { Text("这个分类还没有画像记录。").foregroundColor(muted) }
                        ForEach(visibleTraits) { trait in
                            VStack(alignment:.leading,spacing:9) {
                                HStack {
                                    Text(trait.field).font(.headline)
                                    Label(trait.confirmed ? "手动偏好" : "自动积累",systemImage:trait.confirmed ? "checkmark.seal" : "sparkles")
                                        .font(.caption.bold()).foregroundColor(trait.confirmed ? Color.teal : ink)
                                    Spacer()
                                    if trait.confirmed { Button("编辑") { editingTrait = trait } }
                                    Button("删除") { removing = trait }
                                }
                                Text(trait.value).textSelection(.enabled)
                                if let source = trait.source, let chat = desk.chat.chats.first(where:{ $0.id == source }) {
                                    Button("来源会话 · " + String(chat.title.prefix(36))) {
                                        desk.chat.selected = source
                                        desk.switchTo(.chat)
                                    }.disabled(desk.chat.running)
                                    ForEach(desk.rows.filter { $0.kind == .tasks && $0.sourceChat == source && !$0.archived }) { task in
                                        Button(task.title + " · " + task.state) { desk.open(task) }
                                    }
                                }
                                Text(trait.evidence + " · " + trait.date.formatted()).font(.caption).foregroundColor(muted)
                            }.padding(16).background(paper).cornerRadius(12)
                        }
                    } else {
                        if desk.personal.rules.isEmpty { Text("新建一条规则，生成工作摘要、检查进度或整理会议待办。") }
                        else if visibleRules.isEmpty { Text("没有符合当前筛选条件的规则。").foregroundColor(muted) }
                        ForEach(visibleRules) { rule in
                            ruleCard(rule)
                        }
                    }
                }
            }
        }.padding(26).buttonStyle(SecondaryAction())
        .onAppear { if profile { desk.updatePersonal { $0.infer(desk.chat.chats,names:desk.projectNames) } } }
        .sheet(item:$editingRule) { RuleEditor(desk:desk,rule:$0) }
        .sheet(item:$editingTrait) { TraitEditor(desk:desk,trait:$0) }
        .alert("清空画像并关闭自动学习？",isPresented:$clear) {
            Button("取消",role:.cancel) {}
            Button("清空",role:.destructive) { desk.updatePersonal { $0.clearProfile() } }
        } message: { Text("原始对话、任务和项目会保留。") }
        .alert(item:$removing) { trait in
            Alert(title:Text("移除这个词条？"),primaryButton:.destructive(Text("删除")) {
                desk.updatePersonal {
                    $0.traits.removeAll { $0.id == trait.id }
                    if !trait.confirmed {
                        $0.hidden.insert(trait.source == nil ? trait.field : trait.topicKey)
                        $0.traits.removeAll { !$0.confirmed && $0.topicKey == trait.topicKey }
                    }
                    selectedTrait = nil
                }
            },secondaryButton:.cancel(Text("取消")))
        }
    }

    var automationSummary: some View {
        let today = desk.personal.runs.filter { Calendar.current.isDateInToday($0.date) }
        return HStack(spacing:12) {
            stat("已启用", "\(desk.personal.rules.filter(\.enabled).count)", "bolt.circle")
            stat("今日完成", "\(today.filter { $0.error == nil }.count)", "checkmark.circle")
            stat("今日失败", "\(today.filter { $0.error != nil }.count)", "exclamationmark.circle")
        }
    }

    func stat(_ title: String, _ value: String, _ icon: String) -> some View {
        VStack(alignment:.leading,spacing:8) {
            Label(title,systemImage:icon).font(.caption).foregroundColor(muted)
            Text(value).font(.title2.bold()).foregroundColor(ink)
        }.frame(maxWidth:.infinity,alignment:.leading).padding(14).background(paper).cornerRadius(12)
    }

    func ruleCard(_ rule: Routine) -> some View {
        let history = desk.personal.runs.filter { $0.routine == rule.id }
        let ranToday = history.contains { Calendar.current.isDateInToday($0.date) }
        let weekday = rule.frequency == .weekly ? Calendar.current.shortWeekdaySymbols[rule.weekday-1] : ""
        let time = rule.frequency == .manual ? "" : rule.time.formatted(date:.omitted,time:.shortened)
        return VStack(alignment:.leading,spacing:10) {
            HStack {
                Image(systemName:rule.frequency == .manual ? "hand.tap" : "calendar.badge.clock")
                    .foregroundColor(ink).frame(width:30,height:30).background(Color.white).cornerRadius(8)
                Text(rule.name).font(.headline).lineLimit(2)
                Spacer()
                Button("编辑") { editingRule = rule }
                Button(ranToday ? "今日已尝试" : "立即运行") { desk.execute(rule,at:Date()) }.disabled(!rule.enabled || ranToday)
                Toggle("启用",isOn:Binding(get:{ rule.enabled },set:{ value in
                    desk.updatePersonal { data in
                        if let i = data.rules.firstIndex(where:{ $0.id == rule.id }) { data.rules[i].enabled = value }
                    }
                })).toggleStyle(.switch)
            }
            Text([desk.projectNames[rule.project] ?? "全部项目",rule.title.isEmpty ? "" : rule.action.rawValue,rule.frequency.rawValue,weekday,time]
                .filter { !$0.isEmpty }.joined(separator:"  ·  ")).foregroundColor(muted)
            HStack {
                Label(!rule.enabled ? "已暂停" : ranToday ? "今日已尝试" : rule.frequency == .manual ? "等待手动触发" : "等待计划触发",
                      systemImage:!rule.enabled ? "pause.circle" : "clock").font(.caption).foregroundColor(muted)
                if let next = rule.nextScheduled(after:Date(),attemptedToday:ranToday) {
                    Text("下次：" + next.formatted(date:.abbreviated,time:.shortened)).font(.caption).foregroundColor(muted)
                }
            }
            if history.isEmpty { Text("尚未运行").font(.caption).foregroundColor(muted) }
            else {
            DisclosureGroup("执行记录 · \(history.count) 次") {
            ForEach(history) { run in
                Divider()
                Text(run.date.formatted() + "  ·  " + (run.error ?? (run.summary == nil ? "已生成 \(run.ids.count) 项" : "工作摘要")))
                    .font(.caption).foregroundColor(run.error == nil ? muted : .red)
                if let summary = run.summary { Text(summary).textSelection(.enabled) }
                ForEach(run.ids,id:\.self) { id in
                    if let row = desk.rows.first(where:{ $0.id == id }) {
                        Button { desk.open(row) } label: {
                            Label(row.title + "  ·  " + (row.archived ? "已归档" : row.state),
                                  systemImage:row.state == "已完成" ? "checkmark.circle.fill" : "doc.text")
                        }.buttonStyle(.plain).foregroundColor(ink)
                    }
                }
            }
            }
            }
        }.padding(16).background(paper).cornerRadius(12)
    }
}

struct RuleEditor: View {
    @ObservedObject var desk: Desk
    @State var rule: Routine
    @Environment(\.dismiss) var dismiss

    var body: some View {
        VStack(alignment:.leading,spacing:14) {
            Text("自动化设置").font(.title2.bold())
            TextField("名称，留空使用动作名称",text:$rule.title)
            Picker("动作",selection:$rule.action) {
                ForEach(Routine.Action.allCases,id:\.self) { Text($0.rawValue).tag($0) }
            }.onChange(of:rule.action) { if $0 == .meeting { rule.frequency = .manual } }
            Picker("关联项目",selection:$rule.project) {
                Text("不限项目").tag("")
                ForEach(desk.projects) { Text($0.title).tag($0.id) }
            }
            Picker("触发方式",selection:$rule.frequency) {
                ForEach(Routine.Frequency.allCases,id:\.self) { Text($0.rawValue).tag($0) }
            }
            if rule.frequency == .weekly {
                Picker("日期",selection:$rule.weekday) {
                    ForEach(1...7,id:\.self) { Text(Calendar.current.shortWeekdaySymbols[$0-1]).tag($0) }
                }
            }
            if rule.frequency != .manual {
                DatePicker("运行时间",selection:$rule.time,displayedComponents:.hourAndMinute)
            }
            if rule.action == .meeting || rule.action == .reminder {
                Text(rule.action == .meeting ? "粘贴纪要，每行以 - [ ] 开头的内容生成一条待办" : "待办说明")
                TextEditor(text:$rule.details).frame(height:95).border(Color.secondary.opacity(0.3))
            } else {
                Text(rule.action == .summary ? "把手动任务的当前状态汇总到执行记录。" : "生成一条检查待办，列出未完成的手动任务。")
            }
            HStack {
                Spacer()
                Button("取消") { dismiss() }
                Button("保存") {
                    desk.updatePersonal { data in
                        if let i = data.rules.firstIndex(where:{ $0.id == rule.id }) { data.rules[i] = rule }
                        else { data.rules.insert(rule,at:0) }
                    }
                    dismiss()
                }.buttonStyle(.borderedProminent)
            }
        }.padding(24).frame(width:450)
    }
}

struct TraitEditor: View {
    @ObservedObject var desk: Desk
    @State var trait: Trait
    @Environment(\.dismiss) var dismiss

    var body: some View {
        VStack(alignment:.leading,spacing:14) {
            Text("个人偏好").font(.title2.bold())
            Picker("维度",selection:$trait.field) {
                ForEach(["研究方向","常用项目","常用工具","工作习惯","输出偏好","参与项目","执行工具","会话模型","任务类型","待办线索"],id:\.self) { Text($0).tag($0) }
            }.disabled(desk.personal.traits.contains { $0.id == trait.id })
            TextField("填写偏好",text:$trait.value)
            Text(trait.evidence).foregroundColor(muted)
            HStack {
                Spacer()
                Button("取消") { dismiss() }
                Button("确认保存") {
                    desk.updatePersonal { data in
                        if let original = data.traits.first(where:{ $0.id == trait.id }), original.value != trait.value {
                            trait.evidence = "本人修订"
                        }
                        trait.confirmed = true
                        trait.date = Date()
                        data.traits.removeAll { $0.id == trait.id || (!$0.confirmed && $0.field == trait.field && $0.source == nil && trait.source == nil) }
                        data.traits.insert(trait,at:0)
                    }
                    dismiss()
                }.disabled(trait.value.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty)
            }
        }.padding(24).frame(width:410)
    }
}
