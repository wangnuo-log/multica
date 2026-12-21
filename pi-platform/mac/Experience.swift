import SwiftUI

struct MarkdownBlock: Identifiable {
    enum Kind { case text, heading, quote, code, list, table, divider }
    let id: Int
    let kind: Kind
    let text: String
    var level = 0
    var rows = [[String]]()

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
            } else if index + 1 < lines.count, trimmed.contains("|"),
                      cells(lines[index+1]).count > 1, cells(line).count == cells(lines[index+1]).count,
                      cells(lines[index+1]).allSatisfy({ $0.range(of:#"^:?-{1,}:?$"#,options:.regularExpression) != nil }) {
                var rows = [cells(line)]
                index += 2
                while index < lines.count && lines[index].contains("|") && !lines[index].isEmpty {
                    rows.append(cells(lines[index])); index += 1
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

    func inline(_ text: String) -> Text {
        var value = (try? AttributedString(markdown:text,options:.init(interpretedSyntax:.inlineOnlyPreservingWhitespace))) ?? AttributedString(text)
        for run in value.runs where run.inlinePresentationIntent?.contains(.code) == true {
            value[run.range].font = .system(.callout,design:.monospaced)
            value[run.range].backgroundColor = ink.opacity(0.09)
            value[run.range].foregroundColor = ink
        }
        return Text(value)
    }

    var body: some View {
        VStack(alignment:.leading,spacing:9) {
            ForEach(MarkdownBlock.parse(source)) { block in
                switch block.kind {
                case .heading:
                    inline(block.text).font(block.level == 1 ? .title2.bold() : block.level == 2 ? .title3.bold() : .headline)
                        .padding(.top,block.id == 0 ? 0 : 9)
                case .quote:
                    HStack(alignment:.top,spacing:10) {
                        Rectangle().fill(ink.opacity(0.4)).frame(width:3)
                        inline(block.text).foregroundColor(muted)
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

    func location(_ i: Int, _ size: CGSize) -> CGPoint {
        let key = nodes[i].id
        let count = (nodes.count + (i.isMultiple(of:2) ? 1 : 0))/2
        let x = nodes.count == 1 && !profile ? 0.5 : (i.isMultiple(of:2) ? 0.22 : 0.78)
        let y = (CGFloat(i/2)+0.5)/CGFloat(count)
        let point = (example ? local[key] : desk.personal.positions?[key]) ?? CGPoint(x:x,y:y)
        let delta = moving == key ? translation : .zero
        return CGPoint(x:max(76,min(size.width-76,point.x*size.width+delta.width)),
                       y:max(27,min(size.height-27,point.y*size.height+delta.height)))
    }

    func drag(_ id: String, origin: CGPoint, size: CGSize) -> some Gesture {
        DragGesture(minimumDistance:4,coordinateSpace:.named("map")).onChanged { value in
            if moving == nil { initial = origin }
            moving = id
            translation = value.translation
        }.onEnded { value in
            let point = CGPoint(x:min(1,max(0,(initial.x+value.translation.width)/size.width)),y:min(1,max(0,(initial.y+value.translation.height)/size.height)))
            if example { local[id] = point }
            else {
                desk.updatePersonal { data in
                    if data.positions == nil { data.positions = [:] }
                    data.positions?[id] = point
                }
            }
            moving = nil
            translation = .zero
        }
    }

    var body: some View {
        VStack(spacing:4) {
            HStack {
                Text("拖动词条调整位置，点按查看详情").font(.caption).foregroundColor(muted)
                Spacer()
                Button("重置布局") {
                    if example { local = [:] }
                    else { desk.updatePersonal { data in
                        for node in nodes { data.positions?[node.id] = nil }
                    } }
                }.buttonStyle(.plain).foregroundColor(ink).font(.caption)
            }
            GeometryReader { geo in
                let size = geo.size
                let center = CGPoint(x:size.width/2,y:size.height/2)
                ZStack {
                    Path { path in
                        for (i,node) in nodes.enumerated() {
                            let start = location(i,size)
                            if profile { path.move(to:center); path.addLine(to:start) }
                            for id in node.links {
                                if let j = nodes.firstIndex(where:{ $0.id == id }) {
                                    path.move(to:start); path.addLine(to:location(j,size))
                                }
                            }
                        }
                    }.stroke(ink.opacity(0.27),style:StrokeStyle(lineWidth:1.6,dash:[4,3]))
                    if profile {
                        Text("我").font(.title3.bold()).foregroundColor(.white).frame(width:50,height:50)
                            .background(ink).clipShape(Circle()).position(center)
                    }
                    ForEach(nodes.indices,id:\.self) { i in
                        let node = nodes[i]
                        let point = location(i,size)
                        VStack(spacing:3) {
                            Text(node.title).font(.headline).lineLimit(1)
                            Text(node.caption).font(.caption).foregroundColor(muted).lineLimit(1)
                        }.foregroundColor(node.color).frame(width:146,height:48).background(Color.white)
                            .cornerRadius(10).overlay(RoundedRectangle(cornerRadius:10).stroke(node.color.opacity(0.35)))
                            .contentShape(Rectangle()).onTapGesture { select(i) }
                            .gesture(drag(node.id,origin:point,size:size)).position(point)
                            .zIndex(moving == node.id ? 1 : 0).help(node.title)
                    }
                }.coordinateSpace(name:"map")
            }.frame(height:CGFloat(max(3,(nodes.count+1)/2))*59)
        }.padding(12).background(paper).cornerRadius(12)
    }
}

struct ProfileGraph: View {
    @ObservedObject var desk: Desk
    let traits: [Trait]
    @Binding var selection: UUID?
    @State private var page = 0

    var body: some View {
        let groups = Dictionary(grouping:traits,by:\.topicKey)
        let keys = groups.keys.sorted { a,b in
            groups[a]!.count == groups[b]!.count ? a < b : groups[a]!.count > groups[b]!.count
        }
        let last = max(0,(keys.count-1)/6)
        let visible = Array(keys.dropFirst(min(page,last)*6).prefix(6))
        let nodes = visible.map { key -> MovableMap.Node in
            let group = groups[key]!
            let first = group[0]
            return .init(id:"profile/" + key,title:first.value,caption:first.field + " · \(group.count) 条",
                         links:[],color:first.confirmed ? .teal : ink)
        }
        if !nodes.isEmpty {
            if last > 0 {
                HStack {
                    Text("词条图谱").font(.headline)
                    Spacer()
                    Button("上一页") { page = min(page,last)-1 }.disabled(page == 0)
                    Text("\(min(page,last)+1) / \(last+1)")
                    Button("下一页") { page += 1 }.disabled(page >= last)
                }
            }
            MovableMap(desk:desk,nodes:nodes,profile:true,example:false) { index in
                selection = groups[visible[index]]?.first?.id
            }
        }
    }
}
