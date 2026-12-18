import SwiftUI

enum Pane: Equatable { case personal, team, copy }

@MainActor
final class Desk: ObservableObject {
    let library: Library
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
    @Published var busy = false
    @Published var spaces = [Workspace]()
    @Published var online: Snapshot?
    @Published var copy: Snapshot?
    @Published var compose = false
    var api: Team?
    var snapshot: Snapshot? { pane == .copy ? copy : online }
    var projects: [Record] { rows.filter { $0.kind == .projects && !$0.archived } }
    var projectNames: [String:String] {
        Dictionary(uniqueKeysWithValues: rows.filter { $0.kind == .projects }.map { ($0.id,$0.title) })
    }

    init(directory: URL) throws {
        library = try Library(at:directory)
        rows = try library.all(Record.self)
        copy = try library.all(Snapshot.self,team:true).first
    }

    func switchTo(_ mode: Pane, _ area: Section = .tasks) {
        error = ""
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

    func login(_ email: String, _ password: String) async throws {
        let client = Team()
        let result = try await client.login(email:email,password:password)
        guard !result.isEmpty else { throw Problem("这个账号没有可用工作区。") }
        api = client
        spaces = result
        online = nil
    }

    func sync(_ space: Workspace) async throws {
        guard let api = api else { throw Problem("请先登录团队。") }
        let result = try await api.download(space)
        online = result
        project = ""
        notice = "已获取团队项目和最近任务"
    }

    func keepCopy() throws {
        guard let current = online else { return }
        try library.put(current,key:"team-copy")
        copy = current
        notice = "已保存只读副本"
    }

    func send(_ title: String, note: String, project: String, source: Record?) async throws {
        guard let current = online, let api = api, pane == .team else { throw Problem("请先连接团队。") }
        let key = current.space.id
        if let source = source, rows.first(where: { $0.id == source.id })?.sent[key] != nil {
            throw Problem("这项任务已发送到该工作区。")
        }
        let result = try await api.send(space:current.space,project:project,title:title,note:note)
        online?.issues.insert(result,at:0)
        if var row = source {
            row.sent[key] = result.identifier ?? result.id
            do { try save(row) }
            catch { throw Problem("团队已收到任务，本机未能保存发送标记，请勿重复发送。") }
        }
        notice = "团队已收到 " + (result.identifier ?? result.title)
    }

    func signOut() {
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
