import SwiftUI

struct MarkdownBlock: Identifiable {
    enum Kind { case embedded, text, heading, quote, code, list, table, divider }
    let id: Int
    let kind: Kind
    let text: String
    var level = 0
    var rows = [[String]]()

    static func embedded(_ line:String) -> String? {
        guard line.contains("\\n"), line.first == "{" || line.first == "\"",
              let object = try? JSONSerialization.jsonObject(with:Data(line.utf8),options:.fragmentsAllowed) else { return nil }
        let fields = object as? [String:Any]
        guard let text = object as? String ?? fields?["output"] as? String ?? fields?["text"] as? String,
              text.contains("\n") else { return nil }
        return text
    }

    static func parse(_ source: String) -> [MarkdownBlock] {
        let lines = source.replacingOccurrences(of:"\r\n",with:"\n").components(separatedBy:.newlines)
        var result = [MarkdownBlock]()
        var index = 0
        func cells(_ line: String) -> [String] {
            var value = line.trimmingCharacters(in:.whitespaces)
            if value.hasPrefix("|") { value.removeFirst() }
            if value.hasSuffix("|") { value.removeLast() }
            var cells = [String](), buffer = ""
            var code = false, escape = false
            for ch in value {
                if escape {
                    if ch != "|" { buffer.append("\\") }
                    buffer.append(ch)
                    escape = false
                } else if ch == "\\" { escape = true }
                else if ch == "\u{60}" { code.toggle(); buffer.append(ch) }
                else if ch == "|" && !code { cells.append(buffer); buffer = "" }
                else { buffer.append(ch) }
            }
            if escape { buffer.append("\\") }
            cells.append(buffer)
            return cells.map { $0.trimmingCharacters(in:.whitespaces) }
        }
        func add(_ kind: Kind, _ text: String, level: Int = 0, rows: [[String]] = []) {
            result.append(.init(id:result.count,kind:kind,text:text,level:level,rows:rows))
        }
        while index < lines.count {
            let line = lines[index]
            let trimmed = line.trimmingCharacters(in:.whitespaces)
            if trimmed.isEmpty { index += 1; continue }
            if trimmed.hasPrefix("```") || trimmed.hasPrefix("~~~") {
                let fence = String(trimmed.prefix { $0 == trimmed.first })
                let language = String(trimmed.dropFirst(fence.count).trimmingCharacters(in:.whitespaces))
                index += 1
                var code = [String]()
                while index < lines.count && !lines[index].trimmingCharacters(in:.whitespaces).hasPrefix(fence) {
                    code.append(lines[index]); index += 1
                }
                add(.code,code.joined(separator:"\n"),rows:[[language.isEmpty ? "代码" : language]])
            } else if let decoded = embedded(trimmed) {
                add(.embedded,line,rows:[[decoded]])
            } else if index + 1 < lines.count, trimmed.contains("|"),
                      cells(lines[index+1]).count > 1, cells(line).count == cells(lines[index+1]).count,
                      cells(lines[index+1]).allSatisfy({ $0.range(of:#"^:?-{1,}:?$"#,options:.regularExpression) != nil }) {
                var rows = [cells(line)]
                index += 2
                while index < lines.count && lines[index].contains("|") && !lines[index].isEmpty {
                    let row = cells(lines[index])
                    guard row.count > 1 else { break }
                    rows.append(row)
                    index += 1
                }
                add(.table,"",rows:rows)
                continue
            } else if let prefix = trimmed.range(of:#"^#{1,6}\s+"#,options:.regularExpression) {
                add(.heading,String(trimmed[prefix.upperBound...]),level:trimmed.prefix(while:{ $0 == "#" }).count)
            } else if trimmed.hasPrefix(">") {
                var quote = [String]()
                while index < lines.count {
                    let next = lines[index].trimmingCharacters(in:.whitespaces)
                    guard next.hasPrefix(">") else { break }
                    quote.append(String(next.dropFirst()).trimmingCharacters(in:.whitespaces))
                    index += 1
                }
                add(.quote,quote.joined(separator:"\n"))
                continue
            } else if ["---","***","___"].contains(trimmed) {
                add(.divider,"")
            } else if let prefix = trimmed.range(of:#"^([-*+]\s+|[0-9]+[.)]\s+)"#,options:.regularExpression) {
                let marker = String(trimmed[..<prefix.upperBound]).trimmingCharacters(in:.whitespaces)
                var body = String(trimmed[prefix.upperBound...])
                var label = marker.first?.isNumber == true ? marker : "•"
                if body.hasPrefix("[ ] ") { label = "☐"; body = String(body.dropFirst(4)) }
                if body.lowercased().hasPrefix("[x] ") { label = "☑"; body = String(body.dropFirst(4)) }
                add(.list,body,level:line.prefix(while:{ $0 == " " }).count,rows:[[label]])
            } else if index+1 < lines.count,
                      lines[index+1].range(of:#"^(={3,}|-{3,})$"#,options:.regularExpression) != nil {
                add(.heading,trimmed,level:lines[index+1].hasPrefix("=") ? 1 : 2)
                index += 1
            } else { add(.text,line) }
            index += 1
        }
        return result
    }
}

struct MarkdownReply: View {
    let source: String

    var depth = 0

    static func formatted(_ text: String) -> AttributedString {
        var value = (try? AttributedString(markdown:text,options:.init(interpretedSyntax:.inlineOnlyPreservingWhitespace))) ?? AttributedString(text)
        // CommonMark may leave emphasis next to CJK punctuation unparsed.
        // Only repair remaining pairs in plain runs, preserving literal examples.
        if text.contains("**") && !text.contains("\\*") {
            var result = AttributedString()
            for run in value.runs {
                let part = value[run.range]
                if run.inlinePresentationIntent != nil || run.link != nil {
                    result.append(AttributedString(part))
                    continue
                }
                var rest = String(part.characters)
                while let pair = rest.range(of:#"(?<!\*)\*\*[^*\n]+\*\*(?!\*)"#,options:.regularExpression) {
                    result.append(AttributedString(String(rest[..<pair.lowerBound])))
                    let body = String(rest[pair].dropFirst(2).dropLast(2))
                    var strong = AttributedString(body)
                    strong.inlinePresentationIntent = .stronglyEmphasized
                    result.append(strong)
                    rest = String(rest[pair.upperBound...])
                }
                result.append(AttributedString(rest))
            }
            value = result
        }
        for run in value.runs where run.inlinePresentationIntent?.contains(.code) == true {
            value[run.range].font = .system(.callout,design:.monospaced)
            value[run.range].backgroundColor = ink.opacity(0.09)
            value[run.range].foregroundColor = ink
        }
        return value
    }

    func inline(_ text: String) -> Text {
        Text(Self.formatted(text))
    }

    var body: some View {
        VStack(alignment:.leading,spacing:9) {
            ForEach(MarkdownBlock.parse(source)) { block in
                switch block.kind {
                case .embedded:
                    if depth == 0 {
                        DisclosureGroup("展开 JSON 中的多行正文") {
                            AnyView(MarkdownReply(source:block.rows[0][0],depth:1)).padding(.vertical,8)
                        }
                        DisclosureGroup("查看 JSON 原文") {
                            Text(verbatim:block.text).font(.system(.caption,design:.monospaced))
                        }.foregroundColor(muted)
                    } else { Text(verbatim:block.text) }
                case .heading:
                    inline(block.text).font(block.level == 1 ? .title2.bold() : block.level == 2 ? .title3.bold() : .headline)
                        .padding(.top,block.id == 0 ? 0 : 9)
                case .quote:
                    HStack(alignment:.top,spacing:10) {
                        Rectangle().fill(ink.opacity(0.4)).frame(width:3)
                        if depth < 2 {
                            AnyView(MarkdownReply(source:block.text,depth:depth+1)).foregroundColor(muted)
                        } else { inline(block.text).foregroundColor(muted) }
                    }.fixedSize(horizontal:false,vertical:true).padding(10).frame(maxWidth:.infinity,alignment:.leading).background(paper).cornerRadius(7)
                case .list:
                    HStack(alignment:.top,spacing:9) {
                        let marker = block.rows.first?.first ?? "•"
                        if marker == "☑" || marker == "☐" {
                            Image(systemName:marker == "☑" ? "checkmark.square.fill" : "square")
                                .foregroundColor(marker == "☑" ? .teal : muted)
                        } else { Text(marker).fontWeight(.medium).foregroundColor(ink) }
                        inline(block.text)
                    }.padding(.leading,CGFloat(min(block.level,12))*8)
                case .code:
                    VStack(alignment:.leading,spacing:8) {
                        HStack {
                            Text(block.rows.first?.first ?? "代码").font(.caption.bold()).foregroundColor(.white.opacity(0.8))
                            Spacer()
                            Button("复制代码") {
                                NSPasteboard.general.clearContents()
                                NSPasteboard.general.setString(block.text,forType:.string)
                            }.buttonStyle(.plain).font(.caption)
                        }
                        ScrollView(.horizontal) {
                            Text(verbatim:block.text).foregroundColor(.white).lineSpacing(4).font(.system(.callout,design:.monospaced)).fixedSize(horizontal:true,vertical:false)
                        }
                    }.padding(12).foregroundColor(.white).background(Color(red:0.13,green:0.16,blue:0.24)).cornerRadius(9)
                case .table:
                    ScrollView(.horizontal) {
                        Grid(alignment:.leading,horizontalSpacing:0,verticalSpacing:0) {
                            ForEach(block.rows.indices,id:\.self) { row in
                                GridRow {
                                    ForEach(0..<(block.rows.map(\.count).max() ?? 0),id:\.self) { col in
                                        inline(col < block.rows[row].count ? block.rows[row][col] : "")
                                            .fontWeight(row == 0 ? .semibold : .regular)
                                            .frame(minWidth:92,idealWidth:144,maxWidth:235,alignment:.leading)
                                            .fixedSize(horizontal:false,vertical:true).padding(9)
                                            .foregroundColor(row == 0 ? ink : Color.primary)
                                    }
                                }
                                .background(row == 0 ? ink.opacity(0.1) : row.isMultiple(of:2) ? paper : Color.white)
                                if row < block.rows.count-1 { Divider().gridCellUnsizedAxes(.horizontal) }
                            }
                        }.overlay(RoundedRectangle(cornerRadius:8).stroke(muted.opacity(0.24))).clipShape(RoundedRectangle(cornerRadius:8))
                    }
                case .divider: Divider()
                case .text: inline(block.text).lineSpacing(4)
                }
            }
        }.frame(maxWidth:.infinity,alignment:.leading).lineSpacing(3).textSelection(.enabled)
        .environment(\.openURL,OpenURLAction { url in
            ["https","http"].contains(url.scheme?.lowercased() ?? "") ? .systemAction : .discarded
        })
    }
}

struct ModelPanel: View {
    @ObservedObject var chat: LocalChat
    @Environment(\.dismiss) var dismiss
    @State private var choice = ""

    var body: some View {
        VStack(alignment:.leading,spacing:18) {
            HStack {
                Label("模型与上下文",systemImage:"cpu").font(.title2.bold())
                Spacer()
                Button("完成") { dismiss() }.buttonStyle(SecondaryAction())
            }
            ScrollView {
                if let item = chat.current {
                    Text(item.engine.rawValue + " · 当前会话").foregroundColor(muted)
                    GroupBox("选择模型") {
                        VStack(alignment:.leading,spacing:10) {
                            Picker("模型列表",selection:$choice) {
                                Text("工具默认").tag("")
                                ForEach(Array(Set(chat.models(item.engine) + (choice.isEmpty ? [] : [choice]))).sorted(),id:\.self) {
                                    Text($0).tag($0)
                                }
                            }
                            TextField(item.engine == .opencode ? "供应商/模型 ID" : "模型 ID",text:$choice)
                            LabeledContent("当前生效",value:item.model ?? "工具默认")
                            if item.engine == .codex, !chat.catalog.isEmpty {
                                Text("含本机 Codex 缓存的 \(chat.catalog.count) 个模型，实际权限以调用结果为准。").font(.caption).foregroundColor(muted)
                            }
                            Text("由当前 CLI 账号验证可用性，保存后下一轮生效。").font(.caption).foregroundColor(muted)
                            HStack {
                                Text(chat.message).font(.caption).foregroundColor(muted)
                                Spacer()
                                Button("应用模型") { chat.configure(title:item.alias ?? "",model:choice) }
                                    .disabled(chat.running).buttonStyle(.borderedProminent)
                            }
                        }.padding(8)
                    }
                    GroupBox("额度与用量") {
                        VStack(alignment:.leading,spacing:10) {
                            let reports = item.turns.compactMap(\.usage)
                            if !reports.isEmpty {
                                LabeledContent("会话累计 · 已回报 \(reports.count) 轮",value:"输入 \(reports.reduce(0) { $0 + $1.input }) · 输出 \(reports.reduce(0) { $0 + $1.output }) tokens")
                            }
                            LabeledContent("账户剩余额度",value:"服务商未回报")
                            Text("本客户端未接入余额查询，请在模型服务商账户查看。").font(.caption).foregroundColor(muted)
                            if let usage = item.turns.last?.usage {
                                LabeledContent("最近一轮输入",value:"\(usage.input) tokens")
                                LabeledContent("最近一轮输出",value:"\(usage.output) tokens")
                                if let cached = usage.cached {
                                    LabeledContent("缓存读取",value:"\(cached) tokens")
                                }
                                Text("来源为 CLI 本轮回报，不能据此推算余额。").font(.caption).foregroundColor(muted)
                            } else { LabeledContent("最近一轮用量",value:"工具未回报") }
                        }.padding(8)
                    }
                    GroupBox("上下文") {
                        VStack(alignment:.leading,spacing:10) {
                            LabeledContent("本机会话",value:"\(item.turns.count) 轮 · \(item.turns.reduce(0) { $0 + $1.question.count + $1.answer.count }) 字")
                            LabeledContent("本轮输入",value:"\(chat.draft.count) 字 · \(chat.references.count) 个附件")
                            LabeledContent("附件正文",value:"\(chat.contents.joined().utf8.count) / 65,536 字节")
                            ProgressView(value:Double(chat.contents.joined().utf8.count),total:65536).tint(ink)
                                .accessibilityLabel("附件容量")
                            if item.engine == .codex, let model = item.model, let limit = chat.catalog[model], limit > 0 {
                                LabeledContent("模型标称窗口 · 本机缓存",value:"\(limit) tokens")
                            } else if let last = item.turns.last?.usage, let limit = last.contextWindow {
                                LabeledContent("上轮窗口 · " + (last.actualModel ?? "CLI"),value:"\(limit) tokens")
                            } else { LabeledContent("模型上下文上限",value:"工具未回报") }
                            Text("字数不等于 token；CLI 还会管理历史与工具上下文，压缩情况尚未回报。").font(.caption).foregroundColor(muted)
                        }.padding(8)
                    }
                }
            }
        }.padding(24).frame(width:505,height:490)
        .onAppear { choice = chat.current?.model ?? "" }
    }
}

struct MovableMap: View {
    struct Node: Identifiable {
        let id, title, caption: String
        let links: [String]
        let color: Color
    }
    @ObservedObject var desk: Desk
    let nodes: [Node]
    let profile: Bool
    let example: Bool
    let select: (Int) -> Void
    @State private var local = [String:CGPoint]()
    @State private var moving: String?
    @State private var initial = CGPoint.zero
    @State private var translation = CGSize.zero

    @State private var overview = false
    @State private var hover: String?
    @State private var zoom: CGFloat = 1
    @State private var pan = CGSize.zero
    @GestureState private var shift = CGSize.zero

    // Distribute terms over concentric orbits. Dense graphs can be zoomed and panned.
    static func anchor(_ index: Int, count: Int, profile: Bool) -> CGPoint {
        if count == 1 { return CGPoint(x:profile ? 0.22 : 0.5,y:0.5) }
        var rings = 1
        while 4*rings*(rings+1) < count { rings += 1 }
        var ring = 1
        while ring < rings && index >= (count*ring*(ring+1))/(rings*(rings+1)) { ring += 1 }
        let start = count*(ring-1)*ring/(rings*(rings+1))
        let end = count*ring*(ring+1)/(rings*(rings+1))
        let step = 2*Double.pi/Double(max(1,end-start))
        let angle = Double.pi + step*(Double(index-start) + (ring.isMultiple(of:2) ? 0.48 : 0)) + (count > 2 ? 0.23 : 0)
        let radius = Double(ring)/Double(rings) * (count < 5 ? 1 : 0.92 + 0.08*cos(Double(index)*2.4))
        return CGPoint(x:0.5+0.39*radius*cos(angle),y:0.47+0.34*radius*sin(angle))
    }

    func point(_ i:Int, _ size:CGSize) -> CGPoint {
        let id = nodes[i].id
        let saved = example ? local[id] : desk.personal.positions?[id]
        let p = saved ?? Self.anchor(i,count:nodes.count,profile:profile)
        let delta = moving == id ? translation : .zero
        return CGPoint(x:((p.x-0.5)*zoom+0.5)*size.width + pan.width + shift.width + delta.width,
                       y:((p.y-0.5)*zoom+0.5)*size.height + pan.height + shift.height + delta.height)
    }

    func drag(_ id:String,origin:CGPoint,size:CGSize) -> some Gesture {
        DragGesture(minimumDistance:4,coordinateSpace:.named("map")).onChanged { value in
            if moving == nil { initial = origin }
            moving = id
            translation = value.translation
        }.onEnded { value in
            let x = ((initial.x + value.translation.width-pan.width)/max(1,size.width)-0.5)/zoom+0.5
            let y = ((initial.y + value.translation.height-pan.height)/max(1,size.height)-0.5)/zoom+0.5
            let saved = CGPoint(x:min(0.94,max(0.06,x)),y:min(0.88,max(0.09,y)))
            if example { local[id] = saved }
            else {
                desk.updatePersonal { data in
                    if data.positions == nil { data.positions = [:] }
                    data.positions?[id] = saved
                }
            }
            moving = nil
            translation = .zero
        }
    }

    private var controls: some View {
        HStack(spacing:12) {
            Text("\(nodes.count) 个节点").fontWeight(.semibold)
            Text(profile ? "连线表示同一会话中常一起出现的词条" : "连线表示词条关联").lineLimit(1)
            Spacer()
            Button { zoom = max(1,zoom-0.5); if zoom == 1 { pan = .zero } } label: { Image(systemName:"minus.magnifyingglass") }
                .disabled(zoom == 1)
            Button("\(Int(zoom*100))%") { zoom = 1; pan = .zero }.help("回到中心")
            Button { zoom = min(4,zoom+0.5) } label: { Image(systemName:"plus.magnifyingglass") }
                .disabled(zoom == 4)
            Button("重置布局") {
                zoom = 1
                pan = .zero
                if example { local = [:] }
                else { desk.updatePersonal { data in
                    for node in nodes { data.positions?[node.id] = nil }
                } }
            }
        }.buttonStyle(.plain).foregroundColor(muted).font(.caption)
    }

    func bubble(_ node:Node,degree:Int,active:Bool) -> some View {
        let diameter = min(31,13+CGFloat(degree)*2.5)
        return Circle().fill(node.color.gradient)
            .frame(width:diameter,height:diameter)
            .overlay(Circle().stroke(Color.white,lineWidth:1.5))
            .shadow(color:node.color.opacity(0.26),radius:active ? 9 : 3)
            .scaleEffect(active ? 1.3 : 1)
            .frame(width:36,height:36).contentShape(Circle())
    }

    func title(_ node:Node, active:Bool) -> some View {
        Text(node.title).font(.system(size:active ? 13 : 11,weight:active ? .bold : .medium))
            .lineLimit(1).truncationMode(.middle).foregroundColor(active ? node.color : .primary)
            .frame(maxWidth:active ? 188 : 102).fixedSize(horizontal:false,vertical:true)
            .padding(.horizontal,3).background(Color.white.opacity(0.84)).cornerRadius(4)
            .frame(width:active ? 196 : 110,height:21).contentShape(Rectangle())
    }

    func scene(_ size:CGSize) -> some View {
        let ids = Set(nodes.map(\.id))
        var neighbors = [String:Set<String>]()
        for node in nodes {
            for link in node.links where ids.contains(link) && link != node.id {
                neighbors[node.id,default:[]].insert(link)
                neighbors[link,default:[]].insert(node.id)
            }
        }
        let focus = moving ?? hover
        let points = nodes.indices.map { point($0,size) }
        var labeled = Set<Int>()
        var labels = [CGRect]()
        for i in points.indices {
            let p = points[i]
            if p.x < 0 || p.x > size.width || p.y < 0 || p.y > size.height { continue }
            let frame = CGRect(x:p.x-52,y:p.y+10,width:104,height:18)
            if !labels.contains(where:{ $0.intersects(frame) }) &&
                !points.indices.contains(where:{ $0 != i && frame.insetBy(dx:-5,dy:-8).contains(points[$0]) }) {
                labels.append(frame)
                labeled.insert(i)
            }
        }
        let lookup = Dictionary(uniqueKeysWithValues:zip(nodes.map(\.id),points))
        let center = CGPoint(x:size.width/2+pan.width+shift.width,y:size.height/2+pan.height+shift.height)
        return ZStack {
            Color.white.contentShape(Rectangle()).gesture(DragGesture().updating($shift) { value,state,_ in
                if zoom > 1 { state = value.translation }
            }.onEnded { value in
                let w = size.width*(zoom-1)/2, h = size.height*(zoom-1)/2
                pan.width = min(w,max(-w,pan.width+value.translation.width))
                pan.height = min(h,max(-h,pan.height+value.translation.height))
            })
            Canvas { context,_ in
                func edge(_ a:CGPoint,_ b:CGPoint,_ highlight:Bool) {
                    var line = Path()
                    line.move(to:a); line.addLine(to:b)
                    context.stroke(line,with:.color(highlight ? ink.opacity(0.72) : muted.opacity(focus == nil ? 0.24 : 0.08)),
                                   lineWidth:highlight ? 1.6 : 0.9)
                }
                for (i,node) in nodes.enumerated() {
                    if profile && neighbors[node.id] == nil { edge(center,points[i],node.id == focus) }
                    for link in node.links {
                        if let end = lookup[link] { edge(points[i],end,node.id == focus || link == focus) }
                    }
                }
            }.allowsHitTesting(false)
            if profile {
                Text("我").font(.headline).foregroundColor(.white).frame(width:36,height:36)
                    .background(ink.gradient).clipShape(Circle()).contentShape(Circle())
                    .onTapGesture { overview = true }.help("查看画像概括").position(center).zIndex(3)
            }
            ForEach(nodes.indices,id:\.self) { i in
                let node = nodes[i]
                let active = node.id == focus
                let adjacent = neighbors[node.id]?.contains(focus ?? "") == true
                let degree = neighbors[node.id]?.count ?? 0
                if labeled.contains(i) || active {
                    title(node,active:active)
                        .opacity(focus == nil || active || adjacent ? 1 : 0.4)
                        .onTapGesture { select(i) }
                        .position(x:points[i].x,y:points[i].y+11+min(31,13+CGFloat(degree)*2.5)/2)
                        .zIndex(active ? 2 : 1)
                }
                bubble(node,degree:degree,active:active)
                    .opacity(focus == nil || active || adjacent ? 1 : 0.32)
                    .onHover { on in
                        if on { hover = node.id } else if hover == node.id { hover = nil }
                    }
                    .gesture(drag(node.id,origin:points[i],size:size).exclusively(before:TapGesture().onEnded { select(i) }))
                    .position(points[i]).zIndex(active ? 6 : (adjacent ? 5 : 4))
                    .help(node.title + " · " + node.caption)
            }
        }.coordinateSpace(name:"map").clipped()
        .sheet(isPresented:$overview) {
            VStack(alignment:.leading,spacing:16) {
                Text("画像概括").font(.title2.bold())
                ScrollView { Text(desk.personal.summary).lineSpacing(5).textSelection(.enabled) }
                    .frame(maxHeight:180)
                HStack { Spacer(); Button("关闭") { overview = false }.keyboardShortcut(.cancelAction) }
            }.padding(24).frame(width:470)
        }
    }

    var body: some View {
        VStack(spacing:4) {
            controls
            GeometryReader { geo in scene(geo.size) }
                .frame(height:profile ? (nodes.count > 8 ? 334 : 244) : 181)
            Text(nodes.first(where:{ $0.id == hover }).map { $0.title+" · "+$0.caption } ?? "点击小球或名称查看详情，拖动小球调整位置")
                .font(.caption).foregroundColor(muted).lineLimit(1)
        }.padding(10).background(Color.white).overlay(RoundedRectangle(cornerRadius:12).stroke(muted.opacity(0.17)))
    }
}

struct ProfileGraph: View {
    @ObservedObject var desk: Desk
    let traits: [Trait]
    @State private var detail: MovableMap.Node?

    static func graph(_ traits:[Trait]) -> [MovableMap.Node] {
        let groups = Dictionary(grouping:traits,by:\.topicKey)
        let keys = groups.keys.sorted { a,b in
            groups[a]!.count == groups[b]!.count ? a < b : groups[a]!.count > groups[b]!.count
        }
        var counts = [String:[String:Int]]()
        let sources = Dictionary(grouping:traits.filter { $0.source != nil },by:\.source)
        for list in sources.values {
            let topics = Set(list.map(\.topicKey))
            for a in topics {
                for b in topics where b != a { counts[a,default:[:]][b,default:0] += 1 }
            }
        }
        var links = [String:Set<String>]()
        for key in keys {
            let ranked = (counts[key] ?? [:]).sorted { a,b in a.value == b.value ? a.key < b.key : a.value > b.value }
            for (other,_) in ranked.prefix(2) {
                links[min(key,other),default:[]].insert(max(key,other))
            }
        }
        return keys.map { key in
            let group = groups[key]!
            let first = group[0]
            let color:Color
            switch first.field {
            case "参与项目": color = .purple
            case "任务类型": color = .teal
            case "待办线索": color = .orange
            default: color = first.confirmed ? .pink : ink
            }
            return .init(id:"profile/"+key,title:first.value,caption:first.field+" · \(group.count) 条",
                         links:(links[key] ?? []).sorted().map { "profile/"+$0 },color:color)
        }
    }

    var body: some View {
        let nodes = Self.graph(traits)
        if !nodes.isEmpty {
            MovableMap(desk:desk,nodes:nodes,profile:true,example:false) { i in
                detail = nodes[i]
            }
            .sheet(item:$detail) { node in
                TopicDetail(desk:desk,node:node,traits:traits.filter { "profile/"+$0.topicKey == node.id })
            }
        }
    }
}

struct TopicDetail: View {
    @ObservedObject var desk: Desk
    let node: MovableMap.Node
    let traits: [Trait]
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        VStack(alignment:.leading,spacing:14) {
            HStack {
                Circle().fill(node.color).frame(width:12,height:12)
                Text(node.caption).foregroundColor(muted)
                Spacer()
                Button("关闭") { dismiss() }.keyboardShortcut(.cancelAction)
            }
            ScrollView {
                LazyVStack(alignment:.leading,spacing:12) {
                    Text(node.title).font(.title2.bold()).textSelection(.enabled)
                    Text("来源与依据").font(.headline)
                    ForEach(traits) { trait in
                        VStack(alignment:.leading,spacing:8) {
                            Text(trait.evidence).lineSpacing(3).textSelection(.enabled)
                            Text(trait.date.formatted()).font(.caption).foregroundColor(muted)
                            if let source = trait.source {
                                if let chat = desk.chat.chats.first(where:{ $0.id == source }) {
                                    Button {
                                        dismiss()
                                        desk.chat.selected = source
                                        desk.switchTo(.chat)
                                    } label: {
                                        Label("打开会话 · " + chat.title,systemImage:"arrow.up.right.square").lineLimit(2)
                                    }.disabled(desk.chat.running)
                                } else { Text("来源会话在当前资料库中不可用").foregroundColor(muted) }
                            }
                        }.padding(14).frame(maxWidth:.infinity,alignment:.leading).background(paper).cornerRadius(10)
                    }
                }.frame(maxWidth:.infinity,alignment:.leading)
            }
        }.padding(22).frame(width:510,height:390)
    }
}
