import Foundation
@main struct StudentTasksCheck {
    static func main() throws {
        let scope = StudentTaskScope(server:"fixture",account:"student",workspace:"lab")
        var state = StudentTaskState(scope:scope)
        let now = Date(timeIntervalSince1970:1000)
        let task = StudentTaskState.Task(id:"one",title:"Synthetic task",goal:"Review",acceptance:"Written evidence",due:now)
        try state.synchronize([task],scope:scope)
        do {
            try state.synchronize([],scope:.init(server:"fixture",account:"other",workspace:"lab"))
            preconditionFailure("Cross-account access")
        } catch StudentTaskState.Failure.wrongAccount {}
        let id = UUID()
        _ = try state.prepareReport(taskID:"one",content:"Synthetic result",requestID:id)
        _ = try state.prepareReport(taskID:"one",content:"Synthetic result",requestID:id)
        precondition(state.reports.count == 1)
        try state.acknowledgeReport(id,commentID:"comment")
        precondition(state.reminders(at:now).count == 1)
        precondition(state.reminders(at:now).isEmpty)
        try state.snooze("one",until:now.addingTimeInterval(60))
        precondition(state.reminders(at:now).isEmpty)
        state = try JSONDecoder().decode(StudentTaskState.self,from:JSONEncoder().encode(state))
        precondition(state.reminders(at:now.addingTimeInterval(60)).count == 1)
        do {
            try state.acceptExtension("one",due:now,authorized:false)
            preconditionFailure("Unauthorized extension")
        } catch StudentTaskState.Failure.permissionDenied {}
        var closed = task
        closed.closed = true
        try state.synchronize([closed],scope:scope)
        precondition(state.reminders(at:now).isEmpty)
        var reopened = task
        reopened.revision = 1
        try state.synchronize([reopened],scope:scope)
        precondition(state.reminders(at:now.addingTimeInterval(61)).count == 1)
        print("PASS report retry, account isolation, reminder dedup, snooze, reload, permission, reopen")
    }
}
