import SwiftUI

let ink = Color(red:0.20,green:0.30,blue:0.76)
let paper = Color(red:0.963,green:0.967,blue:0.978)
let muted = Color(red:0.34,green:0.39,blue:0.49)

struct SecondaryAction: ButtonStyle {
    @Environment(\.isEnabled) var enabled
    func makeBody(configuration: Configuration) -> some View {
        configuration.label.foregroundColor(ink).padding(.horizontal,9).padding(.vertical,5)
            .background(ink.opacity(configuration.isPressed ? 0.17 : 0.07)).cornerRadius(6)
            .opacity(enabled ? 1 : 0.5)
    }
}

struct DeskView: View {
    @ObservedObject var desk: Desk
    let legacy: () -> Void
    let updates: () -> Void

    var body: some View {
        GeometryReader { bounds in
            HStack(spacing:0) {
                sidebar
                Divider()
                VStack(spacing:0) {
                    if desk.pane == .personal { LocalView(desk:desk) }
                    else if desk.pane == .chat { ChatView(chat:desk.chat,desk:desk) }
                    else if desk.pane == .research { ProjectHome(desk:desk,chat:desk.chat) }
                    else if desk.pane == .automation || desk.pane == .profile { PersonalView(desk:desk) }
                    else { TeamView(desk:desk,legacy:legacy) }
                    if !desk.studentNotice.isEmpty {
                        HStack {
                            Label(desk.studentNotice,systemImage:"bell.fill").lineLimit(2)
                            Spacer()
                            Button("知道了") { desk.studentNotice = "" }
                        }.padding(10).foregroundColor(ink).background(paper)
                    }
                    if !desk.error.isEmpty || !desk.notice.isEmpty {
                        Divider()
                        HStack {
                            Text(desk.error.isEmpty ? desk.notice : desk.error)
                                .foregroundColor(desk.error.isEmpty ? ink : .red)
                            Spacer()
                            Button("关闭") { desk.error = ""; desk.notice = "" }.buttonStyle(.plain)
                        }.padding(12)
                    }
                }.frame(maxWidth:.infinity,maxHeight:.infinity).background(Color.white)
            }
            .frame(width:bounds.size.width,height:bounds.size.height)
        }
        .font(.system(size:14)).tint(ink).preferredColorScheme(.light)
        .sheet(item:$desk.editing) { Editor(desk:desk, item:$0) }
        .sheet(item:$desk.detail) { Detail(desk:desk, item:$0) }
        .sheet(isPresented:$desk.compose,onDismiss:{ desk.shareSource = nil }) { Composer(desk:desk) }
    }

    var compact: Bool { desk.pane == .chat }

    func nav(_ name: String, _ symbol: String, _ active: Bool, action: @escaping () -> Void) -> some View {
        Button(action:action) {
            HStack(spacing:10) {
                Image(systemName:symbol).font(.system(size:15,weight:.medium)).frame(width:20)
                if !compact {
                    Text(name).fontWeight(active ? .semibold : .regular)
                    Spacer()
                }
            }
            .foregroundColor(active ? ink : muted)
            .padding(.horizontal,10).frame(height:35)
            .background(active ? ink.opacity(0.11) : Color.clear).cornerRadius(9)
            .contentShape(Rectangle())
        }.buttonStyle(.plain).disabled(desk.busy).help(name).accessibilityLabel(name)
    }

