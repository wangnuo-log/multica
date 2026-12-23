"""Count gaps in a pinned synthetic attachment manifest. No file or index I/O."""

import hashlib
import json
import unicodedata
from urllib.error import HTTPError
from uuid import UUID

from chat_archive import authorize, target
from task_archive import validate_name


def _identifier(value):
    if not isinstance(value, str) or str(UUID(value)) != value or not UUID(value).int:
        raise ValueError


def _authorize(fetch, viewer, scope):
    workspace = scope["workspace_id"]
    try:
        if fetch("/api/me")["id"] != viewer:
            raise PermissionError
        if "session_id" in scope:
            authorize(fetch, workspace, viewer, scope["session_id"])
        else:
            project = scope["project_id"]
            info = fetch("/api/projects/" + project)
            if ((info["workspace_id"], info["id"]) != (workspace, project)
                    or info.get("archived_at")):
                raise PermissionError
            target(fetch, workspace, project, scope["issue_id"])
    except (HTTPError, KeyError, TypeError, ValueError, PermissionError):
        raise PermissionError("archive scope unavailable") from None


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError
        result[key] = value
    return result


def _inventory(rows, scope):
    if not isinstance(rows, list):
        raise ValueError
    items = {}
    for row in rows:
        if (not isinstance(row, dict) or set(row) != {"scope", "attachment_id", "name"}
                or row["scope"] != scope):
            raise ValueError
        aid, name = row["attachment_id"], row["name"]
        _identifier(aid)
        if aid in items or not isinstance(name, str) or len(name.encode("utf-8")) > 255:
            raise ValueError
        # Only a leaf within its immutable attachment ID is representable.
        # Never decode, join, resolve or open a path supplied by a manifest.
        normalized = unicodedata.normalize("NFKC", name)
        validate_name(normalized)
        if (normalized.startswith(".") or normalized != normalized.strip()
                or any(c in normalized for c in (":", "%", "\\"))
                or any(unicodedata.category(c).startswith("C") for c in normalized)):
            raise ValueError
        items[aid] = name
    return items


def _compare(raw, digest, scope):
    if (not isinstance(raw, bytes) or len(raw) > 4 * 1024 * 1024
            or hashlib.sha256(raw).hexdigest() != digest):
        raise ValueError
    data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    if (not isinstance(data, dict) or set(data) != {"synthetic", "scope", "expected", "indexed"}
            or data["synthetic"] is not True or data["scope"] != scope):
        raise ValueError
    expected = _inventory(data["expected"], scope)
    indexed = _inventory(data["indexed"], scope)
    common = expected.keys() & indexed.keys()
    return {"expected": len(expected), "indexed": len(indexed),
            "missing": len(expected) - len(common), "unexpected": len(indexed) - len(common),
            "name_mismatch": sum(expected[key] != indexed[key] for key in common)}


def preflight(fetch, load_snapshot, digest, *, workspace, viewer, project=None, issue=None, session=None):
    """Trusted GET session, immutable byte supplier and independently pinned SHA-256."""
    scope = {"workspace_id": workspace}
    if session is not None and project is None and issue is None:
        scope.update(session_id=session, creator_id=viewer)
    elif session is None and project is not None and issue is not None:
        scope.update(project_id=project, issue_id=issue)
    else:
        raise ValueError("choose one archive scope")
    try:
        for value in (viewer, *scope.values()):
            _identifier(value)
    except ValueError:
        raise ValueError("invalid archive scope") from None

    _authorize(fetch, viewer, scope)
    try:
        result = _compare(load_snapshot(), digest, scope)
    except (OSError, ValueError, TypeError, RecursionError):
        result = None
    _authorize(fetch, viewer, scope)
    if result is None:
        raise ValueError("invalid archive snapshot")
    return result


def configured_review(settings, kind, fetch, workspace, viewer):
    """Only server-bound fixture IDs. The caller cannot specify a file or target."""
    if not settings or kind not in ("task", "chat"):
        raise ValueError
    prefix = kind.upper()
    text = settings[prefix + "_JSON"]
    digest = settings[prefix + "_SHA256"]
    if not text or not digest:
        raise ValueError
    if kind == "chat":
        if settings["CREATOR_ID"] != viewer:
            raise PermissionError
        binding = {"session": settings["SESSION_ID"]}
    else:
        binding = {"project": settings["PROJECT_ID"], "issue": settings["ISSUE_ID"]}
    return preflight(fetch, lambda: text.encode("utf-8"), digest,
                     workspace=workspace, viewer=viewer, **binding)
