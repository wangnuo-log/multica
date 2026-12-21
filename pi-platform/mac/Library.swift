import Foundation
import SQLite3

enum Section: String, CaseIterable, Codable, Identifiable {
    case tasks = "任务", projects = "项目", calendar = "日历", finance = "报销", knowledge = "知识图谱", results = "成果"
    var id: String { rawValue }
    var symbol: String {
        switch self {
        case .tasks: return "checkmark.circle"
        case .projects: return "folder"
        case .calendar: return "calendar"
        case .finance: return "creditcard"
        case .knowledge: return "point.3.connected.trianglepath.dotted"
        case .results: return "rosette"
        }
    }
    var states: [String] {
        switch self {
        case .tasks: return ["待办","进行中","已完成","待规划","审核中","已阻塞","已取消"]
        case .finance: return ["待开票","已开票","提交报销","已报销","无法开票"]
        case .results: return ["论文","专利","软件","其他"]
        case .knowledge: return ["词条","文献"]
        case .calendar: return ["会议","提醒"]
        default: return ["待办","进行中","已完成"]
        }
    }
}

struct Record: Identifiable, Codable, Equatable {
    var id = UUID().uuidString
    var kind: Section
    var title = ""
    var number: Int?
    var created, modified, priority, start, phase, parent, icon: String?
    var position: Double?
    var mine: Bool?
    var note = ""
    var state = ""
    var project = ""
    var day: Date?
    var cents = 0
    var category = ""
    var comments: [String] = []
    var files: [String]?
    var analysisFolder: URL?
    var automation: UUID?
    var runKey: String?
    var sourceChat, sourceTurn: UUID?
    var archived = false
    var links: [String] = []
    var sent: [String:String] = [:]

    init(_ kind: Section, _ title: String = "") {
        self.kind = kind
        self.title = title
        self.state = kind.states[0]
        if [.calendar,.finance,.results].contains(kind) { day = Date() }
    }

    var amount: String { String(format: "%.2f", Double(cents)/100) }
}

struct Problem: LocalizedError {
    let message: String
    init(_ value: String) { message = value }
    var errorDescription: String? { message }
}

final class Library {
    private var db: OpaquePointer?
    let files: URL
    private let error = Problem("本机资料库读写失败。请检查磁盘空间、目录权限或备份。")

    init(at directory: URL) throws {
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true,
                                                attributes: [.posixPermissions: 0o700])
        files = directory.appendingPathComponent("Attachments")
        let path = directory.appendingPathComponent("library.sqlite").path
        guard sqlite3_open_v2(path, &db, SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE, nil) == SQLITE_OK else { throw error }
        sqlite3_busy_timeout(db, 3000)
        let sql = "CREATE TABLE IF NOT EXISTS records(id TEXT PRIMARY KEY, content BLOB NOT NULL);"
        guard sqlite3_exec(db, sql, nil, nil, nil) == SQLITE_OK else { throw error }
    }

    deinit { sqlite3_close(db) }

    func forgetCopy() throws {
        guard sqlite3_exec(db,"DELETE FROM records WHERE id='team-copy'",nil,nil,nil) == SQLITE_OK else { throw error }
    }

    func put<T: Encodable>(_ value: T, key: String) throws {
        let data = try JSONEncoder().encode(value)
        var statement: OpaquePointer?
        defer { sqlite3_finalize(statement) }
        let sql = "INSERT INTO records VALUES(?,?) ON CONFLICT(id) DO UPDATE SET content=excluded.content"
        let transient = unsafeBitCast(-1, to: sqlite3_destructor_type.self)
        guard sqlite3_prepare_v2(db, sql, -1, &statement, nil) == SQLITE_OK,
              sqlite3_bind_text(statement, 1, key, -1, transient) == SQLITE_OK,
              data.withUnsafeBytes({ sqlite3_bind_blob(statement, 2, $0.baseAddress, Int32($0.count), transient) }) == SQLITE_OK,
              sqlite3_step(statement) == SQLITE_DONE else { throw error }
    }

    func all<T: Decodable>(_ type: T.Type, team: Bool = false) throws -> [T] {
        var statement: OpaquePointer?
        defer { sqlite3_finalize(statement) }
        let sql = "SELECT content FROM records WHERE id " + (team ? "=" : "!=") + " 'team-copy' ORDER BY rowid DESC"
        guard sqlite3_prepare_v2(db, sql, -1, &statement, nil) == SQLITE_OK else { throw error }
        var rows: [T] = []
        while true {
            let result = sqlite3_step(statement)
            if result == SQLITE_DONE { return rows }
            guard result == SQLITE_ROW, let raw = sqlite3_column_blob(statement, 0) else { throw error }
            let data = Data(bytes: raw, count: Int(sqlite3_column_bytes(statement, 0)))
            rows.append(try JSONDecoder().decode(type, from: data))
        }
    }
}
