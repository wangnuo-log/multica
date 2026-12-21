import SwiftUI

struct MarkdownBlock: Identifiable {
    enum Kind { case text, heading, quote, code, list, table, divider }
    let id: Int
    let kind: Kind
    let text: String
    var level = 0
    var rows = [[String]]()

    static func parse(_ source: String) -> [MarkdownBlock] {
        let lines = source.components(separatedBy:.newlines)
        var result = [MarkdownBlock]()
        var index = 0
        func cells(_ line: String) -> [String] {
            var value = line.trimmingCharacters(in:.whitespaces)
            if value.hasPrefix("|") { value.removeFirst() }
            if value.hasSuffix("|") { value.removeLast() }
            return value.components(separatedBy:"|").map { $0.trimmingCharacters(in:.whitespaces) }
        }
        func add(_ kind: Kind, _ text: String, level: Int = 0, rows: [[String]] = []) {
            result.append(.init(id:result.count,kind:kind,text:text,level:level,rows:rows))
        }
        while index < lines.count {
            let line = lines[index]
            let trimmed = line.trimmingCharacters(in:.whitespaces)
            if trimmed.isEmpty { index += 1; continue }
            if trimmed.hasPrefix("```") || trimmed.hasPrefix("~~~") {
                let fence = String(trimmed.prefix(3))
                let language = String(trimmed.dropFirst(3))
                index += 1
                var code = [String]()
                while index < lines.count && !lines[index].trimmingCharacters(in:.whitespaces).hasPrefix(fence) {
                    code.append(lines[index]); index += 1
                }
                add(.code,code.joined(separator:"\n"),rows:[[language]])
            } else if index + 1 < lines.count, trimmed.contains("|"),
                      cells(lines[index+1]).count > 1,
                      cells(lines[index+1]).allSatisfy({ $0.range(of:#"^:?-{3,}:?$"#,options:.regularExpression) != nil }) {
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
                add(.quote,String(trimmed.dropFirst()).trimmingCharacters(in:.whitespaces))
            } else if ["---","***","___"].contains(trimmed) {
                add(.divider,"")
            } else if let prefix = trimmed.range(of:#"^([-*+]\s+|[0-9]+[.)]\s+)"#,options:.regularExpression) {
                let marker = String(trimmed[..<prefix.upperBound]).trimmingCharacters(in:.whitespaces)
                var body = String(trimmed[prefix.upperBound...])
                var label = marker.first?.isNumber == true ? marker : "•"
                if body.hasPrefix("[ ] ") { label = "☐"; body = String(body.dropFirst(4)) }
                if body.lowercased().hasPrefix("[x] ") { label = "☑"; body = String(body.dropFirst(4)) }
                add(.list,body,level:line.prefix(while:{ $0 == " " }).count,rows:[[label]])
            } else { add(.text,line) }
            index += 1
        }
        return result
    }
}

struct MarkdownReply: View {
    let source: String

    func inline(_ text: String) -> Text {
        Text((try? AttributedString(markdown:text,options:.init(interpretedSyntax:.inlineOnlyPreservingWhitespace))) ?? AttributedString(text))
    }

    var body: some View {
        VStack(alignment:.leading,spacing:9) {
            ForEach(MarkdownBlock.parse(source)) { block in
                switch block.kind {
                case .heading:
                    inline(block.text).font(block.level == 1 ? .title2.bold() : block.level == 2 ? .title3.bold() : .headline)
                        .padding(.top,6)
                case .quote:
                    HStack(alignment:.top,spacing:10) {
                        Rectangle().fill(ink.opacity(0.4)).frame(width:3)
                        inline(block.text).foregroundColor(muted)
                    }.fixedSize(horizontal:false,vertical:true).padding(.vertical,4)
                case .list:
                    HStack(alignment:.top,spacing:9) {
                        Text(block.rows.first?.first ?? "•").foregroundColor(ink)
                        inline(block.text)
                    }.padding(.leading,CGFloat(min(block.level,12))*3)
                case .code:
                    VStack(alignment:.leading,spacing:8) {
                        HStack {
                            Text(block.rows.first?.first ?? "代码").font(.caption).foregroundColor(muted)
                            Spacer()
                            Button("复制代码") {
                                NSPasteboard.general.clearContents()
                                NSPasteboard.general.setString(block.text,forType:.string)
                            }.buttonStyle(.plain).font(.caption)
                        }
                        ScrollView(.horizontal) {
                            Text(block.text).font(.system(.callout,design:.monospaced)).fixedSize(horizontal:true,vertical:false)
                        }
                    }.padding(12).background(paper).cornerRadius(8)
                case .table:
                    ScrollView(.horizontal) {
                        Grid(alignment:.leading,horizontalSpacing:20,verticalSpacing:9) {
                            ForEach(block.rows.indices,id:\.self) { row in
                                GridRow {
                                    ForEach(0..<(block.rows.map(\.count).max() ?? 0),id:\.self) { col in
                                        inline(col < block.rows[row].count ? block.rows[row][col] : "")
                                            .fontWeight(row == 0 ? .semibold : .regular)
                                            .frame(minWidth:90,maxWidth:260,alignment:.leading)
                                    }
                                }
                                if row == 0 { Divider() }
                            }
                        }.padding(12)
                    }.background(paper).cornerRadius(8)
                case .divider: Divider()
                case .text: inline(block.text).lineSpacing(4)
                }
            }
        }.frame(maxWidth:.infinity,alignment:.leading).textSelection(.enabled)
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

struct ProfileGraph: View {
    let traits: [Trait]
    @Binding var selection: UUID?
    private var fields: [String] { Array(Set(traits.map(\.field))).sorted() }

    func point(_ i: Int,center: CGPoint,radius: CGFloat) -> CGPoint {
        let count = (fields.count + (i.isMultiple(of:2) ? 1 : 0)) / 2
        let y = center.y + (CGFloat(i/2) - CGFloat(count-1)/2) * 68
        return CGPoint(x:center.x + (i.isMultiple(of:2) ? -radius : radius),y:y)
    }

    var body: some View {
        VStack(alignment:.leading,spacing:12) {
            Text("我的知识与偏好").font(.headline)
            GeometryReader { geo in
                let height = geo.size.height
                let center = CGPoint(x:geo.size.width/2,y:height/2)
                let radius = min(geo.size.width*0.31,214)
                ZStack {
                    Path { path in
                        for i in fields.indices {

                            path.move(to:center)
                            path.addLine(to:point(i,center:center,radius:radius))
                        }
                    }.stroke(ink.opacity(0.22),style:StrokeStyle(lineWidth:1.5,dash:[5,4]))
                    VStack(spacing:6) {
                        Image(systemName:"person.crop.circle").font(.title)
                        Text("我").font(.headline)
                    }.foregroundColor(ink).frame(width:72,height:72).background(Color.white).clipShape(Circle())
                        .overlay(Circle().stroke(ink.opacity(0.25))).position(center)
                    ForEach(Array(fields.enumerated()),id:\.offset) { i, field in
                        let group = traits.filter { $0.field == field }

                        Button {
                            selection = group.first?.id
                        } label: {
                            VStack(spacing:5) {
                                Text(field).font(.callout.bold())
                                Text("\(group.count) 条 · \(group.filter(\.confirmed).count) 已确认").font(.caption)
                            }.foregroundColor(ink).padding(10).frame(width:132)
                                .background(selection.map { id in group.contains { $0.id == id } } == true ? ink.opacity(0.16) : Color.white)
                                .cornerRadius(12).overlay(RoundedRectangle(cornerRadius:12).stroke(ink.opacity(0.25)))
                        }.buttonStyle(.plain)
                        .position(point(i,center:center,radius:radius))
                    }
                }
            }.frame(height:CGFloat(max(3,(fields.count+1)/2))*68)
            Text("点击维度查看依据与修订。连线表示画像归属，不代表推断出的科研关系。")
                .font(.caption).foregroundColor(muted)
        }.padding(16).background(paper).cornerRadius(14)
    }
}