    var sidebar: some View {
        VStack(spacing:10) {
            HStack(spacing:9) {
                Image(systemName:"square.3.layers.3d").font(.system(size:18,weight:.semibold))
                    .foregroundColor(.white).frame(width:33,height:33).background(ink).cornerRadius(10)
                if !compact { Text("Multica PI").font(.system(size:17,weight:.bold)).lineLimit(1).minimumScaleFactor(0.85); Spacer(minLength:0) }
            }.padding(.horizontal,compact ? 0 : 8).padding(.bottom,6)
            ScrollView(showsIndicators:false) {
                VStack(spacing:4) {
                    nav("本机 AI 对话","bubble.left.and.bubble.right",compact) { desk.switchTo(.chat) }
                    nav("团队空间","person.2",desk.pane == .team) { desk.switchTo(.team) }
                    Divider().padding(.vertical,7)
                    ForEach([Section.projects,.tasks,.calendar]) { area in
                        nav(area.rawValue,area.symbol,(desk.pane == .personal || desk.pane == .research) && desk.section == area) {
                            desk.switchTo(.personal,area)
                        }
                    }
                    nav("自动化","clock.arrow.circlepath",desk.pane == .automation) { desk.switchTo(.automation) }
                    nav("知识图谱","point.3.connected.trianglepath.dotted",desk.pane == .personal && desk.section == .knowledge) { desk.switchTo(.personal,.knowledge) }
                    nav("我的画像","person.crop.circle",desk.pane == .profile) { desk.switchTo(.profile) }
                    if desk.copy != nil {
                        nav("离线副本","arrow.down.circle",desk.pane == .copy) { desk.switchTo(.copy) }
                    }
                }
            }.frame(maxHeight:.infinity)
            Divider()
            Menu {
                Button("打开旧版完整工作台…",action:legacy)
                Button("检查更新…",action:updates)
                Button("显示本机资料库") {
                    NSWorkspace.shared.activateFileViewerSelecting([site.appendingPathComponent("library.sqlite")])
                }
            } label: {
                if compact { Image(systemName:"gearshape") }
                else { Label("设置与兼容工具",systemImage:"gearshape") }
            }.menuStyle(.borderlessButton).help("设置与兼容工具")
        }.padding(.horizontal,compact ? 9 : 13).padding(.vertical,17)
            .frame(width:compact ? 60 : 180).background(paper)
    }

}

struct LocalView: View {
    @State private var example = false
    @ObservedObject var desk: Desk
    var section: Section { desk.section }
    var createLabel: String {
        switch section {
        case .calendar: return "新建日程"
        case .knowledge: return "添加节点"
        default: return "新建" + section.rawValue
        }
    }
    var filtered: [Record] {
        desk.rows.filter { item in
            let belongs = section == .calendar
                ? item.day.map { Calendar.current.isDate($0,inSameDayAs:desk.day) } == true
                : item.kind == section
            return item.kind != .results && item.kind != .finance && belongs && item.archived == desk.archived &&
                (desk.project.isEmpty || desk.project == item.project) &&
                (desk.search.isEmpty || [item.title,item.note,item.category,item.state].joined().localizedCaseInsensitiveContains(desk.search))
        }
    }

    var body: some View {
        VStack(alignment:.leading,spacing:18) {
            HStack {
                VStack(alignment:.leading,spacing:6) {
                    Text("个人空间   /   本机").font(.caption).foregroundColor(muted)
                    Text(section.rawValue).font(.system(size:27,weight:.bold))
                }
                Spacer()
                if section == .knowledge {
                    Button("浏览示例") { example = true }
                        .sheet(isPresented:$example) {
                            VStack(alignment:.leading) {
                                KnowledgeMap(desk:desk,rows:[])
                                HStack { Spacer(); Button("关闭") { example = false } }
                            }.padding(22).frame(width:600,height:365)
                        }
                }
                Menu {
                    Button(desk.archived ? "返回当前记录" : "查看已归档") { desk.archived.toggle() }
                    Button("导出当前列表为 CSV…") {
                        do { try desk.export(filtered) } catch { desk.error = error.localizedDescription }
                    }
                } label: { Image(systemName:"ellipsis.circle") }.menuStyle(.borderlessButton).fixedSize()
                Button {
                    var new = Record(section)
                    new.project = desk.project
                    if section == .calendar { new.day = desk.day }
                    desk.editing = new
                } label: { Label(createLabel, systemImage:"plus") }
                    .buttonStyle(.borderedProminent).controlSize(.large).keyboardShortcut("n")
            }
            if !desk.tabIDs.isEmpty { tabs }
            HStack {
                HStack {
                    Image(systemName:"magnifyingglass").foregroundColor(muted)
                    TextField("搜索名称、说明或状态",text:$desk.search).textFieldStyle(.plain)
                }.padding(9).background(paper).cornerRadius(8).frame(maxWidth:300)
                Spacer()
                if section != .projects {
                    Picker("",selection:$desk.project) {
                        Text("全部项目").tag("")
                        ForEach(desk.projects) { Text($0.title).tag($0.id) }
                    }.labelsHidden().frame(maxWidth:180)
                }
                if desk.archived { Text("已归档").foregroundColor(.orange) }
            }
            if section == .knowledge && !filtered.isEmpty {
                KnowledgeMap(desk:desk,rows:filtered)
            }
            if section == .tasks {
                VStack(alignment:.leading,spacing:6) {
                    Text("左右滚动查看全部 \(section.states.count) 个状态").font(.caption).foregroundColor(muted)
                    GeometryReader { bounds in
                        ScrollView(.horizontal) {
                            board.frame(width:max(bounds.size.width,1550),height:bounds.size.height)
                        }
                    }
                }
            }
            else if section == .calendar {
                HStack(alignment:.top,spacing:20) {
                    DatePicker("",selection:$desk.day,displayedComponents:.date)
                        .datePickerStyle(.graphical).labelsHidden().fixedSize()
                    listing
                }
            } else if section == .knowledge && filtered.isEmpty && desk.search.isEmpty && desk.project.isEmpty && !desk.archived { KnowledgeMap(desk:desk,rows:[]) } else { listing }
            Spacer(minLength:0)
        }.padding(26)
    }

