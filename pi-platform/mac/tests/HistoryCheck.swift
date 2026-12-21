import Foundation
import SwiftUI

let ink = Color.blue, muted = Color.gray, paper = Color.white

@main struct HistoryCheck {
    @MainActor static func main() async throws {
        let root = URL(fileURLWithPath:CommandLine.arguments[1])
        let dir = root.appendingPathComponent("personal")
        let desk = try Desk(directory:dir)
        let chat = LocalChat(directory:dir.appendingPathComponent("LocalChats"),path:root.path)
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
