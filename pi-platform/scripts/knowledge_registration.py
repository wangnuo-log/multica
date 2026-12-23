"""Project-bound achievement registration in a dedicated synthetic sandbox."""
import datetime
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import urllib.error
from urllib.parse import urlparse
from uuid import UUID

from knowledge_preflight import _access, _unique_fields
import knowledge_store as store


def _config():
    root = Path(os.environ["PI_KNOWLEDGE_REGISTER_ROOT"])
    workspace, project = (os.environ["PI_KNOWLEDGE_REGISTER_" + key + "_ID"]
                          for key in ("WORKSPACE", "PROJECT"))
    if (any(str(UUID(i)) != i for i in (workspace, project))
            or root.parent != Path("/tmp") or not re.fullmatch(r"t22-knowledge-[\w-]{6,}", root.name)
            or root.is_symlink() or not root.is_dir() or root.stat().st_uid != os.geteuid()
            or stat.S_IMODE(root.stat().st_mode) != 0o700):
        raise ValueError
    return root, workspace, project


def _bound(root, workspace, project):
    marker = root / "binding.json"
    if marker.is_symlink() or not marker.is_file():
        raise ValueError
    binding = json.loads(marker.read_text(), object_pairs_hook=_unique_fields)
    if (binding.get("synthetic") is not True or binding.get("workspace") != workspace
            or binding.get("project") != project):
        raise ValueError


def _input(handler):
    if (handler.headers.get("Content-Type", "").split(";")[0].strip() != "application/json"
            or len(handler.headers.get_all("Content-Length", [])) != 1
            or "Transfer-Encoding" in handler.headers):
        raise ValueError
    size = int(handler.headers["Content-Length"])
    if not 0 < size <= 4096:
        raise ValueError
    data = json.loads(handler.rfile.read(size).decode(), object_pairs_hook=_unique_fields)
    if (not isinstance(data, dict) or set(data) != {"title", "kind", "date"}
            or not all(isinstance(v, str) for v in data.values())
            or data["kind"] not in store.ACHIEVE_KINDS
            or not 1 <= len(data["title"].strip()) <= 300
            or not store._key_of(data["title"]) or not data["title"].isprintable()
            or datetime.date.fromisoformat(data["date"]).isoformat() != data["date"]):
        raise ValueError
    return data


def _run(root, workspace, project, authorize, fields):
    # Serialize processes on the private directory. Stage the legacy store write
    # separately so a revoked permission cannot leave a visible record.
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        _bound(root, workspace, project)
        scope = authorize()
        writable = scope[0] in ("owner", "admin")
        if fields and not writable:
            raise PermissionError
        target = root / "achievements.json"
        if target.is_symlink() or (target.exists() and not target.is_file()):
            raise ValueError
        data = store.load(root, "achievements")
        if any(row.get("project") != project for row in data["items"]):
            raise ValueError
        duplicate = False
        with tempfile.TemporaryDirectory(dir=root) as staging:
            if fields:
                store.save(staging, "achievements", data)
                try:
                    store.add_achievement(staging, dict(fields, project=project))
                except store.StoreError:
                    duplicate = True
            _bound(root, workspace, project)
            if authorize() != scope:
                raise PermissionError
            if duplicate:
                return 409, {"error": "duplicate"}
            if fields:
                os.replace(Path(staging) / target.name, target)
                data = store.load(root, "achievements")
            items = [{k: row[k] for k in ("id", "title", "kind", "date")} for row in data["items"]]
            return (201 if fields else 200), dict(project=project, can_register=writable, items=items)
    finally:
        os.close(fd)


def handle_registration(handler, method, http):
    reply = handler._json
    if os.getenv("PI_KNOWLEDGE_REGISTER") != "1":
        return reply(404, {"error": "disabled"})
    if method not in ("GET", "POST"):
        return reply(405, {"error": "method"})
    headers = handler.headers
    if (not handler.auth_check_url or not headers.get("Cookie") or "Authorization" in headers
            or urlparse(handler.path).query
            or method == "POST" and headers.get("X-Requested-With") != "pi-knowledge"):
        return reply(403, {"error": "denied"})
    try:
        fields = _input(handler) if method == "POST" else None
    except (ValueError, RecursionError):
        return reply(400, {"error": "invalid"})

    def get(path):
        request = handler._backend_request(path, {
            "Cookie": headers["Cookie"], "X-Workspace-ID": workspace, "Accept": "application/json",
        })
        try:
            with http.open(request, timeout=5) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403, 404):
                raise PermissionError from None
            raise

    try:
        root, workspace, project = _config()
        viewer = headers.get("X-Knowledge-Viewer")
        if workspace != headers.get("X-Workspace-ID") or not viewer:
            raise PermissionError
        code, body = _run(root, workspace, project,
                          lambda: _access(get, workspace, project, viewer), fields)
    except PermissionError:
        return reply(403, {"error": "denied"})
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return reply(503, {"error": "unavailable"})
    return reply(code, body)
