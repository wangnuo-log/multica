#!/usr/bin/env python3
"""Manage the PI PDF library through Zotero 10+'s official loopback API."""

import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from zotero_archive import ITEM_KEY, PDF_LIMIT, ZoteroError, title_key, valid_pdf_name, write_json


ITEMS = "/api/users/0/items"
ALPHABET = "23456789ABCDEFGHIJKLMNPQRSTUVWXYZ"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class ZoteroHTTPError(ZoteroError):
    def __init__(self, status):
        self.status = status
        if status == 401:
            message = "Zotero 写入授权失效，请在本机重新运行 authorize。"
        elif status == 403:
            message = "Zotero 拒绝访问。请检查高级设置中的本地 API 及当前授权。"
        elif status == 412:
            message = "Zotero 文献库实例或附件版本发生变化。请核对后重试。"
        else:
            message = "Zotero 本地 API 返回 HTTP %d。" % status
        super().__init__(message)


def zotero_key(*identity):
    number = int(hashlib.sha256(json.dumps(identity).encode()).hexdigest(), 16)
    out = []
    for _ in range(8):
        number, remainder = divmod(number, len(ALPHABET))
        out.append(ALPHABET[remainder])
    return "".join(out)


def doi_key(value):
    return re.sub(r"^(?:doi:\s*|https?://(?:dx\.)?doi\.org/)", "", str(value or "").strip(),
                  flags=re.I).casefold()


