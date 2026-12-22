import SwiftUI

struct ChatView: View {
    @ObservedObject var chat: LocalChat
    @ObservedObject var desk: Desk
    @State private var collecting: AnalysisChat.Turn?
    @State private var importing = false
    @State private var switching = false
    @State private var destination = Engine.codex
    @State private var engine = Engine.codex
    @State private var notes = ""
    @State private var editing = false

    @State private var query = ""
    @State private var settings = false
    @State private var name = ""
    @State private var model = ""
    @State private var preview = ""
    @State private var showingFile = false
    @State private var sharing = false
    @State private var modelPanel = false

    @State private var collapsed = Set<String>()
    @State private var showHistory = true

    var body: some View {
        HStack(spacing:0) {
            if showHistory || chat.current == nil {
                history
                Divider()
            }
            VStack(alignment:.leading,spacing:12) {
                if let item = chat.current {
                    conversation(item)
                } else {
                    Spacer()
                    VStack(spacing:16) {
                        Image(systemName:"bubble.left.and.bubble.right").font(.system(size:32)).foregroundColor(ink)
                        Text("从哪里开始？").font(.title.bold())
                        Text("打开项目继续分析，或选择一个本机目录开始新对话。").foregroundColor(muted)
                        HStack {
                            Button("打开项目") { desk.switchTo(.personal,.projects) }.buttonStyle(SecondaryAction())
                            Button("选择文件夹",action:create).buttonStyle(.borderedProminent)
                        }
                    }.frame(maxWidth:.infinity)
                    Spacer()
                }
                if !chat.message.isEmpty { Text(chat.message).foregroundColor(ink).textSelection(.enabled) }
                #if PREVIEW || LAYOUT_TEST
                Label("离线试用 · 模型回复和团队发布均为模拟",systemImage:"lock")
                    .font(.caption).foregroundColor(muted).frame(maxWidth:.infinity)
                #else
                Text("续聊会使用原工具的会话上下文。发送可能包含工作目录资料并产生费用，不自动同步到团队。")
                    .font(.caption).foregroundColor(muted).fixedSize(horizontal:false,vertical:true)
                #endif
            }.padding(.horizontal,24).padding(.vertical,17).frame(maxWidth:.infinity)
        }
    }

    func create() { create(engine) }

    func create(_ choice: Engine) {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.prompt = "绑定目录"
        if panel.runModal() == .OK, let url = panel.url { query = ""; collapsed.remove(""); chat.create(choice,folder:url) }
    }

