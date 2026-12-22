import SwiftUI

enum Pane: Equatable { case personal, team, copy, chat, research, automation, profile }

@MainActor
final class Desk: ObservableObject {
    let personalURL: URL
    @Published var personal = Personal()
    let library: Library
    let chat: LocalChat
    private let addressFile: URL
    @Published var teamEmail = ""
    @Published var server: String
    @Published var rows: [Record]
    @Published var pane = Pane.personal
    @Published var section = Section.tasks
    @Published var search = ""
    @Published var archived = false
    @Published var editing: Record?
    @Published var detail: Remote?
    @Published var tabIDs = [String]()
    @Published var project = ""
    @Published var day = Date()
    @Published var error = ""
    @Published var notice = ""
    @Published var studentNotice = ""
    @Published var busy = false
    @Published var spaces = [Workspace]()
    @Published var online: Snapshot?
    @Published var copy: Snapshot?
    @Published var compose = false
    @Published var pendingText: String?
    var shareSource: Record?
    var api: Team?
    var snapshot: Snapshot? { pane == .copy ? copy : online }
    var projects: [Record] { rows.filter { $0.kind == .projects && !$0.archived } }
    var projectNames: [String:String] {
        Dictionary(uniqueKeysWithValues: rows.filter { $0.kind == .projects }.map { ($0.id,$0.title) })
    }

    init(directory: URL, catalog: [String:Int] = [:]) throws {
        personalURL = directory.appendingPathComponent("personal.json")
        addressFile = directory.appendingPathComponent("team-address")
        server = (try? String(contentsOf:addressFile,encoding:.utf8)) ?? Team.standard.absoluteString
        chat = LocalChat(directory:directory.appendingPathComponent("LocalChats"),catalog:catalog)
        library = try Library(at:directory)
        rows = try library.all(Record.self).filter { $0.kind != .finance && $0.kind != .results }
        if FileManager.default.fileExists(atPath:personalURL.path) {
            personal = try JSONDecoder().decode(Personal.self,from:Data(contentsOf:personalURL))
        }
        copy = try library.all(Snapshot.self,team:true).first
    }

    func switchTo(_ mode: Pane, _ area: Section = .tasks) {
        error = ""
        pendingText = nil
        shareSource = nil
        pane = mode
        section = area
        search = ""
        project = ""
        archived = false
        notice = ""
    }

    func open(_ record: Record) {
        if !tabIDs.contains(record.id) { tabIDs.append(record.id) }
        editing = record
    }

    func save(_ item: Record) throws {
        var row = item
        row.title = row.title.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !row.title.isEmpty else { throw Problem("请填写名称。") }
        if row.kind == .finance && row.cents <= 0 { throw Problem("请输入大于零的金额。") }
        try library.put(row,key:row.id)
        if let i = rows.firstIndex(where: { $0.id == row.id }) { rows[i] = row }
        else { rows.insert(row,at:0) }
        if row.archived { tabIDs.removeAll { $0 == row.id } }
    }

    func showProject(_ id: String) {
        switchTo(.research,.projects)
        project = id
    }

    func collect(_ turn: AnalysisChat.Turn, from item: AnalysisChat, kind: Section,
                 title: String, note: String) throws {
        let project = item.projectID ?? ""
        guard project.isEmpty || projects.contains(where:{ $0.id == project }),
              turn.state == "已完成", item.turns.contains(where:{ $0.id == turn.id }),
              kind == .tasks else { throw Problem("请先选择有效项目和已完成的分析。") }
        let name = title.trimmingCharacters(in:.whitespacesAndNewlines)
        guard !rows.contains(where:{ $0.kind == kind && $0.sourceTurn == turn.id &&
            ($0.title == name) }) else { throw Problem("这项内容已保存，请在项目中查看。") }
        var record = Record(kind,name)
        record.project = project
        record.note = note
        record.sourceChat = item.id
        record.sourceTurn = turn.id
        try save(record)
    }

    func login(_ email: String, _ password: String) async throws {
        let client = Team(server:try Team.endpoint(server))
        let result = try await client.login(email:email,password:password)
        try client.origin.absoluteString.write(to:addressFile,atomically:true,encoding:.utf8)
        server = client.origin.absoluteString
        api = client
        teamEmail = email
        spaces = result
        online = nil
        if let only = result.first, result.count == 1 { try await sync(only) }
        if result.isEmpty { notice = "已登录，暂无可用空间。请查看团队邀请。" }
    }

    func sync(_ space: Workspace, refreshing: Bool = false) async throws {
        guard let api = api else { throw Problem("请先登录团队。") }
        guard spaces.contains(where:{ $0.id == space.id }) else { throw Problem("无权访问该团队空间。") }
        let sameSpace = online?.space.id == space.id
        if !refreshing || !sameSpace {
            online = nil
            detail = nil
            search = ""
        }
        let result = try await api.download(space)
        guard self.api === api else { throw Problem("登录状态已变化。") }
        if !sameSpace { studentNotice = "" }
        online = result
        if !refreshing || !sameSpace { project = "" }
        notice = "已获取团队项目和最近任务"
    }

    func keepCopy() throws {
        guard let current = online else { return }
        try library.put(current,key:"team-copy")
        copy = current
        notice = "已保存只读副本"
    }

