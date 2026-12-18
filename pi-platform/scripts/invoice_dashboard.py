#!/usr/bin/env python3
"""发票看板：读取报销台账 xlsx，生成静态可视化页面（无第三方依赖）。

用法：
  python3 scripts/invoice_dashboard.py --ledger <报销台账.xlsx> --out <输出目录>

只用标准库：xlsx 靠 zipfile + XML 直接解析，图表是脚本生成的内联 SVG，
不依赖 CDN，断网也能看。台账里的真实数据只写到 --out 目录，不进仓库。
"""
import argparse
import collections
import datetime as dt
from decimal import Decimal
import html
import json
import os
import re
import zipfile
import xml.etree.ElementTree as ET
from urllib.parse import urlencode

# 看板各页面共用的主题。内联也能让导出的报销快照离线显示。
DASHBOARD_THEME_CSS = """
:root {
  color-scheme: light;
  --board-bg: #f4f6f3;
  --board-surface: #fff;
  --board-line: #dce5df;
  --board-ink: #172c27;
  --board-muted: #526762;
  --board-accent: #146854;
  --board-soft: #eaf3ed;
  --board-radius: 13px;
  --board-gutter: clamp(14px, 3vw, 36px);
  --board-width: 1440px;
}
* { box-sizing: border-box }
body {
  margin: 0;
  color: var(--board-ink);
  background: var(--board-bg);
  font: 14px/1.6 -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif;
}
[hidden] { display: none !important }
button, input, select, textarea { font: inherit }
:focus-visible { outline: 2px solid var(--board-accent); outline-offset: 3px }
.board-shell {
  max-width: var(--board-width);
  margin-inline: auto;
  padding-inline: var(--board-gutter);
}
.board-head { padding-block: 25px 16px }
.board-head .top, .board-head .ctl {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
}
.board-head .top { justify-content: space-between; gap: 14px 24px }
.board-head .ctl { gap: 8px }
.board-head h1 { margin: 0; font-size: clamp(27px, 4vw, 38px); line-height: 1.18 }
.board-head .meta { margin: 7px 0 0; color: var(--board-muted); font-size: 13px; overflow-wrap: anywhere }
button {
  min-height: 38px;
  padding: 7px 12px;
  border: 1px solid var(--board-accent);
  border-radius: 8px;
  background: var(--board-accent);
  color: #fff;
  cursor: pointer;
}
button.ghost { border-color: var(--board-line); background: var(--board-surface); color: var(--board-accent) }
button.ghost:hover { background: var(--board-soft) }
button.danger { background: var(--board-surface); color: #9a392f; border-color: #eac9c3 }
button.mini { min-height: 28px; padding: 3px 9px; font-size: 12px; border-radius: 6px }
input:not([type=checkbox]), select, textarea {
  min-width: 0;
  padding: 7px 10px;
  border: 1px solid var(--board-line);
  border-radius: 8px;
  background: var(--board-surface);
  color: var(--board-ink);
}
select {
  appearance: none;
  padding-right: 27px;
  background-image: linear-gradient(45deg, transparent 50%, var(--board-muted) 50%),
                    linear-gradient(135deg, var(--board-muted) 50%, transparent 50%);
  background-position: right 15px center, right 10px center;
  background-repeat: no-repeat;
  background-size: 5px 5px;
}
.card, .panel, .filters {
  min-width: 0;
  border: 1px solid var(--board-line);
  border-radius: var(--board-radius);
  background: var(--board-surface);
}
.card { padding: 14px 16px }
.card.primary { background: var(--board-accent); border-color: var(--board-accent); color: #fff }
.clabel { color: var(--board-muted); font-size: 12px; font-weight: 600 }
.primary .clabel, .primary .chint { color: #e1f1e9 }
.cvalue {
  margin-top: 2px;
  font-size: clamp(20px, 2.5vw, 30px);
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  letter-spacing: -.035em;
  overflow-wrap: anywhere;
}
.table-scroll { max-width: 100%; overflow-x: auto; border: 1px solid var(--board-line); border-radius: 9px }
table.detail { width: 100%; border-collapse: collapse; font-size: 13px }
.detail th, .detail td { padding: 9px 12px; border-bottom: 1px solid #e9efeb; vertical-align: middle }
.detail th { font-size: 12px; color: var(--board-muted); background: #eff4ef; text-align: left; white-space: nowrap }
.detail tbody tr:nth-child(even) { background: #fafcf9 }
.detail tbody tr:hover { background: var(--board-soft) }
.detail tr:last-child td { border-bottom: 0 }
dialog {
  width: min(540px, calc(100% - 24px));
  min-width: 0;
  max-height: calc(100% - 24px);
  border: 1px solid var(--board-line);
  border-radius: var(--board-radius);
  padding: clamp(15px, 4vw, 24px);
  color: var(--board-ink);
  background: var(--board-surface);
}
dialog::backdrop { background: #172c2766 }
"""

PALETTE = ["#237865", "#6261a4", "#ae653e", "#937039", "#36778b",
           "#986384", "#577947", "#a85045", "#586880", "#397f82"]

# 类型优先级：台账备注里的“类型:”最权威；缺失时按关键词推断，并在页面上标注来源。
TYPE_RULES = [
    ("会议", ("参会", "会议", "注册费", "协会", "大会")),
    ("交通", ("车票", "铁路", "12306", "机票", "打车", "出租车", "运输", "客运")),
    ("住宿", ("住宿", "酒店", "宾馆", "旅馆")),
    ("订阅", ("订阅", "会员", "pro", "plan", "套餐", "数据库")),
    ("API", ("api", "token", "充值", "openrouter", "deepseek", "cursor", "kimi", "scnet", "缙云", "云计算", "信息服务", "技术服务")),
    ("试剂", ("试剂", "生物化学", "化学", "培养基", "抗体", "引物")),
    ("耗材", ("耗材", "塑料", "器材", "枪头", "离心管", "培养皿", "移液")),
    ("印刷", ("印刷", "打印", "复印", "出版", "制版")),
    ("办公", ("办公", "文具")),
]

# 台账「类目」列写的费用类型口径（与 invoice-ledger 的 SKILL.md 一致）
CATEGORY_TYPES = frozenset(
    [name for name, _ in TYPE_RULES] + ["试剂", "耗材", "办公", "印刷", "其他"])

# 手动登记表单里类目下拉的固定顺序
CATEGORY_ORDER = ["试剂", "耗材", "交通", "住宿", "会议", "订阅", "API", "办公", "印刷", "其他"]


OPEN_STATUS = ("待开票", "已开票", "提交报销", "已报销", "无法开票")
# 旧台账（列名还是「报销进度」）的取值映射，与 invoice_ledger 的迁移保持一致
LEGACY_STATUS = {"待提交": "已开票", "已提交": "提交报销", "已到账": "已报销"}


def status_of(record):
    """开票状态：新台账读「开票状态」列，旧台账回退到「报销进度」并按映射转换。"""
    value = str(record.get("开票状态") or "").strip()
    if not value:
        value = LEGACY_STATUS.get(str(record.get("报销进度") or "").strip(), "")
    return value or "未标注"


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _iter_local(root, name):
    for el in root.iter():
        if _local(el.tag) == name:
            yield el


