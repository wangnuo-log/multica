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
        desk.updatePersonal { $0.learning = false }
        var item = AnalysisChat(engine:.codex,folder:dir,projectID:"A")
        item.turns = [.init(question:"Private")]
        desk.updatePersonal { $0.infer([item],names:["A":"Project"]) }
        precondition(desk.personal.traits.isEmpty)
        desk.updatePersonal {
            $0.learning = true
            $0.infer([item],names:["A":"Project"])
        }
        precondition(desk.personal.traits.count == 2 && desk.personal.traits.allSatisfy { !$0.confirmed })
        let first = desk.personal.traits[0].id
        item.turns.append(.init(question:"整理文献并准备组会"))
        item.updated = item.updated.addingTimeInterval(1)
        desk.updatePersonal {
            $0.infer([item],names:["A":"Project"])
            $0.infer([item],names:["A":"Project"])
            $0.traits.append(Trait(field:"输出偏好",value:"简洁"))
            $0.positions = ["profile/test":CGPoint(x:0.3,y:0.6)]
        }
        precondition(desk.personal.traits.count == 5 && desk.personal.traits.first?.id == first)
        precondition(desk.personal.summary.contains("文献整理") && desk.personal.summary.contains("简洁"))
        let saved = try Desk(directory:dir)
        precondition(saved.personal.positions?["profile/test"]?.y == 0.6)
        precondition(saved.personal.traits.filter(\.confirmed).count == 1)
        desk.updatePersonal {
            $0.hidden.insert("任务类型/文献整理")
            $0.analyze(item,projectName:"Project")
        }
        precondition(!desk.personal.summary.contains("文献整理") && desk.personal.summary.contains("会议整理"))
        desk.updatePersonal { $0.clearProfile() }
        let cleared = try Desk(directory:dir)
        precondition(cleared.personal.traits.isEmpty && !cleared.personal.learning && cleared.personal.rules.count == 1)
        print("PASS learning switch, profile summary, topic deduplication, position reload, suppression and clear")
    }
}
