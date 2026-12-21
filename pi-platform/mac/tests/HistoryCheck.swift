import Foundation
import SwiftUI

let ink = Color.blue, muted = Color.gray, paper = Color.white

@main struct HistoryCheck {
    @MainActor static func main() async throws {
        let root = URL(fileURLWithPath:CommandLine.arguments[1])
        let dir = root.appendingPathComponent("personal")
        let desk = try Desk(directory:dir)
        let chat = LocalChat(directory:dir.appendingPathComponent("LocalChats"),path:root.path)
        let sample = root.appendingPathComponent("new.jsonl")
        let source = HistorySource(engine:.codex,session:"12345678-1111-4444-8888-123456789013",
                                   folder:root,file:sample,date:Date())
        let modern = """
        {"type":"response_item","payload":{"type":"message","role":"user","content":[{"type":"input_text","text":"# AGENTS.md instructions for example"}]}}
        {"type":"event_msg","payload":{"type":"item_completed","item":{"type":"Reasoning","content":[{"type":"Text","text":"private"}]}}}
        """
        try modern.write(to:sample,atomically:true,encoding:.utf8)
        precondition(source.indexed().issue != nil)
        let pair = """
        {"type":"event_msg","payload":{"type":"task_started"}}
        {"type":"response_item","payload":{"type":"message","role":"user","content":[{"type":"input_text","text":"测试搜索"}]}}
        {"type":"event_msg","payload":{"type":"item_completed","item":{"type":"UserMessage","content":[{"type":"text","text":"测试搜索"}]}}}
        {"type":"event_msg","payload":{"type":"agent_message","message":"完整回复"}}
        {"type":"event_msg","payload":{"type":"item_completed","item":{"type":"AgentMessage","content":[{"type":"Text","text":"完整回复"}]}}}
        """
        let fallback = """
        {"type":"event_msg","payload":{"type":"task_started"}}
        {"type":"response_item","payload":{"type":"message","role":"user","content":[{"type":"input_text","text":"仅有原始消息"}]}}
        {"type":"response_item","payload":{"type":"message","role":"assistant","content":[{"type":"output_text","text":"可见"}]}}
        """
        try [modern,pair,pair,fallback].joined(separator:"\n").write(to:sample,atomically:true,encoding:.utf8)
        let indexed = source.indexed()
        precondition(indexed.title == "测试搜索" && indexed.rounds == 3 && indexed.replies == 3)
        let history = try indexed.load()
        precondition(history.turns.map(\.answer) == ["完整回复","完整回复","可见"])
        let isolated = root.appendingPathComponent("isolated")
        let client = LocalChat(directory:isolated)
        for _ in 0..<2 { try client.merge(history,project:nil) }
        let reopened = LocalChat(directory:isolated)
        precondition(reopened.chats.count == 1 && reopened.current?.turns.count == 3)
        precondition(reopened.current?.turns.last?.answer == "可见")
        print("PASS modern Codex, mirrors, empty, fallback, repeat import and reopen")
        let config = Engine.configuredModels(home:root)
        precondition(config[.claude] == ["test-model"] && config[.opencode] == ["sample/qa"])
        let sources = HistorySource.scan(home:root)
        precondition(sources.count == 3)
        for source in sources {
            let before = try Data(contentsOf:source.file)
            let imported = try source.load()
            precondition(imported.turns.count == 1 && imported.turns[0].question == "修复测试")
            precondition(imported.turns[0].answer == "- [ ] Verify")
            let first = try chat.merge(imported,project:nil)
            let repeatImport = try chat.merge(imported,project:nil)
            precondition(first.id == repeatImport.id && repeatImport.turns.count == 1)
            var newer = imported
            newer.turns.append(.init(question:"continued",answer:"reply",state:"已完成"))
            let extended = try chat.merge(newer,project:nil)
            precondition(extended.turns.count == 2)
            let after = try Data(contentsOf:source.file)
            precondition(before == after)
            desk.updatePersonal { $0.analyze(extended,projectName:"Example") }
            precondition(desk.personal.traits.contains { $0.field == "任务类型" && $0.source == first.id })
            precondition(desk.personal.traits.contains { $0.value == "Verify" && !$0.confirmed })
        }
        precondition(chat.chats.count == 3)
        let original = chat.chats.first { $0.engine == .opencode }!
        chat.selected = original.id
        chat.draft = "resume"
        await chat.send()
        precondition(chat.current?.turns.last?.answer == "finished",chat.message)
        precondition(chat.current?.turns.last?.usage?.input == 14)
        try chat.branch(.claude,summary:"approved only")
        precondition(chat.current?.session == nil && chat.draft == "approved only" && chat.current?.turns.isEmpty == true)
        precondition(chat.chats.first { $0.id == original.id }?.turns.count == 3)
        let reload = try Desk(directory:dir)
        precondition(reload.chat.chats.count == 4)
        print("PASS three read-only formats, incremental merge, profile provenance, OpenCode resume and draft handoff")
        for kind in [Section.finance,.results] {
            let row = Record(kind,"Legacy")
            try desk.library.put(row,key:row.id)
        }
        let hidden = try Desk(directory:dir)
        let saved = try hidden.library.all(Record.self)
        precondition(hidden.rows.isEmpty && saved.count == 2)
        var row = Remote(id:"1",title:"QA",description:nil,identifier:nil,status:"in_progress",project_id:nil)
        precondition(!ScheduleEntry(row).scheduled)
        row.due_date = "2026-01-05"
        let today = ScheduleEntry.parse("2026-01-06")!
        precondition(ScheduleEntry(row).overdue(today))
        row.status_category = "done"
        precondition(!ScheduleEntry(row).overdue(today))
        row.start_date = "2026-01-09"
        precondition(!ScheduleEntry(row).scheduled)
        precondition(ScheduleEntry.parse("2026-02-30") == nil)
        print("PASS retained hidden records, unscheduled, deadline, completion and reversed dates")
    }
}
