#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""知识库数据层：文献 / 解读记录 / 成果 / 词条（llm-wiki）/ 成果附件的 JSON 存储。

设计约束（与仓库 skill 约定一致）：
  - 只用标准库；JSON 单文件存储，写入前备份到 backups/（保留最近 20 份），
    先写 .tmp 再原子替换，写坏不会丢旧数据。
  - 幂等：文献按「标题+年份」查重、成果按「类型+标题」查重、词条按标题查重，
    重复登记报错并给出已有 id。
  - 引用关系必须指向存在的文献；删除文献时连带清掉引用边，
    但还有解读记录挂着时拒绝删除（先删解读）。
  - 词条（llm-wiki 双链）：正文里的 [[标题]] 会链接到同标题的词条或文献；
    指向不存在条目的链接在保存时自动补建 stub 词条（content 为空，待补充），
    与 Obsidian 的「链接即创建」一致；删除词条不清别人指向它的链接（渲染时降级为死链样式）。
  - 成果附件归档：文件存 `<knowledge-dir>/files/<成果id>/<文件名>`，登记信息记在
    achievements.json 的 files 字段；同名文件拒绝覆盖（原件不覆盖），单个 ≤ 30 MiB。
  - 所有写入都经 _clean 清洗：字符串裁剪限长、列表按逗号切分。
  - 线程安全：模块级锁，供 ThreadingHTTPServer 的多个请求线程共用。

数据文件（--knowledge-dir，默认 /data/knowledge）：
  papers.json          {"version", "updated_at", "items": [文献], "citations": [引用边]}
  interpretations.json {"version", "updated_at", "items": [解读记录]}
  achievements.json    {"version", "updated_at", "items": [成果]}
  entries.json         {"version", "updated_at", "items": [词条]}
