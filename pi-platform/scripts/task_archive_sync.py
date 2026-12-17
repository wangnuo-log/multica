#!/usr/bin/env python3
"""Copy Multica task attachments into enrolled task archives."""

import argparse
from contextlib import contextmanager
from dataclasses import dataclass
import errno
import json
import logging
import os
from pathlib import Path
import time
from urllib.error import HTTPError
from urllib.parse import urlencode, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID, uuid4

from project_schedule import TASK, pending_property
from task_archive import (DIRECTORY_FLAGS, STAGING_PREFIX, UPLOAD_DIRECTORY, archive_directory,
                          archive_file, validate_name)


LOG = logging.getLogger("task-archive-sync")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class ProjectScopeChanged(Exception):
    """The server no longer confirms this task in the allowed project."""


class Multica:
    def __init__(self, origin, workspace, token):
        parsed = urlsplit(origin)
        if (parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username
                or parsed.password or parsed.path not in ("", "/") or parsed.query or parsed.fragment or not token):
            raise ValueError("任务归档需要 Multica API 地址及专用凭据。")
        self.origin = origin.rstrip("/")
        self.headers = {"Authorization": "Bearer " + token, "X-Workspace-ID": workspace}
        self.http = build_opener(NoRedirect())

    def issue(self, task_id):
        return self.get("/api/issues/" + task_id)

    def get(self, path):
        request = Request(self.origin + path, headers=self.headers)
        with self.http.open(request, timeout=8) as response:
            return json.load(response)

    def project_task(self, project, task_id):
        filters = {"project_id": project, "ids": task_id, "limit": 2}
        page = self.get("/api/issues?" + urlencode(filters))
        rows = page["issues"]
        if isinstance(rows, list) and len(rows) == 1 and page["total"] == 1:
            return rows[0]
        return None

    def planning_tasks(self, project, agents):
        filters = {"project_id": project, "creator_filters": ",".join(
            "agent:" + value for value in sorted(agents)), "limit": 100}
        offset = 0
        while True:
            page = self.get("/api/issues?" + urlencode(dict(filters, offset=offset)))
            rows = page["issues"]
            yield from rows
            offset += len(rows)
            if offset >= page["total"]:
                return
            if not rows:
                raise ValueError("项目任务分页未完整返回。")

    def property(self, task_id, prop_id, value):
        path = f"/api/issues/{task_id}/properties/{prop_id}"
        data = json.dumps({"value": value}, ensure_ascii=False).encode() if value else None
        request = Request(self.origin + path, data=data, method="PUT" if value else "DELETE",
                          headers={**self.headers, "Content-Type": "application/json"})
        with self.http.open(request, timeout=8):
            pass

    @contextmanager
    def attachment(self, aid):
        request = Request(self.origin + "/api/attachments/" + aid + "/download", headers=self.headers)
        try:
            response = self.http.open(request, timeout=15)
        except HTTPError as exc:
            location = exc.headers.get("Location")
            if exc.code not in {301, 302, 303, 307, 308} or not location:
                raise
            exc.close()
            target = urljoin(request.full_url, location)
            origin, signed = urlsplit(self.origin), urlsplit(target)
            local = (signed.scheme, signed.netloc) == (origin.scheme, origin.netloc)
            if signed.username or signed.password or not signed.hostname or (not local and signed.scheme != "https"):
                raise ValueError("附件下载重定向无效。") from None
            response = self.http.open(Request(target), timeout=15)
        with response:
            yield response


def enrolled_tasks(root, workspace):
    root_fd = os.open(root, DIRECTORY_FLAGS)
    try:
        try:
            directory = os.open(workspace, DIRECTORY_FLAGS, dir_fd=root_fd)
        except FileNotFoundError:
            return []
        try:
            tasks = []
            for entry in os.listdir(directory):
                try:
                    if str(UUID(entry)) == entry:
                        tasks.append(entry)
                except ValueError:
                    continue
            return sorted(tasks)
        finally:
            os.close(directory)
    finally:
        os.close(root_fd)


