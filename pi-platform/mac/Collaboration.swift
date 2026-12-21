import SwiftUI

struct TeamView: View {
    @ObservedObject var desk: Desk
    let legacy: () -> Void
    @State private var email = ""
    @State private var password = ""
    @State private var confirm = false
    @State private var preview = false
    @State private var forget = false

    var body: some View {
        VStack(alignment:.leading,spacing:18) {
            HStack {
                Text(desk.pane == .copy ? "离线副本" : "团队空间").font(.title.bold())
                Spacer()
                #if WEB_DESK
                if desk.snapshot != nil { Button("打开团队看板") { preview = true } }
                #endif
                if desk.busy { ProgressView().controlSize(.small) }
                if desk.pane == .team {
                    if desk.api != nil {
                        Button("团队智能体与完整工作台") { desktop.start(false) }
                            .help("打开同一服务器的网页，需单独登录。")
                        Button("退出团队") { desk.signOut() }
                    } else {
                        Button(action:legacy) {
                            Label("完整工作台",systemImage:"macwindow").foregroundColor(ink)
                        }.buttonStyle(.plain)
                    }
                } else {
                    Button("移除离线副本…") { forget = true }
                }
            }
            if desk.pane == .team && !desk.spaces.isEmpty {
                HStack {
                    Menu(desk.online?.space.name ?? "选择工作区") {
                        ForEach(desk.spaces) { space in
                            Button(space.name) { desk.run { try await desk.sync(space) } }
                        }
                    }.frame(width:175)
                    if let space = desk.online?.space {
                        Button("同步最新") { desk.run { try await desk.sync(space) } }
                        Button("保存离线副本") { confirm = true }
                        Spacer()
                        Button("向团队发任务…") { desk.compose = true }.buttonStyle(.borderedProminent)
                    } else { Text("选择后读取团队项目和任务，不上传本机数据。").foregroundColor(muted) }
                }
            }
            if let snapshot = desk.snapshot {
                content(snapshot)
            } else if desk.spaces.isEmpty && desk.pane == .team {
                login
            }
            Spacer(minLength:0)
        }.padding(26).disabled(desk.busy)
        #if WEB_DESK
        .sheet(isPresented:$preview) {
            VStack {
                HStack {
                    Text("团队项目和任务 · 只读快照").font(.headline)
                    Spacer()
                    Button("返回团队同步") { preview = false }.keyboardShortcut(.cancelAction)
                }.padding(.horizontal)
                if let snapshot = desk.snapshot { TeamBoard(snapshot:snapshot) }
            }.padding(.top).frame(width:980,height:545)
        }
        #endif
        .alert("移除此 Mac 上的团队离线副本？",isPresented:$forget) {
            Button("取消",role:.cancel) {}
            Button("移除",role:.destructive) {
                desk.run {
                    try desk.library.forgetCopy()
                    desk.copy = nil
                    desk.switchTo(.personal)
                }
            }
        } message: { Text("团队服务器和个人记录不受影响。") }
        .alert("将团队数据保存在这台 Mac？",isPresented:$confirm) {
            Button("取消",role:.cancel) {}
            Button("保存只读副本") { desk.run { try desk.keepCopy() } }
        } message: {
            Text("保存当前列表的项目、任务及说明，替换上一份副本。同一 Mac 用户退出团队后仍能阅读。请先确认团队允许本地保存。")
        }
    }

    var login: some View {
        VStack(spacing:15) {
            Spacer()
            Image(systemName:"person.2.circle.fill").font(.system(size:44)).foregroundColor(ink)
            Text("连接 PI 团队").font(.title2.bold())
            Text("请核对服务器地址，登录信息会发送到该地址。").foregroundColor(muted)
            TextField("HTTPS 服务器地址",text:$desk.server)
                .onChange(of:desk.server) { _ in password = "" }
            TextField("团队邮箱",text:$email)
            SecureField("密码",text:$password)
            Button("登录团队") {
                let value = password
                password = ""
                desk.run { try await desk.login(email,value) }
            }.buttonStyle(.borderedProminent).disabled(email.isEmpty || password.isEmpty).keyboardShortcut(.defaultAction)
            Text("登录仅在本次运行中有效").font(.caption).foregroundColor(muted)
            Spacer()
        }.controlSize(.large).frame(width:350).frame(maxWidth:.infinity)
    }