    var history: some View {
        let matches = chat.chats.filter { item in
            query.isEmpty || [item.title,item.folder.path,desk.projectNames[item.projectID ?? ""] ?? ""]
                .joined(separator:" ").localizedCaseInsensitiveContains(query)
        }
        let groups = Dictionary(grouping:matches) { $0.projectID ?? "" }
        return VStack(alignment:.leading,spacing:14) {
            HStack {
                Text("本机对话").font(.system(size:19,weight:.bold))
                Spacer()
                Menu {
                    ForEach(Engine.allCases,id:\.self) { choice in
                        Button("使用 \(choice.rawValue) 新建") { create(choice) }
                    }
                    Divider()
                    Button("从项目开始") { desk.switchTo(.personal,.projects) }
                } label: { Image(systemName:"square.and.pencil").font(.title3) }
                .menuStyle(.borderlessButton).frame(width:38).help("新建对话")
            }
            HStack {
                Image(systemName:"magnifyingglass").foregroundColor(muted)
                TextField("搜索项目、文件夹或会话",text:$query).textFieldStyle(.plain).font(.callout)
                if !query.isEmpty { Button { query = "" } label: { Image(systemName:"xmark.circle.fill") }.buttonStyle(.plain) }
            }.padding(9).background(Color.white).cornerRadius(9)
            ScrollView {
                LazyVStack(alignment:.leading,spacing:18) {
                    ForEach(groups.keys.sorted(by:{ (desk.projectNames[$0] ?? "～") < (desk.projectNames[$1] ?? "～") }),id:\.self) { id in
                        VStack(alignment:.leading,spacing:7) {
                            Button {
                                if collapsed.contains(id) { collapsed.remove(id) } else { collapsed.insert(id) }
                            } label: {
                                HStack {
                                    Image(systemName:collapsed.contains(id) && query.isEmpty ? "chevron.right" : "chevron.down")
                                        .font(.caption.bold()).frame(width:12)
                                    Text(desk.projectNames[id] ?? "独立对话").font(.headline).lineLimit(2)
                                    Spacer()
                                    Text(String(groups[id]?.count ?? 0)).font(.caption).foregroundColor(muted)
                                }.contentShape(Rectangle())
                            }.buttonStyle(.plain)
                            if !collapsed.contains(id) || !query.isEmpty { folders(groups[id] ?? []) }
                        }
                    }
                    if matches.isEmpty { Text(chat.chats.isEmpty ? "还没有会话" : "没有匹配的会话").foregroundColor(muted) }
                }.padding(.top,6)
            }
            Button { importing = true } label: {
                Label("导入本地会话",systemImage:"square.and.arrow.down").frame(maxWidth:.infinity)
            }.buttonStyle(SecondaryAction())
            .sheet(isPresented:$importing) { ImportView(desk:desk) }
            Button { desk.switchTo(.personal,.projects) } label: {
                Label("浏览全部项目",systemImage:"folder").frame(maxWidth:.infinity)
            }.buttonStyle(SecondaryAction())
        }.padding(.horizontal,14).padding(.vertical,20).frame(width:228).background(paper.opacity(0.68)).disabled(chat.running)
    }

    func folders(_ items: [AnalysisChat]) -> some View {
        let grouped = Dictionary(grouping:items,by:\.folder)
        return ForEach(grouped.keys.sorted { $0.path < $1.path },id:\.self) { folder in
            Label(folder.lastPathComponent,systemImage:"folder").font(.caption).foregroundColor(muted).padding(.leading,13)
                .lineLimit(1).help(folder.path)
            ForEach(grouped[folder] ?? []) { item in
                Button {
                    chat.selected = item.id
                    chat.message = ""
                } label: {
                    VStack(alignment:.leading,spacing:4) {
                        Text(item.title).lineLimit(2).foregroundColor(item.id == chat.selected ? ink : .primary)
                        HStack {
                            Text(item.model ?? item.engine.rawValue).lineLimit(1)
                            Spacer()
                            Text(item.updated,style:.time)
                        }.font(.caption).foregroundColor(muted)
                    }.padding(9).frame(maxWidth:.infinity,alignment:.leading)
                        .background(item.id == chat.selected ? ink.opacity(0.10) : Color.clear)
                        .cornerRadius(8).contentShape(Rectangle())
                }.buttonStyle(.plain)
            }
        }
    }

