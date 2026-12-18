import SwiftUI
import UniformTypeIdentifiers

struct Editor: View {
    @ObservedObject var desk: Desk
    @State var item: Record
    @State private var comment = ""
    @State private var money = ""
    @State private var error = ""
    @State private var imports: [URL] = []
    @Environment(\.dismiss) var dismiss

    var body: some View {
        VStack(alignment:.leading,spacing:12) {
            Group {
            Text(item.kind.rawValue).font(.title2.bold())
            TextField("名称",text:$item.title).controlSize(.large)
            HStack {
                Picker("类型或状态",selection:$item.state) {
                    ForEach(item.kind.states,id:\.self) { Text($0) }
                }
                if item.kind != .projects {
                    Picker("项目",selection:$item.project) {
                        Text("未分配").tag("")
                        ForEach(desk.rows.filter { $0.kind == .projects && (!$0.archived || item.project == $0.id) }) {
                            Text($0.title).tag($0.id)
                        }
                    }
                }
            }
            if item.kind == .finance {
                HStack {
                    TextField("金额（元）",text:$money)
                    TextField("费用类目",text:$item.category)
                }
            }
            HStack {
                Toggle("日期",isOn:Binding(get:{ item.day != nil },set:{ item.day = $0 ? Date() : nil }))
                    .disabled(item.kind == .calendar)
                if item.day != nil {
                    DatePicker("",selection:Binding(get:{ item.day ?? Date() },set:{ item.day = $0 }),
                               displayedComponents:item.kind == .calendar ? [.date,.hourAndMinute] : .date).labelsHidden()
                }
            }
            }
            Text("说明").foregroundColor(muted)
            TextEditor(text:$item.note).font(.body).padding(6).frame(height:80)
                .overlay(RoundedRectangle(cornerRadius:6).stroke(Color.gray.opacity(0.35)))
            if item.kind == .knowledge {
                Menu("关联节点（已选 \(item.links.count)）") {
                    ForEach(desk.rows.filter { $0.kind == .knowledge && $0.id != item.id && !$0.archived }) { other in
                        Button((item.links.contains(other.id) ? "✓ " : "") + other.title) {
                            if item.links.contains(other.id) { item.links.removeAll { $0 == other.id } }
                            else { item.links.append(other.id) }
                        }
                    }
                }
            }
            HStack {
                Button("添加本机附件…") {
                    let panel = NSOpenPanel()
                    panel.canChooseDirectories = false
                    panel.allowsMultipleSelection = true
                    panel.allowedContentTypes = [.pdf,.image,.plainText,.spreadsheet,.presentation,.commaSeparatedText]
                    if panel.runModal() == .OK { imports.append(contentsOf:panel.urls) }
                }
                if !imports.isEmpty { Text("待保存 \(imports.count) 个") }
                if let files = item.files, !files.isEmpty {
                    Menu("已存 \(files.count) 个") {
                        ForEach(files,id:\.self) { path in
                            let url = desk.library.files.appendingPathComponent(path)
                            Button(url.lastPathComponent) { NSWorkspace.shared.activateFileViewerSelecting([url]) }
                        }
                    }
                }
            }
            if !item.comments.isEmpty {
                ScrollView {
                    VStack(alignment:.leading,spacing:7) {
                        ForEach(item.comments.indices,id:\.self) { i in Text(item.comments[i]).textSelection(.enabled) }
                    }.frame(maxWidth:.infinity,alignment:.leading)
                }.frame(height:52)
            }
            TextField("添加一条本机评论（可选）",text:$comment)
            if !error.isEmpty { Text(error).foregroundColor(.red) }
            HStack {
                if desk.rows.contains(where: { $0.id == item.id }) {
                    Toggle("归档",isOn:$item.archived)
                }
                Spacer()
                Button("取消") { dismiss() }.keyboardShortcut(.cancelAction)
                Button("保存到本机",action:save).keyboardShortcut(.defaultAction)
            }
        }.padding(24).frame(width:530).onAppear { if item.cents > 0 { money = item.amount } }
    }

    private func save() {
        var result = item
        if result.kind == .finance {
            guard money.range(of:#"^[0-9]{1,10}([.][0-9]{1,2})?$"#,options:.regularExpression) != nil,
                  let value = Decimal(string:money,locale:Locale(identifier:"en_US_POSIX")) else {
                error = "请输入金额，最多保留两位小数。"
                return
            }
            result.cents = NSDecimalNumber(decimal:value * 100).intValue
        }
        if !comment.isEmpty { result.comments.append(comment) }
        do {
            for file in imports {
                let key = UUID().uuidString
                let directory = desk.library.files.appendingPathComponent(key)
                try FileManager.default.createDirectory(at:directory,withIntermediateDirectories:true,
                                                        attributes:[.posixPermissions:0o700])
                try FileManager.default.copyItem(at:file,to:directory.appendingPathComponent(file.lastPathComponent))
                result.files = (result.files ?? []) + [key + "/" + file.lastPathComponent]
            }
            try desk.save(result)
            desk.archived = false
            desk.search = ""
            if desk.section == .calendar, let date = result.day { desk.day = date }
            dismiss()
        } catch { self.error = error.localizedDescription }
    }
}
