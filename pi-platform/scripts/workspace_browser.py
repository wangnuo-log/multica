"""Read-only member-scoped task workspace browser. No paths from the client are roots."""
from functools import lru_cache
import os
from urllib.error import HTTPError
from urllib.parse import parse_qsl, urlsplit
from uuid import UUID

import personal_calendar
import project_schedule
import task_access
import task_archive

LIMIT = 256 * 1024


def catalog(get, workspace, user):
    projects = personal_calendar.load_projects(get, workspace)
    allowed = task_access.bindings()
    visible = {pid: row for pid, row in projects.items()
               if pid in allowed and not row.get("archived_at")}
    if not visible:
        return []
    # Only cache repeated project membership checks within this pass.
    lookup = lru_cache(maxsize=None)(get)
    groups = {}
    for issue in project_schedule.load_issues(get, workspace, visible):
        if task_access.authorized(lookup, workspace, user, issue):
            pid = issue["project_id"]
            groups.setdefault(pid, []).append({"id": issue["id"], "title": issue["title"]})
    return [{"id": pid, "title": visible[pid]["title"], "tasks": sorted(groups[pid], key=sort_key)}
            for pid in sorted(groups)]


def sort_key(item):
    return item["title"].casefold(), item["id"]


def read(root, legacy, workspace, issue, parts, preview):
    if not root:
        raise task_archive.ArchiveUnavailable()
    with task_archive.archive_directory(root, workspace, issue, parts[:-1] if preview else parts,
                                        use_finder=legacy) as fd:
        if not preview:
            return 200, {"entries": [
                {"name": name, "dir": folder, "preview": not folder and name.lower().endswith(project_schedule.TEXT_TYPES)}
                for name, folder in task_archive.list_entries(fd) if project_schedule.visible_name(name)
            ]}
        if not parts[-1].lower().endswith(project_schedule.TEXT_TYPES):
            return 415, {"error": "请选取文本文件。"}
        with task_archive.archive_file(fd, parts[-1]) as (stream, size):
            raw = stream.read(LIMIT + 1)
            if max(size, len(raw)) > LIMIT:
                return 413, {"error": "仅支持预览不超过 256 KiB 的文本。"}
            try:
                if b"\0" not in raw:
                    return 200, {"text": raw.decode("utf-8-sig")}
            except UnicodeDecodeError:
                pass
            return 415, {"error": "仅支持预览 UTF-8 文本。"}


def handle(handler, get, workspace, user):
    reply = handler._json
    denied = {"error": "请重新核对工作区和任务权限。"}
    invalid = {"error": "文件请求参数无效。"}
    try:
        pairs = parse_qsl(urlsplit(handler.path).query, keep_blank_values=True, strict_parsing=True,
                          errors="strict", max_num_fields=6)
        query = dict(pairs)
        if len(query) != len(pairs):
            return reply(400, invalid)
        if query.pop("workspace", "") != workspace or query.pop("user", "") != user:
            return reply(403, denied)
        if query:
            project = str(UUID(query.pop("project")))
            issue = str(UUID(query.pop("issue")))
            path = query.pop("path", "")
            parts = path.split("/") if path else []
            preview = query.pop("preview", None)
            if query or preview not in (None, "1") or (preview and not parts):
                return reply(400, invalid)
            for name in parts:
                task_archive.validate_name(name)
                if not project_schedule.visible_name(name):
                    return reply(404, {"error": "文件不可用。"})
    except (KeyError, ValueError):
        return reply(400, invalid)

    try:
        if len(pairs) == 2:
            projects = catalog(get, workspace, user)
            if projects != catalog(get, workspace, user) or get("/api/me")["id"] != user:
                return reply(403, denied)
            return reply(200, {"projects": sorted(projects, key=sort_key)})

        def authorized():
            current = get("/api/issues/" + issue)
            return (current.get("id") == issue and current.get("project_id") == project
                    and task_access.authorized(get, workspace, user, current))

        if not authorized():
            return reply(403, denied)
        legacy = project == os.environ.get("PI_WORKSPACE_PROJECT")
        root = handler.task_archive_root if legacy else task_access.PROJECTS / project
        result = read(root, legacy, workspace, issue, parts, preview)
        if not authorized() or get("/api/me")["id"] != user:
            return reply(403, denied)
        return reply(*result)
    except HTTPError as exc:
        if exc.code in (401, 403, 404):
            return reply(403, denied)
    except (FileNotFoundError, NotADirectoryError, IsADirectoryError):
        return reply(404, {"error": "目录尚未同步或文件已移动。"})
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return reply(503, {"error": "工作目录暂不可用。"})