    func content(_ snapshot: Snapshot) -> some View {
        VStack(alignment:.leading,spacing:12) {
            HStack {
                Text(snapshot.space.name).fontWeight(.semibold)
                Text(snapshot.date,style:.date)
                Text(snapshot.date,style:.time)
                Spacer()
                Text("最近 \(snapshot.issues.count) 项任务 · \(snapshot.projects.count) 个项目")
            }.font(.caption).foregroundColor(muted)
            HStack {
                TextField("搜索团队任务",text:$desk.search)
                Picker("",selection:$desk.project) {
                    Text("全部项目").tag("")
                    ForEach(snapshot.projects) { Text($0.title).tag($0.id) }
                }.frame(width:190)
            }
            ScrollView {
                LazyVStack(spacing:8) {
                    ForEach(snapshot.issues.filter { row in
                        (desk.project.isEmpty || row.project_id == desk.project) &&
                        (desk.search.isEmpty || row.title.localizedCaseInsensitiveContains(desk.search))
                    }) { row in
                        Button { desk.detail = row } label: {
                            HStack {
                                Text(row.identifier ?? "任务").font(.caption).foregroundColor(ink)
                                Text(row.title).lineLimit(2)
                                Spacer()
                                Text(row.status ?? "").font(.caption).foregroundColor(muted)
                            }.padding(14).background(paper).cornerRadius(9).contentShape(Rectangle())
                        }.buttonStyle(.plain)
                    }
                }
            }
        }
    }
}

struct Composer: View {
    @ObservedObject var desk: Desk
    @State private var source = ""
    @State private var project = ""
    @State private var title = ""
    @State private var note = ""
    @State private var confirmed = false
    @State private var error = ""
    @Environment(\.dismiss) var dismiss

    var summary: String {
        let team = desk.online?.space.name ?? ""
        let target = desk.online?.projects.first { $0.id == project }?.title ?? "不指定项目"
        return "\(team) / \(target)\n\(title)\n\(note)"
    }

    var sourcePicker: some View {
        Picker("来源",selection:$source) {
            Text("新建团队任务").tag("")
            ForEach(desk.rows.filter { ($0.kind == .tasks || $0.kind == .results) && !$0.archived }) {
                Text($0.kind.rawValue + " · " + $0.title).tag($0.id)
            }
        }.onChange(of:source) { value in
            title = desk.rows.first { $0.id == value }?.title ?? ""
            note = ""
        }
    }

    var body: some View {
        VStack(alignment:.leading,spacing:16) {
            Text("发送到 " + (desk.online?.space.name ?? "")).font(.title2.bold())
            sourcePicker
            Picker("团队项目",selection:$project) {
                Text("不指定项目").tag("")
                ForEach(desk.online?.projects ?? []) { Text($0.title).tag($0.id) }
            }
            TextField("发送的标题",text:$title)
            HStack {
                Text("发送的说明")
                Spacer()
                if let result = desk.rows.first(where:{ $0.id == source && $0.kind == .results }) {
                    Button("填入成果正文供编辑") { note = result.note }.disabled(!note.isEmpty)
                }
            }
            TextEditor(text:$note).frame(height:100).border(Color.gray.opacity(0.3))
            Text("只发送上面的标题、说明和团队项目。不会自动附带本机评论、对话或文件。发送后两边独立编辑。")
                .foregroundColor(muted).fixedSize(horizontal:false,vertical:true)
            if !error.isEmpty { Text(error).foregroundColor(.red) }
            HStack {
                Spacer()
                Button("取消") { dismiss() }
                Button("确认发送…") { confirmed = true }.disabled(title.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty)
            }
        }.padding(24).frame(width:510).disabled(desk.busy)
        .onAppear {
            if let row = desk.shareSource {
                source = row.id
                title = row.title
            }
        }
        .alert("确定发送给团队成员？",isPresented:$confirmed) {
            Button("取消",role:.cancel) {}
            Button("发送") {
                desk.run {
                    do {
                        try await desk.send(title,note:note,project:project,source:desk.rows.first { $0.id == source })
                        dismiss()
                    } catch { self.error = error.localizedDescription }
                }
            }
        } message: {
            Text(summary)
        }
    }
}

struct Detail: View {
    @ObservedObject var desk: Desk
    let item: Remote
    @State private var comments: [Comment] = []
    @State private var text = ""
    @State private var error = ""
    @Environment(\.dismiss) var dismiss

    var body: some View {
        VStack(alignment:.leading,spacing:14) {
            Text(item.title).font(.title2.bold())
            ScrollView {
                VStack(alignment:.leading,spacing:12) {
                    Text(item.description ?? "").textSelection(.enabled)
                    ForEach(comments) { comment in
                        Divider()
                        Text(comment.content).textSelection(.enabled)
                    }
                }.frame(maxWidth:.infinity,alignment:.leading)
            }.frame(height:220)
            if desk.pane == .team, let api = desk.api, let space = desk.online?.space {
                Button("读取团队评论") {
                    desk.run {
                        do { comments = try await api.comments(item,space:space) }
                        catch { self.error = error.localizedDescription }
                    }
                }
                HStack {
                    TextField("写给团队的评论",text:$text)
                    Button("发送评论") {
                        desk.run {
                            do {
                                let row = try await api.comment(text,issue:item,space:space)
                                comments.append(row)
                                text = ""
                            } catch { self.error = error.localizedDescription }
                        }
                    }.disabled(text.isEmpty)
                }
            }
            if !error.isEmpty { Text(error).foregroundColor(.red) }
            Button("关闭") { dismiss() }.keyboardShortcut(.cancelAction)
        }.padding(24).frame(width:510).disabled(desk.busy)
    }
}
