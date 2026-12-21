import SwiftUI

struct ChatView: View {
    @ObservedObject var chat: LocalChat
    @ObservedObject var desk: Desk
    @State private var collecting: AnalysisChat.Turn?
    @State private var kind = Section.results
    @State private var engine = Engine.codex
    @State private var notes = ""
    @State private var editing = false

    var body: some View {
        VStack(alignment:.leading,spacing:16) {
            HStack {
                Text("本机 AI 对话").font(.title.bold())
                Spacer()
                Button("项目分析") { desk.switchTo(.personal,.projects) }
                    .buttonStyle(.plain).foregroundColor(ink)
                Picker("使用",selection:$engine) {
                    ForEach(Engine.allCases,id:\.self) { Text($0.rawValue).tag($0) }
                }.frame(width:175)
                Button("独立对话…",action:create).buttonStyle(.borderedProminent)
            }.disabled(chat.running)
            Divider()
            if let item = chat.current {
                HStack(spacing:16) {
                    history
                    Divider()
                    conversation(item)
                }
            } else {
                Spacer()
                VStack(spacing:14) {
                    Image(systemName:"bubble.left.and.bubble.right").font(.system(size:36)).foregroundColor(ink)
                    Text("从项目主页新建分析，或选择目录开始独立对话").font(.title3.bold())
                    Text("每个对话绑定一个目录和一个模型工具，重开后可接续原会话。")
                    if !qa && !chat.available(engine) {
                        Text("未找到 \(engine.rawValue)，请先安装并登录。").foregroundColor(.orange)
                    }
                }.frame(maxWidth:.infinity).foregroundColor(muted)
                Spacer()
            }
            if !chat.message.isEmpty { Text(chat.message).foregroundColor(ink).textSelection(.enabled) }
            Text("引用文件仅指定重点，工具仍可读取其他资料。发送可能将内容传给模型服务并产生费用，不自动同步到团队。")
                .foregroundColor(muted).font(.caption).fixedSize(horizontal:false,vertical:true)
        }.padding(24)
    }

    func create() {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.prompt = "绑定目录"
        if panel.runModal() == .OK, let url = panel.url { chat.create(engine,folder:url) }
    }

    var history: some View {
        ScrollView {
            LazyVStack(alignment:.leading,spacing:6) {
                ForEach(chat.chats) { item in
                    Button {
                        chat.selected = item.id
                        chat.message = ""
                    } label: {
                        VStack(alignment:.leading,spacing:5) {
                            Text(item.title).font(.headline).lineLimit(2)
                            Text(item.engine.rawValue + " · " + (desk.projectNames[item.projectID ?? ""] ?? item.folder.lastPathComponent))
                                .lineLimit(1).foregroundColor(muted).font(.caption)
                        }.padding(10).frame(maxWidth:.infinity,alignment:.leading)
                            .background(item.id == chat.selected ? ink.opacity(0.09) : Color.clear)
                            .cornerRadius(8).contentShape(Rectangle())
                    }.buttonStyle(.plain)
                }
            }
        }.frame(width:165).disabled(chat.running)
    }

