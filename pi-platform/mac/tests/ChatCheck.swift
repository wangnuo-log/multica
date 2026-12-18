import Foundation

@main struct ChatCheck {
    @MainActor static func main() async throws {
        let root = URL(fileURLWithPath:CommandLine.arguments[1])
        let path = root.appendingPathComponent("bin").path
        let folder = root.appendingPathComponent("project space")
        let id = "12345678-1111-4444-8888-123456789012"
        for bad in ["http://host","https://me:secret@host","https://host/api","https://host?a","https://host#f",
                    "https://host:99999","file:///tmp","https://host:","https://"] {
            precondition((try? Team.endpoint(bad)) == nil,bad)
        }
        let good = try Team.endpoint(" https://team.example:8443/ ")
        precondition(good.appendingPathComponent("api/me").absoluteString == "https://team.example:8443/api/me")
        for engine in Engine.allCases {
            let dir = root.appendingPathComponent(engine.rawValue)
            let chat = LocalChat(directory:dir,path:path)
            if CommandLine.arguments.last == "seed" {
                chat.create(engine,folder:folder)
                chat.draft = "first"
                await chat.send()
                precondition(chat.current?.session == id && chat.current?.turns.last?.answer == "answer first",chat.message)
                chat.checkpoint("phase one")
                chat.draft = "private"
                chat.create(engine,folder:folder)
                precondition(chat.draft.isEmpty)
                chat.selected = chat.chats.last!.id
                chat.checkpoint("phase one")
                precondition(chat.draft == "private")
                continue
            }
            precondition(chat.current?.session == id && chat.current?.milestone == "phase one")
            chat.draft = "again"
            await chat.send()
            precondition(chat.current?.turns.count == 2 && chat.current?.turns.last?.answer == "answer again")
            precondition(chat.current?.turns.last?.state == "已完成")
            for input in ["wrong","fail","empty"] {
                chat.draft = input
                await chat.send()
                precondition(chat.current?.session == id && chat.current?.turns.last?.state == "未完成")
            }
            chat.draft = "slow"
            let work = Task { await chat.send() }
            try await Task.sleep(nanoseconds:250_000_000)
            chat.stop()
            await work.value
            precondition(chat.current?.turns.last?.state == "已停止")
            let missing = LocalChat(directory:dir,path:root.appendingPathComponent("missing").path)
            missing.draft = "missing"
            await missing.send()
            precondition(missing.message.contains("未找到"))
            chat.create(engine,folder:root.appendingPathComponent("absent"))
            chat.draft = "missing"
            await chat.send()
            precondition(chat.message.contains("目录不可用"))
        }
        let interrupted = root.appendingPathComponent("interrupted")
        if CommandLine.arguments.last == "seed" {
            try FileManager.default.createDirectory(at:interrupted,withIntermediateDirectories:true)
            var item = AnalysisChat(engine:.codex,folder:folder,session:id)
            item.turns.append(.init(question:"unfinished"))
            try JSONEncoder().encode(item).write(to:interrupted.appendingPathComponent(item.id.uuidString + ".json"))
        } else {
            let loaded = LocalChat(directory:interrupted,path:path)
            precondition(loaded.current?.turns.last?.state == "上次未完成")
            precondition(loaded.current?.session == id && !loaded.running)
        }
        print("PASS",CommandLine.arguments.last!)
    }
}