class LocalZotero:
    def __init__(self, port, storage, credential_file):
        self.base = "http://127.0.0.1:%d" % port
        self.port = port
        self.storage = Path(storage).resolve()
        self.credentials = Path(credential_file).expanduser()
        self.opener = build_opener(ProxyHandler({}), NoRedirect())
        self.server = ""
        self.key = ""

    def request(self, path, method="GET", body=None, content_type=None, headers=None, auth=True, timeout=15):
        request_headers = {"Zotero-API-Version": "3", "User-Agent": "PI-Zotero-CLI/1"}
        if self.server and auth:
            request_headers["Zotero-Server-ID"] = self.server
        if method != "GET" and self.key and auth:
            request_headers["Zotero-API-Key"] = self.key
        if body is not None:
            if content_type is None:
                body, content_type = json.dumps(body, ensure_ascii=False).encode(), "application/json"
            request_headers["Content-Type"] = content_type
        request_headers.update(headers or {})
        try:
            with self.opener.open(Request(self.base + path, body, request_headers, method=method),
                                  timeout=timeout) as response:
                return response.read(8 * 1024 * 1024 + 1), response.headers
        except HTTPError as exc:
            raise ZoteroHTTPError(exc.code) from None
        except (OSError, URLError):
            raise ZoteroError("无法访问本机 Zotero。请确认打开了指定的文献库和本地 API。") from None

    def json(self, path, **kwargs):
        raw, _ = self.request(path, **kwargs)
        return json.loads(raw) if raw else {}

    def connect(self, write=False):
        _, headers = self.request("/api/", auth=False)
        self.server = headers.get("Zotero-Server-ID", "")
        if headers.get("Zotero-API-Version") != "3" or not self.server:
            raise ZoteroError("归档需使用支持本地写入的 Zotero 10 或更新版本。")
        if write:
            try:
                if self.credentials.stat().st_mode & 0o077:
                    raise ZoteroError("Zotero 凭据文件应仅允许当前用户读取。")
                data = json.loads(self.credentials.read_bytes())
            except FileNotFoundError:
                raise ZoteroError("请先在 Zotero 本机运行 authorize 并授权写入。") from None
            if data.get("server_id") != self.server or not isinstance(data.get("key"), str) or not data["key"]:
                raise ZoteroError("写入授权与当前文献库不符，请核对后重新授权。")
            self.key = data["key"]
        return self.server

    def authorize(self):
        self.connect()
        answer = self.json("/api/local/authorize", method="POST", body={"appName": "Multica PI 文献归档"}, timeout=150)
        if answer.get("remember") is not True or not isinstance(answer.get("key"), str) or not answer["key"]:
            raise ZoteroError("归档一次会用到多次写入。请在 Zotero 授权对话中选择「总是允许」。")
        self.credentials.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        write_json(self.credentials, {"server_id": self.server, "key": answer["key"]})

    def items(self, path, **filters):
        limit, start = 50, 0
        while True:
            query = urlencode({"limit": limit, "start": start, **filters})
            rows = self.json(path + "?" + query)
            if not isinstance(rows, list):
                raise ZoteroError("Zotero 返回了无效的文献列表。")
            yield from (row["data"] for row in rows)
            if len(rows) < limit:
                return
            start += len(rows)

    def item(self, key):
        try:
            return self.json(ITEMS + "/" + key)["data"]
        except ZoteroHTTPError as exc:
            if exc.status == 404:
                return None
            raise

    def create_item(self, record):
        response = self.json(ITEMS, method="POST", body=[record])
        if response.get("failed") or not (response.get("successful") or response.get("unchanged")):
            raise ZoteroError("Zotero 未接受题录或附件。请检查字段和文献库的写权限。")
        saved = self.item(record["key"])
        if not saved:
            raise ZoteroError("Zotero 未返回已保存的文献记录。")
        return saved

    def papers(self, **filters):
        return (row for row in self.items(ITEMS + "/top", **filters)
                if row.get("itemType") not in {"attachment", "note", "annotation"})

    def search(self, query):
        doi = doi_key(query)
        if re.fullmatch(r"10\.\d{4,9}/\S+", doi):
            return (row for row in self.papers() if doi_key(row.get("DOI")) == doi)
        return self.papers(q=query)

    def paper(self, data):
        title = title_key(data["title"])
        year = str(data.get("year") or "")
        doi = doi_key(data.get("doi"))
        records = list(self.papers())
        exact = [row for row in records if doi and doi_key(row.get("DOI")) == doi]
        match = exact or [
            row for row in records if title_key(row.get("title", "")) == title
            and (not year or not row.get("date")
                 or re.search(r"(?<!\d)" + re.escape(year) + r"(?!\d)", row["date"]))
            and (not doi or not row.get("DOI") or doi_key(row["DOI"]) == doi)
        ]
        if len(match) > 1:
            raise ZoteroError("Zotero 中存在多条相符题录，请先在 Zotero 核对后重试。")
        if match:
            return match[0]["key"]
        key = zotero_key(self.server, "paper", doi or [title, year])
        creators = [{"creatorType": "author", "name": value} for value in data.get("authors", [])]
        item = {"key": key, "version": 0, "itemType": "journalArticle", "title": data["title"],
                "creators": creators, "date": year, "DOI": doi, "url": data.get("url", ""),
                "publicationTitle": data.get("venue", ""), "tags": [{"tag": tag} for tag in data.get("tags", [])]}
        return self.create_item(item)["key"]

    def file_path(self, attachment):
        try:
            raw, _ = self.request(ITEMS + "/" + attachment + "/file/view/url")
        except ZoteroHTTPError as exc:
            if exc.status == 404:
                return None
            raise
        parsed = urlsplit(raw.decode().strip())
        if parsed.scheme != "file" or parsed.netloc not in ("", "localhost") or parsed.query or parsed.fragment:
            return None
        file = Path(unquote(parsed.path))
        folder = self.storage / attachment
        if folder.is_symlink() or file.is_symlink() or file.parent.resolve() != folder or not file.is_file():
            return None
        return folder / file.name

    def upload(self, attachment, raw, filename, md5):
        path = ITEMS + "/" + attachment + "/file"
        unchanged = {"If-None-Match": "*"}

        def form(values):
            return self.json(path, method="POST", body=urlencode(values).encode(),
                             content_type="application/x-www-form-urlencoded", headers=unchanged)

        permission = form({"md5": md5, "filename": filename, "filesize": len(raw), "mtime": int(time.time() * 1000)})
        if permission.get("exists") == 1:
            return
        key = permission.get("uploadKey")
        target = urlsplit(permission.get("url", ""))
        if (not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", key)
                or target.path != "/api/local/uploads/" + key
                or target.query or target.fragment or target.username or target.password
                or (target.netloc and (target.scheme != "http" or target.port != self.port
                                       or target.hostname not in ("localhost", "127.0.0.1", "::1")))):
            raise ZoteroError("Zotero 返回的上传地址不属于当前本机实例。")
        self.request(target.path, method="POST", body=raw,
                     content_type=permission.get("contentType") or "application/octet-stream",
                     auth=False, timeout=45)
        form({"upload": key})

    def archive(self, data, source, digest, filename):
        if not valid_pdf_name(filename):
            raise ZoteroError("待归档的 PDF 文件名无效。")
        with source.open("rb") as stream:
            raw = stream.read(PDF_LIMIT + 1)
        if not raw.startswith(b"%PDF-") or len(raw) > PDF_LIMIT or hashlib.sha256(raw).hexdigest() != digest:
            raise ZoteroError("待归档的 PDF 与提交摘要不一致或超过大小限制。")
        md5 = hashlib.md5(raw).hexdigest()  # Required by the Zotero attachment upload protocol.
        for entry in self.items(ITEMS, itemType="attachment"):
            if entry.get("contentType") != "application/pdf" or entry.get("md5") not in (None, "", md5):
                continue
            original = self.file_path(entry["key"])
            if original and original.stat().st_size == len(raw) and original.read_bytes() == raw:
                return {"server_id": self.server, "item": entry.get("parentItem") or entry["key"],
                        "attachment": entry["key"], "filename": original.name}
        paper = self.paper(data)
        attachment = zotero_key(self.server, "pdf", digest)
        existing = self.item(attachment)
        if existing:
            if existing.get("parentItem") != paper or existing.get("itemType") != "attachment":
                raise ZoteroError("Zotero 中已有对应附件记录，请核对题录及本机文件。")
        else:
            self.create_item({"key": attachment, "version": 0, "itemType": "attachment",
                              "parentItem": paper, "linkMode": "imported_file", "title": filename,
                              "contentType": "application/pdf", "filename": filename})
        self.upload(attachment, raw, filename, md5)
        original = self.file_path(attachment)
        if not original or original.stat().st_size != len(raw) or original.read_bytes() != raw:
            raise ZoteroError("Zotero 已更新附件记录，但在指定原件目录中找不到经过核验的 PDF。")
        return {"server_id": self.server, "item": paper, "attachment": attachment, "filename": original.name}