def committed(uploads, aid, filename, size):
    try:
        child = os.open(aid, DIRECTORY_FLAGS, dir_fd=uploads)
    except FileNotFoundError:
        return False
    try:
        with archive_file(child, filename) as (_, stored_size):
            if stored_size != size:
                raise FileExistsError("已归档的附件大小不符，保留现有文件。")
            return True
    finally:
        os.close(child)


def save_attachment(uploads, aid, filename, size, download, require_scope):
    validate_name(filename)
    if committed(uploads, aid, filename, size):
        return False
    require_scope()
    stage = STAGING_PREFIX + uuid4().hex
    os.mkdir(stage, 0o750, dir_fd=uploads)
    published = False
    stage_fd = os.open(stage, DIRECTORY_FLAGS, dir_fd=uploads)
    try:
        target_fd = os.open(filename, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o640, dir_fd=stage_fd)
        with os.fdopen(target_fd, "wb") as target, download(aid) as source:
            remaining = size
            while remaining:
                chunk = source.read(min(remaining, 1024 * 1024))
                if not chunk:
                    raise OSError("附件下载长度不足。")
                target.write(chunk)
                remaining -= len(chunk)
            if source.read(1):
                raise OSError("附件下载长度超出元数据。")
            target.flush()
            os.fsync(target.fileno())

        # A complete upload directory is nonempty, so another writer cannot
        # replace it with rename. Readers only see the final directory.
        require_scope()
        try:
            os.rename(stage, aid, src_dir_fd=uploads, dst_dir_fd=uploads)
        except OSError as exc:
            if exc.errno not in (errno.EEXIST, errno.ENOTEMPTY) or not committed(uploads, aid, filename, size):
                raise
            return False
        published = True
        return True
    finally:
        if not published:
            try:
                os.unlink(filename, dir_fd=stage_fd)
            except FileNotFoundError:
                pass
        os.close(stage_fd)
        if not published:
            os.rmdir(stage, dir_fd=uploads)


def matches_link(value, task_id):
    if not isinstance(value, str):
        return False
    try:
        link = urlsplit(value)
    except ValueError:
        return False
    return (link.scheme in {"http", "https"} and bool(link.hostname) and not link.username
            and not link.password and not link.fragment and link.path == TASK and link.query == "issue=" + task_id)


@dataclass(frozen=True)
class PlanningEnrollment:
    agents: frozenset
    origin: str
    pending_property_id: str

    def matches(self, issue):
        return issue.get("creator_type") == "agent" and issue.get("creator_id") in self.agents

    def reconcile(self, api, root, workspace, issue, archive_property, require_scope):
        task_id = issue["id"]
        properties = issue.get("properties") or {}
        require_scope()
        with archive_directory(root, workspace, task_id, create=True):
            pass
        if not matches_link(properties.get(archive_property), task_id):
            require_scope()
            api.property(task_id, archive_property, self.origin + TASK + "?" + urlencode({"issue": task_id}))
        marker = pending_property(issue)
        if marker != (properties.get(self.pending_property_id) or ""):
            require_scope()
            api.property(task_id, self.pending_property_id, marker)


def in_scope(issue, workspace, project, task_id):
    return (isinstance(issue, dict)
            and (issue.get("workspace_id"), issue.get("project_id"), issue.get("id"))
            == (workspace, project, task_id))


