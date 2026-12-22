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
        // A server-approved extension replaces the old reminder, even across relaunch.
        let later = now.addingTimeInterval(3 * 86400)
        for viaSnapshot in [true,false] {
            var copy = state
            try copy.snooze(task.id,until:now.addingTimeInterval(1800))
            if viaSnapshot {
                var updated = task
                updated.due = later
                try copy.synchronize([updated],scope:scope)
            } else {
                try copy.acceptExtension(task.id,due:later,authorized:true)
            }
            copy = try JSONDecoder().decode(StudentTaskState.self,from:JSONEncoder().encode(copy))
            precondition(copy.reminders(at:now.addingTimeInterval(1800)).isEmpty)
            precondition(copy.reminders(at:later).count == 1)
            precondition(copy.reminders(at:later).isEmpty)
        }
        print("PASS changed deadline cancels snooze via snapshot and approval, new deadline fires once")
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
