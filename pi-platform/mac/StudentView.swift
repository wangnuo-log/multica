import SwiftUI

struct StudentView: View {
    @State private var comments = [Comment]()
    private func load(_ row:Remote) {
        guard let api = desk.api, let snapshot = desk.online else { return }
        desk.run {
            do {
                let result = try await api.comments(row,space:snapshot.space)
                guard desk.api === api, desk.online?.space.id == snapshot.space.id,
                      desk.online?.user == snapshot.user, issue?.id == row.id,
                      desk.myIssues.contains(where:{ $0.id == row.id }) else { return }
                comments = result
                message = result.isEmpty ? "原任务暂无评论" : "已读取原任务评论"
            } catch { message = error.localizedDescription }
        }
    }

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
                            if row.closed {
                                Button("查看详情与评论") { comments = []; issue = row; report = ""; message = "" }
                            } else {
                                HStack {
                                    Button("查看与汇报") { comments = []; issue = row; reviewer = ""; report = ""; review = false; message = "" }
                                    Button("30 分钟后提醒") {
                                        do {
                                            try desk.studentEdit { try $0.snooze(row.id,until:Date().addingTimeInterval(1800)) }
                                            message = "已推迟本机提醒"
                                        } catch { message = error.localizedDescription }
                                    }
                                    Button("申请延期") { comments = []; issue = row; reviewer = ""; review = false; report = "申请延期，请审核。建议截止日期和原因：" }
                                }
                            }
                        }.padding(12).frame(maxWidth:.infinity,alignment:.leading).background(paper).cornerRadius(10)
                    }
                }
            }
            if let row = issue {
                HStack {
                    Text(row.title).font(.headline).lineLimit(1)
                    Spacer()
                    Button("读取原任务评论") { load(row) }
                }
                ScrollView {
                    VStack(alignment:.leading) {
                        MarkdownReply(source:row.description ?? "任务尚未填写说明，请确认目标和验收标准。")
                        ForEach(comments) { comment in
                            Divider()
                            Text(verbatim:comment.content).textSelection(.enabled)
                        }
                    }.frame(maxWidth:.infinity,alignment:.leading)
                }.frame(height:row.closed ? 180 : 105)
                if !row.closed {
                    Picker("邀请复核",selection:$reviewer) {
                        Text("不通知 Agent").tag("")
                        ForEach(reviewers) { person in Text(person.label).tag(person.id) }
                    }
                    TextEditor(text:$report).accessibilityLabel("执行结果与验收证据").frame(height:55).border(muted.opacity(0.25))
                    HStack {
                        Toggle("同时提交审核",isOn:$review)
                        Spacer()
                        Button("预览汇报") { confirmation = true }.disabled(report.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty)
                    }
                }
            }
            Text(message).foregroundColor(ink)
        }.padding(20).frame(width:620,height:520).buttonStyle(SecondaryAction()).disabled(desk.busy)
        .onChange(of:desk.online?.space.id) { _ in dismiss() }
        .onChange(of:desk.online?.user) { _ in dismiss() }
        .onChange(of:desk.myIssues.map { $0.id + String($0.closed) }) { _ in
            if let row = issue, !desk.myIssues.contains(where:{ $0.id == row.id && $0.closed == row.closed }) {
                issue = nil
                comments = []
                confirmation = false
                message = "任务已变更，请重新查看。"
            }
        }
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