"""
import base64
import binascii
import copy
import datetime as dt
import hashlib
import io
import json
import os
from pathlib import Path
import posixpath
import re
import shutil
import tempfile
import threading
import unicodedata
import uuid
from urllib.parse import parse_qs, quote, urlsplit

from zotero_archive import PDF_LIMIT as PAPER_FILE_LIMIT
from zotero_archive import PDF_LIMIT_MIB as PAPER_FILE_LIMIT_MIB
from zotero_archive import attachment_url

LOCK = threading.RLock()
BACKUP_KEEP = 20
TZ = dt.timezone(dt.timedelta(hours=8))  # 北京时间；容器默认 UTC，显式指定

STORES = ("papers", "interpretations", "achievements", "entries")

PAPER_FIELDS = ("title", "authors", "year", "venue", "doi", "url", "tags", "notes")
INTERP_FIELDS = ("paper_id", "date", "analyst", "summary", "tags")
ACHIEVE_FIELDS = ("kind", "title", "date", "project", "members", "status", "link", "notes")
ENTRY_FIELDS = ("title", "content", "tags")

ACHIEVE_KINDS = ("论文", "专利", "软著", "报告", "获奖", "其他")

LIMITS = {"title": 300, "venue": 200, "doi": 200, "notes": 2000,
          "summary": 8000, "analyst": 60, "kind": 20, "project": 120,
          "status": 30, "link": 400, "date": 10, "year": 5,
          "content": 20000}
LIST_LIMITS = {"authors": 30, "tags": 12, "members": 30}


class StoreError(ValueError):
    """可回显给用户的业务错误（查重、引用不存在、字段缺失等）。"""


def _now():
    return dt.datetime.now(TZ).strftime("%Y-%m-%d %H:%M")


def _new_id(prefix):
    return "%s-%s" % (prefix, uuid.uuid4().hex[:8])


def _text(value, field):
    value = str(value or "").strip()
    limit = LIMITS.get(field, 400)
    if len(value) > limit:
        raise StoreError("「%s」超过 %d 字，请精简" % (field, limit))
    return value


def _list(value, field):
    if isinstance(value, str):
        value = value.replace("；", ",").replace("、", ",").split(",")
    if not isinstance(value, (list, tuple)):
        raise StoreError("「%s」应为逗号分隔的列表" % field)
    out = []
    for item in value:
        item = str(item or "").strip()
        if item:
            out.append(item)
    limit = LIST_LIMITS.get(field, 30)
    if len(out) > limit:
        raise StoreError("「%s」最多 %d 项" % (field, limit))
    return out


def _clean(fields, allowed, prefix=""):
    out = {}
    for key in allowed:
        value = fields.get(key)
        if value is None:
            continue
        name = prefix + key
        if key in LIST_LIMITS:
            out[key] = _list(value, name)
        else:
            out[key] = _text(value, name)
    return out


def _year(value):
    value = str(value or "").strip()
    if not value:
        return ""
    if not re.fullmatch(r"(19|20)\d{2}", value):
        raise StoreError("「year」应为 4 位年份，如 2026")
    return value


def _date(value):
    value = str(value or "").strip()
    if not value:
        return ""
    if not re.fullmatch(r"\d{4}-\d{2}(-\d{2})?", value):
        raise StoreError("「date」应为 YYYY-MM-DD 或 YYYY-MM")
    return value


def _key_of(title):
    return re.sub(r"\s+", "", str(title or "")).casefold()


# ---------------------------------------------------------------- 读写底层

def _path(root, name):
    return os.path.join(root, name + ".json")


def load(root, name):
    path = _path(root, name)
    if not os.path.isfile(path):
        data = {"version": 1, "updated_at": "", "items": []}
        if name == "papers":
            data["citations"] = []
        return data
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    data.setdefault("items", [])
    if name == "papers":
        data.setdefault("citations", [])
    return data


def save(root, name, data):
    os.makedirs(root, exist_ok=True)
    os.makedirs(os.path.join(root, "backups"), exist_ok=True)
    data["version"] = 1
    data["updated_at"] = _now()
    target = _path(root, name)
    if os.path.isfile(target):
        stamp = dt.datetime.now(TZ).strftime("%Y%m%d-%H%M%S")
        backup = os.path.join(root, "backups", "%s-%s.json" % (name, stamp))
        with open(target, "r", encoding="utf-8") as fh:
            previous = fh.read()
        with open(backup, "w", encoding="utf-8") as fh:
            fh.write(previous)
        # 清理同前缀的更早备份，保留最近 BACKUP_KEEP 份
        backup_dir = os.path.join(root, "backups")
        siblings = sorted((p for p in os.listdir(backup_dir)
                           if p.startswith(name + "-") and p.endswith(".json")))
        for extra in siblings[:-BACKUP_KEEP]:
            try:
                os.remove(os.path.join(backup_dir, extra))
            except OSError:
                pass
    tmp = target + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    os.replace(tmp, target)


def _touch(root, name, data):
    save(root, name, data)  # 单一入口，便于将来加校验钩子


# ---------------------------------------------------------------- 文献

def _find(items, pid, what="文献"):
    for item in items:
        if item.get("id") == pid:
            return item
    raise StoreError("找不到%s %s" % (what, pid))


def add_paper(root, fields):
    with LOCK:
        data = load(root, "papers")
        entries = load(root, "entries")
        fields = dict(fields or {})
        fields["year"] = _year(fields.get("year"))
        clean = _clean(fields, PAPER_FIELDS)
        if not clean.get("title"):
            raise StoreError("文献标题必填")
        key = _key_of(clean["title"])
        for item in data["items"]:
            if item.get("year", "") == clean.get("year", "") and _key_of(item.get("title")) == key:
                raise StoreError("同名同年文献已登记（id=%s），如需修改请在图谱里编辑该条" % item["id"])
        paper = {"id": _new_id("p"), "added_at": _now()}
        paper.update(clean)
        data["items"].insert(0, paper)
        if clean.get("notes") and _ensure_link_targets(
                entries, data["items"], extract_wiki_links(clean["notes"])):
            save(root, "entries", entries)
        save(root, "papers", data)
        return paper


def update_paper(root, pid, fields):
    with LOCK:
        data = load(root, "papers")
        entries = load(root, "entries")
        paper = _find(data["items"], pid)
        fields = dict(fields or {})
        if "year" in fields:
            fields["year"] = _year(fields["year"])
        clean = _clean(fields, PAPER_FIELDS)
        if "title" in clean and not clean["title"]:
            raise StoreError("文献标题不能清空")
        paper.update(clean)
        if clean.get("notes") and _ensure_link_targets(
                entries, data["items"], extract_wiki_links(clean["notes"])):
            save(root, "entries", entries)
        save(root, "papers", data)
        return paper


def remove_paper(root, pid):
    with LOCK:
        papers = load(root, "papers")
        interps = load(root, "interpretations")
        _find(papers["items"], pid)
        attached = [i["id"] for i in interps["items"] if i.get("paper_id") == pid]
        if attached:
            raise StoreError("该文献还有 %d 条解读记录，先删除解读再删文献" % len(attached))
        papers["items"] = [p for p in papers["items"] if p.get("id") != pid]
        papers["citations"] = [c for c in papers.get("citations", [])
                               if c.get("from") != pid and c.get("to") != pid]
        save(root, "papers", papers)
        return True


def add_citation(root, src, dst):
    src, dst = str(src or "").strip(), str(dst or "").strip()
    if not src or not dst:
        raise StoreError("引用必须给出两篇文献")
    if src == dst:
        raise StoreError("文献不能引用自己")
    with LOCK:
        data = load(root, "papers")
        _find(data["items"], src, "被引文献")
        _find(data["items"], dst, "引文")
        for edge in data["citations"]:
            if edge.get("from") == src and edge.get("to") == dst:
                raise StoreError("这条引用关系已存在")
        data["citations"].append({"from": src, "to": dst})
        save(root, "papers", data)
        return True


def remove_citation(root, src, dst):
    with LOCK:
        data = load(root, "papers")
        left = [c for c in data["citations"]
                if not (c.get("from") == src and c.get("to") == dst)]
        if len(left) == len(data["citations"]):
            raise StoreError("引用关系不存在")
        data["citations"] = left
        save(root, "papers", data)
        return True


# ---------------------------------------------------------------- 解读记录

def add_interpretation(root, fields):
    with LOCK:
        data = load(root, "interpretations")
        papers = load(root, "papers")
        fields = dict(fields or {})
        fields["date"] = _date(fields.get("date")) or _now()[:10]
        clean = _clean(fields, INTERP_FIELDS)
        if not clean.get("paper_id"):
            raise StoreError("解读记录必须挂在一篇文献上")
        _find(papers["items"], clean["paper_id"])
        if not clean.get("summary"):
            raise StoreError("解读内容必填")
        interp = {"id": _new_id("i"), "added_at": _now()}
        interp.update(clean)
        data["items"].insert(0, interp)
        save(root, "interpretations", data)
        return interp


def update_interpretation(root, iid, fields):
    with LOCK:
        data = load(root, "interpretations")
        item = _find(data["items"], iid, "解读记录")
        fields = dict(fields or {})
        if "date" in fields:
            fields["date"] = _date(fields["date"])
        clean = _clean(fields, INTERP_FIELDS)
        item.update(clean)
        save(root, "interpretations", data)
        return item


def remove_interpretation(root, iid):
    with LOCK:
        data = load(root, "interpretations")
        _find(data["items"], iid, "解读记录")
        data["items"] = [i for i in data["items"] if i.get("id") != iid]
        save(root, "interpretations", data)
        return True


# ---------------------------------------------------------------- 词条（llm-wiki 双链）

WIKI_LINK = re.compile(r"\[\[([^\[\]]+?)\]\]")


def extract_wiki_links(text):
    """取正文里的 [[标题]]：去重、保序，单个链接标题限 120 字。"""
    seen, out = set(), []
    for m in WIKI_LINK.finditer(str(text or "")):
        title = m.group(1).strip()
        if not title or len(title) > 120:
            continue
        k = _key_of(title)
        if k and k not in seen:
            seen.add(k)
            out.append(title)
    return out


def _title_index(entries, papers):
    idx = {}
    for e in entries:
        idx[_key_of(e.get("title"))] = "entry"
    for p in papers:
        idx.setdefault(_key_of(p.get("title")), "paper")
    return idx


def _ensure_link_targets(entries_data, papers_items, titles):
    """[[链接]] 指向的标题若既非词条也非文献，自动补建 stub 词条（content 为空）。

    传入的 entries_data 会被就地修改（含新 stub），有改动时返回 True，
    由调用方负责 save。文献/词条自身的保存逻辑先插入本体再调这里，
    所以本体标题已在索引里，不会给自己建 stub。
    """
    idx = _title_index(entries_data["items"], papers_items)
    changed = False
    for title in titles:
        k = _key_of(title)
        if not k or k in idx:
            continue
        entries_data["items"].insert(0, {"id": _new_id("e"), "title": title,
                                         "content": "", "tags": [],
                                         "added_at": _now(), "stub": True})
        idx[k] = "entry"
        changed = True
    return changed


def add_entry(root, fields):
    with LOCK:
        data = load(root, "entries")
        papers = load(root, "papers")
        fields = dict(fields or {})
        clean = _clean(fields, ENTRY_FIELDS)
        if not clean.get("title"):
            raise StoreError("词条标题必填")
        key = _key_of(clean["title"])
        for item in data["items"]:
            if _key_of(item.get("title")) == key:
                raise StoreError("同名词条已存在（id=%s），如需修改请在图谱里编辑该条" % item["id"])
        entry = {"id": _new_id("e"), "added_at": _now()}
        entry.update(clean)
        data["items"].insert(0, entry)
        _ensure_link_targets(data, papers["items"],
                             extract_wiki_links(clean.get("content")))
        save(root, "entries", data)
        return entry


def update_entry(root, eid, fields):
    with LOCK:
        data = load(root, "entries")
        papers = load(root, "papers")
        entry = _find(data["items"], eid, "词条")
        fields = dict(fields or {})
        clean = _clean(fields, ENTRY_FIELDS)
        if "title" in clean:
            if not clean["title"]:
                raise StoreError("词条标题不能清空")
            key = _key_of(clean["title"])
            for item in data["items"]:
                if item.get("id") != eid and _key_of(item.get("title")) == key:
                    raise StoreError("同名词条已存在（id=%s）" % item["id"])
            entry.pop("stub", None)
        entry.update(clean)
        if entry.get("content"):
            entry.pop("stub", None)
        _ensure_link_targets(data, papers["items"],
                             extract_wiki_links(clean.get("content")))
        save(root, "entries", data)
        return entry


def remove_entry(root, eid):
    with LOCK:
        data = load(root, "entries")
        _find(data["items"], eid, "词条")
        data["items"] = [e for e in data["items"] if e.get("id") != eid]
        save(root, "entries", data)
        return True


IMPORT_KINDS = ("数据集", "软件", "概念", "方法", "笔记")
DOI_PREFIX = re.compile(r"^(?:doi:\s*|https?://(?:dx\.)?doi\.org/)", re.I)
PRIVATE_NUMBER = re.compile(
    r"(?<!\d)(?:1[3-9]\d{9}|\d{17}[\dXx]|(?:62|4|5|9)\d{14,18})(?!\d)")


def _import_text(value, field):
    if not isinstance(value, str):
        raise StoreError("「%s」应为文本" % field)
    text = _text(value, field)
    if re.search(r"[\ud800-\udfff]", text):
        raise StoreError("「%s」包含无效字符" % field)
    if PRIVATE_NUMBER.search(text):
        raise StoreError("「%s」疑似包含个人号码，请脱敏后重试" % field)
    return text


def _import_list(value, field, limit):
    if not isinstance(value, list) or len(value) > limit:
        raise StoreError("「%s」应为列表，最多 %d 项" % (field, limit))
    return value


def _doi_key(value):
    text = DOI_PREFIX.sub("", str(value or "").strip()).casefold()
    return text if re.fullmatch(r"10\.\d{4,9}/[^\s]+", text) else ""


def paper_http_url(value):
    try:
        parsed = urlsplit(value or "")
        if parsed.scheme in ("http", "https") and parsed.hostname and not (
                parsed.username or parsed.password or re.search(r"[\s\\]", value)):
            return parsed.geturl()
    except ValueError:
        pass
    return ""


WECHAT_LINK = re.compile(
    r'https://mp\.weixin\.qq\.com/s(?:/[A-Za-z0-9_-]+(?:\?[A-Za-z0-9_.~!$&*+,;=:%@/?-]+)?'
    r'|\?[A-Za-z0-9_.~!$&*+,;=:%@/?-]+)')
WECHAT_TOKEN = re.compile(r"""https://mp\.weixin\.qq\.com/[^\s<>"'…“”‘’（）【】〔〕，。；：、！？()[\]{}\x60]+""")
WEB_ARCHIVE_DIR = "web-archive"


def wechat_urls(text):
    for match in WECHAT_TOKEN.finditer((text or "").replace("&amp;", "&")):
        url = match[0].split("#", 1)[0].rstrip(".,;!?]}")
        if len(url) <= 1024 and WECHAT_LINK.fullmatch(url):
            yield url


def _wechat_key(url):
    parsed = urlsplit(url)
    if parsed.path.startswith("/s/"):
        return parsed.path
    parts = parse_qs(parsed.query)
    fields = ("__biz", "mid", "idx")
    if all(len(parts.get(field, [])) == 1 for field in fields):
        return tuple(parts[field][0] for field in fields)
    return url


def _web_pdf_view(entry, record):
    return {
        **record,
        "pdf_url": "/docs/api/entries/%s/web-pdfs/%s.pdf" % (
            quote(entry["id"], safe=""), record["sha256"]),
    }