def serve(client, queue):
    queue.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (queue / ".worker.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ZoteroError("此入库目录已有 Zotero 收件服务在运行。") from None
        while True:
            for job in sorted(queue.iterdir()):
                if job.is_symlink() or not re.fullmatch(r"[a-f0-9]{64}", job.name):
                    continue
                staged, request, result = (job / name for name in ("source.pdf", "request.json", "result.json"))
                if result.exists() or not (staged.is_file() and request.is_file()):
                    continue
                if request.is_symlink() or staged.is_symlink():
                    continue
                try:
                    meta = json.loads(request.read_bytes())
                    client.connect(write=True)
                    ref = client.archive(meta["paper"], staged, meta["sha256"], meta["filename"])
                    outcome = {"zotero": ref, "sha256": meta["sha256"]}
                except (KeyError, TypeError, OSError, ValueError) as exc:
                    outcome = {"error": str(exc) if isinstance(exc, ZoteroError) else "Zotero 收件数据无效或无法写入。"}
                if "zotero" in outcome:
                    staged.unlink()
                write_json(result, outcome)
            time.sleep(0.25)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=23119)
    parser.add_argument("--storage", type=Path, default=Path.home() / "Zotero/storage")
    parser.add_argument("--credential-file", default="~/pi-platform-secrets/zotero-local.json")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status")
    sub.add_parser("authorize")
    sub.add_parser("serve").add_argument("--queue", type=Path, required=True)
    search = sub.add_parser("search")
    search.add_argument("query")
    sub.add_parser("annotations").add_argument("attachment")
    args = parser.parse_args()
    try:
        client = LocalZotero(args.port, args.storage, args.credential_file)
        if args.command == "authorize":
            client.authorize()
            result = {"status": "authorized", "server_id": client.server}
        elif args.command == "serve":
            serve(client, args.queue)
            return 0
        elif args.command == "search":
            client.connect()
            result = list(client.search(args.query))
        elif args.command == "annotations":
            if not ITEM_KEY.fullmatch(args.attachment):
                raise ZoteroError("附件标识格式无效。")
            client.connect()
            result = list(client.items(ITEMS + "/" + args.attachment + "/children", itemType="annotation"))
        else:
            result = {"status": "ready", "server_id": client.connect()}
        print(json.dumps(result, ensure_ascii=False))
    except (OSError, ValueError, KeyError) as exc:
        print(json.dumps({"error": str(exc) if isinstance(exc, ZoteroError) else "无法完成 Zotero 命令。"},
                         ensure_ascii=False), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
