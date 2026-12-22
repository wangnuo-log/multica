import Foundation

// Scope is supplied by the authenticated adapter, never by task content.
struct StudentTaskScope: Codable, Hashable {
    let server: String
    let account: String
    let workspace: String
}

struct StudentTaskState: Codable {
    struct Task: Codable, Identifiable {
        let id: String
        var title: String
        var goal: String
        var acceptance: String
        var due: Date?
        var closed = false
        var revision = 0
        var start: Date?
    }
    struct Report: Codable, Identifiable {
        let id: UUID
        let taskID: String
        let content: String
        var commentID: String?
    }
    let scope: StudentTaskScope
    init(scope: StudentTaskScope) { self.scope = scope }
    private(set) var tasks: [Task] = []
    private(set) var reports: [Report] = []
    private var delivered: Set<String> = []
    private var snoozed: [String: Date] = [:]

    mutating func synchronize(_ snapshot: [Task], scope: StudentTaskScope) throws {
        guard scope == self.scope else { throw Failure.wrongAccount }
        guard Set(snapshot.map(\.id)).count == snapshot.count else { throw Failure.invalidTask }
        // A snooze belongs to one assignment and schedule, never to a later deadline.
        let previous = Dictionary(uniqueKeysWithValues:tasks.map { ($0.id,$0) })
        let unchanged = Set(snapshot.compactMap { task -> String? in
            guard let old = previous[task.id], !task.closed, !old.closed,
                  task.revision == old.revision, task.start == old.start, task.due == old.due else { return nil }
            return task.id
        })
        snoozed = snoozed.filter { unchanged.contains($0.key) }
        tasks = snapshot
    }

    mutating func prepareReport(taskID: String, content: String, requestID: UUID) throws -> Report {
        guard let task = tasks.first(where: { $0.id == taskID }), !task.closed,
              !content.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { throw Failure.invalidTask }
        if let prior = reports.first(where: { $0.id == requestID }) {
            guard prior.taskID == taskID && prior.content == content else { throw Failure.conflict }
            return prior
        }
        let report = Report(id: requestID, taskID: taskID, content: content)
        reports.append(report)
        return report
    }

    mutating func acknowledgeReport(_ id: UUID, commentID: String) throws {
        guard !commentID.isEmpty, let index = reports.firstIndex(where: { $0.id == id }) else { throw Failure.invalidTask }
        if let prior = reports[index].commentID, prior != commentID { throw Failure.conflict }
        reports[index].commentID = commentID
    }

    mutating func snooze(_ taskID: String, until: Date) throws {
        guard tasks.contains(where: { $0.id == taskID && !$0.closed }) else { throw Failure.invalidTask }
        snoozed[taskID] = until
    }

    // Only call after the server confirms authorization and the updated due date.
    mutating func acceptExtension(_ taskID: String, due: Date, authorized: Bool) throws {
        guard authorized else { throw Failure.permissionDenied }
        guard let index = tasks.firstIndex(where: { $0.id == taskID && !$0.closed }) else { throw Failure.invalidTask }
        guard tasks[index].due != due else { return }
        snoozed[taskID] = nil
        tasks[index].due = due
    }

    mutating func reminders(at now: Date) -> [Task] {
        tasks.filter { task in
            guard !task.closed, snoozed[task.id].map({ $0 <= now }) ?? true,
                  let due = [task.start,task.due,snoozed[task.id]].compactMap({ $0 }).filter({ $0 <= now }).max() else { return false }
            let key = "\(task.id)/\(task.revision)/\(due.timeIntervalSince1970)/\(snoozed[task.id]?.timeIntervalSince1970 ?? 0)"
            return delivered.insert(key).inserted
        }
    }
    enum Failure: Error { case wrongAccount, invalidTask, conflict, permissionDenied }
}

#if !STUDENT_STATE_ONLY
extension Desk {
    var myIssues: [Remote] {
        guard let snapshot = online, let api = api, !api.user.isEmpty, snapshot.user == api.user else { return [] }
        return snapshot.issues.filter {
            ($0.assignee_type == "member" || $0.assignee_type == "user") && $0.assignee_id == snapshot.user
        }
    }

