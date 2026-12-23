#!/usr/bin/env python3
"""发票 → 报销台账（Excel）工具。

子命令：
  extract  识别发票文件（PDF / 图片 / 文件夹），输出 JSON，不写台账
  add      识别并写入台账：复制归档到 <项目>/YYYY.MM、按发票号码查重、追加明细（自动盖「记录时间」）
  update   按提交批次 / 发票号码 / 序号（可限定项目）更新开票状态、可报销情况或记录时间（不改金额）
  export   按项目和/或月份导出单独的 Excel
  summary  打印台账汇总（按项目、按月、按开票状态）与校验结果
  recategorize  把「类目」列按费用类型口径重新归口（不改金额）

依赖：openpyxl；PDF 文本层用 pdfplumber（缺失时退回 pdftotext 命令）；
扫描件 / 图片 OCR 用 pypdfium2 + rapidocr_onnxruntime（可选，缺失时标记“未识别”）。
兼容 Python 3.8+。
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import tempfile
import subprocess
import sys

try:
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
except ImportError:  # pragma: no cover
    sys.exit("缺少 openpyxl：python3 -m pip install --user openpyxl")

COLUMNS = [
    "序号", "报销申请人", "所属项目", "类目", "归档月份", "开票日期", "记录时间", "报销内容", "销售方", "发票号码",
    "票面金额", "报销金额", "不可报销金额", "报销情况", "开票状态", "不可报销原因",
    "提交批次", "提交日期", "到账日期", "凭证文件", "备注",
]
COL = {name: i + 1 for i, name in enumerate(COLUMNS)}
MONEY_COLS = ("票面金额", "报销金额", "不可报销金额")
DETAIL = "明细"
MONTHLY = "月度汇总"
BY_PROJECT = "项目汇总"
TOTAL_LABEL = "合计"
OPEN_STATUS = ("待开票", "已开票", "提交报销", "已报销", "无法开票")
# 旧台账（列名还叫「报销进度」）的取值映射，open_ledger 打开时自动升级
LEGACY_STATUS = {"待提交": "已开票", "已提交": "提交报销", "已到账": "已报销"}
# 加「记录时间」之前的列结构，两种：新版（开票状态）与更旧的（报销进度）
PRE_RECORDED_COLUMNS = [n for n in COLUMNS if n != "记录时间"]
LEGACY_COLUMNS = [("报销进度" if name == "开票状态" else name) for name in PRE_RECORDED_COLUMNS]
STATUS = ("可报销", "不可报销")
# 「类目」列唯一口径：费用类型。发票抬头识别出的税收分类（如“生物化学制品”）由
# normalize_category 归到这十个之一，归不进去的记「其他」。
CATEGORY_TYPES = ("试剂", "耗材", "交通", "住宿", "会议", "订阅", "API", "办公", "印刷", "其他")
CATEGORY_RULES = (
    ("试剂", ("试剂", "生物化学", "化学", "培养基", "抗体", "酶", "引物", "寡核苷酸")),
    ("耗材", ("耗材", "塑料", "实验器材", "器材", "枪头", "离心管", "培养皿", "移液")),
    ("交通", ("运输", "交通", "客运", "铁路", "航空", "车票", "打车", "出租车", "机票")),
    ("住宿", ("住宿", "酒店", "宾馆", "旅馆")),
    ("会议", ("会议", "会展", "注册费", "协会")),
    ("订阅", ("订阅", "会员", "软件", "数据库")),
    ("API", ("api", "云计算", "信息服务", "技术服务", "token", "模型")),
    ("办公", ("办公", "文具", "办公用品")),
    ("印刷", ("印刷", "打印", "复印", "出版", "制版")),
)
PENDING_NOTE = "待验票：尚未收到发票原件"
VERIFY_NOTE = "验票不一致，请人工复核："
# 「无法开票」时若没给具体原因，写这句，别让「不可报销原因」列空着
NO_INVOICE_REASON = "商家/平台无法开票（待补充）"
# 没说明确项目时（公共支出）在「所属项目」列和归档目录用的名字
DEFAULT_PROJECT = "公共"
PDF_EXT = (".pdf",)
IMG_EXT = (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp")

# 平台按北京时间记账；执行容器（runtime）的 TZ 可能是 UTC，所以显式带 +08:00。
TZ_OFFSET = dt.timedelta(hours=8)


def _now():
    return dt.datetime.now(dt.timezone(TZ_OFFSET))


def _today():
    return _now().date().isoformat()


def _stamp():
    """记录时间：登记这一刻的北京时间，精确到分钟。"""
    return _now().strftime("%Y-%m-%d %H:%M")


# ---------------------------------------------------------------- 文本获取
def pdf_pages_text(path):
    """返回每页文本列表；优先 pdfplumber，其次 pdftotext。"""
    try:
        import pdfplumber
        with pdfplumber.open(path) as pdf:
            return [(p.extract_text() or "") for p in pdf.pages]
    except ImportError:
        pass
    if shutil.which("pdftotext"):
        out = subprocess.run(["pdftotext", "-layout", path, "-"],
                             capture_output=True, text=True).stdout
        return out.split("\f")
    raise RuntimeError("没有可用的 PDF 文本抽取工具（pdfplumber / pdftotext）")


_ocr_engine = None


def _ocr():
    global _ocr_engine
    if _ocr_engine is None:
        from rapidocr_onnxruntime import RapidOCR  # 可选依赖
        _ocr_engine = RapidOCR()
    return _ocr_engine


def ocr_image(img):
    """img: 文件路径或 PIL.Image。按行从上到下拼接 OCR 结果。"""
    try:
        engine = _ocr()
    except ImportError:
        return None
    if not isinstance(img, str):
        import numpy as np
        img = np.array(img.convert("RGB"))
    result, _ = engine(img)
    if not result:
        return ""
    # result: [[box, text, score], ...]；按纵坐标聚成行
    items = sorted(((b[0][1], b[0][0], t) for b, t, _ in result))
    lines, cur, cur_y = [], [], None
    for y, x, t in items:
        if cur_y is not None and abs(y - cur_y) > 12:
            lines.append(" ".join(s for _, s in sorted(cur)))
            cur, cur_y = [], None
        if cur_y is None:
            cur_y = y
        cur.append((x, t))
    if cur:
        lines.append(" ".join(s for _, s in sorted(cur)))
    return "\n".join(lines)


def ocr_pdf(path):
    try:
        import pypdfium2 as pdfium
    except ImportError:
        return None
    pages = []
    pdf = pdfium.PdfDocument(path)
    for i in range(len(pdf)):
        img = pdf[i].render(scale=3).to_pil()
        text = ocr_image(img)
        if text is None:
            return None
        pages.append(text)
    return pages


# ---------------------------------------------------------------- 字段解析
def _money(s):
    try:
        return round(float(s.replace(",", "").replace("，", "")), 2)
    except (AttributeError, ValueError):
        return None


def _date(s):
    m = re.search(r"(\d{4})\s*[年\-/.]\s*(\d{1,2})\s*[月\-/.]\s*(\d{1,2})", s or "")
    if not m:
        return None
    try:
        return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
    except ValueError:
        return None


def parse_invoice_text(text):
    """从发票文本中抽取字段。识别不到的字段为 None。"""
    t = text.replace("：", ":").replace("（", "(").replace("）", ")").replace("￥", "¥")
    flat = re.sub(r"[ \t]+", " ", t)
    f = {}
    m = re.search(r"发\s*票\s*号\s*码\s*:?\s*(\d{8,20})", flat)
    f["发票号码"] = m.group(1) if m else None
    m = re.search(r"发\s*票\s*代\s*码\s*:?\s*(\d{10,12})", flat)
    f["发票代码"] = m.group(1) if m else None
    m = re.search(r"开\s*票\s*日\s*期\s*:?\s*([0-9年月日\-/. ]{8,16})", flat)
    f["开票日期"] = _date(m.group(1)) if m else None

    names = re.findall(r"名\s*称\s*:\s*([^\s:]+?)(?=\s|$|销|统一|纳税)", flat)
    f["购买方"] = names[0] if len(names) >= 1 else None
    f["销售方"] = names[1] if len(names) >= 2 else None
    ids = re.findall(r"(?:纳税人识别号|统一社会信用代码)[^:\n]*:\s*([0-9A-Z]{15,20})", flat)
    f["购买方税号"] = ids[0] if len(ids) >= 1 else None
    f["销售方税号"] = ids[1] if len(ids) >= 2 else None

    m = re.search(r"小\s*写\s*\)?\s*¥?\s*([\d,]+\.\d{2})", flat)
    f["价税合计"] = _money(m.group(1)) if m else None
    m = re.search(r"合\s*计\s*¥?\s*([\d,]+\.\d{2})\s*¥?\s*([\d,]+\.\d{2}|\*+)?", flat)
    f["不含税金额"] = _money(m.group(1)) if m else None
    f["税额"] = _money(m.group(2)) if m and m.group(2) and "*" not in m.group(2) else (0.0 if m else None)
    if f["价税合计"] is None and f["不含税金额"] is not None:
        f["价税合计"] = round(f["不含税金额"] + (f["税额"] or 0), 2)

    items = re.findall(r"\*([^*\n]{1,20})\*\s*([^\s\d¥]{1,40})", t)
    f["项目"] = "；".join(dict.fromkeys(f"{a}-{b}" for a, b in items)) or None
    f["类目"] = items[0][0] if items else None  # 税收分类，如“生物化学制品”
    m = re.search(r"([^\s\n]{0,12}(?:电子发票|增值税[^\s\n]{0,8}发票)[^\s\n]{0,8})", t)
    f["发票类型"] = m.group(1) if m else None

    required = ("发票号码", "开票日期", "价税合计", "销售方")
    f["缺失字段"] = [k for k in required if not f.get(k)]
    if f["价税合计"] is not None and f["不含税金额"] is not None:
        if abs(f["不含税金额"] + (f["税额"] or 0) - f["价税合计"]) > 0.011:
            f["缺失字段"].append("金额不平衡")
    return f


def normalize_category(raw):
    """把税收分类 / 项目名归到「类目」口径（费用类型）；已在该口径内的原样返回，归不进去返回 None。"""
    if not raw:
        return None
    text = str(raw).strip()
    if text in CATEGORY_TYPES:
        return text
    low = text.lower()
    for name, keys in CATEGORY_RULES:
        if any(k in low for k in keys):
            return name
    return None


def extract_file(path):
    """返回该文件中识别出的发票列表（一个 PDF 多张发票时逐张返回）。"""
    ext = os.path.splitext(path)[1].lower()
    source = "text"
    if ext in PDF_EXT:
        pages = pdf_pages_text(path)
        if sum(len(p.strip()) for p in pages) < 30:  # 无文本层
            pages, source = ocr_pdf(path), "ocr"
    elif ext in IMG_EXT:
        txt = ocr_image(path)
        pages, source = (None if txt is None else [txt]), "ocr"
    else:
        return []
    if pages is None:
        return [{"文件": path, "识别方式": "ocr不可用", "缺失字段": ["全部"], "可信": False}]

    # 一个 PDF 多张发票：每出现一次“发票号码”就切一张
    chunks, buf = [], ""
    for p in pages:
        if buf and re.search(r"发\s*票\s*号\s*码", p) and re.search(r"发\s*票\s*号\s*码", buf):
            chunks.append(buf)
            buf = p
        else:
            buf = (buf + "\n" + p) if buf else p
    if buf:
        chunks.append(buf)
    results = []
    for i, c in enumerate(chunks):
        f = parse_invoice_text(c)
        f["文件"] = path
        f["页内序号"] = i + 1 if len(chunks) > 1 else None
        f["识别方式"] = source
        f["可信"] = not f["缺失字段"]
        results.append(f)
    return results


def collect_files(paths):
    out = []
    for p in paths:
        if os.path.isdir(p):
            for root, _, files in os.walk(p):
                for name in sorted(files):
                    if name.lower().endswith(PDF_EXT + IMG_EXT) and not name.startswith("."):
                        out.append(os.path.join(root, name))
        elif os.path.isfile(p):
            out.append(p)
        else:
            print(f"[跳过] 不存在：{p}", file=sys.stderr)
    return out


# ---------------------------------------------------------------- 脱敏
_SENSITIVE = [
    (re.compile(r"(?<!\d)(\d{6})(\d{8})(\d{3}[\dXx])(?!\d)"), r"\1********\3"),  # 身份证
    (re.compile(r"(?<!\d)(1[3-9]\d)(\d{4})(\d{4})(?!\d)"), r"\1****\3"),          # 手机号
    (re.compile(r"(?<!\d)(\d{4})\d{8,15}(\d{4})(?!\d)"), r"\1********\2"),         # 银行卡/账号
]


def mask(s):
    if not isinstance(s, str):
        return s
    for pat, rep in _SENSITIVE:
        s = pat.sub(rep, s)
    return s


# ---------------------------------------------------------------- 台账读写
def migrate_status_column(ws):
    """旧台账升级：把「报销进度」列改名「开票状态」，旧取值按 LEGACY_STATUS 映射。

    调用方须保证此时列位置已是新结构（migrate_columns 已插过「记录时间」列）。
    """
    ws.cell(1, COL["开票状态"], "开票状态")
    for r in range(2, ws.max_row + 1):
        cell = ws.cell(r, COL["开票状态"])
        if cell.value in LEGACY_STATUS:
            cell.value = LEGACY_STATUS[cell.value]


def migrate_columns(ws, legacy_status=False):
    """旧台账升级：在第 7 列插入「记录时间」，老行留空（不伪造写入时间）。

    insert_cols 不会平移公式，但所有写盘路径都会先删合计行再重建汇总，公式由
    rebuild_summaries 动态按列名重建，所以插列安全。legacy_status 为真时，插列后
    再把「报销进度」升级成「开票状态」。
    """
    ws.insert_cols(COL["记录时间"])
    head = ws.cell(1, COL["记录时间"], "记录时间")
    head.font = Font(bold=True)
    head.fill = PatternFill("solid", fgColor="DDEBF7")
    head.alignment = Alignment(horizontal="center")
    ws.column_dimensions[get_column_letter(COL["记录时间"])].width = 16
    if legacy_status:
        migrate_status_column(ws)


def open_ledger(path):
    if os.path.exists(path):
        wb = openpyxl.load_workbook(path)
        if DETAIL not in wb.sheetnames:
            sys.exit(f"台账 {path} 中没有“{DETAIL}”工作表，拒绝写入")
        ws = wb[DETAIL]
        header = [c.value for c in ws[1]]
        n = len(PRE_RECORDED_COLUMNS)
        if header[:len(COLUMNS)] == COLUMNS:
            pass
        elif header[:n] in (PRE_RECORDED_COLUMNS, LEGACY_COLUMNS):
            migrate_columns(ws, legacy_status=(header[:n] == LEGACY_COLUMNS))
        else:
            sys.exit(f"台账列与约定不一致，拒绝写入。现有列：{header}")
        return wb
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = DETAIL
    ws.append(COLUMNS)
    widths = [6, 10, 24, 12, 9, 11, 16, 30, 26, 22, 11, 11, 12, 10, 9, 20, 14, 11, 11, 40, 20]
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    for c in ws[1]:
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="DDEBF7")
        c.alignment = Alignment(horizontal="center")
    ws.freeze_panes = "A2"
    return wb


def data_rows(ws):
    """返回 [(行号, {列名: 值})]，跳过表头和合计行。"""
    rows = []
    for r in range(2, ws.max_row + 1):
        first = ws.cell(r, 1).value
        if first is None and ws.cell(r, COL["发票号码"]).value is None:
            continue
        if first == TOTAL_LABEL:
            continue
        rows.append((r, {name: ws.cell(r, COL[name]).value for name in COLUMNS}))
    return rows


def remove_total_rows(ws):
    for r in range(ws.max_row, 1, -1):
        if ws.cell(r, 1).value == TOTAL_LABEL:
            ws.delete_rows(r)


def write_total_row(ws):
    rows = data_rows(ws)
    last = rows[-1][0] if rows else 1
    r = last + 1
    ws.cell(r, 1, TOTAL_LABEL).font = Font(bold=True)
    for name in MONEY_COLS:
        L = get_column_letter(COL[name])
        c = ws.cell(r, COL[name], f"=SUM({L}2:{L}{last})" if rows else 0)
        c.font = Font(bold=True)
        c.number_format = "0.00"


def _rebuild_summary(wb, title, key):
    """按 key 列（归档月份 / 所属项目）分组汇总，全部用公式，Excel 中手改明细后自动更新。"""
    if title in wb.sheetnames:
        del wb[title]
    ws = wb.create_sheet(title)
    head = [key, "张数", "票面金额", "报销金额", "不可报销金额"] + [f"{s}金额" for s in OPEN_STATUS]
    ws.append(head)
    for c in ws[1]:
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="DDEBF7")
    keys = sorted({str(v[key]) for _, v in data_rows(wb[DETAIL]) if v[key]})
    d = f"'{DETAIL}'!"
    kcol = get_column_letter(COL[key])
    pcol = get_column_letter(COL["开票状态"])
    krng = f"{d}${kcol}:${kcol}"
    rng = lambda name: f"{d}${get_column_letter(COL[name])}:${get_column_letter(COL[name])}"
    for i, k in enumerate(keys, start=2):
        ws.cell(i, 1, k).data_type = "s"
        ws.cell(i, 2, f'=COUNTIFS({krng},A{i},{d}$A:$A,"<>{TOTAL_LABEL}")')
        ws.cell(i, 3, f"=SUMIFS({rng('票面金额')},{krng},A{i})")
        ws.cell(i, 4, f"=SUMIFS({rng('报销金额')},{krng},A{i})")
        ws.cell(i, 5, f"=SUMIFS({rng('不可报销金额')},{krng},A{i})")
        for j, p in enumerate(OPEN_STATUS):
            ws.cell(i, 6 + j, f'=SUMIFS({rng("报销金额")},{krng},A{i},{d}${pcol}:${pcol},"{p}")')
    n = len(keys) + 2
    ws.cell(n, 1, TOTAL_LABEL).font = Font(bold=True)
    for c in range(2, len(head) + 1):
        L = get_column_letter(c)
        ws.cell(n, c, f"=SUM({L}2:{L}{n - 1})" if keys else 0).font = Font(bold=True)
    for c in range(3, len(head) + 1):
        for r in range(2, n + 1):
            ws.cell(r, c).number_format = "0.00"
    for i, w in enumerate([24 if key == "所属项目" else 10, 6, 12, 12, 13] + [12] * len(OPEN_STATUS), 1):
        ws.column_dimensions[get_column_letter(i)].width = w


def rebuild_summaries(wb):
    _rebuild_summary(wb, MONTHLY, "归档月份")
    _rebuild_summary(wb, BY_PROJECT, "所属项目")


def save(wb, path):
    tmp = path + ".tmp.xlsx"
    wb.save(tmp)
    if os.path.exists(path):
        shutil.copy2(path, path + ".bak")  # 写入前保留上一版
    os.replace(tmp, path)


# ---------------------------------------------------------------- 归档
def sha1(path):
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def safe_dirname(name):
    """项目名用作目录名：去掉路径分隔符和首尾空白，防止跳出归档目录。"""
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", str(name)).strip(" .")
    return name or "未指定项目"


def archive_copy(src, root, month):
    if not re.fullmatch(r"\d{4}\.(?:0[1-9]|1[0-2])|未识别日期", month):
        raise ValueError("归档月份无效")
    dest_dir = os.path.join(os.path.abspath(root), month)
    if os.path.realpath(dest_dir) != dest_dir:
        raise ValueError("归档目录不可使用符号链接")
    os.makedirs(dest_dir, exist_ok=True)
    base, ext = os.path.splitext(os.path.basename(src))
    digest = sha1(src)
    fd, temporary = tempfile.mkstemp(dir=dest_dir)
    os.close(fd)
    try:
        shutil.copy2(src, temporary)
        n = 1
        while True:
            name = f"{base}{'' if n == 1 else '_' + str(n)}{ext}"
            dest = os.path.join(dest_dir, name)
            try:
                os.link(temporary, dest)
                return dest
            except FileExistsError:
                if not os.path.islink(dest) and os.path.isfile(dest) and sha1(dest) == digest:
                    return dest
                n += 1
    finally:
        os.unlink(temporary)


# ---------------------------------------------------------------- 查重键
def _clean(value):
    return "" if value is None else str(value).strip()


def _alt_key(basename, date, total):
    """带文件的行（识别不出发票号码）的查重键：文件名 + 开票日期 + 票面金额。

    写台账时缺失字段会落成“未识别”/空，而识别结果是 None，两侧要归一化后再比，
    否则同一张识别不了的图片每次提交都会被当成新发票重复入账。
    """
    day = _clean(date)
    money = None if total in (None, "") else round(float(total), 2)
    return (str(basename or ""), "" if day in ("", "未识别") else day, money)


def _manual_key(project, content, total):
    """口头登记（没有发票原件、没有发票号码）的查重键：同项目 + 同报销内容 + 同票面金额。

    这类行补挂发票后号码才落库，所以不能靠发票号码查重；开票日期也可能在验票时才填上，
    所以日期不进键。报销内容要写到能区分的粒度（如带上月份或用途），否则两笔同额采购会被判为重复。
    """
    money = None if total in (None, "") else round(float(total), 2)
    return (str(project or ""), str(content or ""), money)


# ---------------------------------------------------------------- 子命令
def cmd_extract(a):
    out = []
    for p in collect_files(a.paths):
        out.extend(extract_file(p))
    print(json.dumps(out, ensure_ascii=False, indent=2))


def expense_row(a, f, next_no, project, content, arch):
    date = f.get("开票日期")
    month = date[:7].replace("-", ".") if date else "未识别日期"
    no = f.get("发票号码")
    total = f.get("价税合计")
    bad = bool(a.not_reimbursable)
    notes = []
    if not arch:
        notes.append(PENDING_NOTE)
    if not f.get("可信"):
        notes.append("待人工复核：" + "、".join(f.get("缺失字段") or []))
    if f.get("识别方式") == "ocr":
        notes.append("待人工复核：OCR 识别，请核对金额与日期")
    row = {
        "序号": next_no,
        "报销申请人": a.applicant or "待确认",
        "所属项目": project,
        "类目": normalize_category(a.category) or normalize_category(f.get("类目")) or "其他",
        "归档月份": month,
        "开票日期": date or "未识别",
        "记录时间": _stamp(),
        "报销内容": content,
        "销售方": f.get("销售方") or "未识别",
        "发票号码": no or "未识别",
        "票面金额": total,
        "报销金额": (0.0 if bad else total) if total is not None else None,
        "不可报销金额": (total if bad else 0.0) if total is not None else None,
        "报销情况": "不可报销" if bad else "可报销",
        "开票状态": "已开票" if arch else "待开票",
        "不可报销原因": a.not_reimbursable or "",
        "提交批次": a.batch or "",
        "提交日期": "",
        "到账日期": "",
        "凭证文件": arch,
        "备注": mask("；".join(notes)),
    }
    return row


def cmd_add(a):
    root = a.root
    ledger = a.ledger or os.path.join(root, "报销台账.xlsx")
    project = a.project or DEFAULT_PROJECT  # 没说明确项目 = 公共支出
    os.makedirs(root, exist_ok=True)

    invoices = []
    if a.json:
        with open(a.json, encoding="utf-8") as fh:
            invoices = json.load(fh)  # 人工补录：字段同 extract 输出
        for f in invoices:
            f.setdefault("识别方式", "人工补录")
            f["缺失字段"] = [k for k in ("发票号码", "开票日期", "价税合计", "销售方") if not f.get(k)]
            f["可信"] = not f["缺失字段"]
    for p in collect_files(a.paths):
        invoices.extend(extract_file(p))

    wb = open_ledger(ledger)
    ws = wb[DETAIL]
    existing = data_rows(ws)
    seen_no = {str(v["发票号码"]): (v["序号"], v["所属项目"]) for _, v in existing
               if v["发票号码"] and v["发票号码"] != "未识别"}
    seen_alt = {}
    for _, v in existing:
        seen_alt.setdefault(_alt_key(os.path.basename(str(v["凭证文件"] or "")), v["开票日期"], v["票面金额"]),
                            (v["序号"], v["所属项目"]))
    seen_manual = {}
    for _, v in existing:
        seen_manual.setdefault(_manual_key(v["所属项目"], v["报销内容"], v["票面金额"]), (v["序号"], v["所属项目"]))
    next_no = max([int(v["序号"]) for _, v in existing if str(v["序号"]).isdigit()] or [0]) + 1

    remove_total_rows(ws)
    added, skipped, review = [], [], []
    for f in invoices:
        no = f.get("发票号码")
        src = f.get("文件")
        content = mask(a.content or f.get("项目") or "未识别")
        alt = _alt_key(os.path.basename(src or ""), f.get("开票日期"), f.get("价税合计"))
        manual = _manual_key(project, content, f.get("价税合计"))
        why = None
        if no and no in seen_no:
            why = {"序号": seen_no[no][0], "所属项目": seen_no[no][1], "依据": "发票号码"}
        elif not no and src and alt in seen_alt:
            why = {"序号": seen_alt[alt][0], "所属项目": seen_alt[alt][1],
                   "依据": "同一文件（文件名+开票日期+票面金额）"}
        elif not no and not src and manual in seen_manual:
            why = {"序号": seen_manual[manual][0], "所属项目": seen_manual[manual][1],
                   "依据": "同项目+同报销内容+同票面金额"}
        if why is not None:
            f["已登记于"] = why
            skipped.append(f)
            continue
        date = f.get("开票日期")
        month = date[:7].replace("-", ".") if date else "未识别日期"
        proj_dir = os.path.join(root, safe_dirname(project))
        arch = archive_copy(f["文件"], proj_dir, month) if f.get("文件") and os.path.exists(f["文件"]) else (f.get("文件") or "")
        row = expense_row(a, f, next_no, project, content, arch)
        notes = row["备注"]
        r = ws.max_row + 1
        for name, val in row.items():
            c = ws.cell(r, COL[name], val)
            if name in MONEY_COLS:
                c.number_format = "0.00"
        if notes:
            for name in COLUMNS:
                ws.cell(r, COL[name]).fill = PatternFill("solid", fgColor="FFF2CC")
        next_no += 1
        if no:
            seen_no[no] = (row["序号"], project)
        seen_alt.setdefault(alt, (row["序号"], project))
        seen_manual.setdefault(manual, (row["序号"], project))
        added.append(row)
        if notes:
            review.append(row)

    write_total_row(ws)
    rebuild_summaries(wb)
    save(wb, ledger)

    report = {
        "台账": ledger,
        "新增张数": len(added),
        "新增票面合计": round(sum(r["票面金额"] or 0 for r in added), 2),
        "新增报销合计": round(sum(r["报销金额"] or 0 for r in added), 2),
        "新增不可报销合计": round(sum(r["不可报销金额"] or 0 for r in added), 2),
        "待补金额序号": [r["序号"] for r in added if r["票面金额"] is None],
        "所属项目": project,
        "按月分布": _by_month(added),
        "已存在跳过": [{"文件": s.get("文件"), "发票号码": s.get("发票号码"), "已登记于": s.get("已登记于")}
                     for s in skipped],
        "待复核": [{"序号": r["序号"], "文件": os.path.basename(r["凭证文件"]), "备注": r["备注"]} for r in review],
        "申请人待确认序号": [r["序号"] for r in added if r["报销申请人"] == "待确认"],
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))


def _by_month(rows):
    out = {}
    for r in rows:
        m = out.setdefault(r["归档月份"], {"张数": 0, "票面金额": 0.0})
        m["张数"] += 1
        m["票面金额"] = round(m["票面金额"] + (r["票面金额"] or 0), 2)
    return out


def cmd_update(a):
    wb = open_ledger(a.ledger)
    ws = wb[DETAIL]
    rows = data_rows(ws)

    def hit(v):
        if a.serial and str(v["序号"]) not in a.serial:
            return False
        if a.invoice_no and str(v["发票号码"]) not in a.invoice_no:
            return False
        if a.batch and str(v["提交批次"] or "") != a.batch:
            return False
        if a.project and str(v["所属项目"] or "") != a.project:
            return False
        if a.from_status and v["开票状态"] != a.from_status:
            return False
        return True

    if not (a.serial or a.invoice_no or a.batch):
        sys.exit("必须用 --serial / --invoice-no / --batch 指定要更新的行")
    targets = [(r, v) for r, v in rows if hit(v)]
    if not targets:
        print(json.dumps({"命中行数": 0, "说明": "没有匹配的行，未做任何修改"}, ensure_ascii=False))
        return
    if a.dry_run:
        print(json.dumps({"候选行": [{k: v[k] for k in ("序号", "所属项目", "开票日期", "报销内容", "票面金额", "开票状态", "提交批次")}
                                    for _, v in targets]}, ensure_ascii=False, indent=2, default=str))
        return
    amount = getattr(a, "set_amount", None)
    if amount is not None:
        amount = round(amount, 2)
        if not (0 < amount <= 99999999) or len(targets) != 1:
            raise ValueError("补录金额需要唯一单据，金额在 0 至 99999999 元之间且须大于 0")
        current = targets[0][1]["票面金额"]
        if current not in (None, "") and round(float(current), 2) != amount:
            raise ValueError("该单据已有票面金额，请先通过原件核对")
    before = {}
    for r, v in targets:
        before[v["开票状态"]] = before.get(v["开票状态"], 0) + 1
        total = amount if amount is not None else v["票面金额"]
        if amount is not None:
            allowed = v["报销情况"] != "不可报销"
            ws.cell(r, COL["票面金额"], amount)
            ws.cell(r, COL["报销金额"], amount if allowed else 0.0)
            ws.cell(r, COL["不可报销金额"], 0.0 if allowed else amount)
        if a.status:
            ws.cell(r, COL["开票状态"], a.status)
            day = a.date or _today()
            if a.status == "提交报销":
                ws.cell(r, COL["提交日期"], day)
            if a.status == "已报销":
                ws.cell(r, COL["到账日期"], day)
            if a.status == "无法开票":  # 拿不到发票 = 报不了，金额在不报销两列之间转移
                ws.cell(r, COL["报销情况"], "不可报销")
                if total is not None:
                    ws.cell(r, COL["报销金额"], 0.0)
                ws.cell(r, COL["不可报销金额"], total)
                if not a.not_reimbursable and not _clean(v["不可报销原因"]):
                    ws.cell(r, COL["不可报销原因"], NO_INVOICE_REASON)
        if a.set_batch:
            ws.cell(r, COL["提交批次"], a.set_batch)
        if a.set_project:  # 补填/改所属项目：只改台账列，已归档的原件不搬动
            ws.cell(r, COL["所属项目"], a.set_project)
        if a.set_recorded_at:  # 给老行补录 / 改写记录时间（不传则不动）
            ws.cell(r, COL["记录时间"], a.set_recorded_at)
        if a.category:  # 改写类目；能归口就归口，不能归口按原样写入
            ws.cell(r, COL["类目"], normalize_category(a.category) or a.category)
        if a.not_reimbursable:  # 改为不可报销：金额在两列之间转移，票面金额不变
            ws.cell(r, COL["报销情况"], "不可报销")
            if total is not None:
                ws.cell(r, COL["报销金额"], 0.0)
            ws.cell(r, COL["不可报销金额"], total)
            ws.cell(r, COL["不可报销原因"], a.not_reimbursable)
    remove_total_rows(ws)
    write_total_row(ws)
    rebuild_summaries(wb)
    save(wb, a.ledger)
    print(json.dumps({
        "命中行数": len(targets),
        "金额合计": round(sum(v["票面金额"] or 0 for _, v in targets), 2),
        "改前状态分布": before,
        "改后状态": a.status or "未改",
        "改后类目": a.category or "未改",
        "改后所属项目": a.set_project or "未改",
        "改后记录时间": a.set_recorded_at or "未改",
    }, ensure_ascii=False, indent=2))


def _pending(v):
    """这一行还没挂上发票原件（口头先登记的行）。"""
    return not _clean(v["凭证文件"])


def _pick_target(f, candidates, by_serial):
    """给一张发票找要补挂的台账行：先看发票里写的序号，再看发票号码，唯一候选时直接对上。"""
    serial = f.get("序号")
    if serial is not None and str(serial).strip() in by_serial:
        return by_serial[str(serial).strip()]
    no = _clean(f.get("发票号码"))
    if no:
        for row, v in candidates:
            if _clean(v["发票号码"]) == no:
                return row, v
    if len(candidates) == 1:
        return candidates[0]
    return None


def _plan_verify(row, v, f, root, taken=None, dry_run=False):
    """算出这一行要改什么、有什么对不上。不写台账，只返回计划。"""
    setting, changes, problems = {}, [], []
    if f.get("识别方式") == "ocr不可用" or f.get("缺失字段") == ["全部"]:
        problems.append("发票识别不可用（图片类发票需要 OCR），请人工核对原件")
    old_month = _clean(v["归档月份"]) or "未识别日期"
    month = "" if old_month == "未识别日期" else old_month

    no_row, no_inv = _clean(v["发票号码"]), _clean(f.get("发票号码"))
    if no_inv and no_inv not in ("未识别",):
        other = (taken or {}).get(no_inv)
        if other is not None and str(other) != str(v["序号"]):
            problems.append("该发票号码已登记在序号 %s，请确认是否重复提交" % other)
    if no_row in ("", "未识别"):
        if no_inv:
            setting["发票号码"] = no_inv
            changes.append("发票号码")
    elif no_inv and no_row != no_inv:
        problems.append("发票号码不一致：台账 %s，发票 %s" % (no_row, no_inv))

    date_row, date_inv = _clean(v["开票日期"]), _clean(f.get("开票日期"))
    if date_row in ("", "未识别"):
        if date_inv:
            setting["开票日期"] = date_inv
            changes.append("开票日期")
            month = date_inv[:7].replace("-", ".")
    elif date_inv and date_row != date_inv:
        problems.append("开票日期不一致：台账 %s，发票 %s" % (date_row, date_inv))
    month = month or "未识别日期"
    if month != old_month:
        setting["归档月份"] = month
        if "归档月份" not in changes:
            changes.append("归档月份")

    total_row, total_inv = v["票面金额"], f.get("价税合计")
    if total_row in (None, ""):
        if total_inv is not None:
            setting["票面金额"] = total_inv
            if _clean(v["报销情况"]) == "不可报销":
                setting["报销金额"], setting["不可报销金额"] = 0.0, total_inv
            else:
                setting["报销金额"], setting["不可报销金额"] = total_inv, 0.0
            changes.append("票面金额")
    elif total_inv is not None and abs(float(total_row) - float(total_inv)) > 0.011:
        problems.append("金额不一致：台账 %.2f，发票 %.2f" % (float(total_row), float(total_inv)))

    if _clean(v["销售方"]) in ("", "未识别") and _clean(f.get("销售方")):
        setting["销售方"] = f["销售方"]
        changes.append("销售方")

    voucher, src = _clean(v["凭证文件"]), f.get("文件")
    if not voucher and src and os.path.exists(src):
        setting["凭证文件"] = src
        changes.append("凭证文件")
        if _clean(v["开票状态"]) == "待开票":  # 发票到了，状态跟着往前走一步
            setting["开票状态"] = "已开票"
            changes.append("开票状态")
    elif not voucher:
        problems.append("未提供发票原件，无法验票")

    if problems:
        setting, changes = {}, []
    elif "凭证文件" in setting and root and not dry_run:
        setting["凭证文件"] = archive_copy(src, os.path.join(root, safe_dirname(v["所属项目"])), month)

    filled = set(setting) & {"发票号码", "开票日期", "销售方"}
    base = str(v["备注"] or "")
    cut = base.find(VERIFY_NOTE)
    if cut >= 0:
        base = base[:cut]
    kept = []
    for note in base.split("；"):
        note = note.strip()
        if not note or note.startswith(PENDING_NOTE) or note.startswith("已验票"):
            continue
        if note.startswith("待人工复核："):
            left = [x for x in note[len("待人工复核："):].split("、") if x and x not in filled]
            if left:
                kept.append("待人工复核：" + "、".join(left))
            continue
        kept.append(note)
    kept.append(VERIFY_NOTE + "；".join(problems) if problems
                else "已验票 " + _today())
    return {"行号": row, "序号": v["序号"], "改动": changes, "问题": problems,
            "备注": mask("；".join(kept)), "set": setting}


def cmd_verify(a):
    """给已登记的行补挂发票原件：核对发票号码、日期、金额，对不上只报告不覆盖。"""
    wb = open_ledger(a.ledger)
    ws = wb[DETAIL]
    rows = data_rows(ws)
    by_serial = {str(v["序号"]): (r, v) for r, v in rows}
    taken = {_clean(v["发票号码"]): v["序号"] for _, v in rows
             if _clean(v["发票号码"]) not in ("", "未识别")}

    invoices = []
    if a.json:
        with open(a.json, encoding="utf-8") as fh:
            invoices = json.load(fh)
        for f in invoices:
            f.setdefault("识别方式", "人工补录")
            f.setdefault("缺失字段",
                         [k for k in ("发票号码", "开票日期", "价税合计", "销售方") if not f.get(k)])
    for p in collect_files(a.files or []):
        invoices.extend(extract_file(p))
    if not invoices:
        sys.exit("没有可核验的发票：用 --files 或 --json 给出")

    if a.serial:
        candidates = [by_serial[str(s).strip()] for s in a.serial if str(s).strip() in by_serial]
        missing = [s for s in a.serial if str(s).strip() not in by_serial]
        if missing:
            sys.exit("台账里没有这些序号：%s" % "、".join(str(m) for m in missing))
    else:
        candidates = [(r, v) for r, v in rows if _pending(v)]

    plans, unmatched = [], []
    for f in invoices:
        target = _pick_target(f, candidates, by_serial)
        if target is None:
            unmatched.append({"文件": f.get("文件"), "发票号码": f.get("发票号码"),
                              "价税合计": f.get("价税合计"),
                              "原因": "台账里没有可对应的行：用 --serial 指定，或先把这一行登记进去"})
            continue
        candidates = [c for c in candidates if c[0] != target[0]]
        plans.append(_plan_verify(target[0], target[1], f, a.root, taken, a.dry_run))

    if not a.dry_run:
        for pl in plans:
            for name, val in pl["set"].items():
                cell = ws.cell(pl["行号"], COL[name], val)
                if name in MONEY_COLS:
                    cell.number_format = "0.00"
            ws.cell(pl["行号"], COL["备注"], pl["备注"])
            for name in COLUMNS:
                ws.cell(pl["行号"], COL[name]).fill = (
                    PatternFill("solid", fgColor="FFF2CC") if pl["问题"] else PatternFill())
        remove_total_rows(ws)
        write_total_row(ws)
        rebuild_summaries(wb)
        save(wb, a.ledger)

    report = {
        "台账": a.ledger,
        "核验发票张数": len(invoices),
        "已核验": [{"序号": p["序号"], "改动": p["改动"]} for p in plans if not p["问题"]],
        "不一致": [{"序号": p["序号"], "问题": p["问题"]} for p in plans if p["问题"]],
        "未匹配": unmatched,
    }
    if a.dry_run:
        report["说明"] = "dry-run：以上是将要写入的内容，台账未改动"
        report["将写入序号"] = [p["序号"] for p in plans]
    else:
        report["剩余待验票序号"] = [v["序号"] for _, v in data_rows(ws) if _pending(v)]
    print(json.dumps(report, ensure_ascii=False, indent=2))


def cmd_summary(a):
    if not os.path.exists(a.ledger):
        sys.exit(f"台账不存在：{a.ledger}")
    wb = open_ledger(a.ledger)
    rows = [v for _, v in data_rows(wb[DETAIL])]
    errs = []
    for v in rows:
        t, r, n = v["票面金额"], v["报销金额"], v["不可报销金额"]
        if None not in (t, r, n) and abs((r or 0) + (n or 0) - (t or 0)) > 0.011:
            errs.append(f"序号 {v['序号']}：报销金额 + 不可报销金额 ≠ 票面金额")
    if a.project:
        rows = [v for v in rows if str(v["所属项目"] or "") == a.project]

    def group(key):
        out = {}
        for v in rows:
            m = out.setdefault(str(v[key]), {"张数": 0, "票面金额": 0.0, "报销金额": 0.0,
                                             "不可报销金额": 0.0, **{p: 0.0 for p in OPEN_STATUS}})
            m["张数"] += 1
            for k in MONEY_COLS:
                m[k] = round(m[k] + (v[k] or 0), 2)
            if v["开票状态"] in OPEN_STATUS:
                m[v["开票状态"]] = round(m[v["开票状态"]] + (v["报销金额"] or 0), 2)
        return out
    print(json.dumps({
        "总张数": len(rows),
        "票面合计": round(sum(v["票面金额"] or 0 for v in rows), 2),
        "报销合计": round(sum(v["报销金额"] or 0 for v in rows), 2),
        "不可报销合计": round(sum(v["不可报销金额"] or 0 for v in rows), 2),
        "待复核行": [v["序号"] for v in rows if v["备注"] and "复核" in str(v["备注"])],
        "待补金额序号": [v["序号"] for v in rows if v["票面金额"] in (None, "")],
        "申请人待确认行": [v["序号"] for v in rows if v["报销申请人"] == "待确认"],
        "按项目": group("所属项目"),
        "按月": group("归档月份"),
        "校验问题": errs,
    }, ensure_ascii=False, indent=2))


def export_workbook(rows, extra_columns=()):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = DETAIL
    columns = [*COLUMNS, *extra_columns]
    ws.append(columns)
    for c in ws[1]:
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="DDEBF7")
    for v in rows:
        ws.append([v.get(name) for name in columns])
        for cell in ws[ws.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = "s"
        for name in MONEY_COLS:
            ws.cell(ws.max_row, COL[name]).number_format = "0.00"
    for i, w in enumerate([6, 10, 24, 12, 9, 11, 16, 30, 26, 22, 11, 11, 12, 10, 9, 20, 14, 11, 11, 40, 20], 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"
    write_total_row(ws)
    rebuild_summaries(wb)
    return wb


def export_task_workbook(rows, origin):
    """Build the finance workbook with native task and archive links."""
    workbook = export_workbook(
        [{**row, "凭证文件": "打开归档 PDF" if row["原件链接"] else None} for row in rows],
        extra_columns=("任务编号",))
    sheet = workbook[DETAIL]
    task_col = len(COLUMNS) + 1
    sheet.column_dimensions[sheet.cell(1, task_col).column_letter].width = 14
    for i, row in enumerate(rows, 2):
        task_cell = sheet.cell(i, task_col)
        task_cell.hyperlink = origin + row["任务链接"]
        task_cell.style = "Hyperlink"
        if row["原件链接"]:
            voucher_cell = sheet.cell(i, COL["凭证文件"])
            voucher_cell.hyperlink = row["原件链接"]
            voucher_cell.style = "Hyperlink"
    return workbook


def cmd_export(a):
    """按项目 / 月份筛选明细，另存为一个独立的 Excel（不修改台账本身）。"""
    if not (a.project or a.month):
        sys.exit("必须用 --project 和/或 --month 指定导出范围")
    if not os.path.exists(a.ledger):
        sys.exit(f"台账不存在：{a.ledger}")
    src = open_ledger(a.ledger)
    rows = [v for _, v in data_rows(src[DETAIL])
            if (not a.project or str(v["所属项目"] or "") == a.project)
            and (not a.month or str(v["归档月份"] or "") == a.month)]
    out = a.out
    if not out:
        tag = "_".join(x for x in (safe_dirname(a.project) if a.project else "", a.month or "") if x)
        out = os.path.join(os.path.dirname(os.path.abspath(a.ledger)), "导出", f"报销明细_{tag}.xlsx")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    wb = export_workbook(rows)
    wb.save(out)
    print(json.dumps({
        "导出文件": out,
        "张数": len(rows),
        "票面合计": round(sum(v["票面金额"] or 0 for v in rows), 2),
        "报销合计": round(sum(v["报销金额"] or 0 for v in rows), 2),
    }, ensure_ascii=False, indent=2))


def cmd_recategorize(a):
    """把台账「类目」列按费用类型口径重新归口（不改金额、不改其他列）。幂等。"""
    wb = open_ledger(a.ledger)
    ws = wb[DETAIL]
    rows = data_rows(ws)
    changed, unknown, already = [], [], 0
    for r, v in rows:
        old = _clean(v["类目"])
        new = normalize_category(old)
        if new and new != old:
            if not a.dry_run:
                ws.cell(r, COL["类目"], new)
            changed.append({"序号": v["序号"], "原类目": old, "新类目": new})
        elif old in CATEGORY_TYPES:
            already += 1
        else:
            unknown.append({"序号": v["序号"], "类目": old or "(空)"})
    if not a.dry_run and changed:
        remove_total_rows(ws)
        write_total_row(ws)
        rebuild_summaries(wb)
        save(wb, a.ledger)
    print(json.dumps({
        "台账": a.ledger,
        "改写行数": len(changed),
        "改写明细": changed,
        "已是新口径": already,
        "未归类（保留原值，请人工指定）": unknown,
        "试运行": bool(a.dry_run),
    }, ensure_ascii=False, indent=2))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("extract", help="只识别，输出 JSON")
    p.add_argument("paths", nargs="+")
    p.set_defaults(func=cmd_extract)

    p = sub.add_parser("add", help="识别、归档并写入台账")
    p.add_argument("paths", nargs="*")
    p.add_argument("--root", required=True, help="报销记录根目录（台账与 <项目>/YYYY.MM 归档目录所在处）")
    p.add_argument("--project", help="所属项目，如 P2026-01-子宫内膜代谢（也用作归档子目录名）；不填按公共支出记「%s」" % DEFAULT_PROJECT)
    p.add_argument("--category", help="类目（费用类型：试剂/耗材/交通/住宿/会议/订阅/API/办公/印刷/其他）；不填时按发票税收分类归口")
    p.add_argument("--ledger", help="台账路径，默认 <root>/报销台账.xlsx")
    p.add_argument("--applicant", help="报销申请人；不填写“待确认”")
    p.add_argument("--batch", help="提交批次名称")
    p.add_argument("--content", help="统一指定报销内容（默认取发票项目名称）")
    p.add_argument("--not-reimbursable", metavar="原因", help="本批全部记为不可报销，并写明原因")
    p.add_argument("--json", help="人工补录的发票 JSON 列表（字段同 extract 输出）")
    p.set_defaults(func=cmd_add)

    p = sub.add_parser("update", help="更新开票状态 / 可报销情况（不改票面金额）")
    p.add_argument("--ledger", required=True)
    p.add_argument("--serial", nargs="+", help="按序号定位")
    p.add_argument("--invoice-no", nargs="+", help="按发票号码定位")
    p.add_argument("--batch", help="按提交批次定位")
    p.add_argument("--project", help="只更新该项目的行")
    p.add_argument("--from-status", "--from-progress", dest="from_status", choices=OPEN_STATUS,
                   help="只更新当前处于该状态的行")
    p.add_argument("--status", "--progress", dest="status", choices=OPEN_STATUS,
                   help="新状态；取「无法开票」时同时按不可报销处理")
    p.add_argument("--date", help="提交 / 报销日期，默认今天（YYYY-MM-DD）")
    p.add_argument("--set-batch", help="写入提交批次")
    p.add_argument("--set-amount", type=float, help="给单条缺少金额的记录补填票面金额")
    p.add_argument("--set-project", help="写入/改写所属项目（只改台账列，已归档原件不搬动）")
    p.add_argument("--set-recorded-at", help="写入/改写记录时间（YYYY-MM-DD HH:MM），用于给老行补录")
    p.add_argument("--category", help="改写类目（费用类型口径；能归口就归口，否则按原样写入）")
    p.add_argument("--not-reimbursable", metavar="原因", help="改为不可报销")
    p.add_argument("--dry-run", action="store_true", help="只列出候选行，不修改")
    p.set_defaults(func=cmd_update)

    p = sub.add_parser("verify", help="给已登记的行补挂发票原件并核验（号码、日期、金额）")
    p.add_argument("--ledger", required=True)
    p.add_argument("--files", nargs="*", help="要补挂的发票文件")
    p.add_argument("--json", help="人工识别结果的 JSON 列表（字段同 extract 输出，可加“序号”指定行）")
    p.add_argument("--serial", nargs="+", help="限定要核验的行（序号）")
    p.add_argument("--root", help="报销根目录；给出时把原件复制到 <root>/<项目>/YYYY.MM/")
    p.add_argument("--dry-run", action="store_true", help="只报告将改什么，不写台账")
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("recategorize", help="把「类目」列按费用类型口径重新归口（不改金额）")
    p.add_argument("--ledger", required=True)
    p.add_argument("--dry-run", action="store_true", help="只报告会改哪些行，不写台账")
    p.set_defaults(func=cmd_recategorize)

    p = sub.add_parser("export", help="按项目和/或月份导出单独的 Excel")
    p.add_argument("--ledger", required=True)
    p.add_argument("--project", help="项目，如 P2026-01-子宫内膜代谢")
    p.add_argument("--month", help="归档月份，如 2026.12")
    p.add_argument("--out", help="导出路径，默认 <台账目录>/导出/报销明细_<项目>_<月份>.xlsx")
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("summary", help="打印台账汇总与校验结果")
    p.add_argument("--ledger", required=True)
    p.add_argument("--project", help="只汇总该项目")
    p.set_defaults(func=cmd_summary)

    sub.add_parser("configure-fields", help="为私有报销项目配置 Multica 原生字段（工作区管理员）")
    sub.add_parser("backfill-fields", help="将私有报销项目的已有单据补齐原生字段")
    sub.add_parser("sync-excel", help="从私有报销项目刷新固定的 Excel 台账")

    a = ap.parse_args()
    if a.cmd != "extract" and os.environ.get("PI_FINANCE_PROJECT_ID"):
        import invoice_tasks
        try:
            service = invoice_tasks.from_environment()
            if a.cmd == "configure-fields":
                from invoice_properties import FIELDS, provision

                service.project()
                provision(service.fetch, CATEGORY_TYPES)
                result = {"已配置字段": list(FIELDS)}
            elif a.cmd == "backfill-fields":
                result = service.backfill_fields()
            elif a.cmd == "sync-excel":
                result = service.sync_excel(sys.modules[__name__])
            else:
                result = service.run(a, sys.modules[__name__])
        except (ValueError, OSError) as exc:
            sys.exit(str(exc))
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif a.cmd in ("configure-fields", "backfill-fields", "sync-excel"):
        ap.error("先配置私有报销项目 PI_FINANCE_PROJECT_ID")
    else:
        a.func(a)


if __name__ == "__main__":
    main()