    func conversation(_ item: AnalysisChat) -> some View {
        VStack(alignment:.leading,spacing:10) {
            HStack(spacing:12) {
                Button { showHistory.toggle() } label: { Image(systemName:"sidebar.left") }
                    .buttonStyle(.plain).foregroundColor(muted).help("显示或隐藏会话列表")
                VStack(alignment:.leading,spacing:4) {
                    Text(item.title).font(.system(size:18,weight:.semibold)).lineLimit(1).help(item.title)
                    Button {
                        if let id = item.projectID { desk.showProject(id) }
                        else { NSWorkspace.shared.open(item.folder) }
                    } label: {
                        Label([desk.projectNames[item.projectID ?? ""],item.folder.lastPathComponent]
                            .compactMap { $0 }.joined(separator:" / "),systemImage:"folder")
                            .font(.caption).lineLimit(1).foregroundColor(muted)
                    }.buttonStyle(.plain).help(item.folder.path)
                }
                Spacer()
                Button { sharing = true } label: { Label("联合发布",systemImage:"square.and.arrow.up") }
                    .buttonStyle(SecondaryAction()).disabled(chat.running || item.turns.isEmpty)
                Menu {
                    Button("重命名与模型设置") { configure(item) }
                    Button("起草派发任务") {
                        chat.draft += "\n请根据本会话起草任务，信息不全请先追问。确认后按每行一个字段输出，使用以下中文字段名和全角冒号：目标、交付物、验收标准、权限边界、开始日期、截止日期。日期用 yyyy-MM-dd。不要自行发布。"
                    }.disabled(chat.running)
                    Button("会话笔记") { notes = item.milestone; editing = true }
                    Button("在此目录新建对话") {
                        query = ""
                        collapsed.remove(item.projectID ?? "")
                        chat.create(item.engine,folder:item.folder,projectID:item.projectID)
                    }
                } label: { Image(systemName:"ellipsis.circle") }
                    .menuStyle(.borderlessButton).frame(width:36).disabled(chat.running).help("更多操作")
            }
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
                                MarkdownReply(source:turn.question).padding(13).background(ink.opacity(0.08)).cornerRadius(14)
                                    .frame(maxWidth:.infinity,alignment:.trailing)
                                Label(item.engine.rawValue,systemImage:"sparkles").font(.headline).foregroundColor(ink)
                                HStack {
                                    Text(turn.date.formatted()).font(.caption)
                                    Text(turn.model ?? "默认模型").lineLimit(1)
                                    Text(turn.state).font(.caption.bold())
                                }.foregroundColor(muted)
                                if let paths = turn.references, !paths.isEmpty {
                                    Text(paths.joined(separator:" · ")).font(.caption).foregroundColor(muted)
                                }
                                if !turn.answer.isEmpty { MarkdownReply(source:turn.answer) }
                                else if item.imported == true && turn.state != "分析中" {
                                    Text("原记录暂无文字回复").font(.caption).foregroundColor(muted)
                                }
                                if turn.state == "已完成", item.projectID == nil || desk.projects.contains(where:{ $0.id == item.projectID }) {
                                    HStack(spacing:18) {
                                        Button("提取待办") { collecting = turn }
                                    }.buttonStyle(SecondaryAction())
                                }
                            }.textSelection(.enabled).frame(maxWidth:.infinity,alignment:.leading)
                        }
                        Color.clear.frame(height:1).id("end")
                    }.padding(.trailing,8)
                }
                .onAppear { proxy.scrollTo("end") }
                .onChange(of:item.updated) { _ in proxy.scrollTo("end") }
            }
            VStack(alignment:.leading,spacing:10) {
                TextField("提出问题，或添加文件作为参考…",text:$chat.draft,axis:.vertical)
                    .lineLimit(2...4).textFieldStyle(.plain).disabled(chat.running)
                HStack {
                    referenceBar(item)
                    Spacer(minLength:4)
                    if chat.running {
                        ProgressView().controlSize(.small)
                        Button("停止") { chat.stop() }.buttonStyle(SecondaryAction())
                    } else {
                        Button { Task { await chat.send() } } label: {
                            Image(systemName:"arrow.up").font(.headline).foregroundColor(.white)
                                .frame(width:32,height:32).background(chat.draft.isEmpty ? muted.opacity(0.5) : ink).clipShape(Circle())
                        }.buttonStyle(.plain).help("发送 ⌘↩").accessibilityLabel("发送")
                            .keyboardShortcut(.return,modifiers:.command)
                            .disabled(chat.draft.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty || qa)
                    }
                }
            }.padding(14).background(Color.white).cornerRadius(16)
                .overlay(RoundedRectangle(cornerRadius:16).stroke(muted.opacity(0.24)))
                .shadow(color:Color.black.opacity(0.05),radius:7,y:3)
        }
        .sheet(isPresented:$switching) {
            SwitchEngine(chat:chat,engine:destination,summary:item.turns.last.map {
                "前一轮问题\n" + String($0.question.prefix(350)) + "\n\n回复节选\n" + String($0.answer.prefix(800))
            } ?? "")
        }
        .sheet(isPresented:$modelPanel) { ModelPanel(chat:chat) }
        .sheet(isPresented:$sharing) { PublishSelection(desk:desk,item:item) }
        .sheet(isPresented:$showingFile) {
            VStack {
                ScrollView { Text(preview).textSelection(.enabled).frame(maxWidth:.infinity,alignment:.leading) }
                Button("关闭") { showingFile = false }
            }.padding().frame(width:520,height:380)
        }
        .sheet(isPresented:$settings) {
            VStack(alignment:.leading,spacing:14) {
                Text("对话设置").font(.title2.bold())
                TextField("会话名称，留空使用首条问题",text:$name)
                TextField("模型 ID，留空使用工具默认模型",text:$model)
                Text("填写 \(item.engine.rawValue) 账号可用的模型 ID。下一轮生效，权限由服务商验证。").foregroundColor(muted)
                HStack {
                    Button("取消") { settings = false }
                    Button("保存") { chat.configure(title:name,model:model); settings = false }
                }
            }.padding(24).frame(width:440)
        }
        .sheet(item:$collecting) { turn in
            CollectSheet(desk:desk,item:item,turn:turn)
        }
        .sheet(isPresented:$editing) {
            VStack(alignment:.leading,spacing:14) {
                Text("会话笔记与下一步").font(.title2.bold())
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

    func configure(_ item: AnalysisChat) {
        name = item.alias ?? ""
        model = item.model ?? ""
        settings = true
    }

    func referenceBar(_ item: AnalysisChat) -> some View {
        HStack {
            if chat.running {
                Text(chat.activity).foregroundColor(ink)
            } else {
                Menu(item.engine.rawValue) {
                    ForEach(Engine.allCases,id:\.self) { option in
                        Button(option.rawValue + (chat.available(option) ? "" : " · 未安装")) {
                            destination = option
                            switching = true
                        }.disabled(option == item.engine)
                    }
                }.menuStyle(.borderlessButton).frame(width:105).help("切换执行工具")
                Menu(item.model ?? "默认模型") {
                    Button("工具默认") { chat.configure(title:item.alias ?? "",model:"") }
                    ForEach(chat.models(item.engine),id:\.self) { id in
                        Button(id) { chat.configure(title:item.alias ?? "",model:id) }
                    }
                    Button("选择模型与查看用量…") { modelPanel = true }
                    Button("指定模型 ID…") { configure(item) }
                }.menuStyle(.borderlessButton).frame(width:110)
                Button { modelPanel = true } label: {
                    Image(systemName:"chart.pie").foregroundColor(ink)
                }.buttonStyle(.plain).help("模型、额度与上下文").accessibilityLabel("模型、额度与上下文")
                Button {
                    let panel = NSOpenPanel()
                    panel.directoryURL = item.folder
                    panel.allowsMultipleSelection = true
                    panel.prompt = "添加文本"
                    if panel.runModal() == .OK {
                        chat.selectFiles(chat.references + panel.urls.filter { !chat.references.contains($0) })
                    }
                } label: { Image(systemName:"paperclip").help("添加文件").accessibilityLabel("添加文件") }.buttonStyle(.plain).foregroundColor(ink)
                ScrollView(.horizontal,showsIndicators:true) {
                    HStack {
                        ForEach(chat.references,id:\.self) { file in
                            HStack {
                                Button(file.lastPathComponent) {
                                    if let i = chat.references.firstIndex(of:file) {
                                        preview = chat.contents[i]
                                        showingFile = true
                                    }
                                }
                                Button { chat.removeFile(file) } label: {
                                    Image(systemName:"xmark.circle")
                                }.help("移除附件")
                            }.buttonStyle(.plain).padding(5).background(paper).cornerRadius(6)
                        }
                    }
                }.frame(height:30)
            }
        }.font(.callout)
    }
}
