import SwiftUI

struct TeamView: View {
    @ObservedObject var desk: Desk
    let legacy: () -> Void
    @State private var invitations = [Invitation]()
    @State private var joining: Invitation?
    @State private var confirm = false
    @State private var preview = false
    @State private var forget = false
    @State private var connectionSettings = false
    @State private var mine = false
    @State private var gantt = true
    @State private var owner = ""
    @State private var state = ""
    @State private var autoRefresh = false
    private let refreshTimer = Timer.publish(every:30,on:.main,in:.common).autoconnect()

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
                    Button("连接设置") { connectionSettings = true }
                    #if PREVIEW || LAYOUT_TEST
                    Text("离线模拟 · 发布内容仅本次运行可见").foregroundColor(muted)
                    #else
                    if let api = desk.api {
                        Button("查看邀请") {
                            desk.run {
                                invitations = try await api.invitations()
                                if invitations.isEmpty { desk.notice = "暂无待接受邀请" }
                            }
                        }
                        Button("团队智能体与完整工作台") { desktop.start(false) }
                            .help("打开同一服务器的网页，需单独登录。")
                        Button("退出团队") { desk.signOut() }
                    } else {
                        Button(action:legacy) {
                            Label("完整工作台",systemImage:"macwindow").foregroundColor(ink)
                        }.buttonStyle(.plain)
                    }
                #endif
                } else {
                    Button("移除离线副本…") { forget = true }
                }
            }
            if desk.pane == .team, desk.api != nil {
                HStack(spacing:12) {
                    Image(systemName:"network").foregroundColor(ink)
                    VStack(alignment:.leading,spacing:4) {
                        Text(desk.api?.origin.absoluteString ?? "").font(.callout).textSelection(.enabled)
                        Text(desk.teamEmail.isEmpty ? "离线模拟账号" : desk.teamEmail).font(.caption).foregroundColor(muted)
                    }
                    Spacer()
                    Toggle("每 30 秒刷新",isOn:$autoRefresh).toggleStyle(.switch).fixedSize()
                    Button("刷新") {
                        if let space = desk.online?.space { desk.run { try await desk.sync(space,refreshing:true) } }
                    }.disabled(desk.online == nil)
                }.padding(12).background(paper).cornerRadius(12)
            }
            if let api = desk.api, !invitations.isEmpty {
                Menu("加入受邀空间") {
                    ForEach(invitations) { invite in
                        Button(invite.workspace_name) { joining = invite }
                    }
                }.frame(width:180).alert(item:$joining) { invite in
                    Alert(title:Text("确认加入 " + invite.workspace_name + "？"),
                          primaryButton:.default(Text("加入")) {
                            desk.run {
                                desk.spaces = try await api.accept(invite)
                                invitations = []
                            }
                          },secondaryButton:.cancel(Text("取消")))
                }
            }
            if let draft = desk.pendingText {
                VStack(alignment:.leading,spacing:9) {
                    HStack {
                        Label("联合发布草稿",systemImage:"doc.text").font(.headline)
                        Text("\(draft.count) 字 · 尚未发送").font(.caption).foregroundColor(muted)
                        Spacer()
                        Button("放弃草稿") { desk.pendingText = nil }
                    }
                    Text(draft).lineLimit(2).frame(maxWidth:.infinity,alignment:.leading)
                    if desk.api == nil { Text("登录后选择接收空间").foregroundColor(muted) }
                }.padding(14).background(paper).cornerRadius(12)
            }
            if desk.pane == .team && !desk.spaces.isEmpty {
                HStack {
                    Text(desk.pendingText == nil ? "当前空间" : "发布到").font(.headline)
                    Menu(desk.online?.space.name ?? "选择团队空间") {
                        ForEach(desk.spaces) { space in
                            Button(space.name) { desk.run { try await desk.sync(space) } }
                        }
                    }.frame(width:194)
                    Spacer()
                    if let space = desk.online?.space {
                        Menu {
                            Button("同步最新") { desk.run { try await desk.sync(space) } }
                            Button("保存离线副本") { confirm = true }
                        } label: { Image(systemName:"ellipsis.circle") }
                            .menuStyle(.borderlessButton).frame(width:38).help("同步与离线副本")
                        Button("我的任务") { mine = true }.sheet(isPresented:$mine) { StudentView(desk:desk) }
                        Button(desk.pendingText == nil ? "新建团队任务" : "编辑并预览") { desk.compose = true }
                            .buttonStyle(.borderedProminent)
                    }
                }
                if desk.online == nil {
                    ScrollView {
                        VStack(alignment:.leading,spacing:10) {
                            Text("选择空间以查看项目和任务，不会自动发布。").foregroundColor(muted)
                            ForEach(desk.spaces) { space in
                                Button { desk.run { try await desk.sync(space) } } label: {
                                    HStack {
                                        Image(systemName:"person.2.fill").foregroundColor(ink)
                                        Text(space.name).font(.headline)
                                        Spacer()
                                        Image(systemName:"chevron.right").foregroundColor(muted)
                                    }.padding(17).background(paper).cornerRadius(10).contentShape(Rectangle())
                                }.buttonStyle(.plain)
                            }
                        }
                    }
                }
            }
            if let snapshot = desk.snapshot {
                content(snapshot)
            } else if desk.api == nil && desk.pane == .team {
                login
            }
            Spacer(minLength:0)
        }.padding(26).buttonStyle(SecondaryAction()).disabled(desk.busy)
        .onReceive(refreshTimer) { _ in
            if autoRefresh, desk.pane == .team, !desk.busy, !connectionSettings, !desk.compose, desk.detail == nil,
               let space = desk.online?.space {
                desk.run { try await desk.sync(space,refreshing:true) }
            }
        }
        .sheet(isPresented:$connectionSettings) {
            TeamConnectionSettings(desk:desk)
        }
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

    var login: some View { TeamLogin(desk:desk) }

    func content(_ snapshot: Snapshot) -> some View {
        let matches = snapshot.issues.filter { row in
            (owner.isEmpty || (row.assignee_id ?? "-") == owner) &&
            (state.isEmpty || row.state == state) &&
            (desk.project.isEmpty || row.project_id == desk.project) &&
            (desk.search.isEmpty || row.title.localizedCaseInsensitiveContains(desk.search))
        }
        return VStack(alignment:.leading,spacing:12) {
            HStack {
                Text(snapshot.space.name).fontWeight(.semibold)
                Text(snapshot.date,style:.date)
                Text(snapshot.date,style:.time)
                Spacer()
                Text("\(matches.count) / \(snapshot.issues.count) 项任务")
                Picker("视图",selection:$gantt) {
                    Text("甘特图").tag(true)
                    Text("列表").tag(false)
                }.pickerStyle(.segmented).labelsHidden().frame(width:144)
            }.font(.caption).foregroundColor(muted)
            HStack {
                TextField("搜索团队任务",text:$desk.search)
                Picker("",selection:$desk.project) {
                    Text("全部项目").tag("")
                    ForEach(snapshot.projects) { Text($0.title).tag($0.id) }
                }.labelsHidden().frame(width:145)
                Picker("负责人",selection:$owner) {
                    Text("全部负责人").tag("")
                    ForEach(Set(snapshot.issues.map { $0.assignee_id ?? "-" }).sorted(),id:\.self) { id in
                        Text(snapshot.issues.first { ($0.assignee_id ?? "-") == id }?.owner ?? id).tag(id)
                    }
                }.labelsHidden().frame(width:138)
                Picker("状态",selection:$state) {
                    Text("全部状态").tag("")
                    ForEach(Set(snapshot.issues.map(\.state)).sorted(),id:\.self) { Text($0).tag($0) }
                }.labelsHidden().frame(width:115)
            }
            if gantt && !matches.isEmpty {
                ScheduleView(rows:matches,open:{ desk.detail = $0 })
            } else {
            ScrollView {
                LazyVStack(spacing:8) {
                    if matches.isEmpty {
                        VStack(spacing:10) {
                            Image(systemName:"tray").font(.title)
                            Text(snapshot.issues.isEmpty ? "这个空间暂无任务" : "没有匹配的团队任务")
                        }.padding(.top,22).foregroundColor(muted)
                    }
                    ForEach(matches) { row in
                        Button { desk.detail = row } label: {
                            HStack {
                                Text(row.identifier ?? "任务").font(.caption).foregroundColor(ink)
                                Text(row.title).lineLimit(2)
                                Spacer()
                                Text(row.owner).lineLimit(1).frame(maxWidth:124)
                                Text(row.state).font(.caption).foregroundColor(muted)
                            }.padding(14).background(paper).cornerRadius(9).contentShape(Rectangle())
                        }.buttonStyle(.plain)
                    }
                }
            }
            }
        }.onAppear { owner = ""; state = "" }
    }
}