    func conversation(_ item: AnalysisChat) -> some View {
        VStack(alignment:.leading,spacing:10) {
            HStack {
                Text(item.engine.rawValue).font(.headline)
                Text(item.session == nil ? "新会话" : "已绑定原会话").foregroundColor(muted)
                Spacer()
                Button { notes = item.milestone; editing = true } label: {
                    Label("阶段成果",systemImage:"note.text").foregroundColor(ink)
                }.buttonStyle(.plain).disabled(chat.running)
            }
            if let id = item.projectID, let name = desk.projectNames[id] {
                Button { desk.showProject(id) } label: {
                    Label(name,systemImage:"folder.fill").lineLimit(1).foregroundColor(ink)
                }.buttonStyle(.plain)
            }
            Label(item.folder.path,systemImage:"folder").lineLimit(1).truncationMode(.middle)
                .foregroundColor(muted).help(item.folder.path)
            Divider()
            ScrollViewReader { proxy in
                ScrollView {
                    LazyVStack(alignment:.leading,spacing:14) {
                        if !item.milestone.isEmpty {
                            Text(item.milestone).lineLimit(3).textSelection(.enabled).padding(10)
                                .frame(maxWidth:.infinity,alignment:.leading).background(paper).cornerRadius(8)
                        }
                        if item.turns.isEmpty {
                            Text("从一个具体问题开始，例如「梳理这个目录里的研究材料，列出还缺哪些证据」。")
                                .foregroundColor(muted).fixedSize(horizontal:false,vertical:true)
                        }
                        ForEach(item.turns) { turn in
                            VStack(alignment:.leading,spacing:10) {
                                Text(turn.question).padding(10).background(ink.opacity(0.08)).cornerRadius(8)
                                HStack {
                                    Text(turn.date.formatted()).font(.caption)
                                    Text(turn.state).font(.caption.bold())
                                }.foregroundColor(muted)
                                if let paths = turn.references, !paths.isEmpty {
                                    Text(paths.joined(separator:" · ")).font(.caption).foregroundColor(muted)
                                }
                                if !turn.answer.isEmpty { Text(turn.answer).fixedSize(horizontal:false,vertical:true) }
                                if turn.state == "已完成", let id = item.projectID, desk.projects.contains(where:{ $0.id == id }) {
                                    HStack(spacing:18) {
                                        Button("保存为项目成果") { kind = .results; collecting = turn }
                                        Button("提取待办") { kind = .tasks; collecting = turn }
                                    }.buttonStyle(.plain).foregroundColor(ink)
                                }
                            }.textSelection(.enabled).frame(maxWidth:.infinity,alignment:.leading)
                        }
                        Color.clear.frame(height:1).id("end")
                    }.padding(.trailing,8)
                }
                .onAppear { proxy.scrollTo("end") }
                .onChange(of:item.updated) { _ in proxy.scrollTo("end") }
            }
            Divider()
            referenceBar(item)
            HStack(alignment:.bottom) {
                TextField("输入分析问题",text:$chat.draft,axis:.vertical)
                    .lineLimit(2...6).textFieldStyle(.roundedBorder).disabled(chat.running)
                if chat.running {
                    ProgressView().controlSize(.small)
                    Button("停止") { chat.stop() }
                } else {
                    Button("发送") { Task { await chat.send() } }.buttonStyle(.borderedProminent)
                        .keyboardShortcut(.return,modifiers:.command)
                        .disabled(chat.draft.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty || qa)
                }
            }
        }
        .sheet(item:$collecting) { turn in
            CollectSheet(desk:desk,item:item,turn:turn,kind:kind)
        }
        .sheet(isPresented:$editing) {
            VStack(alignment:.leading,spacing:14) {
                Text("阶段成果与下一步").font(.title2.bold())
                Text("仅在本机保存，不会自动发给模型。").foregroundColor(muted)
                TextEditor(text:$notes).border(Color.secondary.opacity(0.2))
                HStack {
                    Spacer()
                    Button("取消") { editing = false }.keyboardShortcut(.cancelAction)
                    Button("保存") { chat.checkpoint(notes); editing = false }.keyboardShortcut(.defaultAction)
                }
            }.padding(20).frame(width:480,height:320)
        }
    }

    func referenceBar(_ item: AnalysisChat) -> some View {
        HStack {
            if chat.running {
                Text(chat.activity).foregroundColor(ink)
            } else {
                Button {
                    let panel = NSOpenPanel()
                    panel.directoryURL = item.folder
                    panel.allowsMultipleSelection = true
                    panel.prompt = "引用所选文件"
                    if panel.runModal() == .OK { chat.selectFiles(panel.urls) }
                } label: { Label("引用文件",systemImage:"paperclip") }.buttonStyle(.plain).foregroundColor(ink)
                if !chat.references.isEmpty {
                    Text(chat.references.map(\.lastPathComponent).joined(separator:" · "))
                        .lineLimit(1).truncationMode(.middle).help(chat.references.map(\.path).joined(separator:"\n"))
                    Button("清空引用") { chat.selectFiles([]) }.buttonStyle(.plain).foregroundColor(ink)
                }
            }
        }.font(.callout)
    }
}