def entry_web_sources(entry, available=None):
    urls = {url: {"url": url, "pdfs": []} for url in wechat_urls(entry.get("content"))}
    for record in entry.get("web_sources") or []:
        url, digest = record.get("url") or "", record.get("sha256") or ""
        if not WECHAT_LINK.fullmatch(url) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            continue
        source = urls.setdefault(url, {"url": url, "pdfs": []})
        if available is None or digest in available:
            source["pdfs"].append(_web_pdf_view(entry, record))
    return list(urls.values())


def archive_entry_web_pdf(root, entry_id, payload):
    url = payload.get("url")
    if not isinstance(url, str) or not WECHAT_LINK.fullmatch(url):
        raise StoreError("请提供微信公众号文章的原文链接")
    name = _safe_filename(payload.get("name"))
    if not name.lower().endswith(".pdf"):
        raise StoreError("网页归档仅接受 PDF 文件")
    try:
        raw = base64.b64decode(str(payload.get("data") or ""), validate=True)
    except (binascii.Error, ValueError):
        raise StoreError("文件内容不是合法的 base64 数据") from None
    if len(raw) > MAX_FILE_SIZE:
        raise StoreError("网页归档 PDF 最大 30 MiB")
    check_achievement_pdf(io.BytesIO(raw), len(raw))
    digest = hashlib.sha256(raw).hexdigest()
    with LOCK:
        data = load(root, "entries")
        entry = _find(data["items"], entry_id, "词条")
        if url not in {source["url"] for source in entry_web_sources(entry)}:
            raise StoreError("请先将公众号原文链接加到词条正文")
        _archive_paper_pdf(os.path.join(root, WEB_ARCHIVE_DIR), {"sha256": digest, "raw": raw})
        records = entry.setdefault("web_sources", [])
        for record in records:
            if record["url"] == url and record["sha256"] == digest:
                return record
        record = {"url": url, "name": name, "sha256": digest, "size": len(raw), "saved_at": _now()}
        records.append(record)
        save(root, "entries", data)
        return record


def entry_web_pdf_path(root, entry_id, filename):
    if not re.fullmatch(r"[a-f0-9]{64}\.pdf", filename):
        raise StoreError("归档 PDF 不存在")
    entry = _find(load(root, "entries")["items"], entry_id, "词条")
    path = os.path.join(root, WEB_ARCHIVE_DIR, filename)
    for source in entry_web_sources(entry):
        for record in source["pdfs"]:
            if record["sha256"] + ".pdf" == filename and os.path.isfile(path):
                return path, os.path.getsize(path), record["name"]
    raise StoreError("归档 PDF 不存在")