def _find_local(root, name):
    for el in root.iter():
        if _local(el.tag) == name:
            return el
    return None


def _num(value):
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = re.sub(r"[^\d.\-]", "", str(value))
    if text in ("", "-", "."):
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _sheet_target(zf, sheet_name):
    wb = ET.fromstring(zf.read("xl/workbook.xml"))
    rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
    rid = None
    for sheet in _iter_local(wb, "sheet"):
        if sheet.get("name") == sheet_name:
            rid = sheet.get("id") or sheet.get(
                "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
    if rid is None:
        raise SystemExit("找不到工作表：%s" % sheet_name)
    for rel in rels:
        if rel.get("Id") == rid:
            target = rel.get("Target").lstrip("/")
            return target if target.startswith("xl/") else "xl/" + target
    raise SystemExit("工作表关系缺失")


def _shared_strings(zf):
    if "xl/sharedStrings.xml" not in zf.namelist():
        return []
    root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
    return ["".join(t.text or "" for t in _iter_local(si, "t")) for si in _iter_local(root, "si")]


def _col_index(ref):
    m = re.match(r"([A-Z]+)", ref or "")
    if not m:
        return 0
    idx = 0
    for ch in m.group(1):
        idx = idx * 26 + (ord(ch) - 64)
    return idx - 1


def read_sheet(path, sheet_name):
    """返回 list[dict]，键为表头文本。"""
    with zipfile.ZipFile(path) as zf:
        shared = _shared_strings(zf)
        root = ET.fromstring(zf.read(_sheet_target(zf, sheet_name)))
        table = []
        for row in _iter_local(root, "row"):
            cells = {}
            for c in _iter_local(row, "c"):
                kind = c.get("t")
                if kind == "inlineStr":
                    node = _find_local(c, "is")
                    value = "".join(t.text or "" for t in _iter_local(node, "t")) if node is not None else ""
                else:
                    v = _find_local(c, "v")
                    value = v.text if v is not None else None
                    if value is not None and kind == "s":
                        value = shared[int(value)]
                cells[_col_index(c.get("r"))] = value
            if cells:
                width = max(cells) + 1
                table.append([cells.get(i) for i in range(width)])
    if not table:
        return []
    header = [str(h).strip() if h is not None else "" for h in table[0]]
    return [dict(zip(header, r + [None] * (len(header) - len(r)))) for r in table[1:]]


def month_of(record):
    """记录所属月份，按「记录时间 → 开票日期 → 归档月份」取第一个有值的。

    优先记录时间：没有开票日期的行（口头先登记、待验票）也能落进本月/今年，
    不再只能藏在「全部」里。三者都没有才判为未识别。
    """
    for key in ("记录时间", "开票日期"):
        m = re.match(r"(\d{4})-(\d{2})", str(record.get(key) or "").strip())
        if m:
            return "%s.%s" % (m.group(1), m.group(2))
    raw = str(record.get("归档月份") or "").strip()
    return raw if re.fullmatch(r"\d{4}\.\d{2}", raw) else "未识别"


def type_of(record):
    m = re.search(r"类型[:：]\s*([^；;]+)", str(record.get("备注") or ""))
    if m:
        return m.group(1).strip(), "台账"
    category = str(record.get("类目") or "").strip()
    if category in CATEGORY_TYPES:  # 台账「类目」列存的就是费用类型，命中就直接采信
        return category, "台账"
    text = (str(record.get("类目") or "") + " " + str(record.get("报销内容") or "")
            + " " + str(record.get("销售方") or "")).lower()
    for name, keys in TYPE_RULES:
        if any(k in text for k in keys):
            return name, "推断"
    return "其他", "推断"


def load_records(path, sheet="明细"):
    return records_from_rows(read_sheet(path, sheet))


def records_from_rows(rows, finance=False):
    out = []
    for r in rows:
        serial = str(r.get("序号") or "").strip()
        if not serial or not serial.isdigit():
            continue
        face = _num(r.get("票面金额"))
        reimb = _num(r.get("报销金额")) or 0.0
        category = str(r.get("类目") or "").strip()
        kind, src = (category, "台账") if finance and category else type_of(r)
        out.append({
            "serial": int(serial),
            "month": month_of(r),
            "recorded": str(r.get("记录时间") or "").strip(),
            "date": str(r.get("开票日期") or "").strip(),
            "content": str(r.get("报销内容") or "").strip(),
            "seller": str(r.get("销售方") or "").strip() or "未识别",
            "no": str(r.get("发票号码") or "").strip(),
            "face": face,
            "reimb": reimb,
            "not_reimb": _num(r.get("不可报销金额")) or 0.0,
            "reimbursable": str(r.get("报销情况") or "").strip(),
            "status": status_of(r),
            "type": kind,
            "type_src": src,
            "project": str(r.get("所属项目") or "").strip() or "未标注",
            "category": category,
            "applicant": str(r.get("报销申请人") or "").strip() or "待确认",
            "batch": str(r.get("提交批次") or "").strip(),
            "identifier": r.get("任务编号") or "",
            "issue_url": r.get("任务链接") or "",
            "voucher_url": r.get("原件链接") or "",
        })
    return out


def period_groups(records, today):
    cur = "%04d.%02d" % (today.year, today.month)
    prev_dt = (today.replace(day=1) - dt.timedelta(days=1))
    prev = "%04d.%02d" % (prev_dt.year, prev_dt.month)
    year = str(today.year)
    return [
        ("month", "本月 (%s)" % cur, [r for r in records if r["month"] == cur]),
        ("previous", "上月 (%s)" % prev, [r for r in records if r["month"] == prev]),
        ("year", "今年 (%s)" % year, [r for r in records if r["month"].startswith(year + ".")]),
        ("all", "全部", list(records)),
    ]


def compute_periods(records, today):
    out = []
    for key, label, rs in period_groups(records, today):
        priced = [r for r in rs if r["face"] is not None]
        months = collections.defaultdict(float)
        for r in priced:
            months[r["month"]] += r["face"]
        out.append({
            "key": key,
            "label": label,
            "summary": {
                "count": len(rs),
                "face": round(sum(r["face"] for r in priced), 2),
                "pending_amount": len(rs) - len(priced),
                "reimb": round(sum(r["reimb"] for r in rs), 2),
                "not_reimb": round(sum(r["not_reimb"] for r in rs), 2),
            },
            "types": collections.Counter(r["type"] for r in rs).most_common(),
            "type_amount": collections.Counter(
                {t: round(sum(x["face"] for x in priced if x["type"] == t), 2)
                 for t in {r["type"] for r in priced}}).most_common(),
            "status": collections.Counter(r["status"] for r in rs).most_common(),
            "status_amount": collections.Counter(
                {p: round(sum(x["face"] for x in priced if x["status"] == p), 2)
                 for p in {r["status"] for r in priced}}).most_common(),
            "sellers": collections.Counter(r["seller"] for r in rs).most_common(8),
            "months": sorted(months.items()),
            "projects": collections.Counter(r["project"] for r in rs).most_common(),
            "project_amount": collections.Counter(
                {p: round(sum(x["face"] for x in priced if x["project"] == p), 2)
                 for p in {r["project"] for r in priced}}).most_common(),
            "detail": sorted(rs, key=lambda r: r["serial"], reverse=True),
        })
    return out


def donut(items, size=150, thickness=17):
    items = [(k, v) for k, v in items if v]
    if not items:
        return '<p class="empty">暂无数据</p>'
    total = sum(v for _, v in items)
    r = size / 2 - thickness / 2 - 2
    c = 2 * 3.141592653589793 * r
    cx = cy = size / 2
    parts = ['<svg viewBox="0 0 %d %d" width="%d" height="%d" aria-hidden="true">' % (size, size, size, size)]
    offset = 0.0
    for i, (label, value) in enumerate(items):
        frac = value / total
        dash = c * frac
        color = PALETTE[i % len(PALETTE)]
        parts.append(
            '<circle cx="%.1f" cy="%.1f" r="%.1f" fill="none" stroke="%s" stroke-width="%d" '
            'stroke-dasharray="%.2f %.2f" stroke-dashoffset="%.2f" '
            'transform="rotate(-90 %.1f %.1f)"><title>%s: %s</title></circle>'
            % (cx, cy, r, color, thickness, dash, c - dash, -offset, cx, cy, html.escape(label), value))
        offset += dash
    parts.append('<text x="%.1f" y="%.1f" text-anchor="middle" font-size="22" font-weight="600" fill="#0f172a">%s</text>'
                 % (cx, cy + 2, total))
    parts.append('<text x="%.1f" y="%.1f" text-anchor="middle" font-size="11" fill="#64748b">合计</text>'
                 % (cx, cy + 20))
    parts.append('</svg>')
    legend = ['<ul class="legend">']
    for i, (label, value) in enumerate(items):
        pct = value / total * 100
        legend.append('<li><span class="dot" style="background:%s"></span><span>%s</span><b>%s</b><em>%.1f%%</em></li>'
                       % (PALETTE[i % len(PALETTE)], html.escape(str(label)), value, pct))
    legend.append('</ul>')
    return '<div class="chartrow">%s%s</div>' % (''.join(parts), ''.join(legend))


def bars(items, height=190, unit=""):
    items = [(str(k), v) for k, v in items if v is not None]
    if not items:
        return '<p class="empty">无数据</p>'
    top = max(v for _, v in items) or 1
    w = 64
    gap = 18
    width = max(320, len(items) * (w + gap) + 60)
    parts = ['<div class="chart-scroll" tabindex="0" role="region" aria-label="月度票面金额图表">'
             '<svg viewBox="0 0 %d %d" width="%d" height="%d" role="img" aria-label="月度票面金额">'
             % (width, height, width, height)]
    for i, (label, value) in enumerate(items):
        h = (value / top) * (height - 58)
        x = 40 + i * (w + gap)
        y = height - 28 - h
        parts.append('<rect x="%d" y="%.1f" width="%d" height="%.1f" rx="5" fill="%s"><title>%s: %.2f%s</title></rect>'
                     % (x, y, w, h, PALETTE[0], html.escape(label), value, unit))
        parts.append('<text x="%d" y="%.1f" text-anchor="middle" font-size="11" fill="#334155">%.0f</text>'
                     % (x + w / 2, y - 5, value))
        parts.append('<text x="%d" y="%d" text-anchor="middle" font-size="11" fill="#64748b">%s</text>'
                     % (x + w / 2, height - 10, html.escape(label)))
    parts.append('</svg></div>')
    return ''.join(parts)


def hbars(items, unit=""):
    items = [(str(k), v) for k, v in items]
    if not items:
        return '<p class="empty">无数据</p>'
    top = max(v for _, v in items) or 1
    rows = []
    for label, value in items:
        pct = value / top * 100
        amount = "{:,.2f}".format(value) if isinstance(value, float) else str(value)
        rows.append(
            '<div class="hbar"><span class="hlabel" title="%s">%s</span>'
            '<span class="htrack"><span class="hfill" style="width:%.1f%%;background:%s"></span></span>'
            '<span class="hvalue">%s%s</span></div>'
            % (html.escape(label), html.escape(label), pct, PALETTE[0], amount, unit))
    return ''.join(rows)


def card(label, value, prominent=False):
    return ('<div class="card%s"><div class="clabel">%s</div><div class="cvalue">%s</div></div>'
            % (" primary" if prominent else "", html.escape(label), html.escape(str(value))))


STATUS_CLASSES = {
    "待开票": "pending",
    "已开票": "issued",
    "提交报销": "submitted",
    "已报销": "paid",
    "无法开票": "blocked",
}


TRUNC = 28


def _cut(text, limit=TRUNC):
    text = str(text or "")
    return text if len(text) <= limit else text[:limit] + "…"


def detail_table(items, finance=False):
    if not items:
        return '<p class="empty">这个周期没有记录</p>'
    headers = ("序号", "记录时间", "开票日期", "报销内容", "所属项目", "类目", "票面金额", "开票状态")
    if finance:
        headers = ("任务", "登记时间", "开票日期", "报销内容", "课题", "报销类型",
                   "票面金额", "开票状态", "申请人", "提交批次", "原件")
    editable = finance and all(it.get("edit") for it in items)
    if editable:
        headers = ("任务", "发票状态", *headers[1:7], *headers[8:], "操作")
    head = "".join('<th scope="col" class="amount-heading">票面金额</th>' if h == "票面金额"
                   else f'<th scope="col">{h}</th>' for h in headers)
    rows = []
    for it in items:
        status = str(it["status"])
        issue_url = html.escape(it.get("issue_url", ""), quote=True)
        title = html.escape(_cut(it["content"] or "未识别"))
        title = f'<a href="{issue_url}" target="_top">{title}</a>' if issue_url else title
        voucher_url = html.escape(it.get("voucher_url", ""), quote=True)
        voucher = f'<a href="{voucher_url}" target="_blank" rel="noopener">PDF</a>' if voucher_url else "待补"
        extra = ""
        if finance:
            extra = "<td>%s</td><td>%s</td><td>%s</td>" % (
                html.escape(it["applicant"]), html.escape(it["batch"] or "—"), voucher)
        label = html.escape(status)
        style = STATUS_CLASSES.get(status, "")
        badge = f'<span class="status {style}">{label}</span>'
        entry = ""
        if editable:
            data = {**it["edit"], "content": it["content"], "status": status,
                    "amount": it["face"], "identifier": it["identifier"]}
            attr = html.escape(json.dumps(data, ensure_ascii=False), quote=True)
            entry = f' data-entry="{attr}"'
            badge = (f'<button type="button" class="status {style}" data-field="status" '
                     f'aria-haspopup="dialog" title="修改发票状态">{label}</button>')
            if not data["admin"] and not data.get("next", True):
                badge = f'<span class="status {style}" title="已到最终状态">{label}</span>'
            money = '<button type="button" data-field="amount">改金额</button>' if data["admin"] else ""
            extra += (f'<td class="edit-actions">'
                      f'<button type="button" data-field="content">编辑</button>{money}</td>')
        identifier = html.escape(str(it["identifier"] or it["serial"]))
        amount = "待补金额" if it["face"] is None else format(it["face"], ",.2f")
        cells = [
            f'<td class="num">{identifier}</td>',
            f'<td class="mono">{html.escape(it["recorded"] or "—")}</td>',
            f'<td class="mono">{html.escape(it["date"] or "未识别")}</td>',
            f'<td class="detail-text" title="{html.escape(str(it["content"]))}">{title}</td>',
            f'<td class="detail-text">{html.escape(it["project"])}</td>',
            f'<td>{html.escape(it["category"] or it["type"])}</td>',
            f'<td class="num">{amount}</td>',
        ]
        cells.insert(1 if editable else len(cells), f"<td>{badge}</td>")
        rows.append(f'<tr{entry}>{"".join(cells)}{extra}</tr>')
    return ('<div class="table-scroll" tabindex="0" role="region" aria-label="逐条明细">'
            '<table class="detail"><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>'
            % (head, "".join(rows)))


FILTER_KEYS = ("project", "type", "status", "q")
FINANCE_FILTER_KEYS = FILTER_KEYS + ("recorded_from", "recorded_to", "invoice_from", "invoice_to",
                                    "amount_min", "amount_max", "batch", "applicant", "content")
EXPORT_ROUTE = "/docs/api/finance/export"


class FinanceFilterError(ValueError):
    pass


def _filter_date(value):
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            return dt.date.fromisoformat(value)
    except ValueError:
        pass
    return None


def _range(filters, start, end, convert, label):
    values = [convert(filters[key]) if filters.get(key) else None for key in (start, end)]
    if any(filters.get(key) and val is None for key, val in zip((start, end), values)):
        raise FinanceFilterError(f"请输入有效的{label}")
    lower, upper = values
    if lower is not None and upper is not None and lower > upper:
        raise FinanceFilterError(f"{label}的起点不能大于终点")
    return lower, upper


def _filter_money(value):
    return Decimal(value) if re.fullmatch(r"[0-9]{1,8}(?:\.[0-9]{1,2})?", value) else None


def _within(value, bounds):
    lower, upper = bounds
    if lower is None and upper is None:
        return True
    return value is not None and (lower is None or value >= lower) and (upper is None or value <= upper)


def apply_filters(records, filters):
    if not filters:
        return records
    selected = {key: filters[key] for key in ("project", "type", "status", "batch", "applicant")
                if filters.get(key)}
    recorded = _range(filters, "recorded_from", "recorded_to", _filter_date, "登记日期")
    invoice = _range(filters, "invoice_from", "invoice_to", _filter_date, "开票日期")
    amounts = _range(filters, "amount_min", "amount_max", _filter_money, "金额")
    content = (filters.get("content") or "").casefold()
    q = (filters.get("q") or "").casefold()
    out = []
    for r in records:
        if any(r[key] != value for key, value in selected.items()):
            continue
        if (not _within(_filter_date(r["recorded"][:10]), recorded)
                or not _within(_filter_date(r["date"][:10]), invoice)
                or not _within(Decimal(str(r["face"])) if r["face"] is not None else None, amounts)):
            continue
        if content and content not in r["content"].casefold():
            continue
        if q and q not in " ".join(
                (r["content"], r["seller"], r["no"], r["project"])).casefold():
            continue
        out.append(r)
    return out


def _select(name, options, current):
    parts = ['<select name="%s"><option value="">全部</option>' % name]
    if current and current not in options:
        options = [current, *options]
    for opt in options:
        mark = " selected" if opt == current else ""
        parts.append('<option value="%s"%s>%s</option>'
                     % (html.escape(opt), mark, html.escape(opt)))
    parts.append("</select>")
    return "".join(parts)


def filter_form(filters, options, active, board_url):
    filters = filters or {}
    return (
        f'<form class="filters" method="get" action="{board_url}">'
        '<label>所属项目 ' + _select("project", options.get("project", []), filters.get("project", "")) + '</label>'
        '<label>类目 ' + _select("type", options.get("type", []), filters.get("type", "")) + '</label>'
        '<label>开票状态 ' + _select("status", options.get("status", []), filters.get("status", "")) + '</label>'
        '<label>关键词 <input name="q" value="%s" placeholder="内容/销售方/发票号"></label>'
        '<div class="filter-actions"><button class="secondary ghost" type="submit">筛选</button>'
        % html.escape(filters.get("q", "")) +
        (f'<a class="clear" href="{board_url}">清除</a>' if active else "") +
        '</div></form>')


def finance_filter_form(filters, options, board_url):
    ranges = (
        ("登记日期", "date", ("recorded_from", "recorded_to"), ("起始", "结束")),
        ("开票日期", "date", ("invoice_from", "invoice_to"), ("起始", "结束")),
        ("金额（元）", "number", ("amount_min", "amount_max"), ("最低", "最高")),
    )
    groups = []
    for title, input_type, keys, labels in ranges:
        constraints = ' min="0" max="99999999.99" step="0.01"' if input_type == "number" else ""
        inputs = "".join(
            f'<label><span>{label}</span><input type="{input_type}" name="{key}"'
            f' aria-label="{title}{label}" value="{html.escape(filters[key], quote=True)}"{constraints}></label>'
            for key, label in zip(keys, labels))
        groups.append(f'<fieldset class="filter-range"><legend>{title}</legend>{inputs}</fieldset>')
    choices = "".join(f'<label>{label}{_select(key, options[key], filters[key])}</label>'
                      for key, label in (("batch", "报销提交批次"), ("applicant", "申请人"),
                                         ("project", "课题"), ("type", "报销类型")))
    advanced = sum(bool(filters[k]) for k in FINANCE_FILTER_KEYS if k not in ("status", "q"))
    count = f"（{advanced}）" if advanced else ""
    query = html.escape(filters["q"], quote=True)
    status = _select("status", list(STATUS_CLASSES), filters["status"])
    content = html.escape(filters["content"], quote=True)
    legacy = f'<label>仅搜报销内容<input name="content" value="{content}"></label>' if content else ""
    return (
        f'<form class="filters finance-filters" method="get" action="{board_url}">'
        '<div class="finance-filter-submit">'
        f'<label>搜索<input type="search" name="q" value="{query}" placeholder="报销内容、发票号、销售方或课题"></label>'
        f'<label>发票状态{status}</label>'
        '<div class="filter-actions"><button class="action" type="submit">查询</button>'
        f'<a class="clear" href="{board_url}">清空</a></div></div>'
        f'<details class="more-filters"{" open" if advanced else ""}><summary>更多筛选{count}</summary>'
        f'<div class="finance-filter-selects">{choices}{legacy}</div>'
        f'<div class="finance-filter-ranges">{"".join(groups)}</div></details></form>')


LEDGER_WRITE = """
async function ledgerWrite(path, method, payload) {
  const headers = {'Content-Type': 'application/json', 'X-Requested-With': 'pi-knowledge'};
  const viewer = document.body.dataset.viewer;
  if (viewer) headers['X-Finance-Viewer'] = viewer;
  const cookies = document.cookie.split(';').map(item => item.trim());
  function read(name) {
    const pair = cookies.find(item => item.startsWith(name + '='));
    return pair ? pair.slice(name.length + 1) : '';
  }
  const token = read('multica_csrf_session') || read('multica_csrf');
  if (token) headers['X-CSRF-Token'] = token;
  const response = await fetch(path, {
    method, headers, body: JSON.stringify(payload), credentials: 'same-origin', redirect: 'manual'
  });
  if (response.type === 'opaqueredirect' || response.status === 401) {
    throw new Error('登录已失效，请重新登录 Multica 后重试。');
  }
  const result = await response.json().catch(() => null);
  if (!response.ok || !result) throw new Error(result?.error || '保存失败，请刷新后重试。');
  return result;
}
"""

VIEWER_CHECK = """
<script>
(() => {
  const viewer = document.body.dataset.viewer;
  if (!viewer) return;
  const reset = () => location.replace('/docs/finance');
  async function check() {
    document.body.hidden = true;
    try {
      const response = await fetch('/api/me', {cache:'no-store', redirect:'manual'});
      if (!response.ok || (await response.json()).id !== viewer) return reset();
      document.body.hidden = false;
    } catch {
      reset();
    }
  }
  addEventListener('pageshow', e => { if (e.persisted) check(); });
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) document.body.hidden = true;
    else check();
  });
})();
</script>
"""


def bind_viewer(page, viewer, personal=False):
    page = page.replace('<body>', f'<body data-viewer="{html.escape(viewer, quote=True)}">', 1)
    if personal:
        page = page.replace('<input id="mf-applicant" maxlength="40">',
                            '<input id="mf-applicant" disabled placeholder="自动使用当前登录人">')
        page = page.replace("报销申请人（留空记为待确认）", "报销申请人")
    return page.replace("</body>", VIEWER_CHECK + "</body>", 1)


def access_page(message, viewer=None):
    action = """
    <p>你可以在当前工作区创建一个仅自己可见的私有项目，用于登记支出和推进发票状态。已有台账不会自动导入。</p>
    <button id="enable" type="button">启用个人台账</button>
    <p role="alert" id="reason"></p>
    <script>
    document.getElementById('enable').onclick = async function() {
      this.disabled = true;
      try {
        await ledgerWrite('/docs/api/finance/personal', 'POST', {});
        location.replace('/docs/finance');
      } catch (error) {
        document.getElementById('reason').textContent = error.message;
        this.disabled = false;
      }
    };
    </script>""" if viewer else ""
    page = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>报销台账</title><style>{DASHBOARD_THEME_CSS}</style></head><body>
    <main class="board-shell" style="max-width:640px;padding-top:10vh">
    <section class="card"><h1>报销台账</h1><p>{html.escape(message)}</p>
    <script>{LEDGER_WRITE}</script>{action}
    <p>如需访问已有台账，请联系项目管理员确认成员范围。</p>
    <a href="/docs/finance">重新检查权限</a></section></main></body></html>"""
    return bind_viewer(page, viewer) if viewer else page


EDIT_DIALOG = """
<dialog id="entry-editor" aria-labelledby="edit-heading">
  <form>
    <h2 id="edit-heading"></h2>
    <p class="dhint" id="edit-info"></p>
    <div id="edit-fields">
      <div class="drow"><label for="edit-status">发票状态</label><select id="edit-status">
        <option>待开票</option><option>已开票</option><option>提交报销</option>
        <option>已报销</option><option>无法开票</option>
      </select></div>
      <div class="drow" id="edit-text"><label for="edit-content">报销内容</label>
        <input id="edit-content" maxlength="200" required></div>
    </div>
    <div class="drow" id="edit-money"><label for="edit-amount">票面金额（元）</label>
      <input id="edit-amount" type="number" required min="0.01" max="99999999" step="0.01"></div>
    <p id="edit-error" role="alert"></p>
    <div class="dactions"><button type="button" class="secondary" id="edit-cancel">取消</button>
      <button class="action" type="submit" id="edit-save">保存</button></div>
  </form>
</dialog>
<script>
(() => {
  const dialog = document.getElementById('entry-editor');
  const field = key => document.getElementById('edit-' + key);
  let row, money;
  document.addEventListener('click', event => {
    const button = event.target.closest('tr[data-entry] button[data-field]');
    if (!button) return;
    row = JSON.parse(button.closest('tr').dataset.entry);
    const statusOnly = button.dataset.field === 'status';
    money = button.dataset.field === 'amount';
    field('heading').textContent = (money ? '修改金额 · ' : statusOnly ? '修改发票状态 · ' : '编辑报销 · ') + row.identifier;
    field('info').textContent = money || statusOnly ? row.content :
      (row.amount == null ? '待补金额' : '票面金额 ¥' + row.amount.toFixed(2)) + ' · 仅管理员可修改金额';
    field('fields').hidden = field('status').disabled = money;
    field('text').hidden = field('content').disabled = money || statusOnly;
    field('money').hidden = field('amount').disabled = !money;
    field('amount').value = row.amount ?? '';
    field('content').value = row.content;
    for (const option of field('status').options) {
      option.disabled = !row.admin && option.value !== row.status && !(row.next || []).includes(option.value);
    }
    field('status').value = row.status;
    field('error').textContent = '';
    dialog.showModal();
  });
  field('cancel').onclick = () => dialog.close();
  dialog.oncancel = event => { if (field('save').disabled) event.preventDefault(); };
  dialog.querySelector('form').onsubmit = async event => {
    event.preventDefault();
    const patch = {revision: row.revision};
    if (money) patch.amount = field('amount').value;
    else {
      if (!field('content').disabled && field('content').value !== row.content) patch.content = field('content').value;
      if (field('status').value !== row.status) patch.status = field('status').value;
    }
    if (Object.keys(patch).length === 1) return dialog.close();
    field('save').disabled = field('cancel').disabled = true;
    try {
      const result = await ledgerWrite('/docs/api/finance/entries/' + row.id, 'PUT', patch);
      if (!result.ok) throw new Error('保存失败，请刷新后重试。');
      if (patch.status) {
        const url = new URL(location.href);
        if (url.searchParams.get('status') && url.searchParams.get('status') !== patch.status) {
          url.searchParams.set('status', patch.status);
          location.replace(url);
          return;
        }
      }
      location.reload();
    } catch (error) {
      field('error').textContent = error.message;
      field('save').disabled = field('cancel').disabled = false;
    }
  };
})();
</script>
"""


def render(periods, records, today, ledger_name,
           total=None, filters=None, active=False, options=None, finance=False, board_url=None):
    counted = collections.Counter(r["type_src"] for r in records)
    total = len(records) if total is None else total
    nodate = sum(1 for r in records if r["month"] == "未识别")
    sections = []
    status_name = "发票状态" if finance else "开票状态"
    selected_filters = {key: value for key, value in (filters or {}).items() if value}
    initial_period = len(periods) - 1 if active and finance else 0
    for i, p in enumerate(periods):
        s = p["summary"]
        cls = " active" if i == initial_period else ""
        hint = ('<p class="period-note">%d 条记录缺少可用日期，仅在「全部」中显示。</p>' % nodate
                if nodate and p["label"] != "全部" else "")
        if s["pending_amount"]:
            hint += '<p class="period-note">%d 条待补金额，金额汇总仅含已登记金额。</p>' % s["pending_amount"]
        export = ""
        if finance:
            url = html.escape(EXPORT_ROUTE + "?" + urlencode({**selected_filters, "period": p["key"]}), quote=True)
            export = f'<a class="secondary ghost" href="{url}">导出 Excel</a>'
        sections.append(
            '<section class="period%s" data-period="%d">' % (cls, i) +
            '<div class="cards">' +
            card("票面合计", "¥{:,.2f}".format(s["face"]), prominent=True) +
            card("报销金额", "¥{:,.2f}".format(s["reimb"])) +
            card("不可报销", "¥{:,.2f}".format(s["not_reimb"])) +
            card("记录数", "%d 张" % s["count"]) +
            '</div>' + hint +
            '<div class="grid">' +
            '<div class="panel"><h2>类目分布 <small>按张数</small></h2>' + donut(p["types"]) + '</div>' +
            '<div class="panel"><h2>类目金额 <small>按票面金额</small></h2>' + hbars(p["type_amount"], " 元") + '</div>' +
            '<div class="panel"><h2>所属项目 <small>按张数</small></h2>' + hbars(p["projects"], " 张") + '</div>' +
            '<div class="panel"><h2>所属项目 <small>按票面金额</small></h2>' + hbars(p["project_amount"], " 元") + '</div>' +
            f'<div class="panel"><h2>{status_name} <small>按张数</small></h2>' + hbars(p["status"], " 张") + '</div>' +
            f'<div class="panel"><h2>{status_name} <small>按票面金额</small></h2>' + hbars(p["status_amount"], " 元") + '</div>' +
            '<div class="panel wide"><h2>月度票面金额</h2>' + bars(p["months"], unit=" 元") + '</div>' +
            '<div class="panel wide"><h2>主要销售方 <small>按张数</small></h2>' + hbars(p["sellers"], " 张") + '</div>' +
            '<div class="panel wide"><div class="detail-heading"><h2>逐条明细</h2>' + export +
            '</div>' + detail_table(p["detail"], finance) + '</div>' +
            '</div></section>')

    tabs = ''.join('<button type="button" class="tab%s" data-target="%d" aria-pressed="%s">'
                   '%s <span>%d 张</span></button>'
                   % (" active" if i == initial_period else "", i, "true" if i == initial_period else "false",
                      html.escape(p["label"]), p["summary"]["count"])
                   for i, p in enumerate(periods))
    note = ("费用类目来自台账 %d 条，按关键词推断 %d 条。"
            % (counted.get("台账", 0), counted.get("推断", 0)))
    page = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>发票看板</title>
<style>
{{THEME}}
h2, p { margin: 0 }
.filter-actions { display: flex; align-items: center; flex-wrap: wrap }
.ctl label { display: inline-flex; align-items: center; gap: 6px; color: var(--board-muted); cursor: pointer }
.ctl input { margin: 0; accent-color: var(--board-accent) }
.action, .secondary, .clear {
  display: inline-flex;
  min-height: 38px;
  align-items: center;
  justify-content: center;
  padding: 7px 12px;
  border-radius: 8px;
  font-weight: 600;
  white-space: nowrap;
}
.action:hover { background: #105745 }
.clear:hover { background: var(--board-soft); color: var(--board-accent) }
.filters {
  display: grid;
  grid-template-columns: minmax(0, 1.2fr) repeat(2, minmax(0, 1fr)) minmax(0, 1.6fr) auto;
  gap: 12px;
  align-items: end;
  padding: 14px 16px;
}
.filters label, .drow { display: grid; min-width: 0; gap: 5px; color: var(--board-muted); font-size: 12px }
.filters select, .filters input, .drow input, .drow select {
  width: 100%;
  min-width: 0;
  min-height: 40px;
  border: 1px solid var(--board-line);
  border-radius: 8px;
  padding: 7px 10px;
  font-size: 13px;
  color: var(--board-ink);
}
.filters select, .drow select { padding-right: 27px }
.filter-actions { gap: 4px }
.filters.finance-filters { display: grid; grid-template-columns: minmax(0, 1fr); gap: 12px }
.finance-filter-ranges, .finance-filter-selects, .finance-filter-submit {
  display: grid;
  gap: 12px;
  align-items: end;
}
.finance-filter-ranges { grid-template-columns: repeat(3, minmax(0, 1fr)) }
.finance-filter-selects { grid-template-columns: repeat(4, minmax(0, 1fr)) }
.finance-filter-submit { grid-template-columns: minmax(0, 1fr) minmax(150px, 22%) auto }
.more-filters summary { width: fit-content; cursor: pointer; color: var(--board-accent); font-size: 13px }
.more-filters > div { margin-top: 12px }
#entry-editor [hidden] { display: none }
button.status { min-height: 32px; border: 1px solid currentColor; font-weight: 600 }
button.status::after { content: ""; display: inline-block; width: 5px; height: 5px; margin: 0 2px 3px 8px;
  border: solid currentColor; border-width: 0 1.5px 1.5px 0; transform: rotate(45deg) }
button.status:hover { box-shadow: 0 0 0 2px var(--board-soft) }
.filter-range {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
  margin: 0;
  padding: 0;
  min-width: 0;
  border: 0;
}
.filter-range legend { margin-bottom: 4px; padding: 0; color: var(--board-ink); font-size: 12px }
.filter-range input { padding-inline: 9px }
.detail-heading { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 14px }
.detail-heading h2 { margin: 0 }
.clear { color: var(--board-muted); text-decoration: none }
.tabs { display: flex; gap: 6px; margin: 20px 0 14px; flex-wrap: wrap }
.tab {
  border: 1px solid transparent;
  background: transparent;
  color: var(--board-muted);
  padding: 8px 11px;
  border-radius: 8px;
  font-weight: 600;
}
.tab:hover { background: var(--board-surface) }
.tab.active { background: var(--board-soft); border-color: var(--board-line); color: var(--board-accent) }
.tab span { margin-left: 4px; font-size: 11px; font-weight: 400; white-space: nowrap }
.period { display: none }
.period.active { display: block }
.cards, .grid { display: grid; gap: 14px }
.cards { grid-template-columns: repeat(4, minmax(0, 1fr)); margin-bottom: 14px }
.period-note { margin: 0 0 14px; color: var(--board-muted); font-size: 12px }
.grid { grid-template-columns: repeat(2, minmax(0, 1fr)) }
.panel { min-width: 0; padding: 16px }
.panel.wide { grid-column: 1/-1 }
.panel h2 { margin-bottom: 14px; font-size: 15px }
.panel h2 small { margin-left: 5px; color: var(--board-muted); font-size: 12px; font-weight: 400 }
.chartrow { display: flex; gap: 16px; align-items: center; flex-wrap: wrap }
.chartrow svg { flex: 0 1 auto; max-width: 100%; height: auto; margin-inline: auto }
.chart-scroll { max-width: 100%; overflow-x: auto }
.chart-scroll svg { display: block }
.legend { list-style: none; margin: 0; padding: 0; font-size: 13px; flex: 1 1 170px; min-width: 0 }
.legend li { display: grid; grid-template-columns: 9px minmax(0, 1fr) auto 42px; align-items: center; gap: 7px; padding: 4px 0 }
.legend li > span { overflow-wrap: anywhere }
.legend b, .legend em { font-variant-numeric: tabular-nums; text-align: right }
.legend em { color: var(--board-muted); font-style: normal; font-size: 12px }
.dot { width: 9px; height: 9px; border-radius: 3px }
.hbar { display: grid; grid-template-columns: minmax(0, 1fr) minmax(30px, 1.6fr) minmax(5em, auto); align-items: center; gap: 10px; padding: 6px 0; font-size: 13px }
.hlabel { overflow: hidden; text-overflow: ellipsis; white-space: nowrap }
.htrack { background: #edf2ed; border-radius: 8px; height: 8px; overflow: hidden }
.hfill { display: block; height: 100%; border-radius: 8px }
.hvalue { color: var(--board-muted); text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap }
.empty {
  display: grid;
  place-items: center;
  min-height: 84px;
  border: 1px dashed var(--board-line);
  border-radius: 8px;
  color: var(--board-muted);
  background: #f7f9f6;
}
table.detail { min-width: 860px }
.detail th:nth-child(1), .detail th.amount-heading, .detail td.num { text-align: right }
.detail td.num, .detail td.mono { font-variant-numeric: tabular-nums; white-space: nowrap }
.detail td.mono { color: var(--board-muted) }
.detail td.detail-text { overflow-wrap: anywhere }
.status {
  display: inline-block;
  border-radius: 6px;
  padding: 2px 7px;
  background: #edf2ed;
  color: #475569;
  font-size: 12px;
  white-space: nowrap;
}
.status.pending { background: #fff3d9; color: #79470c }
.status.issued { background: #e6f0ff; color: #1e50a7 }
.status.submitted { background: #efeafd; color: #5c3a99 }
.status.paid { background: #e0f4ea; color: #196441 }
.status.blocked { background: #fce9e9; color: #96343e }
footer { padding-block: 18px 32px; color: var(--board-muted); font-size: 12px }
.edit-actions { white-space: nowrap }
.edit-actions button { background: transparent; color: var(--board-accent); padding: 6px; border: 0; cursor: pointer }
.edit-actions button:hover { text-decoration: underline }
#edit-error { color: #96343e }
#manual-dialog { box-shadow: 0 18px 55px #172c2726 }
#manual-dialog h2 { font-size: 20px }
.dhint { margin: 6px 0 16px; color: var(--board-muted); font-size: 12px }
.drow { margin-bottom: 11px }
.drow2 { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px }
.dactions { display: flex; gap: 8px; justify-content: flex-end; padding-top: 3px }
@media (max-width: 850px) {
  .filters { grid-template-columns: repeat(2, minmax(0, 1fr)) }
  .filter-actions { grid-column: 1/-1 }
  .finance-filter-ranges { grid-template-columns: repeat(2, minmax(0, 1fr)) }
  .finance-filter-selects { grid-template-columns: repeat(2, minmax(0, 1fr)) }
  .finance-filter-submit { grid-template-columns: minmax(0, 1fr) minmax(115px, 28%) }
  .finance-filter-submit .filter-actions { justify-content: flex-start }
}
@media (max-width: 650px) {
  .cards { grid-template-columns: repeat(2, minmax(0, 1fr)) }
  .grid { grid-template-columns: minmax(0, 1fr) }
  .finance-filter-ranges { grid-template-columns: minmax(0, 1fr) }
}
@media (max-width: 380px) {
  .drow2 { grid-template-columns: minmax(0, 1fr); gap: 0 }
}
@media (max-width: 340px) {
  .filters { grid-template-columns: minmax(0, 1fr) }
}
</style></head>
<body>
<header class="board-head board-shell">
  <div class="top">
    <div>
      <h1>报销台账</h1>
      <div class="meta">数据源：{{LEDGER}} ｜ 生成时间：{{TIME}} ｜ 台账共 {{COUNT}} 条{{FILTERED}}</div>
    </div>
    <div class="ctl">
      <button class="action" id="board-manual" type="button" aria-haspopup="dialog">登记支出</button>
      <button class="secondary ghost" id="board-refresh" type="button">刷新</button>
      <label><input type="checkbox" id="board-auto"> 每 60 秒刷新</label>
    </div>
  </div>
</header>
<main class="board-shell">
  {{FILTERS}}
  <div class="tabs" role="group" aria-label="记录周期"{{FILTERED_TABS}}>{{TABS}}</div>
  {{SECTIONS}}
</main>
<footer class="board-shell">{{NOTE}}</footer>
<script>
{{LEDGER_WRITE}}
(function(){
  var scope = document.body.dataset.viewer || '';
  var KEY_TAB = 'pi-board-period' + scope, KEY_AUTO = 'pi-board-auto' + scope;
  function showTab(name){
    var btn = document.querySelector('.tab[data-target="' + name + '"]');
    if(!btn) return;
    document.querySelectorAll('.tab').forEach(function(b){
      b.classList.toggle('active', b === btn);
      b.setAttribute('aria-pressed', b === btn ? 'true' : 'false');
    });
    document.querySelectorAll('.period').forEach(function(p){p.classList.remove('active')});
    var sec = document.querySelector('.period[data-period="' + name + '"]');
    if(sec) sec.classList.add('active');
  }
  document.querySelectorAll('.tab').forEach(function(btn){
    btn.addEventListener('click', function(){
      showTab(btn.dataset.target);
      try{localStorage.setItem(KEY_TAB, btn.dataset.target)}catch(e){}
    });
  });
  var saved = null;
  try{saved = localStorage.getItem(KEY_TAB)}catch(e){}
  if(!saved && location.hash) saved = location.hash.slice(1);
  if(saved && !document.querySelector('[data-filtered-tabs]')) showTab(saved);

  var btn = document.getElementById('board-refresh');
  if(btn) btn.addEventListener('click', function(){ location.reload() });

  var auto = document.getElementById('board-auto');
  if(auto){
    var on = false;
    try{on = localStorage.getItem(KEY_AUTO) === '1'}catch(e){}
    auto.checked = on;
    if(on) setInterval(function(){ if(!document.querySelector('dialog[open]')) location.reload() }, 60000);
    auto.addEventListener('change', function(){
      try{localStorage.setItem(KEY_AUTO, auto.checked ? '1' : '0')}catch(e){}
      if(auto.checked) location.reload();
    });
  }

  function bindManual(){
    var dlg = document.getElementById('manual-dialog');
    if(!dlg) return;
    document.getElementById('board-manual').addEventListener('click', function(){
      dlg.showModal();
    });
    document.getElementById('manual-cancel').addEventListener('click', function(){
      dlg.close();
    });
    document.getElementById('manual-save').addEventListener('click', function(){
      var body = {
        content: document.getElementById('mf-content').value.trim(),
        amount: document.getElementById('mf-amount').value.trim(),
        project: document.getElementById('mf-project').value.trim(),
        category: document.getElementById('mf-category').value,
        date: document.getElementById('mf-date').value.trim(),
        seller: document.getElementById('mf-seller').value.trim(),
        invoice_no: document.getElementById('mf-no').value.trim(),
        applicant: document.getElementById('mf-applicant').value.trim()
      };
      if (!body.content) { alert('报销内容必填'); return; }
      if (body.amount && !(Number(body.amount) > 0)) { alert('票面金额必须大于 0'); return; }
      ledgerWrite('{{REGISTER_URL}}', 'POST', body)
        .then(function(result){
          var rep = result.report || {};
          var msg = '已登记 ' + (rep['新增张数'] || 0) + ' 条';
          if ((rep['待复核'] || []).length) msg += '（' + rep['待复核'].length + ' 条待验票/待复核）';
          if ((rep['已存在跳过'] || []).length) msg += '，' + (rep['已存在跳过'].length) + ' 条重复被跳过';
          alert(msg);
          location.reload();
        })
        .catch(function(error){ alert(error.message || '网络错误，请重试'); });
    });
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', bindManual);
  } else {
    bindManual();
  }
})();
</script>

<dialog id="manual-dialog" aria-labelledby="manual-heading" aria-describedby="manual-hint">
  <h2 id="manual-heading">登记支出</h2>
  <p class="dhint" id="manual-hint">可以先登记后补票。拿到发票后，可请报销归档智能体核验并归档。</p>
  <div class="drow"><label for="mf-content">报销内容 *</label><input id="mf-content" maxlength="200" placeholder="如：11 月云服务器续费" required></div>
  <div class="drow2">
    <div class="drow"><label for="mf-amount">票面金额（元）</label><input id="mf-amount" type="number" step="0.01" min="0.01" placeholder="未知时留空"></div>
    <div class="drow"><label for="mf-category">类目</label>
      <select id="mf-category">{{CATEGORY_OPTIONS}}</select></div>
  </div>
  <div class="drow2">
    <div class="drow"><label for="mf-project">所属项目（留空记为公共）</label><input id="mf-project" maxlength="60" list="mf-projects"><datalist id="mf-projects">{{PROJECT_OPTIONS}}</datalist></div>
    <div class="drow"><label for="mf-date">开票日期</label><input id="mf-date" type="date"></div>
  </div>
  <div class="drow2">
    <div class="drow"><label for="mf-seller">销售方</label><input id="mf-seller" maxlength="100"></div>
    <div class="drow"><label for="mf-no">发票号码</label><input id="mf-no" maxlength="60"></div>
  </div>
  <div class="drow"><label for="mf-applicant">报销申请人（留空记为待确认）</label><input id="mf-applicant" maxlength="40"></div>
  <div class="dactions">
    <button type="button" class="secondary ghost" id="manual-cancel">取消</button>
    <button type="button" class="action" id="manual-save">登记</button>
  </div>
</dialog>
{{EDIT_DIALOG}}
</body></html>
"""
    page = page.replace("{{LEDGER_WRITE}}", LEDGER_WRITE)
    page = page.replace("{{EDIT_DIALOG}}", EDIT_DIALOG if finance else "")
    filtered = "" if not active else "，筛选后 %d 条" % len(records)
    if finance:
        form = finance_filter_form(filters, options, board_url or "/docs/finance")
    else:
        form = filter_form(filters, options or {}, active, "/docs")
    page = (page.replace("{{THEME}}", DASHBOARD_THEME_CSS)
                .replace("{{LEDGER}}", html.escape(ledger_name))
                .replace("{{TIME}}", dt.datetime.now().strftime("%Y-%m-%d %H:%M"))
                .replace("{{COUNT}}", str(total))
                .replace("{{FILTERED}}", filtered)
                .replace("{{FILTERS}}", form)
                .replace("{{FILTERED_TABS}}", " data-filtered-tabs" if finance and active else "")
                .replace("{{REGISTER_URL}}", "/docs/api/finance/register" if finance else "/docs/api/ledger-entries")
                .replace("{{TABS}}", tabs)
                .replace("{{SECTIONS}}", ''.join(sections))
                .replace("{{NOTE}}", note))
    cats = ['<option value="">不指定（自动归口）</option>']
    cats += ['<option value="%s">%s</option>' % (c, c) for c in CATEGORY_ORDER]
    projects = "".join('<option value="%s"></option>' % html.escape(p)
                       for p in (options or {}).get("project", []))
    page = (page.replace("{{CATEGORY_OPTIONS}}", "".join(cats))
                .replace("{{PROJECT_OPTIONS}}", projects))
    return page


def build(ledger_path, sheet="明细", today=None, filters=None):
    """读台账，返回 (页面 HTML, 数据 dict)。供 CLI 和在线服务共用。

    filters 为 {project,type,status,q}；筛选只影响页面展示，页头仍给出全量条数，
    下拉选项也用全量取值（用筛后集合会让选项自己缩水）。
    """
    return build_records(load_records(ledger_path, sheet), os.path.basename(ledger_path), today, filters)


def build_records(all_records, source_name, today=None, filters=None, finance=False, board_url=None):
    keys = FINANCE_FILTER_KEYS if finance else FILTER_KEYS
    filters = {k: ((filters or {}).get(k) or "").strip() for k in keys}
    active = any(filters.values())
    records = apply_filters(all_records, filters) if active else all_records
    options = {key: sorted({r[key] for r in all_records if r[key]})
               for key in ("project", "type", "status", "batch", "applicant")}
    today = today or dt.date.today()
    periods = compute_periods(records, today)
    page = render(periods, records, today, source_name,
                  total=len(all_records), filters=filters, active=active, options=options, finance=finance,
                  board_url=board_url)
    data = {"generated": today.isoformat(), "periods": periods, "records": records,
            "filters": filters, "total": len(all_records)}
    return page, data


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ledger", required=True, help="报销台账 xlsx 路径")
    ap.add_argument("--out", required=True, help="输出目录")
    ap.add_argument("--sheet", default="明细")
    args = ap.parse_args()

    page, data = build(args.ledger, args.sheet)
    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, "index.html"), "w", encoding="utf-8") as fh:
        fh.write(page)
    with open(os.path.join(args.out, "data.json"), "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    print(json.dumps({"out": args.out, "records": len(data["records"]),
                      "periods": [p["label"] for p in data["periods"]]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
