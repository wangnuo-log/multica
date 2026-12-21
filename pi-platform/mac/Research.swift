import SwiftUI

struct ProjectHome: View {
    @ObservedObject var desk: Desk
    @ObservedObject var chat: LocalChat
    @State private var engine = Engine.codex
    var threads: [AnalysisChat] { chat.chats.filter { $0.projectID == desk.project } }

    var body: some View {
        VStack(alignment:.leading,spacing:16) {
            HStack {
                Button { desk.switchTo(.personal,.projects) } label: {
                    Label("全部项目",systemImage:"chevron.left").foregroundColor(ink)
                }.buttonStyle(.plain)
                Spacer()
                if let row = desk.projects.first(where:{ $0.id == desk.project }) {
                    Button("编辑项目") { desk.open(row) }.buttonStyle(.borderedProminent)
                }
            }
            if let row = desk.projects.first(where:{ $0.id == desk.project }) {
                ScrollView {
                    VStack(alignment:.leading,spacing:16) {
                        Text(row.title).font(.largeTitle.bold()).fixedSize(horizontal:false,vertical:true)
                        if !row.note.isEmpty { Text(row.note).lineLimit(3).foregroundColor(muted) }
                        workspace(row)
                        Text("分析对话  \(threads.count)").font(.title3.bold())
                        if threads.isEmpty { Text("新建分析后，可在这里继续上次对话。").foregroundColor(muted) }
                        ForEach(threads) { thread in
                            Button {
                                chat.selected = thread.id
                                chat.message = ""
                                desk.switchTo(.chat)
                            } label: {
                                HStack {
                                    Image(systemName:"bubble.left.and.bubble.right").foregroundColor(ink)
                                    VStack(alignment:.leading,spacing:4) {
                                        Text(thread.title).fontWeight(.medium).lineLimit(1)
                                        Text(thread.milestone.isEmpty ? thread.folder.path : thread.milestone)
                                            .foregroundColor(muted).lineLimit(1).truncationMode(.middle)
                                    }
                                    Spacer()
                                    Text(thread.engine.rawValue)
                                    Text(thread.turns.last?.state ?? "新会话").foregroundColor(ink)
                                    Image(systemName:"chevron.right")
                                }.padding(12).background(paper).cornerRadius(9)
                            }.buttonStyle(.plain).disabled(chat.running && chat.selected != thread.id)
                        }
                        Divider()
                        records(.results)
                        Divider()
                        records(.tasks)
                    }.frame(maxWidth:.infinity,alignment:.leading).padding(.trailing,8)
                }
            } else { Text("项目已归档。可在项目列表中查看归档记录。") }
            Spacer(minLength:0)
        }.padding(26)
    }

    func workspace(_ row: Record) -> some View {
        VStack(alignment:.leading,spacing:12) {
            HStack {
                Label(row.analysisFolder?.path ?? "选择可信的本机工作目录",systemImage:"folder")
                    .truncationMode(.middle).lineLimit(1)
                Spacer()
                Button(row.analysisFolder == nil ? "选择目录…" : "更换目录…") {
                    let panel = NSOpenPanel()
                    panel.canChooseFiles = false
                    panel.canChooseDirectories = true
                    if panel.runModal() == .OK, let url = panel.url {
                        var updated = row
                        updated.analysisFolder = url.resolvingSymlinksInPath()
                        do { try desk.save(updated) } catch { desk.error = error.localizedDescription }
                    }
                }.buttonStyle(.plain).foregroundColor(ink)
            }
            HStack {
                Picker("本机工具",selection:$engine) {
                    ForEach(Engine.allCases,id:\.self) { Text($0.rawValue).tag($0) }
                }.frame(width:210)
                Spacer()
                Text("已有对话沿用原目录").font(.caption).foregroundColor(muted)
                Button("新建分析") {
                    guard let folder = row.analysisFolder else { return }
                    chat.create(engine,folder:folder,projectID:row.id)
                    if chat.message.isEmpty { desk.switchTo(.chat) } else { desk.error = chat.message }
                }.buttonStyle(.borderedProminent).disabled(row.analysisFolder == nil || chat.running)
            }
        }.padding(16).background(ink.opacity(0.06)).cornerRadius(12)
    }