def chat_pdf_files(plan, message, fetch, web_snapshot=None):
    """Read only PDF attachments on the message proposing this import."""
    if not isinstance(plan, dict):
        return {}
    papers = _import_list(plan.get("papers", []), "papers", 30)
    entries = _import_list(plan.get("entries", []), "entries", 50)
    urls = set(wechat_urls(message.get("content")))
    available = {a["id"]: a for a in message.get("attachments") or [] if a.get("id")}
    files = {}
    for node, is_web in [(row, False) for row in papers] + [(row, True) for row in entries]:
        if not isinstance(node, dict):
            continue
        url = node.get("web_url")
        if is_web and ("web_url" in node or "attachment_id" in node):
            if not isinstance(url, str) or url not in urls:
                raise StoreError("请在发起归档的消息中提供公众号原文链接")
            if "attachment_id" not in node:
                if not web_snapshot or len(files) >= 4 or url in files:
                    raise StoreError("每批最多归档 4 份 PDF，同一网页只提交一次")
                files[url] = web_snapshot(url)
                continue
        if "attachment_id" not in node:
            continue
        aid = node["attachment_id"]
        if not isinstance(aid, str) or aid not in available:
            raise StoreError("PDF 必须来自发起这份草稿的同一条消息，请重新附上文件")
        if aid in files or len(files) >= 4:
            raise StoreError("每批最多归档 4 个不同的 PDF，每份 PDF 只分配给一条来源")
        att = available[aid]
        name = _safe_filename(att.get("filename"))
        limit = MAX_FILE_SIZE if is_web else PAPER_FILE_LIMIT
        if not name.lower().endswith(".pdf") or att.get("size_bytes", 0) > limit:
            raise StoreError("只归档不超过 %d MiB 的 PDF：%s" % (limit // 1048576, name))
        raw = fetch(aid)
        if len(raw) > limit or not raw.startswith(b"%PDF-"):
            raise StoreError("附件不是受支持的 PDF 或超过 %d MiB：%s" % (limit // 1048576, name))
        if is_web:
            check_achievement_pdf(io.BytesIO(raw), len(raw))
        files[aid] = {"name": name, "size": len(raw),
                      "sha256": hashlib.sha256(raw).hexdigest(), "raw": raw}
    return files


def _archive_paper_pdf(root, archive):
    target = os.path.join(root, archive["sha256"] + ".pdf")
    os.makedirs(root, exist_ok=True)
    if not os.path.isfile(target):
        with tempfile.NamedTemporaryFile(dir=root, delete=False) as fh:
            temp = fh.name
            try:
                fh.write(archive["raw"])
                fh.flush()
                try:
                    os.link(temp, target)
                    return
                except FileExistsError:
                    pass
            finally:
                os.unlink(temp)
    with open(target, "rb") as existing:
        if existing.read(PAPER_FILE_LIMIT + 1) != archive["raw"]:
            raise StoreError("归档目录中的同名 PDF 与原件不一致，请管理员检查")


def _paper_file_view(paper_id, record):
    metadata = {key: record[key] for key in ("name", "size", "sha256")}
    metadata["url"] = "/docs/api/papers/%s/files/%s.pdf" % (paper_id, record["sha256"])
    return metadata


def paper_pdf_names(papers):
    """Give each registered digest one portable title-based filename."""
    names, used = {}, set()
    # Records are inserted at the front, so the first association keeps its name.
    for paper in reversed(papers):
        title = unicodedata.normalize("NFC", str(paper.get("title") or ""))
        stem = re.sub(r'[\x00-\x1f\x7f<>:"/\\|?*]', " ", title)
        stem = " ".join(stem.split()).strip(" .")
        stem = stem.encode("utf-8")[:160].decode("utf-8", errors="ignore").rstrip(" .") or "文献"
        if re.fullmatch(r"(?:con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])", stem.split(".")[0], re.I):
            stem = "文献 - " + stem
        year = str(paper.get("year") or "")
        year = year if re.fullmatch(r"[0-9]{4}", year) else ""
        for file in paper.get("files") or []:
            digest = file.get("sha256")
            if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest) or digest in names:
                continue
            name = stem + ".pdf"
            if name.casefold() in used and year:
                name = "%s - %s.pdf" % (stem, year)
            if name.casefold() in used:
                variant = "%s - %s" % (stem, digest[:12])
                name = variant + ".pdf"
                number = 2
                while name.casefold() in used:
                    name = "%s - %d.pdf" % (variant, number)
                    number += 1
            used.add(name.casefold())
            names[digest] = name
    return names


def paper_file_path(root, archive_root, paper_id, filename, zotero=None):
    if not re.fullmatch(r"[a-f0-9]{64}\.pdf", filename or ""):
        raise StoreError("找不到文献 PDF")
    with LOCK:
        papers = load(root, "papers")["items"]
        paper = _find(papers, paper_id)
        metadata = next((item for item in paper.get("files", [])
                         if item.get("sha256") == filename[:-4]), None)
        if not metadata:
            raise StoreError("找不到文献 PDF")
        digest = metadata["sha256"]
        path = available_paper_pdfs({digest}, archive_root, papers, zotero).get(digest)
        if not path:
            raise StoreError("找不到文献 PDF")
        name = paper_pdf_names(papers).get(digest, metadata["name"])
        return path, os.path.getsize(path), name


def _import_node(raw, allowed, required):
    if not isinstance(raw, dict) or set(raw) - set(allowed):
        raise StoreError("导入节点含未知字段或格式错误")
    result = {}
    for field, value in raw.items():
        if field in ("tags", "authors", "links"):
            limit = LIST_LIMITS.get(field, 20)
            result[field] = [_import_text(item, "title" if field == "links" else field)
                             for item in _import_list(value, field, limit)]
        elif field == "web_url":
            if not isinstance(value, str) or len(value) > 1024 or not WECHAT_LINK.fullmatch(value):
                raise StoreError("公众号原文地址无效")
            result[field] = value
        else:
            result[field] = _import_text(value, field)
    if any(not result.get(field) for field in required):
        raise StoreError("导入节点缺少必填字段（%s）" % "、".join(required))
    for field in ("title", "content", "notes", "source"):
        if "[[" in result.get(field, ""):
            raise StoreError("请把双链单独写在 links 列表中")
    return result


def _paper_for_import(papers, title, year, doi):
    if doi:
        doi_matches = [paper for paper in papers if _doi_key(paper.get("doi")) == doi]
        if len(doi_matches) > 1:
            raise StoreError("同一 DOI 匹配到多篇文献，请核对：%s" % title)
        if doi_matches:
            return doi_matches[0]
    matches = []
    key = _key_of(title)
    for paper in papers:
        current_doi = _doi_key(paper.get("doi"))
        current_year = paper.get("year") or ""
        by_title = _key_of(paper.get("title")) == key and (
            not year or not current_year or year == current_year)
        if by_title and doi and current_doi and doi != current_doi:
            raise StoreError("同名文献的 DOI 不一致，请核对：%s" % title)
        if by_title:
            matches.append(paper)
    if len(matches) > 1:
        raise StoreError("匹配到多篇文献，请核对标题或 DOI：%s" % title)
    return matches[0] if matches else None


def import_graph(root, plan, revision=None, archives=None, archive_root=None, zotero=None):
    """预览或追加一个图谱草稿。已有节点与关系保持原样。"""
    if not isinstance(plan, dict) or set(plan) - {"papers", "entries", "citations"}:
        raise StoreError("草稿只接受 papers、entries、citations 三个列表")
    paper_rows = _import_list(plan.get("papers", []), "papers", 30)
    entry_rows = _import_list(plan.get("entries", []), "entries", 50)
    citation_rows = _import_list(plan.get("citations", []), "citations", 60)
    if not (paper_rows or entry_rows or citation_rows):
        raise StoreError("导入草稿为空")

    with LOCK:
        papers = load(root, "papers")
        entries = load(root, "entries")
        files = archives or {}
        hashes = {aid: item["sha256"] for aid, item in files.items()}
        snapshot_parts = [plan, papers, entries]
        if hashes:
            snapshot_parts.append(hashes)
        snapshot = json.dumps(snapshot_parts, sort_keys=True)
        current_revision = hashlib.sha256(snapshot.encode("utf-8")).hexdigest()
        if revision is not None and revision != current_revision:
            raise StoreError("图谱或草稿已变化，请重新预览")

        report = {"revision": current_revision, "added": [], "existing": []}
        new_papers, new_entries, new_citations, new_files = [], [], [], {}
        new_web_files = {}
        registered = {file["sha256"] for paper in papers["items"] for file in paper.get("files") or []}
        available = available_paper_pdfs(registered, archive_root, papers["items"], zotero) if files else {}
        updated_sources = False
        aliases = {}
        submitted_titles = set()

        def register_pdf(paper, archive):
            if not (archive_root or (zotero and zotero.queue)):
                raise StoreError("文献归档目录尚未配置")
            digest = archive["sha256"]
            attachments = paper.setdefault("files", [])
            known = next((file for file in attachments if file["sha256"] == digest), None)
            if known and ((not archive_root and not zotero) or digest in available):
                return None, "内容相同，复用已归档 PDF"
            view = known or _paper_file_view(paper["id"], archive)
            new_files[(paper["id"], digest)] = (paper, archive, view)
            if known:
                return known, "补齐已登记但缺失的 PDF"
            status = "同一文献已有内容不同的 PDF，本次将追加原件" if attachments else "新增 PDF"
            if digest in registered:
                status = "库中已有相同 PDF，复用原件" + ("，本篇另有内容不同的 PDF" if attachments else "")
            attachments.append(view)
            registered.add(digest)
            return view, status

        for raw in paper_rows:
            node = _import_node(raw, (*PAPER_FIELDS, "source", "links", "attachment_id"), ("title", "source"))
            title = node["title"]
            key = _key_of(title)
            year = _year(node.get("year"))
            doi = _doi_key(node.get("doi"))
            if node.get("doi") and not doi:
                raise StoreError("DOI 格式错误，其他链接请放在 url：%s" % title)
            if node.get("url") and not paper_http_url(node["url"]):
                raise StoreError("原文链接应为 HTTP 或 HTTPS：%s" % title)
            archive = files.get(node.get("attachment_id"))
            if node.get("attachment_id") and not archive:
                raise StoreError("PDF 必须作为当前对话消息的附件一起提交：%s" % title)
            if key in submitted_titles:
                raise StoreError("草稿含重复标题：%s" % title)
            submitted_titles.add(key)
            paper = _paper_for_import(papers["items"], title, year, doi)
            if paper:
                aliases[key] = paper
                added_url = node.get("url") if not paper.get("url") else None
                added_doi = doi if not paper.get("doi") else None
                update = {"title": paper["title"]}
                if added_url or added_doi:
                    if added_url:
                        paper["url"] = update["url"] = added_url
                    if added_doi:
                        paper["doi"] = update["doi"] = added_doi
                    updated_sources = True
                file_status = ""
                if archive:
                    view, file_status = register_pdf(paper, archive)
                    if view:
                        update["files"] = [view]
                        updated_sources = True
                if len(update) > 1:
                    update["kind"] = "文献归档" if "files" in update else "文献来源"
                    if file_status:
                        update["pdf_status"] = file_status
                    report["added"].append(update)
                    continue
                existing = {"kind": "文献", "title": title, "matched": paper["title"]}
                if file_status:
                    existing["pdf_status"] = file_status
                report["existing"].append(existing)
                continue
            paper = _clean(node, PAPER_FIELDS)
            paper.update({"id": _new_id("p"), "added_at": _now(), "year": year, "doi": doi})
            pdf_status = register_pdf(paper, archive)[1] if archive else ""
            papers["items"].insert(0, paper)
            aliases[key] = paper
            new_papers.append((paper, node, pdf_status))

        entry_by_key = {_key_of(entry["title"]): entry for entry in entries["items"]}
        entries_by_url = {}
        for entry in entries["items"]:
            for source in entry_web_sources(entry):
                entries_by_url.setdefault(_wechat_key(source["url"]), {})[entry["id"]] = entry
        web_urls = set()

        def register_web_pdf(entry, url, archive, row):
            digest = archive["sha256"]
            records = entry.setdefault("web_sources", [])
            record = next((f for f in records if _wechat_key(f["url"]) == _wechat_key(url)
                           and f["sha256"] == digest), None)
            path = Path(root) / WEB_ARCHIVE_DIR / (digest + ".pdf")
            row["web_url"] = url
            if record and path.is_file():
                row["web_pdf"] = _web_pdf_view(entry, record)
                return False
            if record is None:
                record = {"url": url, "name": archive["name"], "sha256": digest,
                          "size": archive["size"], "saved_at": _now()}
                records.append(record)
            new_web_files[digest] = archive
            row["web_pdf"] = _web_pdf_view(entry, record) if revision is not None else {"name": record["name"]}
            return True

        paper_keys = {_key_of(paper["title"]) for paper in papers["items"]}
        for raw in entry_rows:
            node = _import_node(raw, (*ENTRY_FIELDS, "kind", "source", "links", "web_url", "attachment_id"),
                                ("title", "kind", "content", "source"))
            title = node["title"]
            key = _key_of(title)
            if node["kind"] not in IMPORT_KINDS:
                raise StoreError("词条类型不支持：%s" % node["kind"])
            if key in submitted_titles or key in paper_keys:
                raise StoreError("词条标题与草稿节点或文献冲突：%s" % title)
            submitted_titles.add(key)
            web_url = node.get("web_url")
            archive = None
            if web_url or node.get("attachment_id"):
                archive = files.get(node.get("attachment_id", web_url))
                if not (web_url and archive and node["kind"] == "笔记"):
                    raise StoreError("公众号归档需在原对话同时提交文章 URL 与 PDF，并使用笔记词条")
                web_key = _wechat_key(web_url)
                if web_key in web_urls:
                    raise StoreError("同一草稿只能为同一公众号原文登记一次")
                web_urls.add(web_key)
                matches = list(entries_by_url.get(web_key, {}).values())
                if len(matches) > 1:
                    raise StoreError("公众号原文关联到多个词条，请先核对已有词条")
                if matches:
                    entry = matches[0]
                    if key in entry_by_key and entry_by_key[key] is not entry:
                        raise StoreError("公众号原文与草稿标题指向不同的已有词条")
                    entry_by_key[key] = entry
                    row = {"kind": "公众号归档", "title": entry["title"]}
                    added = register_web_pdf(entry, web_url, archive, row)
                    report["added" if added else "existing"].append(row)
                    continue
                if key in entry_by_key:
                    raise StoreError("已有同名词条。请核对该词条的公众号原文，或区分文章标题")
            if key in entry_by_key:
                report["existing"].append({"kind": node["kind"], "title": title,
                                           "matched": entry_by_key[key]["title"]})
                continue
            entry = _clean(node, ENTRY_FIELDS)
            entry["tags"] = _list(list(dict.fromkeys([node["kind"]] + entry.get("tags", []))), "tags")
            entry.update({"id": _new_id("e"), "added_at": _now()})
            entries["items"].insert(0, entry)
            entry_by_key[key] = entry
            new_entries.append((entry, node, ""))

        def linked_title(label, current):
            key = _key_of(label)
            if key in entry_by_key:
                target = entry_by_key[key]
            elif key in aliases:
                target = aliases[key]
            else:
                target = _paper_for_import(papers["items"], label, "", "")
            if not target or target["id"] == current["id"]:
                raise StoreError("关联目标不存在或指向自身：%s" % label)
            title = target["title"]
            if len(title) > 120 or "[" in title or "]" in title:
                raise StoreError("关联目标标题无法生成双链：%s" % title)
            if target["id"].startswith("p-"):
                canonical = _paper_for_import(papers["items"], title, "", "")
                if _key_of(title) in entry_by_key or canonical["id"] != target["id"]:
                    raise StoreError("双链的文献标题存在歧义：%s" % title)
            return title

        for record, node, pdf_status in new_papers + new_entries:
            field = "content" if "kind" in node else "notes"
            targets = list(dict.fromkeys(linked_title(label, record) for label in node.get("links", [])))
            sections = [node.get(field, ""), "来源：" + node["source"]]
            if targets:
                sections.append("关联：" + "、".join("[[%s]]" % title for title in targets))
            record[field] = _text("\n\n".join(section for section in sections if section), field)
            preview = {k: v for k, v in record.items() if k not in ("id", "added_at")}
            preview["kind"] = node.get("kind", "文献")
            if node.get("web_url"):
                url = node["web_url"]
                register_web_pdf(record, url, files[node.get("attachment_id", url)], preview)
            if pdf_status:
                preview["pdf_status"] = pdf_status
            if revision is None and preview.get("files"):
                # New paper IDs are assigned at commit, so only advertised files
                # on existing nodes already have a stable link in preview.
                preview["files"] = [{k: v for k, v in f.items() if k != "url"}
                                    for f in preview["files"]]
            report["added"].append(preview)

        seen_cites = {(item["from"], item["to"]) for item in papers["citations"]}
        for raw in citation_rows:
            fields = ("from", "to", "source")
            cite = _import_node(raw, fields, fields)
            pair = []
            for field in ("from", "to"):
                label = cite[field]
                paper = aliases.get(_key_of(label)) or _paper_for_import(papers["items"], label, "", "")
                if not paper:
                    raise StoreError("引用端点必须是已登记的文献：%s" % label)
                pair.append(paper)
            ids = (pair[0]["id"], pair[1]["id"])
            if ids[0] == ids[1]:
                raise StoreError("文献不能引用自己")
            item = {"kind": "引用", "title": "%s → %s" % (pair[0]["title"], pair[1]["title"]),
                    "source": cite["source"]}
            if ids in seen_cites:
                report["existing"].append(item)
                continue
            seen_cites.add(ids)
            new_citations.append({"from": ids[0], "to": ids[1], "source": cite["source"]})
            report["added"].append(item)

        filenames = paper_pdf_names(papers["items"]) if hashes else {}
        if revision is not None:
            processed = {file["sha256"]: file["zotero"] for paper in papers["items"]
                         for file in paper.get("files") or []
                         if file.get("zotero") and file["sha256"] in available
                         and zotero and zotero.path(file["zotero"], file["sha256"])}
            for (_, digest), (paper, archive, view) in new_files.items():
                if digest not in processed:
                    if zotero and zotero.queue and digest not in available:
                        processed[digest] = zotero.archive(paper, archive, filenames[digest])
                    else:
                        _archive_paper_pdf(archive_root, archive)
                        processed[digest] = None
                if processed[digest]:
                    view["zotero"] = processed[digest]
        for item in report["added"]:
            if item.get("files"):
                item["files"] = [dict(file, archive_name=filenames[file["sha256"]]) for file in item["files"]]
        if revision is not None:
            for archive in new_web_files.values():
                _archive_paper_pdf(os.path.join(root, WEB_ARCHIVE_DIR), archive)
            if new_papers or new_citations or new_files or updated_sources:
                papers["citations"].extend(new_citations)
                save(root, "papers", papers)
            if new_entries or new_web_files:
                save(root, "entries", entries)
        return report


CHAT_CONFIRMATION = "确认导入"
CHAT_DRAFT_AGE = dt.timedelta(hours=24)
WECHAT_SNAPSHOT_NAME = re.compile(r"[a-f0-9-]{36}-wechat-[a-f0-9]{64}\.json")


def _write_chat_draft(path, data):
    directory = os.path.dirname(path)
    os.makedirs(directory, mode=0o700, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory, delete=False) as fh:
        temp = fh.name
        try:
            json.dump(data, fh, ensure_ascii=False)
            fh.flush()
            os.replace(temp, path)
        finally:
            if os.path.exists(temp):
                os.unlink(temp)


def _snapshot_path(root, session_id, url):
    name = "%s-wechat-%s.json" % (uuid.UUID(session_id), hashlib.sha256(url.encode()).hexdigest())
    return Path(root) / ".chat-imports" / name


def _snapshot_load(root, session_id, message, url):
    path = _snapshot_path(root, session_id, url)
    try:
        with path.open(encoding="utf-8") as fh:
            record = json.load(fh)
    except FileNotFoundError:
        return None
    if (record["message_id"] != message["id"] or
            dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(record["created"]) > CHAT_DRAFT_AGE):
        return None
    return record


def _snapshot_files(root, session_id, message, url):
    stage = _snapshot_load(root, session_id, message, url)
    if stage is None:
        raise StoreError("这条消息没有可用的公众号 PDF，请重新提交原文链接并生成预览")
    return {**stage["file"], "raw": base64.b64decode(stage["pdf"])}


def prepare_wechat_snapshot(root, session_id, message, url, capture):
    sources = {}
    for source in wechat_urls(message.get("content")):
        sources.setdefault(_wechat_key(source), source)
    if not sources:
        raise StoreError("当前消息中未识别到微信公众号原文链接")
    if url is None:
        if len(sources) != 1:
            raise StoreError("当前消息有多篇公众号文章，请指定其中一篇的原文链接")
        key, url = next(iter(sources.items()))
    else:
        candidates = {_wechat_key(source) for source in wechat_urls(url)} if isinstance(url, str) else set()
        if len(candidates) != 1 or not candidates.issubset(sources):
            raise StoreError("指定的公众号链接与当前消息不一致，请使用消息中的原文链接")
        key = candidates.pop()
        url = sources[key]
    entries = load(root, "entries")["items"]
    matches = {entry["id"]: entry for entry in entries
               if any(_wechat_key(source["url"]) == key for source in entry_web_sources(entry))}
    if len(matches) > 1:
        raise StoreError("这条原文已关联到多个词条，请先核对已有词条")
    existing = next(iter(matches.values()), None)
    if existing:
        for source in entry_web_sources(existing):
            if _wechat_key(source["url"]) == key:
                files = [f for f in source["pdfs"]
                         if (Path(root) / WEB_ARCHIVE_DIR / (f["sha256"] + ".pdf")).is_file()]
                if files:
                    return {"status": "existing", "title": existing["title"],
                            "web_url": source["url"], "web_pdf": files[-1]}

    stage = _snapshot_load(root, session_id, message, url)
    if stage is None:
        capture_result = capture(url)
        pdf = capture_result.pop("raw")
        stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", capture_result["title"]).strip(" .")[:110]
        name = _safe_filename((stem or "公众号文章") + ".pdf")
        file = {"name": name, "sha256": hashlib.sha256(pdf).hexdigest(), "size": len(pdf)}
        now = dt.datetime.now(dt.timezone.utc)
        stage = {"message_id": message["id"], "created": now.isoformat(),
                 "file": file, "pdf": base64.b64encode(pdf).decode("ascii"),
                 "review": {**capture_result, "web_url": url, "web_pdf": {"name": name}}}
        with LOCK:
            found = _snapshot_load(root, session_id, message, url)
            if found is not None:
                return {"status": "staged", **found["review"]}
            path = _snapshot_path(root, session_id, url)
            _write_chat_draft(path, stage)
            for candidate in path.parent.iterdir():
                if WECHAT_SNAPSHOT_NAME.fullmatch(candidate.name):
                    try:
                        if now.timestamp() - candidate.stat().st_mtime > CHAT_DRAFT_AGE.total_seconds():
                            candidate.unlink()
                    except FileNotFoundError:
                        pass
    return {"status": "staged", **stage["review"]}


def import_graph_from_chat(root, session_id, messages, request, archive_root=None, fetch=None, zotero=None,
                           web_capture=None):
    """Use a persisted draft and a confirmation read from Multica itself."""
    path = os.path.join(root, ".chat-imports", str(uuid.UUID(session_id)) + ".json")
    current = messages[-1]
    if current.get("role") != "user" or current.get("message_kind") != "message":
        raise StoreError("请在助手对话中发送一条新消息")
    mode = request.get("mode")
    if mode == "wechat" and not set(request) - {"mode", "url"} and web_capture is not None:
        return prepare_wechat_snapshot(root, session_id, current, request.get("url"), web_capture)
    if mode == "preview" and set(request) == {"mode", "plan"}:
        plan = request["plan"]
        files = chat_pdf_files(plan, current, fetch, lambda url: _snapshot_files(root, session_id, current, url))
        with LOCK:
            review = import_graph(root, plan, archives=files, archive_root=archive_root, zotero=zotero)
            if not review["added"]:
                return {"added": [], "existing": review["existing"]}
            code = uuid.uuid4().hex[:12]
            _write_chat_draft(path, {"code": code, "revision": review["revision"], "plan": plan,
                                     "source_message": current["id"],
                                     "created_at": dt.datetime.now(dt.timezone.utc).isoformat()})
            return {"code": code, "added": review["added"], "existing": review["existing"]}

    with LOCK:
        if mode != "apply" or set(request) != {"mode", "code"}:
            raise StoreError("请先生成草稿，确认时只提交草稿编号")
        if current.get("content", "").strip() != CHAT_CONFIRMATION or current.get("attachments"):
            raise StoreError("需要你在当前对话单独回复「确认导入」")
        if len(messages) < 3:
            raise StoreError("当前对话没有可确认的预览，请重新生成草稿")
        try:
            with open(path, encoding="utf-8") as fh:
                draft = json.load(fh)
        except FileNotFoundError:
            raise StoreError("当前对话没有可确认的草稿") from None
        source, preview = messages[-3:-1]
        marker = "草稿编号 " + draft["code"]
        if (request["code"] != draft["code"] or source["id"] != draft["source_message"]
                or preview["role"] != "assistant" or marker not in preview["content"]
                or source.get("task_id") != preview.get("task_id")
                or not source.get("task_id") or not current.get("task_id")
                or source["task_id"] == current["task_id"]):
            raise StoreError("确认只适用于本对话上一条展示的草稿，请重新预览")
        if "result" in draft:
            return draft["result"]
        created = dt.datetime.fromisoformat(draft["created_at"])
        if dt.datetime.now(dt.timezone.utc) - created > CHAT_DRAFT_AGE:
            raise StoreError("草稿已过期，请重新预览")
    files = chat_pdf_files(draft["plan"], source, fetch, lambda url: _snapshot_files(root, session_id, source, url))
    with LOCK:
        with open(path, encoding="utf-8") as fh:
            current_draft = json.load(fh)
        if current_draft["code"] != draft["code"]:
            raise StoreError("草稿已变化，请重新预览")
        if "result" in current_draft:
            return current_draft["result"]
        result = import_graph(root, draft["plan"], revision=draft["revision"],
                              archives=files, archive_root=archive_root, zotero=zotero)
        receipt = {"code": draft["code"], "added": result["added"], "existing": result["existing"]}
        draft.pop("plan")
        draft["result"] = receipt
        _write_chat_draft(path, draft)
        return receipt


# ---------------------------------------------------------------- 成果

def add_achievement(root, fields):
    with LOCK:
        data = load(root, "achievements")
        fields = dict(fields or {})
        fields["date"] = _date(fields.get("date"))
        clean = _clean(fields, ACHIEVE_FIELDS)
        if not clean.get("title"):
            raise StoreError("成果名称必填")
        kind = clean.get("kind") or "其他"
        if kind not in ACHIEVE_KINDS:
            raise StoreError("成果类型必须是：%s" % " / ".join(ACHIEVE_KINDS))
        clean["kind"] = kind
        key = _key_of(clean["title"])
        for item in data["items"]:
            if item.get("kind") == kind and _key_of(item.get("title")) == key:
                raise StoreError("同类型同名成果已登记（id=%s）" % item["id"])
        record = {"id": _new_id("a"), "added_at": _now()}
        record.update(clean)
        data["items"].insert(0, record)
        save(root, "achievements", data)
        return record


def update_achievement(root, aid, fields):
    with LOCK:
        data = load(root, "achievements")
        item = _find(data["items"], aid, "成果")
        fields = dict(fields or {})
        if "date" in fields:
            fields["date"] = _date(fields["date"])
        clean = _clean(fields, ACHIEVE_FIELDS)
        if "title" in clean and not clean["title"]:
            raise StoreError("成果名称不能清空")
        if "kind" in clean and clean["kind"] not in ACHIEVE_KINDS:
            raise StoreError("成果类型必须是：%s" % " / ".join(ACHIEVE_KINDS))
        item.update(clean)
        save(root, "achievements", data)
        return item


def remove_achievement(root, aid):
    with LOCK:
        data = load(root, "achievements")
        _find(data["items"], aid, "成果")
        data["items"] = [i for i in data["items"] if i.get("id") != aid]
        save(root, "achievements", data)
        shutil.rmtree(_files_dir(root, aid), ignore_errors=True)
        return True


# ---------------------------------------------------------------- 成果附件归档

MAX_FILE_SIZE = 30 * 1024 * 1024
_FILES_SUBDIR = "files"


def _safe_filename(name):
    """归档文件名：去路径分隔符与控制字符，防目录穿越；保留中英文与常用符号。"""
    name = str(name or "").strip()
    name = name.replace("\\", "/").split("/")[-1]
    name = re.sub(r"[\x00-\x1f]", "", name).strip()
    if not name or name in (".", ".."):
        raise StoreError("文件名无效")
    if len(name) > 150:
        raise StoreError("文件名超过 150 字，请缩短")
    return name


def _files_dir(root, aid):
    return os.path.join(root, _FILES_SUBDIR, aid)


def check_achievement_pdf(stream, size):
    """检查 PDF 文件头和结尾标记，识别占位文件与明显截断的文件。"""
    head = stream.read(1024)
    stream.seek(max(0, size - 1024))
    if not re.search(rb"%PDF-[0-9]+\.[0-9]+", head) or b"%%EOF" not in stream.read(1024):
        raise StoreError("PDF 文件不完整，无法预览。请上传能在本地正常打开的原件。")


def add_achievement_file(root, aid, filename, b64data):
    with LOCK:
        data = load(root, "achievements")
        item = _find(data["items"], aid, "成果")
        name = _safe_filename(filename)
        try:
            raw = base64.b64decode(str(b64data or ""), validate=True)
        except (binascii.Error, ValueError):
            raise StoreError("文件内容不是合法的 base64 数据")
        if not raw:
            raise StoreError("文件内容为空")
        if len(raw) > MAX_FILE_SIZE:
            raise StoreError("文件超过 %d MiB，请压缩后再传" % (MAX_FILE_SIZE // 1048576))
        if name.lower().endswith(".pdf"):
            check_achievement_pdf(io.BytesIO(raw), len(raw))
        target = os.path.join(_files_dir(root, aid), name)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        if os.path.exists(target):
            raise StoreError("同名文件已存在于该成果的归档目录（%s），请改名后上传" % name)
        tmp = target + ".tmp"
        with open(tmp, "wb") as fh:
            fh.write(raw)
        os.replace(tmp, target)
        item.setdefault("files", []).append({"name": name, "size": len(raw),
                                             "added_at": _now()})
        save(root, "achievements", data)
        return {"name": name, "size": len(raw), "added_at": item["files"][-1]["added_at"]}


def remove_achievement_file(root, aid, name):
    with LOCK:
        data = load(root, "achievements")
        item = _find(data["items"], aid, "成果")
        name = _safe_filename(name)
        files = item.get("files") or []
        left = [f for f in files if f.get("name") != name]
        if len(left) == len(files):
            raise StoreError("该成果没有名为「%s」的附件" % name)
        try:
            os.remove(os.path.join(_files_dir(root, aid), name))
        except OSError:
            pass
        item["files"] = left
        save(root, "achievements", data)
        return True


def achievement_file_path(root, aid, name):
    """返回 (绝对路径, 大小)；文件不存在或登记不一致时报错。"""
    with LOCK:
        data = load(root, "achievements")
        item = _find(data["items"], aid, "成果")
        name = _safe_filename(name)
        if not any(f.get("name") == name for f in (item.get("files") or [])):
            raise StoreError("该成果没有名为「%s」的附件" % name)
        path = os.path.realpath(os.path.join(_files_dir(root, aid), name))
        root_real = os.path.realpath(_files_dir(root, aid))
        if not path.startswith(root_real + os.sep):
            raise StoreError("文件路径无效")
        if not os.path.isfile(path):
            raise StoreError("附件文件已丢失（登记还在）：%s" % name)
        return path, os.path.getsize(path)


# ---------------------------------------------------------------- 汇总视图

def merged(root):
    """图谱页与成果页共用的只读汇总。深拷贝，避免页面层误改存储。

    wiki_links 是 [[双链]] 的解析结果（from/to 都是已存在的 id）：
    词条正文与文献备注里的 [[标题]] 指到同标题词条或文献，渲染层直接当边用。
    """
    with LOCK:
        papers = load(root, "papers")
        interps = load(root, "interpretations")
        achievements = load(root, "achievements")
        entries = load(root, "entries")
        id_by_key = {}
        for e in entries["items"]:
            id_by_key[_key_of(e.get("title"))] = e["id"]
        for p in papers["items"]:
            id_by_key.setdefault(_key_of(p.get("title")), p["id"])
        wiki_links, seen = [], set()

        def _collect(src_id, text):
            for title in extract_wiki_links(text):
                tid = id_by_key.get(_key_of(title))
                if tid and tid != src_id and (src_id, tid) not in seen:
                    seen.add((src_id, tid))
                    wiki_links.append({"from": src_id, "to": tid})

        for e in entries["items"]:
            _collect(e["id"], e.get("content"))
        for p in papers["items"]:
            _collect(p["id"], p.get("notes"))
        return {
            "papers": copy.deepcopy(papers["items"]),
            "citations": copy.deepcopy(papers.get("citations", [])),
            "interpretations": copy.deepcopy(interps["items"]),
            "achievements": copy.deepcopy(achievements["items"]),
            "entries": copy.deepcopy(entries["items"]),
            "wiki_links": wiki_links,
            "generated_at": _now(),
        }


def _wiki_label(value):
    """可用于标题、列表项与 Markdown 链接文字的单行文字。"""
    return re.sub(r"([\\`*_[\]<>])", r"\\\1", " ".join(str(value or "").split()))


def _wiki_pages(data, available, pdf_names, web_files):
    papers = data["papers"]
    entries = data["entries"]
    paper_ids = {p["id"] for p in papers}
    titles, pages, keywords = {}, {}, {}
    paths = {}
    for records, folder in ((entries, "topics"), (papers, "sources")):
        for record in records:
            record_id = record["id"]
            if not re.fullmatch(r"[a-z0-9-]+", record_id):
                raise StoreError("Wiki 条目标识无效")
            paths[record_id] = "wiki/%s/%s.md" % (folder, record_id)
            titles.setdefault(_key_of(record["title"]), record_id)
    topic_titles = {_key_of(e["title"]): e["id"] for e in entries}
    records = {item["id"]: item["title"] for item in entries + papers}
    tagged_papers = {}
    for item in papers + entries:
        for tag in item.get("tags") or []:
            key = _key_of(tag)
            if not key:
                continue
            if key not in keywords:
                keyword_id = topic_titles.get(key)
                if not keyword_id:
                    keyword_id = "keyword-" + hashlib.sha256(key.encode()).hexdigest()[:24]
                    records[keyword_id] = tag
                    paths[keyword_id] = "wiki/topics/%s.md" % keyword_id
                    titles.setdefault(key, keyword_id)
                keywords[key] = keyword_id
            if item["id"] in paper_ids:
                tagged_papers.setdefault(keywords[key], set()).add(item["id"])

    related = {}
    for edge in data["wiki_links"]:
        source, target = edge["from"], edge["to"]
        related.setdefault(source, set()).add(target)
        related.setdefault(target, set()).add(source)

    def order_key(p):
        return (_key_of(p["title"]), p.get("year") or "", p.get("doi") or "", p["id"])

    sorted_papers = sorted(papers, key=order_key)

    def link(where, target):
        relative = posixpath.relpath(paths[target], posixpath.dirname(where) or ".")
        return "[%s](%s)" % (_wiki_label(records[target]), relative)

    def pdf_link(where, digest, label, fragment=""):
        relative = posixpath.relpath("raw/papers/" + pdf_names[digest], posixpath.dirname(where) or ".")
        return "[%s](%s%s)" % (_wiki_label(label), quote(relative, safe="/"), fragment)

    def archived_file(where, file):
        name, digest = file["name"], file["sha256"]
        if digest not in available:
            return "- %s（原件待补）" % _wiki_label(name)
        canonical = pdf_names[digest]
        original = " · 原文件名 %s" % _wiki_label(name) if canonical != name else ""
        return "- " + pdf_link(where, digest, canonical) + original

    def indexed_names(file):
        canonical = pdf_names.get(file["sha256"])
        return {name.casefold() for name in (file["name"], canonical) if name}

    files_by_name = {}
    for paper in papers:
        for file in paper.get("files") or []:
            for name in indexed_names(file):
                files_by_name.setdefault(name, set()).add(file["sha256"])
    names = sorted(files_by_name, key=lambda name: (-len(name), name))
    pattern = (re.compile(r"\[[^\]\n]+\]\([^\n)]*\)|`[^`\n]+`|(?P<file>" +
                          "|".join(re.escape(name) for name in names) + ")", re.IGNORECASE)
               if names else None)
    pdf_page = re.compile(r"\s*[·・]\s*PDF\s*第\s*([0-9]+)\s*页", re.IGNORECASE)

    def body(where, text, files=()):
        text = WIKI_LINK.sub(lambda match: link(where, titles[_key_of(match[1])])
                            if _key_of(match[1]) in titles else match[0], text or "")
        own = {}
        for file in files:
            for name in indexed_names(file):
                own.setdefault(name, set()).add(file["sha256"])
        # 从已知文件名识别正文引述，保留同名歧义下的原有文字。
        if not pattern:
            return text

        def source_link(match):
            if not match["file"]:
                return match[0]
            name = match[0]
            key = name.casefold()
            candidates = own.get(key, files_by_name[key])
            sha = next(iter(candidates)) if len(candidates) == 1 else ""
            page = pdf_page.match(text, match.end())
            fragment = "#page=" + page[1] if page and page[1].strip("0") else ""
            return pdf_link(where, sha, name, fragment) if sha in available else name

        return pattern.sub(source_link, text)

    def section(lines, label, values):
        values = list(values)
        if values:
            lines.extend(["", "## " + label, ""] + values)

    def tag_links(where, item):
        ids = dict.fromkeys(keywords.get(_key_of(tag)) for tag in item.get("tags") or [])
        return ("- " + link(where, ident) for ident in ids if ident and paths[ident] != where)

    def web_source_rows(where, entry):
        for source in entry_web_sources(entry, web_files):
            yield "- [打开公众号原文](<%s>)" % source["url"]
            for record in source["pdfs"]:
                relative = posixpath.relpath("raw/web/" + record["sha256"] + ".pdf",
                                             posixpath.dirname(where))
                yield "  - [%s](%s) · 归档于 %s" % (
                    _wiki_label(record["name"]), relative, record["saved_at"])

    for paper in papers:
        pid = paper["id"]
        where = paths[pid]
        files = paper.get("files") or []
        lines = ["# " + _wiki_label(paper["title"]), "",
                 "[知识库首页](../../index.md) · [文献索引](index.md)"]
        fields = [("作者", "、".join(paper.get("authors") or [])), ("年份", paper.get("year")),
                  ("期刊", paper.get("venue")), ("DOI", paper.get("doi"))]
        source = ["- %s · %s" % (label, _wiki_label(value)) for label, value in fields if value]
        url = paper_http_url(paper.get("url"))
        if url:
            source.append("- 原文网页 · <%s>" % quote(url, safe=":/%?&=#@+;,$!~*'[]-._"))
        section(lines, "题录", source)
        section(lines, "原文 PDF", (archived_file(where, file) for file in files))
        zotero_links = dict.fromkeys(attachment_url(file.get("zotero")) for file in files)
        lines.extend("- [在 Zotero 中打开 PDF](%s)" % url for url in zotero_links if url)
        section(lines, "关键词", tag_links(where, paper))
        section(lines, "关联条目", ("- " + link(where, target)
                                    for target in sorted(related.get(pid, ())) if target in paths))
        section(lines, "文献笔记", [body(where, paper["notes"], files)] if paper.get("notes") else [])
        section(lines, "解读记录", (body(where, i["summary"], files) for i in data["interpretations"]
                                 if i["paper_id"] == pid and i.get("summary")))
        section(lines, "引用", ("- " + link(where, c["to"]) +
                                (" · " + body(where, c["source"], files) if c.get("source") else "")
                                for c in data["citations"] if c["from"] == pid and c["to"] in paths))
        section(lines, "被引用", ("- " + link(where, c["from"])
                                  for c in data["citations"] if c["to"] == pid and c["from"] in paths))
        pages[where] = "\n".join(lines) + "\n"

    entry_map = {e["id"]: e for e in entries}
    for tid, where in paths.items():
        if tid in paper_ids:
            continue
        entry = entry_map.get(tid, {})
        index_link = "[主题索引](index.md)" if entry else "[关键词索引](../keywords.md)"
        lines = ["# " + _wiki_label(records[tid]), "", "[知识库首页](../../index.md) · " + index_link]
        if entry.get("content"):
            lines.extend(["", body(where, entry["content"])])
        section(lines, "网页来源", web_source_rows(where, entry))
        section(lines, "标签", tag_links(where, entry))
        linked = related.get(tid, set())
        sources = tagged_papers.get(tid, set()) | (linked & paper_ids)
        section(lines, "来源文献", ("- " + link(where, p["id"]) for p in sorted_papers if p["id"] in sources))
        section(lines, "相关主题", ("- " + link(where, target)
                                    for target in sorted(linked - paper_ids) if target in paths))
        if not entry.get("content") and sources:
            lines.extend(["", "可从来源文献核对这个主题的用法与证据。"])
        pages[where] = "\n".join(lines) + "\n"

    raw_index_path = "raw/index.md"
    raw_index = ["# 原始 PDF 索引", "", "[知识库首页](../index.md) · [文献索引](../wiki/sources/index.md)",
                 "", "已归档 %d 份去重 PDF。" % len(available)]
    if not papers:
        raw_index.extend(["", "此知识库暂无文献。"])
    for paper in sorted_papers:
        raw_index.extend(["", "## " + link(raw_index_path, paper["id"]), ""])
        details = [
            "%s · %s" % (label, _wiki_label(value))
            for label, value in (("作者", "、".join(paper.get("authors") or [])),
                                 ("年份", paper.get("year")), ("DOI", paper.get("doi")))
            if value
        ]
        if details:
            raw_index.extend([" / ".join(details), ""])
        files = paper.get("files") or []
        if not files:
            raw_index.append("未关联 PDF。")
        for file in files:
            raw_index.append(archived_file(raw_index_path, file))
    if web_files:
        raw_index.extend(["", "## 网页归档 PDF", ""])
        for entry in sorted(entries, key=order_key):
            if any(source["pdfs"] for source in entry_web_sources(entry, web_files)):
                raw_index.append("- " + link(raw_index_path, entry["id"]))
                raw_index.extend("  " + row for row in web_source_rows(raw_index_path, entry))
    pages[raw_index_path] = "\n".join(raw_index) + "\n"

    source_index = "wiki/sources/index.md"
    source_rows = ["# 文献索引", "", "[知识库首页](../../index.md) · [原始 PDF 索引](../../raw/index.md)", ""]
    for paper in sorted_papers:
        year = "（%s）" % _wiki_label(paper["year"]) if paper.get("year") else ""
        source_rows.append("- " + link(source_index, paper["id"]) + year)
    pages[source_index] = "\n".join(source_rows) + "\n"

    topic_index = "wiki/topics/index.md"
    topic_rows = ["# 主题索引", "", "[知识库首页](../../index.md) · [关键词索引](../keywords.md)"]
    sorted_entries = sorted(entries, key=order_key)
    section(topic_rows, "主题", ("- " + link(topic_index, e["id"]) for e in sorted_entries if not e.get("stub")))
    section(topic_rows, "待补充", ("- " + link(topic_index, e["id"]) for e in sorted_entries if e.get("stub")))
    pages[topic_index] = "\n".join(topic_rows) + "\n"

    keyword_index = "wiki/keywords.md"
    keyword_rows = ["# 关键词索引", "", "[知识库首页](../index.md) · [主题索引](topics/index.md)", ""]
    for _, ident in sorted(keywords.items()):
        count = len(tagged_papers.get(ident, set()) | (related.get(ident, set()) & paper_ids))
        keyword_rows.append("- %s · %d 篇关联文献" % (link(keyword_index, ident), count))
    pages[keyword_index] = "\n".join(keyword_rows) + "\n"

    index = ["# 默认知识库", "", "收录 %d 篇文献、%d 个主题、%d 个关键词和 %d 份归档 PDF。" % (
        len(papers), sum(not e.get("stub") for e in entries), len(keywords), len(available)), "",
        "- [文献索引](%s)" % source_index, "- [主题索引](%s)" % topic_index,
        "- [关键词索引](%s)" % keyword_index, "- [原始 PDF 索引](%s)" % raw_index_path,
        "- [更新记录](log.md)"]
    pages["index.md"] = "\n".join(index)
    return pages


def available_paper_pdfs(hashes, archive_root, papers=(), zotero=None):
    """Return registered PDF files that are present in the configured archive."""
    found = {}
    if archive_root:
        archive = Path(archive_root)
        found = {sha: archive / (sha + ".pdf") for sha in hashes
                 if isinstance(sha, str) and re.fullmatch(r"[a-f0-9]{64}", sha)
                 and (archive / (sha + ".pdf")).is_file()}
    if zotero:
        for paper in papers:
            for file in paper.get("files") or ():
                digest = file.get("sha256")
                if digest in hashes and file.get("zotero"):
                    path = zotero.path(file["zotero"], digest)
                    if path:
                        found[digest] = path
    return found


def publish_default_wiki(root, archive_root, zotero=None):
    """从确认后的知识库生成 Markdown 版本，完整版本就绪后原子更新默认库入口。"""
    with LOCK:
        library = Path(root) / "libraries"
        versions = library / ".versions"
        blobs = library / ".raw"
        current = library / "default"
        if current.exists() and not current.is_symlink():
            raise StoreError("默认知识库路径已被占用，请管理员检查")
        previous = os.readlink(current) if current.is_symlink() else ""
        if previous and not re.fullmatch(r"\.versions/[a-f0-9]{64}", previous):
            raise StoreError("默认知识库版本路径无效")
        data = merged(root)
        files = {f["sha256"] for p in data["papers"] for f in p.get("files") or []}
        available = available_paper_pdfs(files, archive_root, data["papers"], zotero)
        pdf_names = paper_pdf_names(data["papers"])
        legacy_names = sorted(sha for sha in available if (current / "raw" / (sha + ".pdf")).is_file())
        web_hashes = {record["sha256"] for entry in data["entries"]
                      for source in entry_web_sources(entry) for record in source["pdfs"]}
        web_files = available_paper_pdfs(web_hashes, Path(root) / WEB_ARCHIVE_DIR)
        pages = _wiki_pages(data, available, pdf_names, web_files)
        state = {"pages": sum(path.startswith("wiki/") for path in pages),
                 "pdfs": len(available), "missing_pdfs": len(files) - len(available)}
        source_paths = {sha: str(path) for sha, path in available.items()
                        if zotero and zotero.storage in path.parents}
        revision_payload = [pages, pdf_names, legacy_names, state]
        if source_paths:
            revision_payload.append(source_paths)
        content = hashlib.sha256(json.dumps(revision_payload, ensure_ascii=False,
                                             sort_keys=True).encode()).hexdigest()
        report = {"status": "published", "library": "default", "path": str(current), **state}
        if previous and (current / ".revision").read_text(encoding="ascii").strip() == content:
            return report

        versions.mkdir(parents=True, exist_ok=True)
        blobs.mkdir(exist_ok=True)
        revision = hashlib.sha256((content + previous).encode()).hexdigest()
        name = ".versions/" + revision
        with tempfile.TemporaryDirectory(prefix=".publish-", dir=library) as temp:
            pending = Path(temp) / "release"
            raw_dir = pending / "raw"
            source_dir = raw_dir / "papers"
            source_dir.mkdir(parents=True)
            for folder in ("sources", "topics"):
                (pending / "wiki" / folder).mkdir(parents=True)
            for sha, source in available.items():
                if sha in source_paths:
                    target = os.path.relpath(source_paths[sha], library / name / "raw/papers")
                    (source_dir / pdf_names[sha]).symlink_to(target)
                    continue
                blob = blobs / (sha + ".pdf")
                if not blob.exists():
                    copy_path = Path(temp) / "pdf"
                    shutil.copyfile(source, copy_path)
                    if hashlib.sha256(copy_path.read_bytes()).hexdigest() != sha:
                        raise StoreError("归档 PDF 摘要与题录不一致")
                    copy_path.chmod(0o444)
                    copy_path.replace(blob)
                os.link(blob, source_dir / pdf_names[sha])
            for sha in legacy_names:
                (raw_dir / (sha + ".pdf")).symlink_to("papers/" + pdf_names[sha])
            if web_files:
                web_dir = raw_dir / "web"
                web_dir.mkdir()
                for sha, source in web_files.items():
                    os.link(source, web_dir / (sha + ".pdf"))
            log = (current / "log.md").read_text(encoding="utf-8") if previous else "# 更新记录\n"
            pages["log.md"] = log + "\n- %s · 同步 %d 页 Wiki、%d 份 PDF。\n" % (
                _now(), state["pages"], state["pdfs"])
            for rel, text in pages.items():
                (pending / rel).write_text(text, encoding="utf-8")
            (pending / ".revision").write_text(content + "\n", encoding="ascii")
            if not (library / name).exists():
                pending.rename(library / name)
            pointer = Path(temp) / "default"
            pointer.symlink_to(name, target_is_directory=True)
            pointer.replace(current)
        return report