struct Composer: View {
    @ObservedObject var desk: Desk
    @State private var source = ""
    @State private var project = ""
    @State private var title = ""
    @State private var note = ""
    @State private var confirmed = false
    @State private var plan = Assignment()
    @State private var people = [Recipient]()
    @State private var owner = ""
    @State private var spaceID = ""
    @State private var account = ""
    @State private var connection: Team?
    private var ready:Bool { plan.missing.isEmpty && !title.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty }
    private var fields:some View {
        VStack(alignment:.leading,spacing:9) {
            Picker("负责人",selection:$owner) {
                Text("选择成员或 Agent").tag("")
                ForEach(people) { person in Text(person.label).tag(person.id) }
            }.onChange(of:owner) { id in plan.recipient = people.first { $0.id == id } }
            HStack { Text("目标").frame(width:58,alignment:.leading); TextField("目标 · 需要解决的问题",text:$plan.goal) }
            HStack { Text("交付物").frame(width:58,alignment:.leading); TextField("交付物 · 例如报告和可复核的数据表",text:$plan.deliverable) }
            HStack { Text("验收标准").frame(width:58,alignment:.leading); TextField("验收标准 · 如何判断已经完成",text:$plan.acceptance) }
            HStack { Text("权限边界").frame(width:58,alignment:.leading); TextField("权限边界 · 允许使用的资料与操作",text:$plan.scope) }
            HStack {
                HStack { Text("开始").frame(width:58,alignment:.leading); TextField("开始 yyyy-MM-dd",text:$plan.start) }
                HStack { Text("截止").frame(width:58,alignment:.leading); TextField("截止 yyyy-MM-dd",text:$plan.due) }
            }
            if !plan.missing.isEmpty {
                Text("请补充或核对" + plan.missing.joined(separator:"、")).font(.caption).foregroundColor(.orange)
            }
        }
    }
    @State private var error = ""
    @Environment(\.dismiss) var dismiss