    var tabs: some View {
        ScrollView(.horizontal,showsIndicators:false) {
            HStack {
                ForEach(desk.tabIDs,id:\.self) { id in
                    if let row = desk.rows.first(where: { $0.id == id }) {
                        HStack {
                            Button(row.title) { desk.open(row) }.lineLimit(1).frame(maxWidth:160)
                            Button { desk.tabIDs.removeAll { $0 == id } } label: { Image(systemName:"xmark").font(.caption) }
                        }.buttonStyle(.plain).foregroundColor(ink).padding(7).background(paper).cornerRadius(6)
                    }
                }
            }
        }.fixedSize(horizontal:false,vertical:true)
    }

    var board: some View {
        HStack(alignment:.top,spacing:12) {
            ForEach(section.states.indices,id:\.self) { i in
                let state = section.states[i]
                let rows = filtered.filter { $0.state == state }
                VStack(alignment:.leading,spacing:12) {
                    HStack {
                        Circle().fill([muted,ink,Color.green][i % 3]).frame(width:9,height:9)
                        Text(state).fontWeight(.semibold)
                        Text(String(rows.count)).foregroundColor(muted)
                        Spacer()
                        Button {
                            var task = Record(.tasks)
                            task.state = state
                            task.project = desk.project
                            desk.editing = task
                        } label: { Image(systemName:"plus") }.buttonStyle(.plain).help("新建任务")
                    }.padding(5)
                    ScrollView {
                        LazyVStack(alignment:.leading,spacing:9) {
                            ForEach(rows) { item in card(item) }
                            if rows.isEmpty {
                                Text(i == 0 && desk.rows.isEmpty ? "点击 + 添加第一项任务" : "暂无任务")
                                    .font(.caption).foregroundColor(muted).frame(maxWidth:.infinity).padding(.vertical,24)
                            }
                        }
                    }
                }.padding(10).frame(maxWidth:.infinity,maxHeight:.infinity).background(paper).cornerRadius(12)
            }
        }
    }

    var listing: some View {
        ScrollView {
            LazyVStack(spacing:9) {
                if filtered.isEmpty {
                    VStack(spacing:14) {
                        Image(systemName:section.symbol).font(.system(size:34)).foregroundColor(ink)
                        Text(section == .calendar ? "当天没有日程或到期记录" : "暂无匹配记录")
                        if section == .knowledge { Text("新建词条或文献，在编辑页关联其他节点。").font(.caption) }
                    }.foregroundColor(muted).padding(60).frame(maxWidth:.infinity)
                }
                ForEach(filtered) { row in card(row) }
            }.padding(1)
        }.frame(maxWidth:.infinity)
    }

