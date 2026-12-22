#if TEAM_FIXTURE
import Foundation

@main struct TeamCheck {
    @MainActor static func main() async {
        do {
            let fixture = URL(fileURLWithPath:CommandLine.arguments[1])
            guard fixture.lastPathComponent == "check" else { throw Problem("Expected check fixture") }
            let directory = fixture.appendingPathComponent("sync-test")
            let desk = try Desk(directory:directory)
            if CommandLine.arguments.last == "offline" {
                desk.switchTo(.copy)
                guard desk.server == "https://127.0.0.1:24131", desk.chat.current?.milestone == "Private analysis",
                      desk.snapshot?.issues.contains(where: { $0.title.hasPrefix("Shared QA") }) == true,
                      desk.api == nil, desk.rows.contains(where: { !$0.sent.isEmpty }) else { throw Problem("Missing copy") }
                print("PASS offline copy and send marker")
                return
            }
            let credentials = try JSONDecoder().decode([String:String].self,from:Data(contentsOf:fixture.appendingPathComponent("credentials")))
            var personal = Record(.tasks,"Private title")
            personal.note = "Not for team"
            personal.comments = ["Local comment"]
            try desk.save(personal)
            desk.chat.create(.codex,folder:directory)
            desk.chat.checkpoint("Private analysis")
            desk.server = "https://127.0.0.1:24131/"
            desk.switchTo(.team)
            try await Team(server:Team.endpoint(desk.server)).probe()
            try await desk.login(credentials["email"]!,credentials["password"]!)
            guard let first = desk.spaces.first, let api = desk.api else { throw Problem("Missing workspace") }
            precondition(desk.online?.space.id == first.id)
            print("PASS unauthenticated probe, login and single space sync")
            try await desk.sync(first)
            guard let initial = desk.online, let project = initial.projects.first else { throw Problem("Missing project") }
            guard !initial.issues.contains(where: { $0.title == personal.title }) else { throw Problem("Private leak") }
            desk.search = "preserve"
            desk.project = project.id
            try await desk.sync(first,refreshing:true)
            precondition(desk.search == "preserve" && desk.project == project.id)
            precondition(desk.teamEmail == credentials["email"]!)
            print("PASS refresh retains current space filters and account label")
            precondition(initial.issues.map(\.owner) == ["Alice","Agent"])
            precondition(initial.issues[0].due_date == "2026-12-07" && initial.issues[1].finished)
            print("PASS paging, dates and owner names")
            print("PASS download",initial.projects.count,initial.issues.count)
            let title = "Shared QA " + UUID().uuidString
            try await desk.send(title,note:"Approved text",project:project.id,source:personal)
            do {
                try await desk.send(title,note:"Approved text",project:project.id,source:personal)
                throw Problem("Duplicate")
            } catch let e as Problem where e.message.contains("已发送") {}
            try await desk.sync(first)
            guard let row = desk.online?.issues.first(where: { $0.title == title }),
                  row.description == "Approved text", row.project_id == project.id,
                  desk.online?.issues.count == initial.issues.count+1,
                  desk.rows.first(where: { $0.id == personal.id })?.note == personal.note else { throw Problem("Unexpected transfer") }
            print("PASS explicit copy, privacy, duplicate prevention")
            let old = try await api.comments(row,space:first)
            guard old.isEmpty else { throw Problem("Private comments transferred") }
            _ = try await api.comment("Team reply",issue:row,space:first)
            let comments = try await api.comments(row,space:first)
            guard comments.first?.content == "Team reply" else { throw Problem("No team reply") }
            desk.pendingText = "Approved text"
            let approved = desk.pendingText!
            try await desk.send("Shared QA chat",note:approved,project:project.id,source:nil)
            precondition(desk.pendingText == nil && desk.online?.issues.first?.description == approved)
            let recipients = try await api.recipients(first)
            var plan = Assignment(goal:"Sum",acceptance:"Equals 5",deliverable:"Result",scope:"Numbers only",start:"2027-01-03",due:"2027-01-04")
            precondition(plan.missing == ["负责人"])
            plan.recipient = recipients.first { $0.kind == "agent" }
            let agent = try await api.send(space:first,project:project.id,title:"Compute",note:approved,assignment:plan)
            let duplicate = try await api.send(space:first,project:project.id,title:"Compute",note:approved,assignment:plan)
            precondition(duplicate.id == agent.id)
            let pending = try await api.comments(agent,space:first)
            precondition(pending.map(\.content) == ["confirm scope"] && agent.status == "todo")
            _ = try await api.comment("scope confirmed",issue:agent,space:first)
            let results = try await api.comments(agent,space:first)
            precondition(results.last?.content == "simulated result: 2 + 3 = 5")
            try await desk.sync(first)
            precondition(desk.online?.issues.first { $0.id == agent.id }?.status == "in_review")
            precondition(desk.myIssues.isEmpty)
            plan.token = UUID()
            plan.recipient = recipients.first { $0.key == "test" }
            let reviewText = "[@Review](mention://agent/a1) Submitted"
            try await desk.send("Collect",note:approved,project:project.id,source:nil,assignment:plan)
            guard let mine = desk.myIssues.first else { throw Problem("Missing personal task") }
            let deadline = Date(timeIntervalSince1970:1_800_000_000)
            desk.remindStudent(deadline)
            precondition(desk.studentNotice.contains("Collect"))
            desk.studentNotice = ""
            desk.remindStudent(deadline)
            precondition(desk.studentNotice.isEmpty)
            try desk.studentEdit { try $0.snooze(mine.id,until:deadline.addingTimeInterval(60)) }
            desk.remindStudent(deadline.addingTimeInterval(61))
            precondition(desk.studentNotice.contains("Collect"))
            desk.studentNotice = ""
            guard let index = desk.online?.issues.firstIndex(where:{ $0.id == mine.id }) else { fatalError() }
            desk.online?.issues[index].start_date = nil
            desk.online?.issues[index].due_date = "2026-12-22"
            let day = Calendar.current.date(from:DateComponents(year:2026,month:12,day:22))!
            desk.remindStudent(day)
            precondition(desk.studentNotice.contains("Collect"))
            desk.studentNotice = ""
            try desk.studentEdit { try $0.snooze(mine.id,until:day.addingTimeInterval(1800)) }
            desk.online?.issues[index].due_date = "2026-12-25"
            desk.remindStudent(day.addingTimeInterval(1800))
            precondition(desk.studentNotice.isEmpty)
            let newDue = Calendar.current.date(byAdding:.day,value:3,to:day)!
            desk.remindStudent(newDue)
            precondition(desk.studentNotice.contains("Collect"))
            desk.studentNotice = ""
            desk.remindStudent(newDue)
            precondition(desk.studentNotice.isEmpty)
            print("PASS persisted deadline extension 22 -> 25 suppresses old 00:30 snooze")
            try await desk.report(reviewText,issue:mine,status:"in_review")
            try await desk.report(reviewText,issue:mine,status:"in_review")
            let feedback = try await api.comments(mine,space:first)
            precondition(feedback.count == 2 && feedback.last?.content == "simulated review")
            precondition(desk.myIssues.first?.status == "in_review")
            print("PASS simulated notification, clarification, same issue execution, report, review and retry")
            let invitations = try await api.invitations()
            desk.spaces = try await api.accept(invitations[0])
            let second = desk.spaces[1]
            try await desk.sync(second)
            precondition(desk.online?.issues.isEmpty == true)
            do {
                try await desk.send("invalid",note:"",project:project.id,source:nil)
                throw Problem("Cross-space project accepted")
            } catch let e as Problem where e.message.contains("不属于") {}
            do {
                try await desk.send("denied",note:"",project:"",source:nil)
                throw Problem("Read-only write")
            } catch let e as Problem where e.message.contains("403") {}
            precondition(desk.online?.issues.isEmpty == true)
            try await desk.sync(first)
            print("PASS invite, switch, stale project, read-only rejection")
            try desk.keepCopy()
            desk.signOut()
            guard desk.api == nil, desk.teamEmail.isEmpty, desk.online == nil, desk.pane == .personal else { throw Problem("Sign out") }
            print("PASS comment, save copy, sign out")
        } catch {
            print("FAIL",error)
            exit(1)
        }
    }
}
#endif
