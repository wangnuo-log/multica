import SwiftUI

struct ImportView: View {
    @ObservedObject var desk: Desk
    @Environment(\.dismiss) private var dismiss
    @State private var sources = [HistorySource]()
    @State private var total = 0
    @State private var selected = Set<String>()
    @State private var focus: HistorySource?
    @State private var preview = ""
    @State private var excerpts = [AnalysisChat.Turn]()
    @State private var query = ""
    @State private var tool = ""
    @State private var days = 0
    @State private var target = ""
    @State private var analyze = false
    @State private var busy = false
    @State private var status = ""

    func project(_ source: HistorySource) -> String? {
        desk.projects.first { $0.analysisFolder?.standardizedFileURL.path == source.folder.standardizedFileURL.path }?.id
    }

    var filtered: [HistorySource] {
        sources.filter { source in
            (tool.isEmpty || source.engine.rawValue == tool) &&
            (days == 0 || source.date >= Calendar.current.date(byAdding:.day,value: -days,to:Date())!) &&
            (query.isEmpty || source.title.localizedCaseInsensitiveContains(query) || source.folder.path.localizedCaseInsensitiveContains(query) ||
                (desk.projectNames[project(source) ?? ""] ?? "").localizedCaseInsensitiveContains(query))
        }
    }

    func scan(_ url: URL? = nil) async {
        busy = true
        selected = []
        focus = nil
        status = "正在读取会话索引…"
        #if LAYOUT_TEST
        let home = site
        let location = site.appendingPathComponent("import-fixture")
        #else
        let home = FileManager.default.homeDirectoryForCurrentUser
        let location = url
        #endif
        sources = []
        total = 0
        let found = await Task.detached(priority:.userInitiated) { HistorySource.scan(home:home,custom:location) }.value
        total = found.count
        for source in found {
            status = "正在检查正文 \(sources.count + 1) / \(total)"
            let row = await Task.detached(priority:.userInitiated) { source.indexed() }.value
            sources.append(row)
        }
        busy = false
        status = "重复导入只补充新内容"
    }

    func inspect(_ source: HistorySource) async {
        excerpts = []
        focus = source
        if let issue = source.issue { preview = issue; return }
        preview = "正在预览…"
        do {
            let chat = try await Task.detached(priority:.userInitiated) { try source.load() }.value
            guard focus?.id == source.id else { return }
            preview = "\(chat.turns.count) 轮 · 最近 3 轮节选"
            excerpts = Array(chat.turns.suffix(3))
        } catch {
            if focus?.id == source.id { preview = error.localizedDescription }
        }
    }

    func importSelection() async {
        busy = true
        var success = 0, failures = [String]()
        for source in sources.filter({ selected.contains($0.id) }).reversed() {
            status = "正在导入 \(success + failures.count + 1) / \(selected.count)"
            do {
                let raw = try await Task.detached(priority:.userInitiated) { try source.load() }.value
                let item = try desk.chat.merge(raw,project:target.isEmpty ? project(source) : target)
                if analyze {
                    desk.updatePersonal { $0.analyze(item,projectName:desk.projectNames[item.projectID ?? ""]) }
                }
                success += 1
            } catch { failures.append(error.localizedDescription) }
        }
        busy = false
        status = "已同步 \(success) 个，跳过 \(failures.count) 个。" + (failures.first ?? "")
        if success > 0 { desk.chat.message = status }
        if failures.isEmpty { dismiss() }
    }