    func card(_ row: Record) -> some View {
        Button {
            if row.kind == .projects && !row.archived { desk.showProject(row.id) }
            else { desk.open(row) }
        } label: {
            VStack(alignment:.leading,spacing:8) {
                HStack {
                    Text(row.title).fontWeight(.semibold).lineLimit(2)
                    Spacer()
                    if row.kind == .projects && !row.archived { Label("进入项目",systemImage:"chevron.right").foregroundColor(ink) }
                }
                if !row.note.isEmpty { Text(row.note).foregroundColor(muted).lineLimit(2) }
                HStack {
                    if section != .tasks { Text(row.state).foregroundColor(ink) }
                    if let project = desk.projectNames[row.project] { Text(project).lineLimit(1) }
                    if let day = row.day {
                        Text(day,style:.date)
                        if row.kind == .calendar { Text(day,style:.time) }
                    }
                    if !row.comments.isEmpty { Label(String(row.comments.count),systemImage:"bubble.left") }
                    if !row.sent.isEmpty { Image(systemName:"paperplane.fill") }
                }.font(.caption).foregroundColor(muted)
                if row.kind == .projects {
                    let tasks = desk.rows.filter { $0.kind == .tasks && !$0.archived && $0.project == row.id }
                    let done = tasks.filter { $0.state == "已完成" }.count
                    if !tasks.isEmpty {
                        ProgressView(value:Double(done),total:Double(tasks.count))
                        Text("已完成 \(done) / \(tasks.count) 项任务").font(.caption)
                    }
                }
                if row.kind == .knowledge {
                    ForEach(desk.rows.filter { row.links.contains($0.id) || $0.links.contains(row.id) }) { link in
                        Label(link.title,systemImage:"link").font(.caption).foregroundColor(ink)
                    }
                }
            }.padding(14).frame(maxWidth:.infinity,alignment:.leading).background(Color.white).cornerRadius(9)
                .overlay(RoundedRectangle(cornerRadius:9).stroke(Color.gray.opacity(0.18))).contentShape(Rectangle())
        }.buttonStyle(.plain)
    }
}

struct KnowledgeMap: View {
    @ObservedObject var desk: Desk
    let rows: [Record]
    @State private var selected = 0
    @State private var exampleDetail: Record?
    static let samples: [Record] = {
        var a = Record(.knowledge,"文献综述")
        var b = Record(.knowledge,"检索策略")
        var c = Record(.knowledge,"筛选记录")
        var d = Record(.knowledge,"阅读笔记")
        a.note = "先确定研究问题，再把检索方法和阅读笔记关联到这条综述。"
        b.note = "按主题词、数据库和时间范围记录检索条件，方便下次复查。"
        c.note = "记录纳入理由和排除标准，关联对应的检索策略。"
        d.note = "按研究问题、方法、主要发现和局限整理一篇文献。"
        d.state = "文献"
        var e = Record(.knowledge,"证据表")
        var f = Record(.knowledge,"关键词")
        var g = Record(.knowledge,"纳入标准")
        var h = Record(.knowledge,"研究问题")
        e.note = "逐篇记录研究设计和主要结论，回链到阅读笔记。"
        f.note = "为核心概念列出同义词，并记录检索范围。"
        g.note = "先明确研究对象、资料类型和时间跨度。"
        h.note = "将综述目标拆成可以检索和核对的问题。"
        e.links = [d.id,a.id]
        f.links = [b.id]
        g.links = [b.id,c.id]
        h.links = [a.id,f.id]
        a.links = [b.id,d.id]
        b.links = [c.id]
        c.links = [d.id]
        return [a,h,f,b,g,c,d,e]
    }()
    var body: some View {
        let example = rows.isEmpty
        let items = example ? Self.samples : rows
        let nodes = items.map { row in
            MovableMap.Node(id:"knowledge/"+row.id,title:row.title,caption:row.state,
                links:row.links.map { "knowledge/"+$0 },color:row.state == "文献" ? .teal : ink)
        }
        if example {
            Text("示例 · 文献综述知识库（仅预览，不写入个人资料）").font(.headline)
        }
        MovableMap(desk:desk,nodes:nodes,profile:false,example:example) { i in
            if example { selected = i; exampleDetail = items[i] } else { desk.open(items[i]) }
        }
        .sheet(item:$exampleDetail) { row in
            VStack(alignment:.leading,spacing:14) {
                Text("知识图谱示例 · " + row.state).foregroundColor(muted)
                Text(row.title).font(.title2.bold())
                Text(row.note).lineSpacing(4).textSelection(.enabled)
                Divider()
                Text("关联节点").font(.headline)
                Text(Self.samples.filter { row.links.contains($0.id) || $0.links.contains(row.id) }
                    .map(\.title).joined(separator:"、"))
                HStack { Spacer(); Button("关闭") { exampleDetail = nil }.keyboardShortcut(.cancelAction) }
            }.padding(24).frame(width:450)
        }
        if example {
            Text(items[selected].title + "  ·  " + items[selected].note).lineSpacing(4)
            Spacer()
        }
    }
}