def sync_once(api, root, workspace, projects, property_id, planning=None):
    if len(projects) != 1:
        raise ValueError("任务归档同步须配置唯一的获准项目。")
    project = str(UUID(next(iter(projects))))
    copied = errors = 0
    tasks = set(enrolled_tasks(root, workspace))
    if planning:
        try:
            for issue in api.planning_tasks(project, planning.agents):
                if isinstance(issue, dict):
                    task_id = issue.get("id")
                    if task_id and in_scope(issue, workspace, project, task_id) and planning.matches(issue):
                        tasks.add(str(UUID(task_id)))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            errors += 1
            LOG.warning("项目规划任务发现待重试 error=%s", type(exc).__name__)
    for task_id in sorted(tasks):
        def require_scope():
            if not in_scope(api.project_task(project, task_id), workspace, project, task_id):
                raise ProjectScopeChanged

        try:
            require_scope()
            issue = api.issue(task_id)
        except ProjectScopeChanged:
            continue
        except HTTPError as exc:
            if exc.code not in (403, 404):
                errors += 1
                LOG.warning("任务读取待重试 task=%s status=%s", task_id, exc.code)
            continue
        except (OSError, ValueError, KeyError, TypeError) as exc:
            errors += 1
            LOG.warning("任务读取待重试 task=%s error=%s", task_id, type(exc).__name__)
            continue
        try:
            if not in_scope(issue, workspace, project, task_id):
                continue
            if planning and planning.matches(issue):
                planning.reconcile(api, root, workspace, issue, property_id, require_scope)
            else:
                if not matches_link((issue.get("properties") or {}).get(property_id), task_id):
                    continue
                with archive_directory(root, workspace, task_id):
                    pass
            attachments = issue.get("attachments") or []
            if not attachments:
                continue
            require_scope()
            with archive_directory(root, workspace, task_id, (UPLOAD_DIRECTORY,), create=True) as uploads:
                for row in attachments:
                    if (not isinstance(row, dict)
                            or (row.get("issue_id"), row.get("workspace_id")) != (task_id, workspace)):
                        continue
                    try:
                        aid = str(UUID(row["id"]))
                        size = row["size_bytes"]
                        if type(size) is not int or size < 0:
                            raise ValueError("附件大小无效。")
                        copied += save_attachment(uploads, aid, row["filename"], size, api.attachment, require_scope)
                    except (OSError, ValueError, KeyError, TypeError) as exc:
                        errors += 1
                        LOG.warning("附件同步待重试 task=%s error=%s", task_id, type(exc).__name__)
        except ProjectScopeChanged:
            continue
        except HTTPError as exc:
            errors += 1
            LOG.warning("任务归档配置待重试 task=%s status=%s", task_id, exc.code)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            errors += 1
            LOG.warning("任务同步待重试 task=%s error=%s", task_id, type(exc).__name__)
    return {"copied": copied, "errors": errors}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--interval", type=int, default=10)
    args = parser.parse_args()
    if args.interval < 1:
        parser.error("轮询秒数须为正数。")
    try:
        workspace = str(UUID(os.environ["PI_TASK_SYNC_WORKSPACE_ID"]))
        projects = {str(UUID(os.environ["PI_TASK_SYNC_PROJECT_IDS"].strip()))}
        property_id = str(UUID(os.environ["PI_TASK_ARCHIVE_PROPERTY_ID"]))
        root = os.environ["PI_TASK_ARCHIVE_ROOT"]
        token = Path(os.environ["PI_TASK_SYNC_TOKEN_FILE"]).read_text().strip()
        api = Multica(os.environ["PI_TASK_SYNC_API_URL"], workspace, token)
        planning = None
        if os.environ.get("PI_TASK_SYNC_AGENT_IDS"):
            agents = frozenset(str(UUID(item.strip())) for item in os.environ["PI_TASK_SYNC_AGENT_IDS"].split(","))
            origin = os.environ["PI_TASK_SYNC_WEB_ORIGIN"].rstrip("/")
            check = urlsplit(origin)
            if (check.scheme not in {"http", "https"} or not check.hostname or check.username or check.password
                    or check.path or check.query or check.fragment):
                raise ValueError("项目规划归档需要有效的同源地址。")
            pending_id = str(UUID(os.environ["PI_TASK_PENDING_PROPERTY_ID"]))
            if pending_id == property_id:
                raise ValueError("归档和待确认需要不同属性。")
            planning = PlanningEnrollment(agents, origin, pending_id)
    except (OSError, KeyError, ValueError):
        parser.error("请核对同步服务配置、获准项目及专用凭据文件。")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    while True:
        start = time.monotonic()
        try:
            result = sync_once(api, root, workspace, projects, property_id, planning)
        except OSError as exc:
            LOG.warning("任务归档挂载不可用，等待下轮重试 error=%s", type(exc).__name__)
            result = {"copied": 0, "errors": 1}
        if args.once or result["copied"] or result["errors"]:
            print(json.dumps(result), flush=True)
        if args.once:
            return int(bool(result["errors"]))
        time.sleep(max(0.1, args.interval - (time.monotonic() - start)))


if __name__ == "__main__":
    raise SystemExit(main())
