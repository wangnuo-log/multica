"""File-based handoff between the Multica container and the local Zotero CLI."""

import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time
import unicodedata


PDF_LIMIT_MIB = 50
PDF_LIMIT = PDF_LIMIT_MIB * 1024 * 1024
ITEM_KEY = re.compile(r"[23456789ABCDEFGHIJKLMNPQRSTUVWXYZ]{8}")


class ZoteroError(ValueError):
    pass


def title_key(value):
    return " ".join(unicodedata.normalize("NFKC", value).split()).casefold()


def valid_pdf_name(name):
    return (isinstance(name, str) and name.lower().endswith(".pdf")
            and not re.search(r"[/\\\x00-\x1f]", name))


def valid_ref(ref):
    if not isinstance(ref, dict):
        return False
    return (
        isinstance(ref.get("server_id"), str) and bool(ref["server_id"])
        and all(ITEM_KEY.fullmatch(str(ref.get(key, ""))) for key in ("item", "attachment"))
        and valid_pdf_name(ref.get("filename"))
    )


def attachment_url(ref):
    return "zotero://open-pdf/library/items/" + ref["attachment"] if valid_ref(ref) else ""


def atomic_write(path, data):
    path = Path(path)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        pending = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            pending.replace(path)
        finally:
            if pending.exists():
                pending.unlink()


def write_json(path, value):
    atomic_write(path, json.dumps(value, ensure_ascii=False).encode("utf-8"))


class ZoteroArchive:
    def __init__(self, queue, storage, timeout=30):
        self.queue = Path(queue) if queue else None
        self.storage = Path(storage).resolve()
        self.timeout = timeout

    def path(self, ref, digest=None):
        if not valid_ref(ref):
            return None
        directory = self.storage / ref["attachment"]
        if directory.is_symlink():
            return None
        path = directory / ref["filename"]
        if not path.is_symlink() and path.is_file():
            return path
        if digest:
            for candidate in directory.glob("*"):
                if (valid_pdf_name(candidate.name) and not candidate.is_symlink() and candidate.is_file()
                        and candidate.stat().st_size <= PDF_LIMIT
                        and hashlib.sha256(candidate.read_bytes()).hexdigest() == digest):
                    return candidate
        return None

    def archive(self, paper, file, filename):
        fields = ("title", "doi", "year", "url", "venue", "authors", "tags")
        metadata = {key: paper[key] for key in fields if paper.get(key)}
        identity = paper.get("doi") or [title_key(paper["title"]), paper.get("year", "")]
        digest = file["sha256"]
        key = hashlib.sha256(json.dumps([identity, digest]).encode()).hexdigest()
        job = self.queue / key
        job.mkdir(parents=True, exist_ok=True, mode=0o700)
        result, request, staged = job / "result.json", job / "request.json", job / "source.pdf"
        if result.exists():
            saved = json.loads(result.read_bytes())
            if saved.get("sha256") == digest and self.path(saved.get("zotero"), digest):
                return saved["zotero"]
            result.unlink()
        # A completed successful job is also recoverable if the dashboard was restarted
        # before it could commit its own graph transaction.
        if not staged.exists():
            atomic_write(staged, file["raw"])
        if not request.exists():
            write_json(request, {"paper": metadata, "sha256": digest, "filename": filename})
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            if result.exists():
                saved = json.loads(result.read_bytes())
                if saved.get("error"):
                    raise ZoteroError(saved["error"])
                if saved.get("sha256") != digest or not self.path(saved.get("zotero"), digest):
                    raise ZoteroError("Zotero 已写入，但其原件目录在 Multica 中不可读。")
                return saved["zotero"]
            time.sleep(0.2)
        raise ZoteroError("Zotero 没有及时完成归档。请确认本机 Zotero 和收件服务正在运行，再重试原草稿。")
