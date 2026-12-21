import Foundation

@main struct PersonalCheck {
    @MainActor static func main() throws {
        let dir = URL(fileURLWithPath:CommandLine.arguments[1])
        let desk = try Desk(directory:dir)
        let cal = Calendar.current
        let now = cal.startOfDay(for:Date()).addingTimeInterval(43200)
        var rule = Routine(action:.review,time:now)
        precondition(rule.nextScheduled(after:now,attemptedToday:false) == now)
        let tomorrow = rule.nextScheduled(after:now.addingTimeInterval(-3600),attemptedToday:true)!
        precondition(cal.isDate(tomorrow,inSameDayAs:cal.date(byAdding:.day,value:1,to:now)!))
        var paused = rule
        paused.enabled = false
        precondition(paused.nextScheduled(after:now,attemptedToday:false) == nil)
        paused.enabled = true
        paused.frequency = .manual
        precondition(paused.nextScheduled(after:now,attemptedToday:false) == nil)
        desk.updatePersonal { $0.rules = [rule] }
        desk.tick(now.addingTimeInterval(-60))
        precondition(desk.rows.isEmpty)
        desk.tick(now)
        desk.tick(now)
        precondition(desk.rows.count == 1 && desk.personal.runs.count == 1)
        var task = desk.rows[0]
        task.state = "已完成"
        try desk.save(task)
        let reload = try Desk(directory:dir)
        reload.tick(now)
        precondition(reload.rows.count == 1 && reload.rows.first?.state == "已完成")
        precondition(reload.personal.runs.first?.ids == [task.id])
        rule.enabled = false
        precondition(!rule.due(now))
        rule.enabled = true
        rule.frequency = .weekly
        rule.weekday = cal.component(.weekday,from:now)
        precondition(rule.due(now) && !rule.due(now.addingTimeInterval(86400)))
        let meeting = Routine(action:.meeting,frequency:.manual,details:"- [ ] Review\n- [ ] Review\n- [x] Done")
        precondition(!meeting.due(now))
        desk.execute(meeting,at:now)
        desk.execute(meeting,at:now)
        precondition(desk.rows.filter { $0.title == "Review" }.count == 1)
        desk.execute(Routine(action:.meeting),at:now)
        precondition(desk.personal.runs.first?.error != nil)
        desk.execute(Routine(),at:now)
        precondition(desk.personal.runs.first?.summary != nil && !desk.rows.contains { $0.kind == .results })
        print("PASS schedule, pause, weekly, manual, history, failure, state, restart and dedup")
        var item = AnalysisChat(engine:.codex,folder:dir,projectID:"A")
        item.turns = [.init(question:"Private")]
        desk.updatePersonal { $0.infer([item],names:["A":"Project"]) }
        precondition(desk.personal.traits.isEmpty)
        desk.updatePersonal {
            $0.learning = true
            $0.infer([item],names:["A":"Project"])
        }
        precondition(desk.personal.traits.count == 2 && !desk.personal.traits[0].confirmed)
        desk.updatePersonal {
            $0.traits[0].value = "Corrected"
            $0.traits[0].confirmed = true
            $0.hidden.insert($0.traits.removeLast().field)
            $0.infer([item],names:["A":"Project"])
        }
        precondition(desk.personal.traits.count == 1 && desk.personal.traits[0].value == "Corrected")
        desk.updatePersonal { $0.clearProfile() }
        let cleared = try Desk(directory:dir)
        precondition(cleared.personal.traits.isEmpty && !cleared.personal.learning && cleared.personal.rules.count == 1)
        print("PASS opt-in, local inference, correction, suppression and clear")
    }
}
