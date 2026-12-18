import Foundation
import Combine

enum Engine: String, Codable, CaseIterable {
    case codex = "Codex", claude = "Claude Code"

    static var searchPath: String {
        let home = NSHomeDirectory()
        return ["\(home)/.local/bin","/opt/homebrew/bin","/usr/local/bin",
                "/Applications/Codex.app/Contents/Resources",
                ProcessInfo.processInfo.environment["PATH"] ?? "/usr/bin:/bin"].joined(separator:":")
    }

    func executable(in path: String) -> URL? {
        for folder in path.split(separator:":") where folder.hasPrefix("/") {
            let url = URL(fileURLWithPath:String(folder)).appendingPathComponent(self == .codex ? "codex" : "claude")
            if FileManager.default.isExecutableFile(atPath:url.path), !url.hasDirectoryPath { return url }
        }
        return nil
    }

    func arguments(session: String?) -> [String] {
        switch self {
        case .codex:
            return ["exec","--sandbox","read-only","--skip-git-repo-check","--json"]
                + (session.map { ["resume",$0] } ?? []) + ["-"]
        case .claude:
            return ["-p","--output-format","stream-json","--verbose","--tools","Read,Glob,Grep",
                    "--allowedTools","Read,Glob,Grep","--permission-mode","dontAsk"]
                + (session.map { ["--resume",$0] } ?? [])
        }
    }
}

struct AnalysisChat: Codable, Identifiable {
    struct Turn: Codable, Identifiable {
        var id = UUID()
        var date = Date()
        let question: String
        var answer = ""
        var state = "分析中"
    }

    var id = UUID()
    let engine: Engine
    let folder: URL
    var session: String?
    var turns = [Turn]()
    var milestone = ""
    var updated = Date()
    var title: String { String((turns.first?.question ?? folder.lastPathComponent).prefix(42)) }
}

struct ChatEvents {
    var session: String?
    var answer = ""
    var completed = false
    var failed = false

    mutating func read(_ line: String, engine: Engine) {
        guard let event = try? JSONSerialization.jsonObject(with:Data(line.utf8)) as? [String:Any],
              let type = event["type"] as? String else { return }
        let identifier: String?
        switch engine {
        case .codex:
            identifier = type == "thread.started" ? event["thread_id"] as? String : nil
            if type == "item.completed", let item = event["item"] as? [String:Any],
               item["type"] as? String == "agent_message", let text = item["text"] as? String {
                answer += (answer.isEmpty ? "" : "\n\n") + text
            }
            if type == "turn.completed" { completed = true }
            if type == "turn.failed" { failed = true }
        case .claude:
            identifier = event["session_id"] as? String
            if type == "result" {
                completed = event["is_error"] as? Bool == false && event["subtype"] as? String == "success"
                if completed { answer = event["result"] as? String ?? "" }
                else { failed = true }
            }
        }
        if let id = identifier {
            guard UUID(uuidString:id) != nil, session == nil || session == id else { failed = true; return }
            session = id
        }
    }
}

@MainActor
final class LocalChat: ObservableObject {
    private let directory: URL
    private let path: String
    private var process: Process?
    @Published private(set) var chats = [AnalysisChat]()
    private var drafts = [UUID:String]()
    @Published var selected: UUID? {
        didSet {
            if let old = oldValue { drafts[old] = draft }
            draft = selected.flatMap { drafts[$0] } ?? ""
        }
    }
    @Published var draft = ""
    @Published var message = ""
    @Published private(set) var running = false
    private var stopping = false
    var current: AnalysisChat? { chats.first { $0.id == selected } }

    init(directory: URL, path: String = Engine.searchPath) {
        self.directory = directory
        self.path = path
        do {
            try FileManager.default.createDirectory(at:directory,withIntermediateDirectories:true,
                                                    attributes:[.posixPermissions:0o700])
            for url in try FileManager.default.contentsOfDirectory(at:directory,includingPropertiesForKeys:nil)
                where url.pathExtension == "json" {
                guard var chat = try? JSONDecoder().decode(AnalysisChat.self,from:Data(contentsOf:url)),
                      chat.id.uuidString == url.deletingPathExtension().lastPathComponent,
                      chat.session.map({ UUID(uuidString:$0) != nil }) ?? true else {
                    message = "有对话无法读取，已保留原文件。"
                    continue
                }
                if let last = chat.turns.indices.last, chat.turns[last].state == "分析中" {
                    chat.turns[last].state = "上次未完成"
                }
                chats.append(chat)
            }
            chats.sort { $0.updated > $1.updated }
            selected = chats.first?.id
        } catch { message = "无法读取本机对话目录。" }
    }