    func records(_ kind: Section) -> some View {
        let rows = desk.rows.filter { !$0.archived && $0.project == desk.project && $0.kind == kind }
        return VStack(alignment:.leading,spacing:10) {
            HStack {
                Text("\(kind.rawValue)  \(rows.count)").font(.title3.bold())
                Spacer()
                Button("查看全部") {
                    let id = desk.project
                    desk.switchTo(.personal,kind)
                    desk.project = id
                }.buttonStyle(.plain).foregroundColor(ink)
            }
            if rows.isEmpty { Text(kind == .results ? "可从分析回复保存成果。" : "可从分析回复提取待办。").foregroundColor(muted) }
            ForEach(rows.prefix(5)) { row in
                HStack {
                    Button { desk.open(row) } label: {
                        Label(row.title,systemImage:kind.symbol).lineLimit(1)
                    }.buttonStyle(.plain)
                    Spacer()
                    Text(row.state).foregroundColor(muted)
                    if kind == .results {
                        Button("分享…") {
                            desk.switchTo(.team)
                            desk.shareSource = row
                            if desk.online != nil { desk.compose = true }
                            else { desk.notice = "登录并选择工作区后，点「向团队发任务」核对成果。" }
                        }.buttonStyle(.plain).foregroundColor(ink).disabled(desk.busy)
                    }
                    if let id = row.sourceChat, threads.contains(where:{ $0.id == id }) {
                        Button("来源对话") { chat.selected = id; desk.switchTo(.chat) }
                            .buttonStyle(.plain).foregroundColor(ink).disabled(chat.running)
                    }
                }.padding(.vertical,3)
            }
        }
    }
}

struct CollectSheet: View {
    @ObservedObject var desk: Desk
    let item: AnalysisChat
    let turn: AnalysisChat.Turn
    let kind: Section
    @State private var title = ""
    @State private var note = ""
    @State private var tasks = [String]()
    @State private var error = ""
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        VStack(alignment:.leading,spacing:14) {
            Text(kind == .results ? "保存项目成果" : "确认项目待办").font(.title2.bold())
            Text(desk.projectNames[item.projectID ?? ""] ?? "").foregroundColor(ink)
            if kind == .results {
                TextField("成果名称",text:$title)
                TextEditor(text:$note).border(Color.gray.opacity(0.25))
            } else {
                Text("已提取未勾选的清单项。可编辑或移除，确认后加入任务看板。").foregroundColor(muted)
                ScrollView {
                    ForEach(tasks.indices,id:\.self) { index in
                        HStack {
                            TextField("待办事项",text:Binding(get:{ tasks.indices.contains(index) ? tasks[index] : "" },
                                set:{ if tasks.indices.contains(index) { tasks[index] = $0 } }))
                            Button { tasks.remove(at:index) } label: { Image(systemName:"minus.circle") }
                                .buttonStyle(.plain).help("移除这条建议")
                        }
                    }
                }
                Button("添加一项") { tasks.append("") }
            }
            if !error.isEmpty { Text(error).foregroundColor(.red) }
            HStack {
                Spacer()
                Button("取消") { dismiss() }.keyboardShortcut(.cancelAction)
                Button(kind == .results ? "保存成果" : "确认加入") { save() }
                    .buttonStyle(.borderedProminent).disabled(kind == .tasks && tasks.isEmpty)
            }
        }.padding(22).frame(width:540,height:410).onAppear {
            title = String(turn.question.prefix(56))
            note = turn.answer
            tasks = turn.suggestions
            if tasks.isEmpty { tasks = [""] }
        }
    }

    func save() {
        do {
            if kind == .results {
                try desk.collect(turn,from:item,kind:kind,title:title,note:note)
                desk.notice = "成果已保存到项目。可在团队空间选择成果并预览发送内容。"
            } else {
                try desk.validateTasks(tasks,turn:turn)
                while let name = tasks.first {
                    try desk.collect(turn,from:item,kind:kind,title:name,note:"")
                    tasks.removeFirst()
                }
                desk.notice = "已加入项目任务看板"
            }
            dismiss()
        } catch { self.error = error.localizedDescription }
    }
}