    var summary: String {
        let team = desk.online?.space.name ?? ""
        let target = desk.online?.projects.first { $0.id == project }?.title ?? "不指定项目"
        return "\(desk.api?.origin.host ?? "") · \(team) · 按团队项目权限可见\n \(target)\n\(title)\n\(plan.description(note))"
    }

    var sourcePicker: some View {
        Picker("来源",selection:$source) {
            Text("新建团队任务").tag("")
            ForEach(desk.rows.filter { $0.kind == .tasks && !$0.archived }) {
                Text($0.kind.rawValue + " · " + $0.title).tag($0.id)
            }
        }.onChange(of:source) { value in
            title = desk.rows.first { $0.id == value }?.title ?? ""
            note = ""
        }
    }

    var body: some View {
        VStack(alignment:.leading,spacing:10) {
            Text("发送到 " + (desk.online?.space.name ?? "")).font(.title2.bold())
            if desk.pendingText == nil { sourcePicker }
            Picker("团队项目",selection:$project) {
                Text("不指定项目").tag("")
                ForEach(desk.online?.projects ?? []) { Text($0.title).tag($0.id) }
            }
            HStack { Text("标题").frame(width:58,alignment:.leading); TextField("发送的标题",text:$title) }
            fields
            HStack {
                Text("选定的补充资料")
                Spacer()
            }
            TextEditor(text:$note).frame(height:65).border(Color.gray.opacity(0.3))
            Text("仅发布预览内容。平台可能立即执行分派给 Agent 的任务。权限说明不会更改平台授权。")
                .foregroundColor(muted).fixedSize(horizontal:false,vertical:true)
            if !error.isEmpty { Text(error).foregroundColor(.red) }
            HStack {
                Spacer()
                Button("取消") { dismiss() }
                Button("预览并确认…") { confirmed = true }.buttonStyle(SecondaryAction()).disabled(!ready)
            }
        }.padding(18).frame(width:570).buttonStyle(SecondaryAction()).disabled(desk.busy)
        .task {
            guard let api = desk.api, let snapshot = desk.online else { return }
            connection = api
            account = api.user
            spaceID = snapshot.space.id
            do { people = try await api.recipients(snapshot.space) }
            catch { self.error = error.localizedDescription }
        }
        .onAppear {
            if let draft = desk.pendingText {
                title = String(draft.split(separator:"\n").first?.prefix(50) ?? "")
                note = draft
                plan.extract(draft)
            } else if let row = desk.shareSource {
                source = row.id
                title = row.title
            }
        }
        .sheet(isPresented:$confirmed) {
            VStack(alignment:.leading,spacing:12) {
                Text("确认派发").font(.title2.bold())
                ScrollView { Text(verbatim:summary).textSelection(.enabled).frame(maxWidth:.infinity,alignment:.leading) }
                HStack {
                    Button("返回修改") { confirmed = false }
                    Spacer()
                    Button("确认发布") {
                        confirmed = false
                        desk.run {
                            do {
                                guard ready, desk.online?.space.id == spaceID, desk.api === connection, desk.api?.user == account else {
                                    throw Problem("空间或账号已改变，请重新预览。")
                                }
                                try await desk.send(title,note:note,project:project,source:desk.rows.first { $0.id == source },assignment:plan)
                                dismiss()
                            } catch { self.error = error.localizedDescription }
                        }
                    }
                }
            }.padding(20).frame(width:490,height:415)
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
                    MarkdownReply(source:item.description ?? "")
                    ForEach(comments) { comment in
                        Divider()
                        MarkdownReply(source:comment.content)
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

struct PublishSelection: View {
    @ObservedObject var desk: Desk
    let item: AnalysisChat
    @Environment(\.dismiss) var dismiss
    @State private var selection = Set<String>()
    struct Part: Identifiable {
        let id, name, text: String
    }

    var parts: [Part] {
        var result = [Part]()
        for turn in item.turns {
            result.append(Part(id:"q"+turn.id.uuidString,name:"我的问题",text:turn.question))
            if !turn.answer.isEmpty {
                result.append(Part(id:"a"+turn.id.uuidString,name:"模型回复",text:turn.answer))
            }
        }
        for row in desk.rows where !row.archived && row.sourceChat == item.id && row.kind == .tasks {
            result.append(Part(id:"r"+row.id,name:row.kind.rawValue,text:row.title + "\n" + row.note))
        }
        return result
    }

    var body: some View {
        VStack(alignment:.leading,spacing:14) {
            Text("联合发布到团队").font(.title2.bold())
            Text("仅勾选需要分享的内容。下一步选择团队空间，编辑并预览任务。").foregroundColor(muted)
            List(parts) { part in
                Toggle(isOn:Binding(get:{ selection.contains(part.id) },set:{ on in
                    if on { selection.insert(part.id) } else { selection.remove(part.id) }
                })) {
                    VStack(alignment:.leading,spacing:5) {
                        Text(part.name).font(.caption.bold()).foregroundColor(ink)
                        Text(part.text).lineLimit(4)
                    }.padding(.vertical,5)
                }
            }
            HStack {
                Button("取消") { dismiss() }
                Spacer()
                Text("已选 \(selection.count) 项").foregroundColor(muted)
                Button("选择团队空间") {
                    let body = parts.filter { selection.contains($0.id) }.map(\.text).joined(separator:"\n\n")
                    dismiss()
                    desk.switchTo(.team)
                    desk.pendingText = body
                }.disabled(selection.isEmpty).buttonStyle(.borderedProminent)
            }
        }.padding(22).frame(width:520,height:420)
    }
}

struct TeamLogin: View {
    @ObservedObject var desk: Desk
    @State private var email = ""
    @State private var password = ""
    @State private var status = ""
    @State private var checking = false

    func probe() async {
        guard !checking else { return }
        let address = desk.server
        checking = true
        defer { checking = false }
        do {
            try await Team(server:Team.endpoint(address)).probe()
            if desk.server == address { status = "HTTPS 可达 · 等待登录" }
        } catch {
            if desk.server == address { status = error.localizedDescription }
        }
    }
    var body: some View {
        VStack(spacing:15) {
            Spacer()
            Image(systemName:"person.2.circle.fill").font(.system(size:44)).foregroundColor(ink)
            Text("连接 PI 团队").font(.title2.bold())
            Text("请核对服务器地址，登录信息会发送到该地址。").foregroundColor(muted)
            VStack(spacing:15) {
                TextField("HTTPS 服务器地址",text:$desk.server)
                    .onChange(of:desk.server) { _ in password = ""; status = "" }
                HStack {
                    Button("检测连接") { Task { await probe() } }
                        .buttonStyle(SecondaryAction()).disabled(checking)
                    Text(checking ? "检测中…" : status).font(.caption).foregroundColor(muted)
                }.frame(maxWidth:.infinity,alignment:.leading)
                TextField("团队邮箱",text:$email)
                SecureField("密码",text:$password)
            }
            Button("登录团队") {
                let value = password
                password = ""
                desk.error = ""
                desk.run { try await desk.login(email.trimmingCharacters(in:.whitespacesAndNewlines),value) }
            }.buttonStyle(.borderedProminent).disabled(email.isEmpty || password.isEmpty).keyboardShortcut(.defaultAction)
            if desk.busy { ProgressView("正在连接…").controlSize(.small) }
            if !desk.error.isEmpty { Text(desk.error).font(.caption).foregroundColor(.red).fixedSize(horizontal:false,vertical:true) }
            Text("登录仅在本次运行中有效").font(.caption).foregroundColor(muted)
            Spacer()
        }.controlSize(.large).frame(width:365).frame(maxWidth:.infinity)
        #if !PREVIEW && !LAYOUT_TEST
        .task {
            if !qa && desk.server == Team.standard.absoluteString { await probe() }
        }
        #endif
    }

}

struct TeamConnectionSettings: View {
    @ObservedObject var desk: Desk
    @Environment(\.dismiss) var dismiss
    var body: some View {
        VStack(alignment:.leading,spacing:16) {
            HStack {
                Text("团队连接设置").font(.title2.bold())
                Spacer()
                Button("完成") { dismiss() }.buttonStyle(SecondaryAction())
            }
            if desk.api != nil {
                LabeledContent("登录 URL",value:desk.api?.origin.absoluteString ?? "")
                LabeledContent("邮箱",value:desk.teamEmail.isEmpty ? "模拟账号" : desk.teamEmail)
                LabeledContent("密码",value:"本次登录有效 · 未保存")
                Text("更换地址或账号需先退出，重新输入邮箱与密码。").foregroundColor(muted)
                #if !PREVIEW && !LAYOUT_TEST
                Button("退出并更换连接") {
                    desk.signOut()
                    desk.switchTo(.team)
                }
                #else
                Text("此试用包使用模拟团队，不会向服务器发送凭据。").foregroundColor(muted)
                #endif
            } else { TeamLogin(desk:desk) }
        }.padding(24).frame(width:490,height:440)
    }
}

struct StudentView: View {
    @ObservedObject var desk:Desk
    @Environment(\.dismiss) var dismiss
    @State private var issue:Remote?
    @State private var report = ""
    @State private var review = false
    @State private var reviewers = [Recipient]()
    @State private var reviewer = ""
    private var bodyText:String {
        guard let agent = reviewers.first(where:{ $0.id == reviewer }) else { return report }
        return "[@复核助手](mention://agent/" + agent.key + ") 请按原任务验收标准复核汇报，缺少依据请追问，在本任务下评论反馈。\n\n" + report
    }
    @State private var confirmation = false
    @State private var message = ""
    var body: some View {
        VStack(alignment:.leading,spacing:12) {
            HStack {
                Text("我的任务 · " + (desk.online?.space.name ?? "")).font(.title2.bold())
                Spacer()
                Button("同步") {
                    if let space = desk.online?.space { desk.run { try await desk.sync(space,refreshing:true) } }
                }
                Button("关闭") { dismiss() }
            }
            Text("按本机日期提醒开始和截止，客户端退出后暂停。稍后提醒不会改变团队截止日期。").foregroundColor(muted)
            ScrollView {
                LazyVStack(alignment:.leading,spacing:12) {
                    if desk.myIssues.isEmpty { Text("当前空间没有分派给你的任务。") }
                    ForEach(desk.myIssues) { row in
                        VStack(alignment:.leading,spacing:8) {
                            Text(row.title).font(.headline)
                            Text(row.state + " · " + ScheduleEntry(row).period).foregroundColor(muted)
                            if !row.closed {
                                HStack {
                                    Button("查看与汇报") { issue = row; reviewer = ""; report = ""; review = false; message = "" }
                                    Button("30 分钟后提醒") {
                                        do {
                                            try desk.studentEdit { try $0.snooze(row.id,until:Date().addingTimeInterval(1800)) }
                                            message = "已推迟本机提醒"
                                        } catch { message = error.localizedDescription }
                                    }
                                    Button("申请延期") { issue = row; reviewer = ""; review = false; report = "申请延期，请审核。建议截止日期和原因：" }
                                }
                            }
                        }.padding(12).frame(maxWidth:.infinity,alignment:.leading).background(paper).cornerRadius(10)
                    }
                }
            }
            if let row = issue {
                Text(row.title).font(.headline)
                ScrollView { MarkdownReply(source:row.description ?? "") }.frame(height:85)
                Picker("邀请复核",selection:$reviewer) {
                    Text("不通知 Agent").tag("")
                    ForEach(reviewers) { person in Text(person.label).tag(person.id) }
                }
                TextEditor(text:$report).frame(height:55).border(muted.opacity(0.25))
                HStack {
                    Toggle("同时提交审核",isOn:$review)
                    Spacer()
                    Button("预览汇报") { confirmation = true }.disabled(report.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty)
                }
            }
            Text(message).foregroundColor(ink)
        }.padding(20).frame(width:620,height:520).buttonStyle(SecondaryAction()).disabled(desk.busy)
        .task {
            if let space = desk.online?.space, let api = desk.api {
                do { reviewers = try await api.recipients(space).filter { $0.kind == "agent" } }
                catch { message = "未能获取复核助手，仍可直接汇报。" }
            }
        }
        .alert("确认在原任务下发布评论？",isPresented:$confirmation) {
            Button("取消",role:.cancel) {}
            Button("发布") {
                guard let row = issue else { return }
                desk.run {
                    do {
                        try await desk.report(bodyText,issue:row,status:review ? "in_review" : nil)
                        message = "已汇报到 " + row.title + (reviewer.isEmpty ? "" : " · 请在任务评论查看复核回复")
                        issue = nil
                    } catch { message = "请核对评论和任务状态。" + error.localizedDescription }
                }
            }
        } message: { Text((issue?.title ?? "") + "\n" + bodyText + (review ? "\n提交审核" : "")) }
    }
}
