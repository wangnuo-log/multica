import SwiftUI

// Runs inside the native app with a unique, caller-owned synthetic profile.
@MainActor
func runChecks(_ desk: Desk, in view: NSView) {
    Task {
        do {
            let blocks = MarkdownBlock.parse("## Heading\n- [ ] Action\n> Quote\n| A | B |\n| --- | --- |\n| 1 | 2 |\n```swift\nlet n = 1\n```")
            precondition(blocks.map(\.kind) == [.heading,.list,.quote,.table,.code])
            precondition(blocks[3].rows == [["A","B"],["1","2"]])
            precondition(MarkdownBlock.parse("```text\nincomplete").first?.text == "incomplete")
            precondition(MarkdownBlock.parse("| plain | text |\nnot a separator").allSatisfy { $0.kind == .text })
            let rich = MarkdownBlock.parse("标题\r\n===\r\n> 一\n> 二\n| 列 | 值 |\n| :- | -: |\n| a\\|b | \u{60}x|y\u{60} |\n  - [x] 完成")
            precondition(rich.map(\.kind) == [.heading,.quote,.table,.list])
            precondition(rich[2].rows[1] == ["a|b","\u{60}x|y\u{60}"] && rich[3].level == 2)
            let json = MarkdownBlock.parse(###"{"output":"## 标题\n- 第一项"}"###)
            precondition(json.first?.kind == .embedded && json.first?.rows.first?.first == "## 标题\n- 第一项")
            let strong = MarkdownReply.formatted("** 加粗**正文 \u{60}**\u{60}")
            precondition(String(strong.characters) == " 加粗正文 **")
            precondition(strong.runs.contains { $0.inlinePresentationIntent?.contains(.stronglyEmphasized) == true })
            let same = UUID()
            let terms = (0..<24).map { Trait(field:"词条",value:String($0),confirmed:false,source:same) }
            let graph = ProfileGraph.graph(terms + [terms[0]])
            precondition(graph.count == 24 && graph.contains { !$0.links.isEmpty })
            var project = Record(.projects,"【模拟数据】科研项目与组会材料整理")
            project.analysisFolder = site
            project.note = String(repeating:"整理文献证据、核对实验记录并准备组会。",count:12)
            try desk.save(project)
            for (index,state) in Section.tasks.states.enumerated() {
                for n in 0..<12 {
                    var row = Record(.tasks,"【模拟】\(state) · 第 \(n+1) 项长标题任务，需要核对文献和实验记录")
                    row.state = state
                    row.project = project.id
                    row.note = "用于窗口布局验证，不含业务数据。"
                    try desk.save(row)
                }
                if index == 0 { try desk.save(Record(.knowledge,"【模拟】文献节点")) }
            }
            desk.chat.create(.claude,folder:site)
            desk.chat.configure(title:"独立笔记",model:"")
            desk.chat.create(.codex,folder:site,projectID:project.id)
            desk.chat.checkpoint(String(repeating:"【模拟阶段成果】已整理证据，下一步准备讨论。",count:12))
            desk.chat.draft = String(repeating:"模拟问题，检查输入区在小窗口内的可用性。",count:12)
            desk.chat.configure(title:"下周组会计划",model:"demo-local")
            desk.chat.draft = "梳理组会的准备事项"
            await desk.chat.send()
            let sample = site.appendingPathComponent("讨论提纲.txt")
            try "模拟资料".write(to:sample,atomically:true,encoding:.utf8)
            desk.chat.selectFiles([sample])
            desk.chat.draft = String(repeating:"核对讨论提纲，列出下周计划。",count:10)
            desk.updatePersonal {
                $0.rules = [Routine(frequency:.manual),Routine(action:.review,frequency:.weekly)]
                $0.traits = [Trait(field:"输出偏好",value:"先给结论，再列任务")]
                $0.learning = true
                $0.infer(desk.chat.chats,names:desk.projectNames)
            }
            let routine = desk.personal.rules[1]
            desk.execute(routine,at:Date())
            let space = desk.spaces[0]
            try await desk.sync(space)
            func day(_ offset: Int) -> String {
                let f = DateFormatter()
                f.dateFormat = "yyyy-MM-dd"
                return f.string(from:Calendar.current.date(byAdding:.day,value:offset,to:Date())!)
            }
            desk.online?.issues = [
                Remote(id:"1",title:"核对文献数据",description:nil,identifier:"DEMO-1",status:"done",project_id:nil,start_date:day(-8),due_date:day(-4),assignee_id:"a",ownerLabel:"小陈"),
                Remote(id:"2",title:"整理实验记录",description:nil,identifier:"DEMO-2",status:"in_progress",project_id:nil,start_date:day(-5),due_date:day(-1),assignee_id:"b",ownerLabel:"小林"),
                Remote(id:"3",title:"汇总组会提纲",description:nil,identifier:"DEMO-3",status:"in_progress",project_id:nil,start_date:day(-2),due_date:day(5),assignee_id:"a",ownerLabel:"小陈"),
                Remote(id:"4",title:"确认下一阶段排期",description:nil,identifier:"DEMO-4",status:"todo",project_id:nil)
            ]
            if let sampleChat = desk.chat.current {
                desk.updatePersonal { $0.analyze(sampleChat,projectName:project.title) }
            }
            let sizes: [(String,NSSize)] = [("small",NSSize(width:935,height:578)),
                                            ("regular",NSSize(width:1150,height:713)),
                                            ("large",NSScreen.main?.visibleFrame.size ?? NSSize(width:1440,height:878)),
                                            ("fullscreen",NSScreen.main?.frame.size ?? NSSize(width:1440,height:900))]
            @MainActor func scrolls(_ node: NSView) -> [NSScrollView] {
                var result = [NSScrollView]()
                if let scroll = node as? NSScrollView { result.append(scroll) }
                return result + node.subviews.flatMap { scrolls($0) }
            }
            var report = "Synthetic native window snapshots. No model or team calls.\n"
            for (name,size) in sizes {
                if name == "fullscreen" {
                    desktop.home.collectionBehavior.insert(.fullScreenPrimary)
                    desktop.home.toggleFullScreen(nil)
                    try await Task.sleep(nanoseconds:1_500_000_000)
                    guard desktop.home.styleMask.contains(.fullScreen) else { throw Problem("Fullscreen not entered") }
                } else { desktop.home.setContentSize(size) }
                try await Task.sleep(nanoseconds:200_000_000)
                let expectedSize = view.bounds.size
                for (mode,area,label) in [(Pane.personal,Section.tasks,"tasks"),(.personal,.knowledge,"knowledge"),
                                          (.personal,.calendar,"calendar"),(.research,.projects,"project"),
                                          (.chat,.tasks,"chat"),(.team,.tasks,"team"),(.automation,.tasks,"automation"),(.profile,.tasks,"profile")] {
                    if mode == .research { desk.showProject(project.id) }
                    else { desk.switchTo(mode,area) }
                    if mode == .team && name == "small" { desk.pendingText = "模拟分享内容" }
                    try await Task.sleep(nanoseconds:400_000_000)
                    view.layoutSubtreeIfNeeded()
                    guard let rep = view.bitmapImageRepForCachingDisplay(in:view.bounds), view.bounds.width > 0 else {
                        throw Problem("Snapshot failed")
                    }
                    view.cacheDisplay(in:view.bounds,to:rep)
                    try rep.representation(using:.png,properties:[:])?.write(to:site.appendingPathComponent("\(name)-\(label).png"))
                    if ProcessInfo.processInfo.environment["PI_LAYOUT_ASSERT"] == "1" {
                        guard view.bounds.size == expectedSize else { throw Problem("Page changed window size: \(name)-\(label)") }
                    }
                    if label == "tasks" {
                        let all = scrolls(view)
                        guard all.count >= 9 else { throw Problem("Missing board or column scroll views") }
                        report += "Native scroll views: \(all.count)\n"
                        // Lazy columns refine their document height as rows appear.
                        for _ in 0..<8 {
                            for scroll in all {
                                guard let document = scroll.documentView else { continue }
                                let x = max(0,document.bounds.width-scroll.contentView.bounds.width)
                                let y = max(0,document.bounds.height-scroll.contentView.bounds.height)
                                scroll.contentView.scroll(to:NSPoint(x:x,y:y))
                                scroll.reflectScrolledClipView(scroll.contentView)
                            }
                            try await Task.sleep(nanoseconds:100_000_000)
                        }
                        for scroll in all {
                            guard let document = scroll.documentView else { continue }
                            let bottom = max(0,document.bounds.height-scroll.contentView.bounds.height)
                            guard abs(scroll.contentView.bounds.origin.y-bottom) < 2 else { throw Problem("Column did not reach bottom") }
                        }
                        if let end = view.bitmapImageRepForCachingDisplay(in:view.bounds) {
                            view.cacheDisplay(in:view.bounds,to:end)
                            try end.representation(using:.png,properties:[:])?.write(to:site.appendingPathComponent("\(name)-tasks-scrolled.png"))
                        }
                    }
                    report += "\(name)-\(label): requested \(size), actual \(view.bounds.size), window \(desktop.home.frame.size)\n"
                }
            }
            let panel = NSPanel(contentRect:NSRect(x:0,y:0,width:530,height:660),
                                styleMask:[.titled],backing:.buffered,defer:false)
            @MainActor func capturePanel<V: View>(_ content: V, _ name: String) async throws {
                let host = NSHostingView(rootView:content.background(Color.white).preferredColorScheme(.light).tint(ink))
                panel.contentView = host
                panel.center()
                panel.makeKeyAndOrderFront(nil)
                try await Task.sleep(nanoseconds:500_000_000)
                host.layoutSubtreeIfNeeded()
                guard let rep = host.bitmapImageRepForCachingDisplay(in:host.bounds) else { throw Problem("Panel snapshot failed") }
                host.cacheDisplay(in:host.bounds,to:rep)
                try rep.representation(using:.png,properties:[:])?.write(to:site.appendingPathComponent(name + ".png"))
                report += "\(name): \(host.bounds.size)\n"
                panel.orderOut(nil)
            }
            let blankLibrary = try Desk(directory:site.appendingPathComponent("example-fixture"))
            try await capturePanel(KnowledgeMap(desk:blankLibrary,rows:[]).frame(width:620,height:310).padding(16),"example")
            precondition(blankLibrary.rows.isEmpty)
            let excerpt = """
            ## 文献阅读计划
            请按 **优先级** 梳理以下材料。
            | 类型 | 数量 |
            | --- | --- |
            | 综述 | 3 篇 |
            | 原始研究 | 5 篇 |
            """
            try await capturePanel(VStack(alignment:.leading,spacing:12) {
                Text("模拟导入会话 · 提问").font(.caption).foregroundColor(muted)
                MarkdownReply(source:excerpt).padding(14).background(paper).cornerRadius(12)
                Text("回复").font(.caption).foregroundColor(muted)
                MarkdownReply(source:"### 建议顺序\n- [x] 先读综述，建立术语表\n- [ ] 对照原始研究，标记研究设计\n> 结论请回到原文核实。")
            }.padding(22).frame(width:610),"imported-markdown")
            let demoNodes = [MovableMap.Node(id:"profile/demo",title:"文献整理",caption:"任务类型",links:[],color:ink)]
            var hits = 0
            let map = MovableMap(desk:desk,nodes:demoNodes,profile:true,example:false) { _ in hits += 1 }
            let host = NSHostingView(rootView:map.frame(width:600,height:300).background(Color.white))
            panel.contentView = host
            panel.makeKeyAndOrderFront(nil)
            try await Task.sleep(nanoseconds:400_000_000)
            for (type,x,y) in [(NSEvent.EventType.leftMouseDown,139,156),(.leftMouseDragged,176,128),(.leftMouseDragged,206,101),(.leftMouseUp,206,101)] {
                let event = NSEvent.mouseEvent(with:type,location:NSPoint(x:x,y:y),modifierFlags:[],
                    timestamp:ProcessInfo.processInfo.systemUptime,windowNumber:panel.windowNumber,context:nil,
                    eventNumber:0,clickCount:1,pressure:1)!
                NSApp.postEvent(event,atStart:false)
                try await Task.sleep(nanoseconds:140_000_000)
            }
            let reopened = try Desk(directory:site)
            guard let saved = reopened.personal.positions?["profile/demo"], saved.x > 0.3 && saved.y > 0.6 else {
                throw Problem("Dragging or restoring a profile term failed")
            }
            @MainActor func clickPoint(_ x:Double,_ y:Double) async throws {
                for type in [NSEvent.EventType.leftMouseDown,.leftMouseUp] {
                    let event = NSEvent.mouseEvent(with:type,location:NSPoint(x:x,y:y),modifierFlags:[],
                        timestamp:ProcessInfo.processInfo.systemUptime,windowNumber:panel.windowNumber,context:nil,
                        eventNumber:0,clickCount:1,pressure:1)!
                    NSApp.postEvent(event,atStart:false)
                }
                try await Task.sleep(nanoseconds:600_000_000)
            }
            guard hits == 0 else { throw Problem("Drag fired a click") }
            try await clickPoint(206,101)
            guard hits == 1 else { throw Problem("Click after drag missed") }
            try await clickPoint(206,80)
            guard hits == 2 else { throw Problem("Label click missed") }
            panel.orderOut(nil)
            let sourceID = desk.chat.current!.id
            desk.chat.selected = nil
            @MainActor func inspectSheet<V:View>(_ page:V,_ x:Double,_ y:Double,_ name:String) async throws {
                let container = NSHostingView(rootView:page.frame(width:600,height:320).background(Color.white))
                panel.contentView = container
                panel.makeKeyAndOrderFront(nil)
                try await Task.sleep(nanoseconds:350_000_000)
                try await clickPoint(x,y)
                guard let sheet = panel.sheets.first, let content = sheet.contentView,
                      let rep = content.bitmapImageRepForCachingDisplay(in:content.bounds) else { throw Problem("Missing node sheet: " + name) }
                content.cacheDisplay(in:content.bounds,to:rep)
                try rep.representation(using:.png,properties:[:])?.write(to:site.appendingPathComponent(name+".png"))
                if let windowShot = CGWindowListCreateImage(.null,.optionIncludingWindow,CGWindowID(sheet.windowNumber),.boundsIgnoreFraming) {
                    try NSBitmapImageRep(cgImage:windowShot).representation(using:.png,properties:[:])?.write(to:site.appendingPathComponent("sheet-"+name+".png"))
                }
                if name == "profile-node" {
                    for type in [NSEvent.EventType.leftMouseDown,.leftMouseUp] {
                        let event = NSEvent.mouseEvent(with:type,location:NSPoint(x:55,y:204),modifierFlags:[],
                            timestamp:ProcessInfo.processInfo.systemUptime,windowNumber:sheet.windowNumber,context:nil,
                            eventNumber:0,clickCount:1,pressure:1)!
                        NSApp.postEvent(event,atStart:false)
                    }
                    try await Task.sleep(nanoseconds:650_000_000)
                    guard panel.sheets.isEmpty && desk.pane == .chat && desk.chat.selected == sourceID else {
                        throw Problem("Open source conversation failed")
                    }
                    report += "Source conversation link opened the expected chat.\n"
                } else { panel.endSheet(sheet) }
                try await Task.sleep(nanoseconds:450_000_000)
                panel.orderOut(nil)
                report += name + " sheet opened by mouse.\n"
            }
            let evidence = Trait(field:"任务类型",value:"文献整理",evidence:"模拟资料 · 有两轮问题涉及文献",confirmed:false,source:sourceID)
            try await inspectSheet(ProfileGraph(desk:desk,traits:[evidence]),139,160,"profile-node")
            try await inspectSheet(ProfileGraph(desk:desk,traits:[evidence]),300,160,"profile-center")
            try await inspectSheet(KnowledgeMap(desk:blankLibrary,rows:[]),80,179,"knowledge-node")
            report += "Native mouse drag and persisted position passed.\n"
            try await capturePanel(ModelPanel(chat:desk.chat),"model-context")
            try await capturePanel(TeamConnectionSettings(desk:desk),"team-settings")
            let empty = try Desk(directory:site.appendingPathComponent("login-fixture"))
            try await capturePanel(TeamConnectionSettings(desk:empty),"team-login")
            report += "Markdown headings, checklist, quote, table, code and incomplete streaming fence passed.\n"
            let folder = site.appendingPathComponent("import-fixture")
            try FileManager.default.createDirectory(at:folder,withIntermediateDirectories:true)
            let fixture = """
            {"type":"session_meta","payload":{"id":"12345678-1111-4444-8888-123456789012","cwd":"/Demo/文献整理"}}
            {"type":"event_msg","payload":{"type":"item_completed","item":{"type":"UserMessage","content":[{"type":"text","text":"【模拟】整理下周的文献讨论计划"}]}}}
            {"type":"event_msg","payload":{"type":"item_completed","item":{"type":"AgentMessage","content":[{"type":"Text","text":"- [ ] 汇总证据表"}]}}}
            """
            let blank = String(fixture.split(separator:"\n")[0]).replacingOccurrences(of:"12345678-",with:"22345678-")
            try blank.write(to:folder.appendingPathComponent("empty.jsonl"),atomically:true,encoding:.utf8)
            try fixture.write(to:folder.appendingPathComponent("sample.jsonl"),atomically:true,encoding:.utf8)
            try await capturePanel(ImportView(desk:desk),"import")
            try await capturePanel(SwitchEngine(chat:desk.chat,engine:.opencode,summary:"【模拟】继续梳理组会材料"),"switch")
            let lab = try Desk(directory:site.appendingPathComponent("dispatch-test"))
            let api = Team(server:URL(string:"https://preview.invalid")!)
            lab.api = api
            lab.spaces = [space]
            lab.switchTo(.team)
            try await lab.sync(space)
            let recipients = try await api.recipients(space)
            var plan = Assignment()
            let chosen = "目标：核对材料\n交付物：证据表\n验收标准：每项可追溯\n权限边界：只读模拟资料\n开始日期：2026-12-22\n截止日期：2026-12-25"
            plan.extract(chosen)
            lab.pendingText = chosen
            try await capturePanel(Composer(desk:lab),"dispatch")
            precondition(plan.missing == ["负责人"])
            plan.recipient = recipients.first { $0.kind == "agent" }
            try await lab.send("整理证据",note:chosen,project:space.id,source:nil,assignment:plan)
            let agentTask = lab.online!.issues[0]
            let questions = try await api.comments(agentTask,space:space)
            precondition(questions.count == 1)
            _ = try await api.comment("确认执行",issue:agentTask,space:space)
            try await lab.sync(space)
            precondition(lab.online?.issues.first?.status == "in_review")
            plan.token = UUID()
            plan.recipient = recipients.first { $0.kind == "member" }
            try await lab.send("核对证据表",note:chosen,project:space.id,source:nil,assignment:plan)
            precondition(lab.myIssues.count == 1)
            try await capturePanel(StudentView(desk:lab),"student")
            try await lab.report("模拟结果",issue:lab.myIssues[0],status:"in_review")
            precondition(lab.myIssues.first?.status == "in_review")
            report += "PASS native simulated agent and student dispatch.\n"
            var expense = Record(.tasks,"【模拟】长说明任务")
            expense.comments = [String(repeating:"【模拟】本机评论。",count:30)]
            desk.editing = expense
            try await Task.sleep(nanoseconds:500_000_000)
            if let sheet = desktop.home.sheets.first, let content = sheet.contentView,
               let rep = content.bitmapImageRepForCachingDisplay(in:content.bounds) {
                content.cacheDisplay(in:content.bounds,to:rep)
                try rep.representation(using:.png,properties:[:])?.write(to:site.appendingPathComponent("editor.png"))
                report += "Editor sheet: \(sheet.frame)\n"
            } else { throw Problem("Editor sheet missing") }
            desk.editing = nil
            if desktop.home.styleMask.contains(.fullScreen) {
                desktop.home.toggleFullScreen(nil)
                try await Task.sleep(nanoseconds:1_200_000_000)
            }
            try report.write(to:site.appendingPathComponent("layout-result.txt"),atomically:true,encoding:.utf8)
        } catch {
            try? error.localizedDescription.write(to:site.appendingPathComponent("failure"),atomically:true,encoding:.utf8)
        }
        NSApp.terminate(nil)
    }
}