    func available(_ engine: Engine) -> Bool { engine.executable(in:path) != nil }

    private func save(_ value: AnalysisChat) throws {
        var chat = value
        chat.updated = Date()
        let url = directory.appendingPathComponent(chat.id.uuidString + ".json")
        try JSONEncoder().encode(chat).write(to:url,options:.atomic)
        chats.removeAll { $0.id == chat.id }
        chats.insert(chat,at:0)
        selected = chat.id
    }

    func create(_ engine: Engine, folder: URL) {
        guard !running else { return }
        do {
            try save(AnalysisChat(engine:engine,folder:folder.resolvingSymlinksInPath()))
            message = ""
        } catch { message = "无法新建对话，请检查本机目录权限。" }
    }

    func checkpoint(_ text: String) {
        guard !running, var chat = current else { return }
        chat.milestone = text
        do { try save(chat); message = "已保存阶段成果" }
        catch { message = "保存失败，请检查本机存储。" }
    }

    func stop() {
        guard running else { return }
        stopping = true
        if let process = process, process.isRunning { process.terminate() }
    }

    func send() async {
        guard !running, var chat = current else { return }
        let question = draft.trimmingCharacters(in:.whitespacesAndNewlines)
        guard !question.isEmpty else { return }
        guard let binary = chat.engine.executable(in:path) else {
            message = "未找到 \(chat.engine.rawValue)，请先安装并登录。"
            return
        }
        guard chat.folder.isFileURL, (try? chat.folder.resourceValues(forKeys:[.isDirectoryKey]).isDirectory) == true else {
            message = "工作目录不可用，请恢复原目录。"
            return
        }
        let task = Process(), input = Pipe(), output = Pipe()
        task.executableURL = binary
        task.currentDirectoryURL = chat.folder
        task.arguments = chat.engine.arguments(session:chat.session)
        var env = ProcessInfo.processInfo.environment
        env["PATH"] = path
        task.environment = env
        task.standardInput = input
        task.standardOutput = output
        task.standardError = FileHandle.nullDevice
        running = true
        stopping = false
        process = task
        defer { process = nil; running = false }
        message = ""
        let index = chat.turns.count
        chat.turns.append(.init(question:question))
        var events = ChatEvents()
        do {
            try save(chat)
            try task.run()
            draft = ""
            let writer = input.fileHandleForWriting
            DispatchQueue.global().async {
                _ = fcntl(writer.fileDescriptor,F_SETNOSIGPIPE,1)
                try? writer.write(contentsOf:Data((question + "\n").utf8))
                try? writer.close()
            }
            for try await line in output.fileHandleForReading.bytes.lines {
                if stopping { continue }
                let prior = events.answer
                events.read(line,engine:chat.engine)
                if let id = events.session, let old = chat.session, old != id {
                    events.failed = true
                    break
                }
                if events.failed { break }
                if (chat.session == nil && events.session != nil) || prior != events.answer {
                    if let id = events.session { chat.session = id }
                    chat.turns[index].answer = events.answer
                    try save(chat)
                }
            }
            if events.failed {
                try? output.fileHandleForReading.close()
                if task.isRunning { task.terminate() }
            }
            while task.isRunning { try await Task.sleep(nanoseconds:20_000_000) }
            guard !stopping, task.terminationStatus == 0, events.completed, !events.failed,
                  events.session != nil, !events.answer.isEmpty else { throw Problem("未完成") }
            chat.turns[index].state = "已完成"
        } catch {
            if task.isRunning { task.terminate() }
            chat.turns[index].state = stopping ? "已停止" : "未完成"
            message = stopping ? "已请求停止，未自动重试。" : "请检查 CLI 登录、版本、工作目录与原会话是否可用。未自动重试。"
        }
        do { try save(chat) }
        catch { message = "对话保存失败，请检查磁盘空间与目录权限。" }
    }
}
