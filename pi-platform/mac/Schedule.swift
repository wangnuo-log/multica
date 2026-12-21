import SwiftUI

struct ScheduleEntry: Identifiable {
    let row: Remote
    let start, due: Date?
    var id: String { row.id }
    var first: Date? { start ?? due }
    var last: Date? { due ?? start }
    var scheduled: Bool {
        guard let first = first, let last = last else { return false }
        return first <= last
    }
    func overdue(_ today: Date) -> Bool {
        scheduled && !row.closed && (due.map { $0 < today } ?? false)
    }
    static func parse(_ raw: String?) -> Date? {
        guard let raw = raw else { return nil }
        let parts = raw.prefix(10).split(separator:"-").compactMap { Int($0) }
        guard parts.count == 3 else { return nil }
        let cal = Calendar(identifier:.gregorian)
        let day = DateComponents(year:parts[0],month:parts[1],day:parts[2])
        return day.isValidDate(in:cal) ? cal.date(from:day) : nil
    }
    init(_ row: Remote) {
        self.row = row
        start = Self.parse(row.start_date)
        due = Self.parse(row.due_date)
    }
    var period: String {
        if !scheduled { return first == nil ? "未排期" : "日期顺序有误" }
        let a = start?.formatted(.dateTime.month().day())
        let b = due?.formatted(.dateTime.month().day())
        if let a = a, let b = b { return a + " – " + b }
        return a.map { $0 + " 开始" } ?? ((b ?? "") + " 截止")
    }
}

struct ScheduleView: View {
    let rows: [Remote]
    let open: (Remote) -> Void
    private let cal = Calendar.current
    private let today = Calendar.current.startOfDay(for:Date())

    var body: some View {
        let entries = rows.map(ScheduleEntry.init)
        let scheduled = entries.filter(\.scheduled).sorted { $0.first! < $1.first! }
        let others = entries.filter { !$0.scheduled }
        let low = min(scheduled.first?.first ?? today,cal.date(byAdding:.day,value:-3,to:today)!)
        let high = max(scheduled.compactMap(\.last).max() ?? today,cal.date(byAdding:.day,value:3,to:today)!)
        let count = days(low,high)+1
        return VStack(alignment:.leading,spacing:8) {
            HStack(spacing:13) {
                Text("已排期 \(scheduled.count)").foregroundColor(ink)
                Text("已完成 \(entries.filter { $0.row.finished }.count)").foregroundColor(.teal)
                Text("逾期 \(entries.filter { $0.overdue(today) }.count)").foregroundColor(.red)
                Text("未排期 \(others.count)")
                Spacer()
                Label("今日",systemImage:"line.diagonal").foregroundColor(.orange)
            }.font(.caption.bold())
            ScrollView {
                LazyVStack(alignment:.leading,spacing:6,pinnedViews:[.sectionHeaders]) {
                    if !scheduled.isEmpty {
                        SwiftUI.Section {
                            ForEach(scheduled) { item in
                                line(item,low:low,count:count)
                            }
                        } header: {
                            HStack {
                                Text("任务 / 负责人").frame(width:225,alignment:.leading)
                                HStack {
                                    ForEach(0..<4,id:\.self) { i in
                                        if i > 0 { Spacer() }
                                        Text(cal.date(byAdding:.day,value:(count-1)*i/3,to:low)!,
                                             format:.dateTime.month().day())
                                    }
                                }
                            }.font(.caption).foregroundColor(muted).padding(.horizontal,10).frame(height:30).background(Color.white)
                        }
                    }
                    if !others.isEmpty {
                        Text("未排期与待核对").font(.headline).padding(.top,6)
                        ForEach(others) { item in line(item,low:low,count:count) }
                    }
                }
            }
        }
    }

    func days(_ start: Date,_ end: Date) -> Int {
        cal.dateComponents([.day],from:start,to:end).day ?? 0
    }

    func line(_ item: ScheduleEntry,low: Date,count: Int) -> some View {
        let color: Color = item.row.finished ? .teal : item.row.closed ? muted : item.overdue(today) ? .red : ink
        let hint = item.row.title + " · " + (item.row.start_date ?? "—") + " / " + (item.row.due_date ?? "—")
        return Button { open(item.row) } label: {
            HStack {
                VStack(alignment:.leading,spacing:4) {
                    Text(item.row.title).lineLimit(1).font(.headline)
                    HStack {
                        Text(item.row.owner).lineLimit(1)
                        Text(item.row.state).foregroundColor(color)
                        if item.overdue(today) { Text("逾期").foregroundColor(.red) }
                    }.font(.caption).foregroundColor(muted)
                }.frame(width:225,alignment:.leading)
                bar(item,low:low,count:count,color:color)
            }.padding(10).background(paper).cornerRadius(9).contentShape(Rectangle())
        }.buttonStyle(.plain).help(hint)
    }

    @ViewBuilder
    func bar(_ item: ScheduleEntry,low: Date,count: Int,color: Color) -> some View {
        if item.scheduled, let first = item.first, let last = item.last {
            VStack(alignment:.leading,spacing:3) {
                Text(item.period).font(.caption).foregroundColor(muted)
                GeometryReader { geo in
                    let unit = geo.size.width/CGFloat(count)
                    ZStack(alignment:.leading) {
                        Capsule().fill(muted.opacity(0.10)).frame(height:8)
                        Capsule().fill(color).frame(width:max(3,unit*CGFloat(days(first,last)+1)),height:10)
                            .offset(x:unit*CGFloat(days(low,first)))
                        Rectangle().fill(Color.orange).frame(width:2,height:16)
                            .offset(x:unit*(CGFloat(days(low,today))+0.5))
                    }
                }.frame(height:16)
            }
        } else { Text(item.period).foregroundColor(muted); Spacer() }
    }
}
