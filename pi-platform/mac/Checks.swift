import WebKit

@MainActor
func runChecks(_ desk: Desk, in view: WKWebView) {
    Task {
        do {
            let fresh = desk.rows.isEmpty
            for _ in 0..<60 {
                if (try? await view.evaluateJavaScript("typeof window.go==='function'")) as? Bool == true { break }
                try await Task.sleep(nanoseconds:500_000_000)
            }
            if fresh {
                let success: Any? = try await withCheckedThrowingContinuation { continuation in
                    view.callAsyncJavaScript("""
                async function send(path,data,method='POST'){
                    const res=await fetch('/api/'+path,{method,body:JSON.stringify(data)})
                    if(!res.ok)throw Error(await res.text())
                    return await res.json()
                }
                const p=await send('projects',{title:'课题计划'})
                for(const [title,status] of [['整理文献笔记','todo'],['准备组会材料','in_progress'],['核对设备清单','backlog']]){
                    const task=await send('issues',{title,project_id:p.id,status:'todo'})
                    await send('issues/'+task.id,{status},'PATCH')
                    if(status==='in_progress')await send('issues/'+task.id+'/comments',{content:'仅保存在本机'})
                }
                return true
                """,arguments:[:],in:nil,in:.page) { continuation.resume(with:$0) }
                }
                guard success as? Bool == true else { throw Problem("Bridge failed") }
                var expense = Record(.finance,"样本运输")
                expense.cents = 1234
                expense.category = "耗材"
                expense.project = desk.projects.first!.id
                try desk.save(expense)
                var entry = Record(.knowledge,"参考文献")
                entry.note = "组会文献"
                try desk.save(entry)
                view.reload()
                try await Task.sleep(nanoseconds:5_000_000_000)
            }
            let rows = try desk.library.all(Record.self)
            guard rows.first(where: { $0.kind == .finance })?.cents == 1234,
                  rows.filter({ $0.kind == .tasks }).count == 3,
                  rows.contains(where: { $0.state == "进行中" && $0.comments == ["仅保存在本机"] }),
                  rows.contains(where: { $0.state == "待规划" }) else { throw Problem("Fixture invalid") }
            for page in ["issues","projects","issues/MPI-1","issues/MPI-2","board","calendar","knowledge-graph","achievements"] {
                _ = try await view.evaluateJavaScript("window.go('/workspace/\(page)');true")
                try await Task.sleep(nanoseconds:2_000_000_000)
                let screen = try await view.takeSnapshot(configuration:nil)
                let name = page.replacingOccurrences(of:"/",with:"-")
                let text = try await view.evaluateJavaScript("document.body.innerText") as? String ?? ""
                if page == "issues" && !text.contains("核对设备清单") { throw Problem("Board failed") }
                if page == "issues/MPI-2" && !text.contains("仅保存在本机") { throw Problem("Comment missing") }
                try text.write(to:site.appendingPathComponent(name+".txt"),atomically:true,encoding:.utf8)
                try NSBitmapImageRep(data:screen.tiffRepresentation!)!.representation(using:.png,properties:[:])!.write(
                    to:site.appendingPathComponent(name+".png"))
            }
            let sample = Remote(id:UUID().uuidString,title:"团队看板示例",description:nil,
                                identifier:"TEST-1",status:"todo",project_id:nil)
            let snapshot = Snapshot(space:Workspace(id:UUID().uuidString,name:"测试空间"),
                                    projects:[],issues:[sample],date:Date(),user:"QA")
            let preview = TeamBoard.preview(TeamBoard.Reader(snapshot))
            preview.frame = view.bounds
            view.addSubview(preview)
            try await Task.sleep(nanoseconds:6_000_000_000)
            let verified = try await preview.evaluateJavaScript("""
                document.body.innerText.includes('团队看板示例') && !document.body.innerText.includes('准备组会材料')
                """)
            guard verified as? Bool == true else { throw Problem("Team preview failed") }
            preview.removeFromSuperview()
            _ = try await view.evaluateJavaScript("window.go('/workspace/issues');true")
            try await Task.sleep(nanoseconds:1_000_000_000)
            _ = try await view.evaluateJavaScript("document.querySelector('button[aria-label=新建任务]').click();true")
            try await Task.sleep(nanoseconds:1_000_000_000)
            let modal = try await view.takeSnapshot(configuration:nil)
            try NSBitmapImageRep(data:modal.tiffRepresentation!)!.representation(using:.png,properties:[:])!.write(
                to:site.appendingPathComponent("create.png"))
            try (fresh ? "seed" : "reopened").write(to:site.appendingPathComponent("result"),atomically:true,encoding:.utf8)
        } catch {
            try? String(describing:error).write(to:site.appendingPathComponent("failure"),atomically:true,encoding:.utf8)
        }
        NSApp.terminate(nil)
    }
}
