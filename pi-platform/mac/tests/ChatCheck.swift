import Foundation

@main struct ChatCheck {
    @MainActor static func main() async throws {
        var events = ChatEvents()
        events.read(#"{"type":"turn.completed","usage":{"input_tokens":120,"cached_input_tokens":30,"output_tokens":45}}"#,engine:.codex)
        precondition(events.usage?.input == 120 && events.usage?.output == 45 && events.usage?.cached == 30)
        var claude = ChatEvents()
        claude.read(#"{"type":"result","is_error":false,"subtype":"success","result":"OK","modelUsage":{"mock":{"contextWindow":8192}},"usage":{"input_tokens":12,"output_tokens":8}}"#,engine:.claude)
        precondition(claude.usage?.input == 12 && claude.usage?.output == 8 && claude.usage?.contextWindow == 8192)
        var malformed = ChatEvents()
        malformed.read(#"{"type":"turn.completed","usage":{"input_tokens":-1,"output_tokens":8}}"#,engine:.codex)
        precondition(malformed.usage == nil)
        print("PASS reported token usage and unavailable malformed usage")
        let root = URL(fileURLWithPath:CommandLine.arguments[1])
        let cache = root.appendingPathComponent("models_cache.json")
        try #"{"models":[{"slug":"visible","visibility":"list","context_window":32000},{"slug":"private","visibility":"hide"}]}"#.write(to:cache,atomically:true,encoding:.utf8)
        precondition(ModelCatalog.read(cache) == ["visible":32000])
        let path = root.appendingPathComponent("bin").path
        let folder = root.appendingPathComponent("project space")
        let id = "12345678-1111-4444-8888-123456789012"
        for bad in ["http://host","https://me:secret@host","https://host/api","https://host?a","https://host#f",
                    "https://host:99999","file:///tmp","https://host:","https://"] {
            precondition((try? Team.endpoint(bad)) == nil,bad)
        }
        let good = try Team.endpoint(" https://team.example:8443/ ")
        precondition(good.appendingPathComponent("api/me").absoluteString == "https://team.example:8443/api/me")
        let projectStore = root.appendingPathComponent("personal")
        let desk = try Desk(directory:projectStore)
        let local = LocalChat(directory:projectStore.appendingPathComponent("LocalChats"),path:path)
        if CommandLine.arguments.last == "seed" {
            var project = Record(.projects,"Research")
            project.analysisFolder = folder
            try desk.save(project)
            let file = folder.appendingPathComponent("notes A.txt")
            let external = root.appendingPathComponent("elsewhere")
            let link = folder.appendingPathComponent("link")
            for url in [file,external] { try "file body".write(to:url,atomically:true,encoding:.utf8) }
            try FileManager.default.createSymbolicLink(at:link,withDestinationURL:external)
            for bad in [external,link,folder] {
                precondition((try? LocalChat.relativePaths([bad],in:folder)) == nil)
            }
            for engine in Engine.allCases {
                local.create(engine,folder:folder,projectID:project.id)
                local.configure(title:"Example",model:"fixture")
                local.selectFiles([file])
                local.removeFile(file)
                local.configure(title:"Example",model:"other")
                precondition(local.models(engine) == ["fixture","other"])
                local.configure(title:"Example",model:"fixture")
                precondition(local.contents.isEmpty)
                local.selectFiles([file])
                try "changed".write(to:file,atomically:true,encoding:.utf8)
                local.draft = "research"
                await local.send()
                precondition(local.current!.turns.isEmpty)
                try "file body".write(to:file,atomically:true,encoding:.utf8)
                local.selectFiles([file])
                local.draft = "research"
                await local.send()
                precondition(local.current?.turns.last?.state == "已完成",local.message)
                precondition(local.current?.turns.last?.usage?.input == 120 && local.current?.turns.last?.usage?.output == 45)
                precondition(local.current?.turns.last?.references == ["notes A.txt"] && local.references.isEmpty)
            }
            let item = local.current!
            var turn = item.turns.last!
            turn.answer = "- [ ] Check source\n- [x] Done\n- [ ] Check source\n* [ ] Review"
            precondition(turn.suggestions == ["Check source","Review"])
            try desk.validateTasks(turn.suggestions,turn:turn)
            precondition(desk.rows.count == 1)
            try desk.collect(turn,from:item,kind:.results,title:"Summary",note:"Edited")
            try desk.collect(turn,from:item,kind:.tasks,title:"Check source",note:"")
            precondition((try? desk.validateTasks(turn.suggestions,turn:turn)) == nil)
            precondition((try? desk.collect(turn,from:item,kind:.results,title:"Again",note:"")) == nil)
        } else {
            let project = desk.projects.first!
            precondition(project.analysisFolder?.lastPathComponent == "project space")
            precondition(local.chats.allSatisfy { $0.turns.last?.usage?.input == 120 })
            precondition(local.chats.count == 2 && local.chats.allSatisfy { $0.projectID == project.id && $0.title == "Example" && $0.model == "fixture" })
            let children = desk.rows.filter { $0.project == project.id }
            precondition(children.count == 2 && children.allSatisfy { $0.sourceChat == local.current?.id })
            precondition(children.contains { $0.kind == .results && $0.note == "Edited" })
        }
        print("PASS project references, decisions and persistence")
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
