import SwiftUI

@MainActor
func runChecks(_ desk: Desk, in view: NSView) {
    Task {
        do {
            let fresh = desk.rows.isEmpty
            if fresh {
                desk.chat.create(.codex,folder:site)
                desk.chat.checkpoint("已完成文献分类，下一步整理证据表。")
                let project = Record(.projects,"课题计划")
                try desk.save(project)
                for (n,title) in ["整理文献笔记","准备组会材料","核对设备清单"].enumerated() {
                    var task = Record(.tasks,title)
                    task.project = project.id
                    task.day = Date()
                    task.state = Section.tasks.states[0]
                    try desk.save(task)
                    task.state = Section.tasks.states[n]
                    if n == 1 { task.comments = ["仅保存在本机"] }
                    try desk.save(task)
                }
                var expense = Record(.finance,"样本运输")
                expense.cents = 1234
                try desk.save(expense)
                var entry = Record(.knowledge,"参考文献")
                entry.state = "文献"
                try desk.save(entry)
                var next = Record(.knowledge,"研究方向")
                next.links = [entry.id]
                try desk.save(next)
                try desk.save(Record(.calendar,"每周组会"))
                try desk.save(Record(.results,"研究报告"))
            }
            let rows = try desk.library.all(Record.self)
            guard desk.chat.current?.milestone == "已完成文献分类，下一步整理证据表。",
                  Set(rows.map(\.kind)) == Set(Section.allCases),
                  rows.first(where: { $0.kind == .finance })?.cents == 1234,
                  rows.filter({ $0.kind == .tasks }).count == 3,
                  rows.contains(where: { !$0.comments.isEmpty }),
                  rows.contains(where: { !$0.links.isEmpty }) else { throw Problem("Fixture invalid") }
            for (mode,section,name) in [(Pane.personal,Section.tasks,"local"),(.personal,.knowledge,"graph"),
                                        (.personal,.calendar,"calendar"),(.chat,.tasks,"chat"),(.team,.tasks,"team"),(.personal,.tasks,"back")] {
                desk.switchTo(mode,section)
                try await Task.sleep(nanoseconds:800_000_000)
                guard let rep = view.bitmapImageRepForCachingDisplay(in:view.bounds) else { throw Problem("Snapshot failed") }
                view.cacheDisplay(in:view.bounds,to:rep)
                try rep.representation(using:.png,properties:[:])?.write(to:site.appendingPathComponent(name+".png"))
            }
            try (fresh ? "seed" : "reopened").write(to:site.appendingPathComponent("result"),atomically:true,encoding:.utf8)
        } catch {
            try? error.localizedDescription.write(to:site.appendingPathComponent("failure"),atomically:true,encoding:.utf8)
        }
        NSApp.terminate(nil)
    }
}
