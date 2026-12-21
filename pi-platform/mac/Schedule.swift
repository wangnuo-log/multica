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
    @State private var offset = 0
    @State private var zoom = 1
    private var count: Int { [14,42,120][zoom] }
    private var low: Date { day(offset-count/2,from:today) }
    private func day(_ delta: Int,from date: Date) -> Date {
        cal.date(byAdding:.day,value:delta,to:date) ?? date
    }
    private func days(_ start: Date,_ end: Date) -> Int {
        cal.dateComponents([.day],from:start,to:end).day ?? 0
    }

    var body: some View {
        let entries = rows.map(ScheduleEntry.init)
        let scheduled = entries.filter(\.scheduled).sorted { $0.first! < $1.first! }
        let others = entries.filter { !$0.scheduled }
        return VStack(alignment:.leading,spacing:8) {
            HStack(spacing:8) {
                Button { offset -= count/2 } label: { Image(systemName:"chevron.left") }
                Button("今天") { offset = 0 }
                Button { offset += count/2 } label: { Image(systemName:"chevron.right") }
                Text(low,format:.dateTime.year().month().day())
                Text("–")
                Text(day(count-1,from:low),format:.dateTime.year().month().day())
                Spacer()
                Picker("时间刻度",selection:$zoom) {
                    Text("日").tag(0)
                    Text("周").tag(1)
                    Text("月").tag(2)
                }.pickerStyle(.segmented).labelsHidden().frame(width:145)
            }.font(.callout).buttonStyle(.borderless)
            HStack(spacing:15) {
                Text("已排期 \(scheduled.count)").foregroundColor(ink)
                Text("已完成 \(entries.filter { $0.row.finished }.count)").foregroundColor(.teal)
                Text("逾期 \(entries.filter { $0.overdue(today) }.count)").foregroundColor(.red)
                Text("未排期 \(others.count)")
                Spacer()
                Text("左右拖动时间轴").foregroundColor(muted)
            }.font(.caption.bold())
            ScrollView {
                LazyVStack(alignment:.leading,spacing:0,pinnedViews:[.sectionHeaders]) {
                    if !scheduled.isEmpty {
                        SwiftUI.Section {
                            ForEach(scheduled) { item in
                                line(item)
                                Divider()
                            }
                        } header: {
                            HStack(spacing:0) {
                                Text("任务 / 负责人").font(.headline).padding(.leading,12).frame(width:214,alignment:.leading)
                                track(nil,color:ink).frame(height:48)
                            }.background(paper)
                        }
                    }
                    if !others.isEmpty {
                        Text("未排期与待核对").font(.headline).padding(12).frame(maxWidth:.infinity,alignment:.leading).background(paper)
                        ForEach(others) { item in line(item); Divider() }
                    }
                }
            }.overlay(RoundedRectangle(cornerRadius:9).stroke(muted.opacity(0.2))).clipShape(RoundedRectangle(cornerRadius:9))
        }
    }

    func line(_ item: ScheduleEntry) -> some View {
        let color: Color = item.row.finished ? .teal : item.row.closed ? muted : item.overdue(today) ? .red : ink
        return HStack(spacing:0) {
            Button { open(item.row) } label: {
                VStack(alignment:.leading,spacing:5) {
                    Text(item.row.title).lineLimit(1).font(.headline)
                    HStack(spacing:6) {
                        Text(item.row.identifier ?? "")
                        Text(item.row.owner)
                        Text(item.row.state).foregroundColor(color)
                        if item.overdue(today) { Text("逾期").foregroundColor(.red) }
                    }.font(.caption).foregroundColor(muted).lineLimit(1)
                }.padding(.horizontal,10).frame(width:214,alignment:.leading).contentShape(Rectangle())
            }.buttonStyle(.plain)
            if item.scheduled {
                track(item,color:color).onTapGesture {
                    if let first = item.first, let last = item.last, last < low || first >= day(count,from:low) {
                        offset = days(today,first)
                    } else { open(item.row) }
                }
            } else {
                Text(item.period).foregroundColor(muted).padding(.leading,12)
                Spacer()
            }
        }.frame(height:54).help(item.row.title + " · " + item.period)
    }

    func track(_ item: ScheduleEntry?,color: Color) -> some View {
        let start = low
        let dates = (0..<count).map { day($0,from:start) }
        return Canvas { context,size in
            let unit = size.width/CGFloat(count)
            let h = size.height
            func label(_ text:String,_ x:CGFloat,_ y:CGFloat,_ tint:Color) {
                context.draw(Text(text).font(.system(size:11,weight:.medium)).foregroundColor(tint),
                             at:CGPoint(x:x,y:y),anchor:.leading)
            }
            for (i,date) in dates.enumerated() {
                let x = CGFloat(i)*unit
                let month = cal.component(.day,from:date) == 1
                let monday = cal.component(.weekday,from:date) == 2
                if cal.isDateInWeekend(date) && zoom != 2 {
                    context.fill(Path(CGRect(x:x,y:0,width:unit,height:h)),with:.color(muted.opacity(0.075)))
                }
                if i == 0 || month || zoom == 0 || (zoom == 1 && monday) {
                    context.fill(Path(CGRect(x:x,y:0,width:1,height:h)),with:.color(muted.opacity(month ? 0.28 : 0.13)))
                }
                if item == nil {
                    let remaining = cal.range(of:.day,in:.month,for:date)!.count - cal.component(.day,from:date)+1
                    if (i == 0 || month) && min(CGFloat(remaining)*unit,size.width-x) >= 40 {
                        label("\(cal.component(.month,from:date)) 月",x+5,12,ink)
                    }
                    if zoom == 0 || (zoom == 1 && monday) || (zoom == 2 && month) {
                        let text = zoom == 0 ? String(cal.component(.day,from:date)) : date.formatted(.dateTime.month(.twoDigits).day())
                        if size.width-x > (zoom == 0 ? 17 : 34) { label(text,x+4,34,muted) }
                    }
                }
            }
            let x = (CGFloat(days(start,today))+0.5)*unit
            if x >= 0 && x < size.width {
                context.fill(Path(CGRect(x:x,y:item == nil ? 42 : 0,width:1.6,height:h)),with:.color(.orange.opacity(0.85)))
                if item == nil { context.fill(Path(ellipseIn:CGRect(x:x-3,y:39,width:7,height:7)),with:.color(.orange.opacity(0.85))) }
            }
            if let item = item, let first = item.first, let last = item.last {
                let a = CGFloat(days(start,first))*unit
                let b = CGFloat(days(start,last)+1)*unit
                if b <= 0 || a >= size.width {
                    label((b <= 0 ? "← " : "→ ") + item.period + " · 点击定位",10,h/2,muted)
                } else {
                    let x = max(0,a)
                    let width = max(4,min(size.width,b)-x)
                    context.fill(Path(roundedRect:CGRect(x:x,y:15,width:width,height:24),cornerRadius:5),with:.color(color.opacity(0.88)))
                    if width >= 130 { label(item.period,x+7,h/2,.white) }
                    else if x > 125 && b <= CGFloat(days(start,today))*unit { label(item.period,x-122,h/2,color) }
                    else if size.width-b > 125 { label(item.period,b+6,h/2,color) }
                    else if x > 125 { label(item.period,x-122,h/2,color) }
                }
            }
        }.contentShape(Rectangle()).gesture(DragGesture(minimumDistance:8).onEnded { value in
            if abs(value.translation.width) > abs(value.translation.height) {
                offset -= Int((value.translation.width / [30.0,12.0,5.0][zoom]).rounded())
            }
        })
    }
}