    func send(_ title: String, note: String, project: String, source: Record?, assignment: Assignment? = nil) async throws {
        guard let current = online, let api = api, pane == .team else { throw Problem("请先连接团队。") }
        guard spaces.contains(where:{ $0.id == current.space.id }), current.user == api.user,
              project.isEmpty || current.projects.contains(where:{ $0.id == project }) else {
            throw Problem("目标项目不属于当前团队空间。")
        }
        let key = api.origin == Team.standard ? current.space.id : api.origin.absoluteString + "|" + current.space.id
        if let source = source, rows.first(where: { $0.id == source.id })?.sent[key] != nil {
            throw Problem("这条记录已发送到该工作区。")
        }
        let result = try await api.send(space:current.space,project:project,title:title,note:note,assignment:assignment)
        guard self.api === api, online?.space.id == current.space.id else { throw Problem("已切换空间，请核对原空间的发送结果。") }
        pendingText = nil
        online?.issues.removeAll { $0.id == result.id }
        online?.issues.insert(result,at:0)
        if var row = source {
            row.sent[key] = result.identifier ?? result.id
            do { try save(row) }
            catch { throw Problem("团队已收到任务，本机未能保存发送标记，请勿重复发送。") }
        }
        notice = "团队已收到 " + (result.identifier ?? result.title)
    }

    func signOut() {
        studentNotice = ""
        teamEmail = ""
        api = nil
        online = nil
        spaces = []
        switchTo(.personal)
    }

    func run(_ operation: @escaping @MainActor () async throws -> Void) {
        guard !busy else { return }
        busy = true
        notice = ""
        Task {
            defer { busy = false }
            do { try await operation() }
            catch { self.error = error.localizedDescription }
        }
    }

    func export(_ records: [Record]) throws {
        let panel = NSSavePanel()
        panel.nameFieldStringValue = "Multica PI-" + section.rawValue + ".csv"
        guard panel.runModal() == .OK, let url = panel.url else { return }
        let names = projectNames
        func csv(_ text: String) -> String {
            let safe = "=+-@".contains(text.trimmingCharacters(in:.whitespacesAndNewlines).first ?? " ") ? "'" + text : text
            return "\"" + safe.replacingOccurrences(of:"\"",with:"\"\"") + "\""
        }
        var lines = ["类型,名称,状态,项目,日期,金额,类目,说明,评论"]
        for row in records {
            let fields = [row.kind.rawValue,row.title,row.state,names[row.project] ?? "",
                          row.day?.formatted(date:.numeric,time:.omitted) ?? "",
                          row.kind == .finance ? row.amount : "",row.category,row.note,row.comments.joined(separator:"\n")]
            lines.append(fields.map(csv).joined(separator:","))
        }
        try ("\u{FEFF}" + lines.joined(separator:"\r\n")).write(to:url,atomically:true,encoding:.utf8)
    }
}

extension Desk {
    func apply(_ kind: Section, _ id: String, _ sub: String, _ data: [String:Any]) throws -> Record {
        let stamp = ISO8601DateFormatter().string(from:Date())
        var row = Record(kind)
        if !id.isEmpty {
            guard let current = rows.first(where:{$0.id == id && $0.kind == kind && !$0.archived}),
                  editing?.id != id else { throw Problem("资料不可用或正在编辑。") }
            row = current
        } else {
            row.created = stamp
            if kind == .tasks { row.number = rows.filter{$0.kind == .tasks}.count + 1 }
        }
        row.modified = stamp
        if sub == "comments" {
            guard let content = data["content"] as? String, !content.isEmpty else { throw Problem("评论为空") }
            row.comments.append(content)
        } else {
            if let title = data["title"] as? String { row.title = title }
            if data["description"] != nil { row.note = data["description"] as? String ?? "" }
            if let status = data["status"] as? String {
                if kind == .tasks {
                    let states = ["todo":"待办","in_progress":"进行中","done":"已完成","backlog":"待规划",
                                  "in_review":"审核中","blocked":"已阻塞","cancelled":"已取消"]
                    guard let state = states[status] else { throw Problem("未知状态") }
                    row.state = state
                } else {
                    row.phase = status
                    row.state = status == "completed" ? "已完成" : status == "in_progress" ? "进行中" : "待办"
                }
            }
            if data["project_id"] != nil { row.project = data["project_id"] as? String ?? "" }
            if data["parent_issue_id"] != nil { row.parent = data["parent_issue_id"] as? String }
            if data["assignee_id"] != nil { row.mine = data["assignee_id"] is String }
            if data["icon"] != nil { row.icon = data["icon"] as? String }
            if data["start_date"] != nil { row.start = data["start_date"] as? String }
            if data["due_date"] != nil {
                row.day = nil
                if let date = data["due_date"] as? String, !date.isEmpty {
                    let format = DateFormatter()
                    format.locale = Locale(identifier:"en_US_POSIX")
                    format.dateFormat = "yyyy-MM-dd"
                    row.day = ISO8601DateFormatter().date(from:date) ?? format.date(from:String(date.prefix(10)))
                    if row.day == nil { throw Problem("日期无效") }
                }
            }
            if let priority = data["priority"] as? String { row.priority = priority }
            if let position = data["position"] as? Double { row.position = position }
        }
        try save(row)
        return row
    }
}

extension Desk {
    func validateTasks(_ names: [String], turn: AnalysisChat.Turn) throws {
        var seen = Set(rows.filter { $0.kind == .tasks && $0.sourceTurn == turn.id }.map(\.title))
        for name in names {
            let trimmed = name.trimmingCharacters(in:.whitespacesAndNewlines)
            guard !trimmed.isEmpty else { throw Problem("请补充或移除空白待办。") }
            guard seen.insert(trimmed).inserted else { throw Problem("已存在同名待办，请修改或移除重复项。") }
        }
    }
}