    private var studentURL:URL { personalURL.deletingLastPathComponent().appendingPathComponent("student.json") }
    func studentEdit(_ edit:(inout StudentTaskState) throws -> Void) throws {
        guard let api = api,let snapshot = online, !api.user.isEmpty, snapshot.user == api.user else { throw Problem("请先连接团队。") }
        let scope = StudentTaskScope(server:api.origin.absoluteString,account:api.user,workspace:snapshot.space.id)
        var all = [StudentTaskState]()
        if FileManager.default.fileExists(atPath:studentURL.path) {
            all = try JSONDecoder().decode([StudentTaskState].self,from:Data(contentsOf:studentURL))
        }
        var state = all.first { $0.scope == scope } ?? StudentTaskState(scope:scope)
        let f = DateFormatter()
        f.locale = Locale(identifier:"en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd"
        let old = state.tasks
        let tasks = myIssues.map { issue -> StudentTaskState.Task in
            let previous = old.first { $0.id == issue.id }
            let revision = (previous?.revision ?? 0) + (previous?.closed == true && !issue.closed ? 1 : 0)
            let due = issue.due_date.flatMap { f.date(from:String($0.prefix(10))) }
            let start = issue.start_date.flatMap { f.date(from:String($0.prefix(10))) }
            return .init(id:issue.id,title:issue.title,goal:"",acceptance:"",due:due,closed:issue.closed,revision:revision,start:start)
        }
        try state.synchronize(tasks,scope:scope)
        try edit(&state)
        all.removeAll { $0.scope == scope }
        all.append(state)
        let encoder = JSONEncoder()
        encoder.outputFormatting = .sortedKeys
        let data = try encoder.encode(all)
        if (try? Data(contentsOf:studentURL)) != data { try data.write(to:studentURL,options:.atomic) }
    }

    func remindStudent(_ now:Date) {
        guard online != nil, api != nil, !busy, error.isEmpty else { return }
        do {
            var titles = [String]()
            try studentEdit { state in titles = state.reminders(at:now).map(\.title) }
            if !titles.isEmpty { studentNotice = "我的任务 · 开始或截止提醒  " + titles.joined(separator:"、") }
        } catch { self.error = "个人提醒记录无法保存。" }
    }

    func report(_ content:String, issue:Remote, status:String?) async throws {
        guard let api = api,let snapshot = online, myIssues.contains(where:{ $0.id == issue.id && !$0.closed }) else {
            throw Problem("当前账号不能汇报这项任务。")
        }
        let space = snapshot.space
        func current() throws {
            guard self.api === api, online?.space.id == space.id, online?.user == snapshot.user else {
                throw Problem("账号或空间已切换，请刷新。")
            }
        }
        let fresh = try await api.download(space)
        try current()
        guard fresh.issues.contains(where:{ $0.id == issue.id && !$0.closed && $0.assignee_id == api.user && $0.assignee_type == issue.assignee_type }) else {
            throw Problem("任务已关闭或转派，请刷新。")
        }
        var request = UUID()
        var sent = false
        try studentEdit { state in
            if let existing = state.reports.first(where:{ $0.taskID == issue.id && $0.content == content }) {
                request = existing.id
                sent = existing.commentID != nil
            }
            _ = try state.prepareReport(taskID:issue.id,content:content,requestID:request)
        }
        if !sent {
            let body = content + "\n\n汇报编号 " + request.uuidString
            let prior = try await api.comments(issue,space:space)
            try current()
            let comment: Comment
            if let existing = prior.first(where:{ $0.content == body }) { comment = existing }
            else { comment = try await api.comment(body,issue:issue,space:space) }
            try current()
            try studentEdit { try $0.acknowledgeReport(request,commentID:comment.id) }
            if comment.trigger_outcomes?.contains(where:{ $0.status == "blocked" }) == true {
                throw Problem("汇报已保存，平台未触发复核助手，请核对权限和在线状态。")
            }
        }
        let after = try await api.download(space)
        try current()
        if let status = status, let latest = after.issues.first(where:{ $0.id == issue.id }),
           latest.status != status && !latest.finished {
            guard latest.assignee_id == api.user, latest.assignee_type == issue.assignee_type, status == "in_review", ["todo","in_progress"].contains(latest.status ?? "") else {
                throw Problem("评论已记录，当前阶段不支持自动送审，请核对团队流程。")
            }
            _ = try await api.updateStatus(status,issue:issue,space:space)
            try current()
        }
        try await sync(space,refreshing:true)
    }
}

#endif