    var body: some View {
        VStack(alignment:.leading,spacing:12) {
            HStack {
                Text("导入本地会话").font(.title2.bold())
                Spacer()
                Button("默认位置") { Task { await scan() } }
                #if !LAYOUT_TEST
                Button("选择目录或数据库…") {
                    let panel = NSOpenPanel()
                    panel.canChooseDirectories = true
                    if panel.runModal() == .OK, let url = panel.url { Task { await scan(url) } }
                }
                #endif
            }
            HStack {
                TextField("搜索会话标题、项目或文件夹",text:$query)
                Picker("工具",selection:$tool) {
                    Text("全部工具").tag("")
                    ForEach(Engine.allCases,id:\.self) { Text($0.rawValue).tag($0.rawValue) }
                }.labelsHidden().frame(width:145)
                Picker("更新日期",selection:$days) {
                    Text("全部时间").tag(0)
                    ForEach([7,30,90],id:\.self) { Text("近 \($0) 天").tag($0) }
                }.labelsHidden().frame(width:118)
            }
            let matches = filtered
            let usable = matches.filter { $0.issue == nil }
            HStack(spacing:12) {
                Text("共发现 \(total) 个").foregroundColor(muted)
                Text("匹配 \(matches.count) 个").bold()
                Text("可导入 \(usable.count) 个").foregroundColor(ink)
                if usable.count < matches.count {
                    Text("不可导入 \(matches.count - usable.count) 个").foregroundColor(.orange)
                }
                Spacer()
                Button("全选可导入项") { selected.formUnion(usable.map(\.id)) }.disabled(usable.isEmpty)
                Button("清空选择") { selected.removeAll() }.disabled(selected.isEmpty)
            }.font(.callout).monospacedDigit()
            HStack(spacing:14) {
                ScrollView {
                    LazyVStack(alignment:.leading,spacing:6) {
                        ForEach(matches) { source in
                            HStack {
                                Toggle("选择",isOn:Binding(get:{ selected.contains(source.id) },set:{ on in
                                    if on { selected.insert(source.id) } else { selected.remove(source.id) }
                                })).labelsHidden().disabled(source.issue != nil)
                                Button { Task { await inspect(source) } } label: {
                                    VStack(alignment:.leading,spacing:4) {
                                        Text(source.title.isEmpty ? source.folder.lastPathComponent : source.title)
                                            .font(.headline).lineLimit(1)
                                        Text(source.engine.rawValue + " · " + source.date.formatted()).font(.caption)
                                        Text(source.folder.lastPathComponent + " · " + (source.issue == nil ? "\(source.rounds) 轮 · \(source.replies) 轮有回复" : "不可导入"))
                                            .font(.caption).lineLimit(1).truncationMode(.head)
                                            .foregroundColor(source.issue == nil ? muted : .orange)
                                    }.frame(maxWidth:.infinity,alignment:.leading).contentShape(Rectangle())
                                }.buttonStyle(.plain)
                            }.padding(8).background(focus?.id == source.id ? ink.opacity(0.1) : paper).cornerRadius(8)
                        }
                        if matches.isEmpty && !busy { Text("未找到匹配的会话").foregroundColor(muted) }
                    }
                }.frame(width:292)
                Divider()
                ScrollView {
                    VStack(alignment:.leading,spacing:10) {
                        Text(focus?.folder.path ?? "选择左侧会话预览").font(.headline)
                        Text(focus == nil ? "支持 Codex、Claude Code 的 JSONL 目录和 OpenCode 的 SQLite 数据库。原始文件只读，未勾选的会话不会导入。" : preview)
                            .textSelection(.enabled).lineSpacing(3)
                        if let current = focus {
                            ForEach(excerpts) { turn in
                                Divider()
                                Text("提问").font(.caption.bold()).foregroundColor(ink)
                                MarkdownReply(source:String(turn.question.prefix(480)))
                                Text(current.engine.rawValue).font(.caption.bold()).foregroundColor(ink)
                                MarkdownReply(source:turn.answer.isEmpty ? "原记录暂无文字回复" : String(turn.answer.prefix(720)))
                            }
                        }
                    }.frame(maxWidth:.infinity,alignment:.leading)
                }
            }
            Divider()
            HStack {
                Picker("归属项目",selection:$target) {
                    Text("按目录匹配，否则独立保存").tag("")
                    ForEach(desk.projects) { Text($0.title).tag($0.id) }
                }.frame(width:285)
                Spacer()
                Toggle("在本机提取任务画像与待办线索",isOn:$analyze)
            }
            Text("导入不调用模型。续聊时原工具可能使用完整历史，切换工具只带入你确认的摘要。").font(.caption).foregroundColor(muted)
            HStack {
                let hidden = selected.subtracting(matches.map(\.id)).count
                Text(hidden > 0 && !busy ? "含 \(hidden) 个筛选外的已选会话" : status).font(.caption).lineLimit(2)
                Spacer()
                Button("关闭") { dismiss() }
                Button("导入已选 \(selected.count) 项") { Task { await importSelection() } }
                    .disabled(selected.isEmpty).buttonStyle(.borderedProminent)
            }
        }.buttonStyle(SecondaryAction()).padding(20).frame(width:750,height:496).disabled(busy).interactiveDismissDisabled(busy)
        .onChange(of:filtered.map(\.id)) { visible in
            if let current = focus, !visible.contains(current.id) { focus = nil; preview = "" }
        }
        .task {
            #if LAYOUT_TEST
            await scan(site.appendingPathComponent("import-fixture"))
            #elseif !PREVIEW
            await scan()
            #endif
        }
    }
}

struct SwitchEngine: View {
    @ObservedObject var chat: LocalChat
    let engine: Engine
    @State var summary: String
    @Environment(\.dismiss) var dismiss

    var body: some View {
        VStack(alignment:.leading,spacing:14) {
            Text("切换至 " + engine.rawValue).font(.title2.bold())
            Text("在当前目录新建会话，原会话保留。请核对或删去下面的摘要，确认后仅填入草稿，发送时才交给新工具。")
                .foregroundColor(muted).fixedSize(horizontal:false,vertical:true)
            TextEditor(text:$summary).border(muted.opacity(0.2))
            if !chat.available(engine) { Text("未找到此工具，可先保存草稿。").foregroundColor(.orange) }
            HStack {
                Button("清空摘要") { summary = "" }
                Spacer()
                Button("取消") { dismiss() }
                Button("确认并新建") {
                    do { try chat.branch(engine,summary:summary) }
                    catch { chat.message = error.localizedDescription }
                    dismiss()
                }.buttonStyle(.borderedProminent)
            }
        }.buttonStyle(SecondaryAction()).padding(22).frame(width:525,height:375)
    }
}
