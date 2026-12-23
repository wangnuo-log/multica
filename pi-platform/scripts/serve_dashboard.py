#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把发票看板作为 Multica 的 /docs 上游来提供，并且要求登录。

数据来源：**每次请求都读台账重新生成**（按 mtime 缓存），所以台账一改，
刷新页面就是新的。台账读不到时退回上一次成功生成的页面，或 --root 里的
静态快照，并在页面顶部标出原因 —— 不会悄悄给你看旧数据。「台账文件还不
存在」单独按空状态提示（台账尚未就位 + 快照日期），不写成读取失败。不加
--ledger 就退化成纯静态服务（旧行为）。

背景（已在 multica v0.11.1 上实测）：
  multica-web 的中间件把 /docs 与 /docs/* 反代到环境变量 DOCS_URL 指向的地址；
  Next.js 会先把带尾斜杠的路径 308 重定向掉（trailingSlash=false），即 /docs/ -> /docs，
  之后才轮到中间件。因此本服务必须做到：
    1. /docs 直接返回 200（不能对目录做 301 跳转到 /docs/，否则形成无限重定向）；
    2. /docs/<相对路径> 返回对应文件；
    3. 请求必须带有效的 Multica 凭据 —— 中间件只做反代、不校验身份，
       所以这里的做法是把浏览器带来的 Cookie（或 Authorization）转发给后端
       /api/me 校验；未通过就 302 到 /login。

用法：
  python3 serve_dashboard.py --ledger /data/finance/报销/报销台账.xlsx \
      --root /srv/dashboard --port 8000 \
      --auth-check-url http://backend:8080/api/me
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
import datetime as dt
import html
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, parse_qsl, quote, unquote, urljoin, urlparse

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import invoice_dashboard  # noqa: E402  （同一目录下的生成脚本）
import knowledge_dashboard  # noqa: E402
import knowledge_store as kstore  # noqa: E402
import member_directory  # noqa: E402
import member_training  # noqa: E402
import personal_calendar  # noqa: E402
import project_gantt
import task_detail
import task_access
import workspace_browser  # noqa: E402
import project_schedule  # noqa: E402
import task_archive  # noqa: E402
import chat_archive  # noqa: E402
from zotero_archive import ZoteroArchive, ZoteroError  # noqa: E402

MIME = {
    ".html": "text/html; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".pdf": "application/pdf",
    ".txt": "text/plain; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
    ".md": "text/plain; charset=utf-8",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".zip": "application/zip",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
}

# 成果附件上传走 base64 JSON：原始文件 ≤ 30 MiB，放宽请求体到 base64 后的大小
MAX_UPLOAD_BODY = 42 * 1024 * 1024
MAX_NORMAL_BODY = 262144
GRAPH_WRITE_ROUTES = {"graph-import", "entries", "papers", "citations", "interpretations"}


def sync_default_wiki(root, archive, zotero=None):
    try:
        return kstore.publish_default_wiki(root, archive, zotero)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print("[wiki] sync failed: %s" % exc, flush=True)
        return {"status": "pending", "library": "default"}

PASS = "pass"
DENY = "deny"
UNAVAILABLE = "unavailable"

BANNER_STYLE = (
    "background:#fef3c7;border-bottom:1px solid #fcd34d;color:#92400e;"
    "padding:10px 28px;font-size:13px"
)


class LedgerSource:
    """按台账文件实时生成看板页面；文件没变就复用上一次的结果。"""

    def __init__(self, ledger_path, sheet, fallback_root):
        self.ledger_path = ledger_path
        self.sheet = sheet
        self.fallback_root = fallback_root
        self._lock = threading.Lock()
        self._stamp = None
        self._page = None
        self._state = None
        self.last_message = None
        self._cache = {}  # (台账指纹, 筛选条件) -> 页面字节；筛选结果不会互相串

    # --- 内部 -------------------------------------------------------------
    def _log_state(self, state, detail=""):
        if state == self._state:
            return
        self._state = state
        suffix = "（%s）" % detail if detail else ""
        print("[ledger] %s%s" % (state, suffix), flush=True)

    def _read_static(self):
        target = os.path.join(self.fallback_root, "index.html")
        if not os.path.isfile(target):
            return None
        with open(target, "rb") as fh:
            return fh.read()

    def _with_banner(self, body, message):
        banner = ('<div style="%s">&#9888; %s</div>'
                  % (BANNER_STYLE, html.escape(message))).encode("utf-8")
        if b"<body>" in body:
            return body.replace(b"<body>", b"<body>" + banner, 1)
        return banner + body

    def _snapshot_date(self):
        """回退快照的生成日期，用来说明清出来的旧数据是哪一天的。"""
        body = self._read_static()
        if not body:
            return ""
        try:
            text = body.decode("utf-8")
        except UnicodeDecodeError:
            return ""
        marker = "生成时间："
        idx = text.find(marker)
        if idx < 0:
            return ""
        return text[idx + len(marker):].split("｜")[0].split("<")[0].strip()[:20]

    # --- 对外 -------------------------------------------------------------
    def page(self, filters=None):
        """返回 (body 或 None, state)。state 为 live / stale / static / missing。

        filters 为 {project,type,status,q}，来自浏览器查询串；不同筛选各自缓存。
        """
        if not self.ledger_path:
            body = self._read_static()
            self.last_message = None if body else "没有可用的看板页面：--root 下缺少 index.html"
            self._log_state("static" if body else "missing", self.last_message or "")
            return body, ("static" if body else "missing")

        key = tuple(sorted((k, (filters or {}).get(k, "") or "")
                           for k in invoice_dashboard.FILTER_KEYS))
        with self._lock:
            try:
                st = os.stat(self.ledger_path)
                stamp = (st.st_mtime_ns, st.st_size)
                ck = (stamp, key)
                if ck not in self._cache:
                    page, _ = invoice_dashboard.build(self.ledger_path, self.sheet, filters=dict(key))
                    self._cache[ck] = page.encode("utf-8")
                    self._stamp = stamp
                body = self._cache[ck]
                self._page = body  # 台账读不到时回退显示最后这次成功的页面
                self.last_message = None
                self._log_state("live", "%d 条" % _count_of(body))
                return body, "live"
            except FileNotFoundError:
                missing = True
                reason = "台账尚未就位：%s 还不存在" % self.ledger_path
            except Exception as exc:  # 写了一半、格式不对……
                missing = False
                reason = "台账读取失败：%s（%s）" % (self.ledger_path, exc)

        body = self._page
        if body is None:
            body = self._read_static()
            if body is not None:
                made = self._snapshot_date()
                reason += "，下面显示的是%s的快照" % (("%s " % made) if made else "上一次")
        if missing:
            reason += "。把台账放到这个路径后刷新页面即可。"
        self.last_message = reason

        if body is None:
            self._log_state("missing", reason)
            return None, "missing"
        self._log_state("stale", reason)
        return self._with_banner(body, reason), "stale"


def _count_of(page):
    """从页面里抠出记录数，只用于日志。"""
    marker = "台账共 ".encode("utf-8")
    idx = page.find(marker)
    if idx < 0:
        return 0
    tail = page[idx + len(marker):idx + len(marker) + 8]
    digits = b""
    for byte in tail:
        if 48 <= byte <= 57:
            digits += bytes([byte])
        else:
            break
    return int(digits) if digits else 0


# 台账是单写者文件（与报销 agent 共用），手动登记串行执行
LEDGER_LOCK = threading.RLock()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


INTERNAL_HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())


class DashboardHandler(BaseHTTPRequestHandler):
    root = "/srv/dashboard"
    auth_check_url = ""
    login_path = "/login"
    source = None
    knowledge_dir = "/data/knowledge"
    ledger_root = ""
    graph_agent_id = ""
    training_agent_id = ""
    graph_workspace_id = ""
    graph_workspace_slug = "workspace"
    paper_archive = ""
    zotero_archive = None
    calendar_workspace_id = ""
    task_archive_root = ""
    finance_project_id = ""
    finance_workspace_id = ""
    finance_origin = ""
    finance_root = ""
    archive_review = False
    archive_settings = None
    member_review = False
    member_snapshot = ""
    knowledge_review = False
    knowledge_snapshot = ""
    knowledge_digest = ""
    finance_primary = False
    server_version = "pi-invoice-dashboard"

    def do_GET(self):
        self._route("GET", True)

    def do_HEAD(self):
        self._route("HEAD", False)

    def do_POST(self):
        self._route("POST", True)

    def do_PUT(self):
        self._route("PUT", True)

    def do_DELETE(self):
        self._route("DELETE", True)

    # --- 登录校验 ---------------------------------------------------------
    def _auth_state(self):
        """把请求携带的凭据转给 Multica 后端校验，返回 PASS/DENY/UNAVAILABLE。"""
        if not self.auth_check_url:
            return PASS
        forwarded = {}
        for name in ("Cookie", "Authorization"):
            value = self.headers.get(name)
            if value:
                forwarded[name] = value
        if not forwarded:
            return DENY
        req = urllib.request.Request(self.auth_check_url, headers=forwarded, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                return PASS if resp.status == 200 else DENY
        except urllib.error.HTTPError:
            return DENY
        except Exception:
            return UNAVAILABLE

    # --- 路由 -------------------------------------------------------------
    def _route(self, method, with_body):
        url_path = unquote(urlparse(self.path).path)
        if url_path == "/docs/api/finance/manual":
            from finance_registration import handle
            return handle(self, method)
        if url_path == "/docs/api/knowledge/register":
            from knowledge_registration import handle_registration
            return handle_registration(self, method, INTERNAL_HTTP)
        if url_path in ("/docs/api/member-review", "/docs/api/archive-review"):
            return self._private_review(method, archive=url_path.endswith("/archive-review"))
        if url_path in ("/docs/api/knowledge/review", "/docs/api/knowledge/search"):
            return self._knowledge_review(method, search=url_path.endswith("/search"))
        if url_path in member_directory.ROUTES or url_path in member_training.ROUTES:
            return self._member_route(method, url_path, with_body)
        if url_path == "/docs/api/graph-chat" and method == "POST":
            if not self._task_authorization():
                return self._json(403, {"error": "仅限已配置的知识图谱助手网页对话"})
            return self._api_write(method, url_path)
        state = self._auth_state()
        if state == UNAVAILABLE:
            self._fail(503, "认证服务暂不可用，请稍后重试")
            return
        if state == DENY:
            self.send_response(302)
            self.send_header("Location", self.login_path)
            self.send_header("Content-Length", "0")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return

        if url_path == "/docs/achievements":
            try:
                self._require_pi_workspace()
            except PermissionError as exc:
                return self._fail(403, str(exc))
            except (OSError, ValueError):
                return self._fail(503, "暂时无法读取项目进度。")
            url_path = project_schedule.PAGE
        if (url_path in (personal_calendar.PAGE, personal_calendar.API, personal_calendar.SCHEDULE_API,
                         personal_calendar.DETAIL_API)
                or url_path in project_schedule.ROUTES or url_path in chat_archive.ROUTES):
            return self._calendar_route(method, url_path, with_body)
        if method in ("GET", "HEAD") and (
                url_path in ("/docs/finance", invoice_dashboard.EXPORT_ROUTE)
                or url_path.startswith("/docs/api/finance/vouchers/")
                or (self.finance_primary and url_path in ("", "/", "/docs", "/docs/"))):
            return self._finance_route(url_path, with_body)
        if url_path.startswith("/docs/api/") or url_path == "/docs/api":
            if method == "GET" or (method == "HEAD" and
                                   re.fullmatch(r"/docs/api/(?:papers/[^/]+/files|entries/[^/]+/web-pdfs)/[^/]+",
                                                url_path)):
                return self._api_get(url_path, with_body)
            if method in ("POST", "PUT", "DELETE"):
                return self._api_write(method, url_path)
            return self._fail(405, "method not allowed")
        if method not in ("GET", "HEAD"):
            self._fail(405, "method not allowed")
            return

        if url_path in ("", "/", "/docs", "/docs/"):
            qs = parse_qs(urlparse(self.path).query)
            filters = {k: (qs.get(k) or [""])[0].strip()
                       for k in invoice_dashboard.FILTER_KEYS}
            body, state = self.source.page(filters)
            if body is None:
                self._fail(503, self.source.last_message or "台账不可读，且没有可用的快照")
                return
            self._send(body, "text/html; charset=utf-8", with_body)
            return

        if url_path == "/docs/graph":
            if "workspace" in parse_qs(urlparse(self.path).query, keep_blank_values=True):
                try:
                    self._require_pi_workspace()
                except PermissionError as exc:
                    return self._fail(403, str(exc))
                except (OSError, ValueError):
                    return self._fail(503, "Multica 工作区校验暂不可用")
            data = kstore.merged(self.knowledge_dir)
            chat_path = self._graph_workspace_path("chat")
            chat_url = ("%s?agent=%s" % (chat_path, quote(self.graph_agent_id, safe=""))
                        if self.graph_agent_id else "")
            pdf_upload = None
            if (self.auth_check_url and self.graph_agent_id and self.graph_workspace_id
                    and (self.paper_archive or (self.zotero_archive and self.zotero_archive.queue))):
                pdf_upload = (self.graph_workspace_id, self.graph_agent_id, chat_path)
            page = knowledge_dashboard.graph_page(
                data, chat_url=chat_url, pdf_upload=pdf_upload, archive_root=self.paper_archive,
                zotero=self.zotero_archive, knowledge_root=self.knowledge_dir).encode("utf-8")
            self._send(page, "text/html; charset=utf-8", with_body)
            return

        if url_path == "/docs/results":
            try:
                self._require_pi_workspace()
            except PermissionError as exc:
                return self._fail(403, str(exc))
            except (OSError, ValueError):
                return self._fail(503, "暂时无法读取成果展示，请稍后重试。")
            qs = parse_qs(urlparse(self.path).query)
            filters = {k: (qs.get(k) or [""])[0].strip()
                       for k in knowledge_dashboard.FILTER_KEYS}
            data = kstore.merged(self.knowledge_dir)
            page = knowledge_dashboard.achievements_page(data, filters=filters).encode("utf-8")
            self._send(page, "text/html; charset=utf-8", with_body)
            return

        if url_path.startswith("/docs/"):
            rel = url_path[len("/docs/"):]
        else:
            self._fail(404, "not found")
            return

        target = os.path.realpath(os.path.join(self.root, rel))
        root = os.path.realpath(self.root)
        if target != root and not target.startswith(root + os.sep):
            self._fail(403, "forbidden")
            return
        if os.path.isdir(target):
            target = os.path.join(target, "index.html")
        if not os.path.isfile(target):
            self._fail(404, "not found")
            return
        with open(target, "rb") as fh:
            body = fh.read()
        ctype = MIME.get(os.path.splitext(target)[1].lower(), "application/octet-stream")
        self._send(body, ctype, with_body)

    def _require_pi_workspace(self):
        if not self.auth_check_url or not self.graph_workspace_id:
            raise OSError("PI dashboard workspace is not configured")
        if self._task_authorization():
            raise PermissionError("请使用成员账号进入此页面。")
        requested = parse_qs(urlparse(self.path).query, keep_blank_values=True).get("workspace")
        if requested is not None and requested != [self.graph_workspace_slug]:
            raise PermissionError("此入口仅供 PI 工作区成员使用。")
        workspace = str(uuid.UUID(self.graph_workspace_id))
        credentials = {key: self.headers[key] for key in ("Cookie", "Authorization") if self.headers.get(key)}
        credentials["X-Workspace-ID"] = workspace
        request = self._backend_request("/api/workspaces/" + workspace, credentials)
        try:
            with INTERNAL_HTTP.open(request, timeout=6):
                pass
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403, 404):
                raise PermissionError("此入口仅供 PI 工作区成员使用。") from None
            raise

    def _member_route(self, method, path, with_body):
        directory = member_directory
        training = member_training
        if path == training.SELF and os.getenv("PI_NATIVE_TRAINING") != "1":
            return self._json(404, {"error": "not found"})
        methods = {training.SELF: ("GET", "PUT"), directory.PROFILE: ("PUT",), directory.TAGS: ("GET", "PUT"),
                   directory.TRAINING_TAGS: ("GET",),
                   training.PLAN: ("PUT",), training.FEEDBACK: ("PUT",), training.CONTEXT: ("GET",)}
        if method not in methods.get(path, ("GET", "HEAD")):
            return self._fail(405, "method not allowed")
        writing = method == "PUT"
        bearer = self.headers.get("Authorization", "").split()
        cloud_token = len(bearer) == 2 and bearer[0].lower() == "bearer" and bearer[1].startswith("mcn_")
        if cloud_token or (self._task_authorization() and path not in (directory.DIRECTORY, directory.TRAINING_TAGS)):
            return self._json(403, {"error": "请用成员账号打开成员设置。"})
        if writing and self.headers.get("X-Requested-With") != "pi-members":
            return self._json(403, {"error": "请从成员设置页提交。"})
        if not self.auth_check_url or not self.graph_workspace_id:
            return self._json(503, {"error": "成员设置尚未配置工作区。"})

        try:
            workspace = str(uuid.UUID(self.graph_workspace_id))
            params = parse_qs(urlparse(self.path).query, keep_blank_values=True)
            if path == directory.TAGS and params.get("workspace_id") != [workspace]:
                return self._json(404, {"error": "此工作区未启用成员能力标签。"})
            credentials = {key: self.headers[key] for key in ("Cookie", "Authorization") if self.headers.get(key)}
            if not credentials and path in (directory.PAGE, directory.GUIDE, training.PAGE):
                self.send_response(302)
                self.send_header("Location", self.login_path)
                self.send_header("Content-Length", "0")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                return
            if not credentials:
                return self._json(401, {"error": "请先登录 Multica。"})
            credentials["X-Workspace-ID"] = workspace

            def api_get(endpoint):
                with INTERNAL_HTTP.open(self._backend_request(endpoint, credentials), timeout=6) as response:
                    return json.load(response)

            user = str(uuid.UUID(api_get("/api/me")["id"]))
            roster = api_get("/api/workspaces/" + workspace + "/members")
            members = {item["user_id"]: item for item in roster if item["workspace_id"] == workspace
                       and item["role"] in directory.HUMAN_ROLES}
            if user not in members:
                return self._json(403, {"error": "仅当前工作区成员可使用成员设置。"})
            viewer = members[user]
            if path == directory.TRAINING_TAGS:
                return self._training_tags(workspace, viewer, members, params)
            if path == directory.TAGS and viewer["role"] not in directory.ADMINS:
                return self._json(403, {"error": "只有工作区所有者和管理员可管理能力标签。"})
            if path == training.SELF:
                if (params or self.headers.get("X-Workspace-ID") != workspace
                        or self.headers.get("X-Member-Viewer") != user):
                    raise PermissionError("请重新核对身份和工作区。")

                def recheck():
                    if (api_get("/api/me")["id"] != user or not any(
                            row["user_id"] == user and row["workspace_id"] == workspace
                            and row["role"] in directory.HUMAN_ROLES
                            for row in api_get("/api/workspaces/" + workspace + "/members"))):
                        raise PermissionError("当前身份或工作区权限已变化。")

                if writing:
                    return self._save_member_settings(training.FEEDBACK, workspace, user, members,
                                                      training_member=user, recheck=recheck)
                record = training.read(self.knowledge_dir, workspace, user)
                recheck()
                return self._json(200, record)
            if path in training.ROUTES:
                return self._training_route(path, workspace, viewer, members, params, api_get, with_body)
            if writing:
                return self._save_member_settings(path, workspace, user, members)
            if path == directory.GUIDE:
                return self._send(directory.guide(workspace, user).encode(), MIME[".md"], with_body)
            stored = directory.records(self.knowledge_dir, workspace)
            if path == directory.TAGS:
                return self._json(200, {"tags": {uid: stored.get(uid, {}).get("tags", []) for uid in members}})
            if path == directory.PAGE:
                body = directory.render(viewer, stored, workspace, self.graph_workspace_slug)
                return self._send(body.encode(), MIME[".html"], with_body)

            tags = directory.clean_tags(params.get("tag", []))
            project = params.get("project_id", [""])[0]
            project_members = None
            if project:
                try:
                    project = str(uuid.UUID(project))
                except ValueError:
                    raise directory.DirectoryError("项目 ID 须为 Multica 项目 UUID。") from None
                project_members = {item["user_id"] for item in api_get("/api/projects/" + project + "/members")["members"]
                                   if item["project_id"] == project}
            try:
                workload = directory.load_workload(api_get, workspace) if tags else None
            except (OSError, ValueError, TypeError, KeyError):
                workload = None
            return self._json(200, {"project_id": project or None, "requested_tags": tags,
                                    "workload_scope": "仅当前调用身份可见的未开始和进行中任务",
                                    "candidates": directory.candidates(list(members.values()), stored, tags,
                                                                       workload, project_members)})
        except training.Conflict as exc:
            return self._json(409, {"error": str(exc)})
        except (directory.DirectoryError, training.TrainingError) as exc:
            return self._json(400, {"error": str(exc)})
        except PermissionError as exc:
            return self._json(403, {"error": str(exc)})
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403, 404):
                return self._json(403, {"error": "当前账号或助手无法访问指定工作区或项目。"})
            return self._json(503, {"error": "Multica 成员接口暂不可用。"})
        except (OSError, ValueError, TypeError, KeyError, sqlite3.Error):
            self.__class__._log_exception()
            return self._json(503, {"error": "成员设置暂不可用，请稍后重试。"})

    def _training_tags(self, workspace, viewer, members, params):
        directory = member_directory
        message = "仅限工作区所有者与成员培养助手的私有对话。"
        if viewer["role"] != "owner" or not self.training_agent_id or not self._task_authorization():
            raise PermissionError(message)
        self._agent_chat_context(self.training_agent_id, message)
        targets = params.get("member", [])
        if set(params) != {"member"} or len(targets) != 1 or not targets[0].strip() or len(targets[0]) > 160:
            raise directory.DirectoryError("请指定一位成员的显示名或账号 UUID。")
        target = targets[0].strip()
        matches = ([target] if target in members else
                   [uid for uid, member in members.items() if member["name"].strip().casefold() == target.casefold()])
        if len(matches) > 1:
            return self._json(409, {"error": "该显示名对应多位成员，请提供账号 UUID。"})
        if not matches:
            return self._json(404, {"error": "找不到当前工作区的成员，请核对显示名或账号 UUID。"})
        return self._json(200, {"tags": directory.tags_for_member(self.knowledge_dir, workspace, matches[0])})

    def _training_route(self, path, workspace, viewer, members, params, api_get, with_body):
        training = member_training
        user = viewer["user_id"]
        owner = viewer["role"] == "owner"
        embedded = params.get("embedded") == ["1"]
        binding = params.get("workspace_id")
        if (embedded or binding is not None) and binding != [workspace]:
            return self._json(404, {"error": "此工作区未启用成员培养。"})
        targets = params.get("member", [""])
        if len(targets) != 1:
            raise training.TrainingError("请选择一位成员。")
        target = targets[0] or ("" if owner and path == training.PAGE and not embedded else user)
        if ((not owner and target != user) or (path == training.PLAN and not owner)
                or (path == training.FEEDBACK and target != user)):
            raise PermissionError("当前账号没有该培养规划的访问权限。")
        if target and target not in members:
            return self._json(404, {"error": "找不到当前工作区的成员。"})
        if path == training.PAGE:
            record = training.read(self.knowledge_dir, workspace, target) if target else {}
            page = training.render(viewer, members, target, record, embedded_workspace=workspace if embedded else "")
            return self._send(page.encode(), MIME[".html"], with_body,
                              extra_headers=(("Content-Security-Policy", "frame-ancestors 'self'"),))
        if path == training.CONTEXT:
            return self._json(200, self._training_context(api_get, workspace, target))
        return self._save_member_settings(path, workspace, user, members, training_member=target)

    def _training_context(self, api_get, workspace, target):
        projects = personal_calendar.load_projects(api_get, workspace)

        def participation(project_id):
            try:
                rows = api_get("/api/projects/" + project_id + "/members")["members"]
            except urllib.error.HTTPError as exc:
                if exc.code in (403, 404):
                    return False
                raise
            return any(row["user_id"] == target and row["project_id"] == project_id for row in rows)

        links = []
        slug = quote(self.graph_workspace_slug, safe="")
        with ThreadPoolExecutor(max_workers=6) as pool:
            for project_id, belongs in zip(projects, pool.map(participation, projects)):
                if belongs:
                    links.append({"title": projects[project_id]["title"],
                                  "url": "/%s/projects/%s" % (slug, project_id)})
        counts = member_directory.load_workload(api_get, workspace, member=target)
        return {"projects": sorted(links, key=lambda row: row["title"]),
                "workload": counts[target] if counts is not None else None}

    def _save_member_settings(self, path, workspace, user, members, training_member=None, recheck=None):
        directory = member_directory
        if self.headers.get_content_type() != "application/json":
            return self._json(415, {"error": "请提交 JSON。"})
        try:
            length = int(self.headers.get("Content-Length", ""))
            if not 0 < length <= (65536 if training_member else 16384):
                raise ValueError
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict):
                raise ValueError
        except ValueError:
            return self._json(400, {"error": "提交内容无效或超出长度限制。"})
        if path == member_training.PLAN:
            revision, plan = member_training.clean_plan(payload, directory._text)
            revision = member_training.save_plan(self.knowledge_dir, workspace, training_member, revision, plan)
            return self._json(200, {"revision": revision})
        if path == member_training.FEEDBACK:
            ident, feedback = member_training.clean_feedback(payload, directory._text)
            if recheck:
                recheck()
            member_training.add_feedback(self.knowledge_dir, workspace, training_member, ident, feedback)
            return self._json(200, {"id": ident})
        if path == directory.PROFILE:
            profile = directory.clean_profile(payload)
            directory.save(self.knowledge_dir, workspace, user, profile=profile)
            return self._json(200, {"profile": profile})
        if set(payload) != {"user_id", "tags"} or not isinstance(payload["user_id"], str) or payload["user_id"] not in members:
            return self._json(400, {"error": "请选择当前工作区成员。"})
        tags = directory.clean_tags(payload["tags"])
        directory.save(self.knowledge_dir, workspace, payload["user_id"], tags=tags)
        return self._json(200, {"tags": tags})

    def _calendar_route(self, method, path, with_body):
        chat = path in chat_archive.ROUTES
        meeting_list = path == personal_calendar.API and method == "GET"
        schedule_write = path == personal_calendar.SCHEDULE_API
        detail = path == personal_calendar.DETAIL_API
        if detail and method not in ("GET", "POST"):
            return self._fail(405, "method not allowed")
        meeting_write = (detail and method == "POST") or schedule_write or (path == personal_calendar.API and not meeting_list)
        if path == project_schedule.BROWSE and method != "GET":
            return self._fail(405, "method not allowed")
        schedule = path in project_schedule.ROUTES
        feature = "项目排期" if schedule else "个人日历"
        if chat:
            feature = "对话文件"
            if path == chat_archive.SHARE:
                if method != "POST" or self.headers.get("X-Requested-With") != "pi-chat-files":
                    return self._json(403, {"error": "请从对话文件页操作。"})
            elif method not in ("GET", "HEAD"):
                return self._fail(405, "method not allowed")
        elif (meeting_write and method != "POST") or (not meeting_write and method not in ("GET", "HEAD")):
            return self._fail(405, "method not allowed")
        if meeting_write and self.headers.get("X-Requested-With") != "pi-calendar":
            return self._json(403, {"error": "请从日历页面提交会议登记。"})
        bearer = self.headers.get("Authorization", "").split()
        cloud_token = len(bearer) == 2 and bearer[0].lower() == "bearer" and bearer[1].startswith("mcn_")
        if not self.auth_check_url or self._task_authorization() or cloud_token:
            return self._json(403, {"error": f"请使用成员账号进入{feature}。"})
        if not self.calendar_workspace_id:
            return self._json(503, {"error": f"{feature}尚未配置工作区。"})

        try:
            workspace_id = str(uuid.UUID(self.calendar_workspace_id))
            credentials = {key: self.headers[key] for key in ("Cookie", "Authorization")
                           if self.headers.get(key)}
            credentials.update({"X-Workspace-ID": workspace_id, "Accept": "application/json"})

            def api_get(endpoint):
                request = self._backend_request(endpoint, credentials)
                with INTERNAL_HTTP.open(request, timeout=6) as response:
                    return json.load(response)

            user_id = str(uuid.UUID(api_get("/api/me")["id"]))
            workspace = api_get("/api/workspaces/" + workspace_id)
            roster = api_get("/api/workspaces/" + workspace_id + "/members")
            members = {row["user_id"]: row.get("name") or "工作区成员" for row in roster
                       if row["workspace_id"] == workspace_id and row["role"] in member_directory.HUMAN_ROLES}
            if workspace["id"] != workspace_id or user_id not in members:
                return self._json(403, {"error": f"仅当前工作区成员可使用{feature}。"})
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403, 404):
                return self._json(403, {"error": f"仅当前工作区成员可使用{feature}。"})
            return self._json(503, {"error": "Multica 身份校验暂不可用。"})
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return self._json(503, {"error": "Multica 身份校验暂不可用。"})

        if chat:
            return chat_archive.handle(self, path, api_get, workspace_id, user_id, with_body)
        if path == project_schedule.BROWSE:
            return workspace_browser.handle(self, api_get, workspace_id, user_id)
        if schedule:
            return self._schedule_route(path, api_get, workspace, user_id, with_body, members)

        try:
            if meeting_list or schedule_write or detail:
                if (self.headers.get("X-Workspace-ID") != workspace_id
                        or self.headers.get("X-Calendar-Member") != user_id):
                    return self._json(403, {"error": "账号或工作区不匹配。"})
            if detail:
                params = parse_qs(urlparse(self.path).query)
                day = personal_calendar.parse_day(params.get("day", [""])[0])
                meeting_id = personal_calendar.clean_id(params.get("id", [""])[0], "会议编号无效。")
                projects = personal_calendar.load_projects(api_get, workspace_id)
                visible = personal_calendar.list_meetings(
                    self.knowledge_dir, workspace_id, user_id, day, day, projects)
                selected = next((m for m in visible if m["id"] == meeting_id), None)
                if not selected:
                    return self._json(404, {"error": "找不到可查看的会议。"})
                if method == "GET":
                    return self._json(200, personal_calendar.meeting_detail(
                        selected, user_id, members, projects, api_get, workspace_id))
            if meeting_list:
                dates = parse_qs(urlparse(self.path).query, keep_blank_values=True).get("day")
                if dates and len(dates) != 1:
                    return self._json(400, {"error": "请选择一个日期。"})
                start = personal_calendar.parse_day(dates[0]) if dates else personal_calendar.today()
                end = start if dates else start + dt.timedelta(days=6)
                projects = personal_calendar.load_projects(api_get, workspace_id)
                rows = personal_calendar.list_meetings(
                    self.knowledge_dir, workspace_id, user_id, start, end, projects)
                return self._json(200, {"meetings": [
                    dict(id=row["id"], title=row["title"], day=row["day"], start=row["start"],
                         end=row["end"], **({"edit": {key: row[key] for key in
                             ("revision", "location", "kind", "project_id")}} if row["user"] == user_id else {}))
                    for row in rows
                ]})
            if meeting_write:
                if self.headers.get_content_type() != "application/json":
                    return self._json(415, {"error": "请提交 JSON 登记内容。"})
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                    if length < 1:
                        raise ValueError
                except ValueError:
                    return self._json(400, {"error": "缺少会议登记内容。"})
                if length > 65536:
                    return self._json(413, {"error": "登记内容过长。"})
                try:
                    payload = json.loads(self.rfile.read(length).decode("utf-8"))
                    if not isinstance(payload, dict):
                        raise ValueError
                except ValueError:
                    return self._json(400, {"error": "登记内容不是有效的 JSON 对象。"})
                if detail:
                    saved = personal_calendar.update_minutes(
                        self.knowledge_dir, workspace_id, user_id, selected, payload, api_get)
                    try:
                        return self._json(200, saved)
                    except (BrokenPipeError, ConnectionResetError):
                        # A page reload after commit cannot receive another response.
                        return
                if schedule_write:
                    allowed = {"id", "revision", "title", "day", "start", "end", "location",
                               "kind", "project_id", "participants"}
                    if set(payload) - allowed:
                        return self._json(400, {"error": "日程字段无效。"})
                projects = (personal_calendar.load_projects(api_get, workspace_id)
                            if payload.get("kind") == "project" else {})
                result = personal_calendar.register_meeting(
                    self.knowledge_dir, workspace_id, user_id, payload, members, projects, api_get,
                    schedule_only=schedule_write)
                return self._json(200, result)

            query = parse_qs(urlparse(self.path).query)
            now = personal_calendar.today()
            period = query.get("period", ["day" if "day" in query else "week"])[0]
            if period not in {"week", "day", "overdue", "undated"}:
                return self._json(400, {"error": "待办范围无效。"})
            day = personal_calendar.parse_day(query["day"][0]) if "day" in query else now
            if period == "week":
                day = now
            project_filter = query.get("project", [""])[0]
            if project_filter:
                project_filter = personal_calendar.clean_id(project_filter, "课题编号无效。")
            status_filter = query.get("status", [""])[0]
            view = query.get("view", ["all"])[0]
            if view not in personal_calendar.VIEWS:
                return self._json(400, {"error": "日程筛选无效。"})
            if period in {"overdue", "undated"}:
                view = "deadlines"
            selected_id = query.get("meeting", [""])[0]
            if selected_id:
                selected_id = personal_calendar.clean_id(selected_id, "会议编号无效。")
                if view == "deadlines":
                    view = "meetings"
            start, end = personal_calendar.month_range(day)
            if period == "week":
                end = max(end, now + dt.timedelta(days=6))
            projects, meetings, deadlines, tasks = {}, [], [], []
            deadline_error = projects_error = False
            selected = None
            try:
                projects = personal_calendar.load_projects(api_get, workspace_id)
            except (OSError, ValueError, TypeError, KeyError):
                projects_error = True
            if view != "deadlines":
                meetings = personal_calendar.list_meetings(
                    self.knowledge_dir, workspace_id, user_id, start, end, projects)
                if selected_id:
                    selected = next((item for item in meetings if item["id"] == selected_id and
                                     item["day"] == day.isoformat()), None)
                    if selected is None:
                        return self._json(404, {"error": "找不到可查看的会议。"})
                    try:
                        tasks = personal_calendar.linked_tasks(api_get, workspace_id, selected["task_ids"])
                    except (OSError, ValueError, TypeError, KeyError):
                        tasks = []
            try:
                deadlines = personal_calendar.load_todos(api_get, workspace_id, user_id)
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                deadline_error = True
            page = personal_calendar.render(
                day, deadlines, meetings, workspace["slug"], deadline_error, view=view, user=user_id,
                members=members, projects=projects, selected=selected, tasks=tasks, projects_error=projects_error,
                period=period, project=project_filter, status=status_filter)
            return self._send(page.encode("utf-8"), "text/html; charset=utf-8", with_body)
        except personal_calendar.MeetingConflict as exc:
            return self._json(409, {"error": str(exc)})
        except personal_calendar.CalendarError as exc:
            return self._json(400, {"error": str(exc)})
        except PermissionError as exc:
            return self._json(403, {"error": str(exc)})
        except (sqlite3.Error, OSError, ValueError, TypeError, KeyError):
            return self._json(503, {"error": "会议日程暂不可用，请稍后重试。"})

    def _schedule_route(self, route, api_get, workspace, user, with_body, members):
        query = dict(parse_qsl(urlparse(self.path).query, keep_blank_values=True))
        workspace_id = workspace["id"]
        try:
            project = query.get("project", "")
            if project:
                project = personal_calendar.clean_id(project, "课题编号无效。")
            month = query.get("month", personal_calendar.today().isoformat()[:7])
            first, last = personal_calendar.month_range(personal_calendar.parse_day(month + "-01"))
            mine = query.get("mine", "")
            if mine not in {"", "1"}:
                raise personal_calendar.CalendarError("待办筛选无效。")
            if route == project_schedule.PAGE:
                projects = personal_calendar.load_projects(api_get, workspace_id)
                if project and project not in projects:
                    return self._json(404, {"error": "找不到可查看的项目。"})
                projects = {key: item for key, item in projects.items()
                            if mine or not item.get("archived_at") or key == project}
                if not project:
                    projects[None] = {"title": "未分配项目"}
                issues = project_schedule.load_issues(api_get, workspace_id, projects, project, user if mine else "")
                # Only offer directory navigation for authorized tasks. Recheck
                # against live membership on every directory and file request.
                from functools import lru_cache
                @lru_cache(maxsize=None)
                def project_access(path):
                    return api_get(path)

                for item in issues:
                    try:
                        item["_directory"] = task_access.authorized(project_access, workspace_id, user, item)
                    except (OSError, ValueError, TypeError, KeyError, AttributeError):
                        item["_directory"] = False
                html = project_gantt.render(projects, issues, project, mine, first, members,
                                            workspace["slug"], user, personal_calendar.today())
                return self._send(html.encode(), "text/html; charset=utf-8", with_body)

            issue_id = personal_calendar.clean_id(query.get("issue", ""), "任务编号无效。")
            issue = api_get("/api/issues/" + issue_id)
            if issue.get("workspace_id") != workspace_id or issue.get("id") != issue_id:
                return self._json(404, {"error": "找不到可查看的任务。"})
            raw = query.get("path", "")
            parts = tuple(raw.split("/")) if raw else ()
            uploads = []
            allowed_project = issue.get("project_id")
            legacy = allowed_project == os.environ.get("PI_WORKSPACE_PROJECT")
            accessible = task_access.authorized(api_get, workspace_id, user, issue)
            root = self.task_archive_root if legacy else (
                task_access.PROJECTS / allowed_project if accessible else None)

            def directory(parts):
                return task_archive.archive_directory(root, workspace_id, issue_id, parts, use_finder=legacy)

            def still_visible():
                current = api_get("/api/issues/" + issue_id)
                return (api_get("/api/me")["id"] == user and current.get("workspace_id") == workspace_id
                        and current.get("id") == issue_id and current.get("project_id") == allowed_project
                        and not current.get("archived_at") and not current.get("deleted_at")
                        and (not accessible or task_access.authorized(api_get, workspace_id, user, current)))

            if project and project != issue.get("project_id"):
                return self._json(404, {"error": "任务与项目不匹配。"})
            if any(not project_schedule.visible_name(part) for part in parts):
                return self._json(404, {"error": "不可访问此文件。"})
            if not accessible and route != project_schedule.DETAIL:
                return self._json(404, {"error": "此任务未启用工作目录。"})
            if not root or not accessible:
                if route in (project_schedule.DOWNLOAD, project_schedule.PREVIEW) or parts:
                    return self._json(404, {"error": "该归档不可用。"})
                entries, archive_status = [], "尚未配置任务归档。"
            elif route in (project_schedule.DOWNLOAD, project_schedule.PREVIEW):
                if not parts:
                    raise personal_calendar.CalendarError("请选择要下载的文件。")
                with directory(parts[:-1]) as fd:
                    if route == project_schedule.PREVIEW:
                        if not parts[-1].lower().endswith(project_schedule.TEXT_TYPES):
                            return self._fail(415, "该类型仅支持下载。")
                        with task_archive.archive_file(fd, parts[-1]) as (stream, size):
                            page = project_schedule.preview(issue, parts, stream, size,
                                    {"project":project,"month":month,"mine":mine})
                        if not still_visible():
                            return self._json(403, {"error": "权限已变化。"})
                        return self._send(page.encode(), "text/html; charset=utf-8", with_body,
                                          extra_headers=(("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'self'"),))
                    if not still_visible():
                        return self._json(403, {"error": "权限已变化。"})
                    return self._download_task_file(fd, parts[-1], with_body)
            else:
                try:
                    with directory(parts) as fd:
                        entries, archive_status = task_archive.list_entries(fd), ""
                        if parts == (task_archive.UPLOAD_DIRECTORY,):
                            entries = [item for item in entries if not item[0].startswith(task_archive.STAGING_PREFIX)]
                        if not parts:
                            uploads = task_archive.archived_uploads(fd)
                            if uploads:
                                entries = [item for item in entries if item != (task_archive.UPLOAD_DIRECTORY, True)]
                except FileNotFoundError:
                    if parts:
                        raise
                    entries, archive_status = [], "尚无任务归档。"
            entries = [entry for entry in entries if project_schedule.visible_name(entry[0])]
            uploads = [row for row in uploads if project_schedule.visible_name(row[0])]

            scope = ":".join((workspace_id, user, issue_id, allowed_project or ""))
            if route == project_schedule.TASK and query.get("listing") == "1":
                if not still_visible():
                    return self._json(403, {"error": "权限已变化。"})
                listing = project_schedule.render_directory(parts, entries, archive_status,
                    {"issue": issue_id, "project": project, "month": month, "mine": mine}, uploads)
                return self._json(200, {"scope": scope, "html": listing})
            if route == project_schedule.DETAIL:
                try:
                    comments = api_get("/api/issues/" + issue_id + "/comments")
                    if not isinstance(comments, list):
                        comments = None
                except (OSError, ValueError):
                    comments = None
                if not still_visible():
                    return self._json(403, {"error": "权限已变化。"})
                return self._json(200, task_detail.panels(issue, comments, members, workspace["slug"],
                                                           entries, uploads, archive_status))
            snapshots = {}
            for name in ("PROGRESS.md", "MEMORY.md"):
                try:
                    with directory(()) as fd:
                        with task_archive.archive_file(fd, name) as (stream, size):
                            raw = stream.read(65536)
                            snapshots[name] = (raw.decode("utf-8", "replace"), size > len(raw))
                except FileNotFoundError:
                    continue
                except (OSError, task_archive.InvalidPath):
                    snapshots[name] = ("暂时无法读取，请刷新重试。", False)
            if not still_visible():
                return self._json(403, {"error": "权限已变化。"})
            html = project_schedule.render_task(issue, workspace["slug"], parts, entries, archive_status,
                                                {"project": project, "month": month, "mine": mine}, uploads,
                                                members=members, snapshots=snapshots, scope=scope)
            return self._send(html.encode(), "text/html; charset=utf-8", with_body)
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403, 404):
                return self._json(404, {"error": "找不到可查看的项目或任务。"})
            return self._json(503, {"error": "Multica 项目数据暂不可用。"})
        except (FileNotFoundError, NotADirectoryError):
            return self._json(404, {"error": "找不到归档目录或文件。"})
        except (personal_calendar.CalendarError, task_archive.InvalidPath) as exc:
            return self._json(400, {"error": str(exc)})
        except (OSError, ValueError, TypeError, KeyError):
            return self._json(503, {"error": "项目排期或归档暂不可用。"})

    def _download_task_file(self, fd, name, with_body):
        with task_archive.archive_file(fd, name) as (stream, size):
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + quote(name, safe=""))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(size))
            self.end_headers()
            if with_body:
                try:
                    shutil.copyfileobj(stream, self.wfile)
                except (BrokenPipeError, ConnectionResetError):
                    pass

    # --- JSON API ---------------------------------------------------------
    def _json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _api_get(self, path, with_body=True):
        if path in ("/docs/api/finance/preflight", "/docs/api/finance/overview"):
            if not self.finance_primary or self.headers.get("Authorization") or not self.headers.get("Cookie"):
                return self._json(403, {"error": "无权核对报销记录"})
            from invoice_tasks import WorkflowChanged, WorkflowMappingError
            try:
                service = self._finance_client()
                scope = self.headers.get("X-Workspace-ID"), self.headers.get("X-Finance-Viewer")
                counts = (service.preflight(*scope, overview=True) if path.endswith("/overview")
                          else service.preflight(*scope))
            except WorkflowChanged:
                return self._json(409, {"error": "工作流已变更，请刷新"})
            except WorkflowMappingError:
                if not path.endswith("/overview"):
                    return self._json(503, {"error": "报销记录暂时无法核对"})
                return self._json(422, {"error": "请核对报销工作流配置"})
            except PermissionError:
                return self._json(403, {"error": "无权核对报销记录"})
            except (OSError, ValueError, KeyError, TypeError, AttributeError, ArithmeticError):
                return self._json(503, {"error": "报销记录暂时无法核对"})
            return self._json(200, counts)
        parts = [p for p in path[len("/docs/api/"):].split("/") if p]
        if len(parts) == 4 and parts[0] == "papers" and parts[2] == "files":
            return self._send_paper_file(parts[1], parts[3], with_body)
        if len(parts) == 4 and parts[0] == "entries" and parts[2] == "web-pdfs":
            return self._send_entry_web_pdf(parts[1], parts[3], with_body)
        if len(parts) >= 4 and parts[0] == "achievements" and parts[2] == "files":
            return self._send_achievement_file(parts[1], "/".join(parts[3:]))
        head = parts[0] if parts else ""
        data = kstore.merged(self.knowledge_dir)
        if head in ("papers", "citations", "interpretations", "achievements", "entries"):
            return self._json(200, {head: data.get(head, [])})
        if head in ("", "all"):
            return self._json(200, data)
        self._json(404, {"error": "not found"})

    def _send_achievement_file(self, aid, name):
        """成果附件下发：登录校验已在 _route 统一做过。"""
        try:
            fpath, size = kstore.achievement_file_path(self.knowledge_dir, aid, name)
        except kstore.StoreError as exc:
            return self._json(404, {"error": str(exc)})
        ctype = MIME.get(os.path.splitext(fpath)[1].lower(), "application/octet-stream")
        if ctype == "application/pdf":
            try:
                with open(fpath, "rb") as fh:
                    kstore.check_achievement_pdf(fh, size)
            except kstore.StoreError as exc:
                return self._fail(422, str(exc))
            except FileNotFoundError:
                return self._fail(404, "附件文件已丢失，请重新上传。")
        self._stream_file(fpath, size, name, ctype, True)

    def _send_paper_file(self, paper_id, filename, with_body):
        if not ((self.paper_archive or self.zotero_archive) and self.graph_workspace_id and self.auth_check_url):
            return self._json(404, {"error": "文献归档不可用"})
        credentials = {key: self.headers[key] for key in ("Cookie", "Authorization") if self.headers.get(key)}
        check = self._backend_request("/api/workspaces/" + self.graph_workspace_id, credentials)
        try:
            with INTERNAL_HTTP.open(check, timeout=5):
                pass
        except urllib.error.HTTPError:
            return self._json(403, {"error": "仅工作区成员可打开归档 PDF"})
        except (OSError, urllib.error.URLError):
            return self._json(503, {"error": "Multica 工作区校验暂不可用"})
        try:
            path, size, name = kstore.paper_file_path(self.knowledge_dir, self.paper_archive,
                                                     paper_id, filename, self.zotero_archive)
        except kstore.StoreError as exc:
            return self._json(404, {"error": str(exc)})
        self._stream_file(path, size, name, "application/pdf", with_body)

    def _stream_file(self, fpath, size, name, ctype, with_body):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(size))
        self.send_header("Content-Disposition",
                         "inline; filename*=UTF-8''%s" % quote(name))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if not with_body:
            return
        with open(fpath, "rb") as fh:
            while True:
                chunk = fh.read(65536)
                if not chunk:
                    break
                self.wfile.write(chunk)

    def _send_entry_web_pdf(self, entry_id, filename, with_body):
        try:
            self._require_pi_workspace()
            path, size, name = kstore.entry_web_pdf_path(self.knowledge_dir, entry_id, filename)
        except PermissionError as exc:
            return self._json(403, {"error": str(exc)})
        except kstore.StoreError as exc:
            return self._json(404, {"error": str(exc)})
        except (OSError, ValueError):
            return self._json(503, {"error": "网页归档暂不可用"})
        self._stream_file(path, size, name, "application/pdf", with_body)

    def _api_write(self, method, path):
        # 浏览器跨站表单发不出自定义头；缺这个头就拒绝一切写入
        if self.headers.get("X-Requested-With") != "pi-knowledge":
            return self._json(403, {"error": "缺少 X-Requested-With 头，拒绝写入"})
        parts = [p for p in path[len("/docs/api/"):].split("/") if p]
        if self._task_authorization() and parts and parts[0] in GRAPH_WRITE_ROUTES:
            return self._json(403, {"error": "助手须通过对话确认入口写入图谱"})
        payload = {}
        if method in ("POST", "PUT"):
            is_upload = (method == "POST" and len(parts) >= 3
                         and (parts[0], parts[2]) in (("achievements", "files"), ("entries", "web-pdfs")))
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if length < 0:
                    raise ValueError
            except ValueError:
                return self._json(400, {"error": "Content-Length 无效"})
            limit = MAX_UPLOAD_BODY if is_upload else MAX_NORMAL_BODY
            if length > limit:
                return self._json(413, {"error": "请求体过大（该接口上限 %d MiB）" % (limit // 1048576)})
            raw = self.rfile.read(length) if length else b""
            try:
                payload = json.loads(raw.decode("utf-8")) if raw else {}
            except (ValueError, UnicodeDecodeError):
                return self._json(400, {"error": "请求体不是合法 JSON"})
            if not isinstance(payload, dict):
                return self._json(400, {"error": "请求体应为 JSON 对象"})
        try:
            result = self._api_dispatch(method, parts, payload)
        except kstore.StoreError as exc:
            return self._json(400, {"error": str(exc)})
        except ZoteroError as exc:
            return self._json(503, {"error": str(exc)})
        except PermissionError as exc:
            return self._json(403, {"error": str(exc)})
        except urllib.error.URLError:
            return self._json(503, {"error": "Multica 校验服务暂不可用"})
        except Exception:
            self.__class__._log_exception()
            return self._json(500, {"error": "服务器内部错误，详情看容器日志"})
        report = dict(result) if isinstance(result, dict) else {"ok": True}
        route = parts[0] if parts else ""
        if route == "graph-chat":
            report["knowledge_url"] = self._graph_workspace_path("knowledge-graph")
        if ((route in GRAPH_WRITE_ROUTES or route == "graph-chat")
                and payload.get("mode") not in ("preview", "wechat")):
            report["wiki"] = sync_default_wiki(self.knowledge_dir, self.paper_archive, self.zotero_archive)
        return self._json(200, report)

    def _graph_workspace_path(self, page):
        return "/%s/%s" % (quote(self.graph_workspace_slug, safe=""), page)

    def _task_authorization(self):
        header = self.headers.get("Authorization", "").split()
        return len(header) == 2 and header[0].lower() == "bearer" and header[1].startswith("mat_")

    def _private_review(self, method, *, archive):
        enabled = self.archive_review if archive else self.member_review
        if not enabled:
            return self._json(404, {"error": "disabled"})
        if method != "GET":
            return self._json(405, {"error": "GET only"})
        workspace = self.graph_workspace_id
        viewer = self.headers.get("X-Member-Viewer")
        cookie = self.headers.get("Cookie")
        if (not workspace or not viewer or not cookie or "Authorization" in self.headers
                or self.headers.get_all("X-Workspace-ID") != [workspace]
                or len(self.headers.get_all("X-Member-Viewer")) != 1
                or len(self.headers.get_all("Cookie")) != 1):
            return self._json(403, {"error": "denied"})
        query = urlparse(self.path).query
        project = None
        if archive:
            if query not in ("scope=task", "scope=chat"):
                return self._json(400, {"error": "invalid"})
        elif query:
            try:
                project = str(uuid.UUID(query.partition("=")[2]))
            except ValueError:
                return self._json(400, {"error": "invalid"})
            if query != "project_id=" + project:
                return self._json(400, {"error": "invalid"})

        def get(path):
            request = self._backend_request(path, {
                "Cookie": cookie, "X-Workspace-ID": workspace, "Accept": "application/json",
            })
            try:
                with INTERNAL_HTTP.open(request, timeout=5) as response:
                    return json.load(response)
            except urllib.error.HTTPError as exc:
                if exc.code in (401, 403, 404):
                    raise PermissionError from None
                raise

        try:
            if not self.auth_check_url:
                raise ValueError
            if archive:
                from archive_preflight import configured_review
                result = configured_review(self.archive_settings, query.split("=")[1], get, workspace, viewer)
            else:
                result = self._member_counts(get, workspace, viewer, project)
        except PermissionError:
            return self._json(403, {"error": "denied"})
        except (OSError, ValueError, KeyError, TypeError, AttributeError, sqlite3.Error, RecursionError):
            return self._json(503, {"error": "unavailable"})
        return self._json(200, result)

    def _member_counts(self, get, workspace, viewer, project):
        from member_preflight import preflight
        root = Path(self.member_snapshot) / ("synthetic-" + str(uuid.UUID(workspace)))
        if (not root.is_absolute() or root.resolve() != root or not root.is_dir()
                or any((root / name).is_symlink() for name in (".member-directory", ".member-training"))):
            raise ValueError
        return preflight(root, get, workspace, viewer, project)

    def _knowledge_review(self, method, *, search=False):
        if not self.knowledge_review:
            return self._json(404, {"error": "disabled"})
        if method != "GET":
            return self._json(405, {"error": "GET only"})
        workspace = self.headers.get("X-Workspace-ID")
        viewer = self.headers.get("X-Knowledge-Viewer")
        cookie = self.headers.get("Cookie")
        if (not self.auth_check_url or not cookie or not workspace or not viewer
                or "Authorization" in self.headers or urlparse(self.path).query):
            return self._json(403, {"error": "denied"})

        def get(path):
            request = self._backend_request(path, {
                "Cookie": cookie, "X-Workspace-ID": workspace, "Accept": "application/json",
            })
            try:
                with INTERNAL_HTTP.open(request, timeout=5) as response:
                    return json.load(response)
            except urllib.error.HTTPError as exc:
                if exc.code in (401, 403, 404):
                    raise PermissionError from None
                raise

        from knowledge_preflight import review_manifest, search_terms
        terms = None
        if search:
            try:
                values = self.headers.get_all("X-Paper-Query", [])
                if len(values) != 1 or len(values[0]) > 4096:
                    raise ValueError
                terms = search_terms(json.loads(unquote(values[0], errors="strict")))
            except (ValueError, RecursionError):
                return self._json(400, {"error": "invalid"})
        try:
            result = review_manifest(self.knowledge_snapshot, self.knowledge_digest,
                                     workspace, viewer, get, terms=terms)
        except PermissionError:
            return self._json(403, {"error": "denied"})
        except (OSError, ValueError, KeyError, AttributeError, TypeError, IndexError):
            return self._json(503, {"error": "unavailable"})
        return self._json(200, result)

    def _backend_request(self, path, headers):
        upstream = urlparse(self.auth_check_url)
        target = upstream._replace(path=path.split("?", 1)[0], params="",
                                   query=path.partition("?")[2], fragment="").geturl()
        return urllib.request.Request(target, headers=headers)

    def _chat_api_get(self, path, denied="仅限已配置的知识图谱助手网页对话"):
        req = self._backend_request(path, {
            "Authorization": self.headers["Authorization"],
            "X-Workspace-ID": self.graph_workspace_id,
            "Accept": "application/json",
        })
        try:
            with INTERNAL_HTTP.open(req, timeout=5) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            if exc.code in (400, 401, 403, 404):
                raise PermissionError(denied) from None
            raise
        except (TimeoutError, ValueError) as exc:
            raise urllib.error.URLError("Multica chat response unavailable") from exc

    def _fetch_graph_attachment(self, attachment_id):
        attachment_id = str(uuid.UUID(attachment_id))
        req = self._backend_request("/api/attachments/%s/download" % attachment_id, {
            "Authorization": self.headers["Authorization"],
            "X-Workspace-ID": self.graph_workspace_id,
        })
        try:
            try:
                response = INTERNAL_HTTP.open(req, timeout=12)
            except urllib.error.HTTPError as exc:
                location = exc.headers.get("Location") or ""
                if exc.code not in (301, 302, 303, 307, 308) or not location:
                    raise
                target = urljoin(req.full_url, location)
                upstream, signed = urlparse(req.full_url), urlparse(target)
                local = (upstream.scheme, upstream.netloc) == (signed.scheme, signed.netloc)
                if signed.username or signed.password or (not local and signed.scheme != "https"):
                    raise kstore.StoreError("附件存储返回的下载地址不可用")
                # Signed storage URLs must never receive the Multica credential.
                response = INTERNAL_HTTP.open(urllib.request.Request(target), timeout=12)
            with response:
                return response.read(kstore.PAPER_FILE_LIMIT + 1)
        except (OSError, urllib.error.URLError):
            raise kstore.StoreError("无法读取 Multica 原始 PDF，请重试或重新上传附件") from None

    def _graph_chat_context(self):
        return self._agent_chat_context(self.graph_agent_id, "仅限已配置的知识图谱助手网页对话", graph=True)

    def _agent_chat_context(self, agent_id, denied, *, graph=False):
        if not (agent_id and self.graph_workspace_id and self.auth_check_url
                and self._task_authorization()):
            raise PermissionError(denied)
        # Multica binds /api/chat/history to the caller's task token, ignoring client
        # session IDs. Match its actual message ID to a session for the configured agent.
        history = self._chat_api_get("/api/chat/history?limit=1", denied)
        if history.get("channel_type") or not history.get("messages"):
            raise PermissionError("请在 Multica 网页的助手对话里导入" if graph else denied)
        latest = history["messages"][-1]
        if latest.get("role") != "user" or not latest.get("id"):
            raise PermissionError("请在助手对话中发送一条新消息")
        for session in self._chat_api_get("/api/chat/sessions", denied) or []:
            message = session.get("last_message") or {}
            if (session.get("agent_id") != agent_id
                    or session.get("workspace_id") != self.graph_workspace_id
                    or message.get("role") != "user" or message.get("content") != latest.get("text")):
                continue
            session_id = str(uuid.UUID(session["id"]))
            page = self._chat_api_get("/api/chat/sessions/%s/messages/page?limit=3" % session_id, denied)
            messages = page.get("messages") or []
            if messages and messages[-1].get("id") == latest["id"]:
                return session_id, messages
        raise PermissionError("无法将当前运行绑定到知识图谱助手的对话" if graph else denied)

    def _capture_wechat(self, url):
        endpoint = os.environ.get("PI_WECHAT_RENDER_URL", "")
        if not endpoint:
            raise kstore.StoreError("当前环境还未配置网页归档服务，请补交浏览器保存的 PDF")
        from wechat_archive import capture
        return capture(url, endpoint)

    def _api_dispatch(self, method, parts, payload):
        root = self.knowledge_dir
        head = parts[0] if parts else ""
        item_id = parts[1] if len(parts) > 1 else ""
        if parts == ["graph-chat"] and method == "POST":
            session_id, messages = self._graph_chat_context()
            return kstore.import_graph_from_chat(root, session_id, messages, payload,
                                                 self.paper_archive, self._fetch_graph_attachment,
                                                 zotero=self.zotero_archive, web_capture=self._capture_wechat)
        if parts == ["graph-import"] and method == "POST":
            mode = payload.get("mode")
            if mode == "preview":
                return kstore.import_graph(root, payload.get("plan"))
            revision = payload.get("revision")
            if mode == "apply" and isinstance(revision, str) and revision:
                return kstore.import_graph(root, payload.get("plan"), revision=revision)
            raise kstore.StoreError("写入前请先预览导入草稿")
        if head == "papers":
            if method == "POST" and not item_id:
                return kstore.add_paper(root, payload)
            if item_id and method == "PUT":
                return {"paper": kstore.update_paper(root, item_id, payload)}
            if item_id and method == "DELETE":
                kstore.remove_paper(root, item_id)
                return {"ok": True}
        elif head == "citations":
            if method == "POST":
                kstore.add_citation(root, payload.get("from"), payload.get("to"))
                return {"ok": True}
            if method == "DELETE":
                qs = parse_qs(urlparse(self.path).query)
                kstore.remove_citation(root, (qs.get("from") or [""])[0],
                                       (qs.get("to") or [""])[0])
                return {"ok": True}
        elif head == "interpretations":
            if method == "POST" and not item_id:
                return kstore.add_interpretation(root, payload)
            if item_id and method == "PUT":
                return {"interpretation": kstore.update_interpretation(root, item_id, payload)}
            if item_id and method == "DELETE":
                kstore.remove_interpretation(root, item_id)
                return {"ok": True}
        elif head == "entries":
            if len(parts) >= 3:
                if method == "POST" and len(parts) == 3 and parts[2] == "web-pdfs":
                    self._require_pi_workspace()
                    return {"file": kstore.archive_entry_web_pdf(root, item_id, payload)}
                raise kstore.StoreError("未知词条操作")
            if method == "POST" and not item_id:
                return kstore.add_entry(root, payload)
            if item_id and method == "PUT":
                return {"entry": kstore.update_entry(root, item_id, payload)}
            if item_id and method == "DELETE":
                kstore.remove_entry(root, item_id)
                return {"ok": True}
        elif head == "achievements":
            if len(parts) >= 3 and parts[2] == "files":
                if method == "POST" and len(parts) == 3:
                    return {"file": kstore.add_achievement_file(
                        root, item_id, payload.get("name"), payload.get("data"))}
                if method == "DELETE" and len(parts) >= 4:
                    kstore.remove_achievement_file(root, item_id, "/".join(parts[3:]))
                    return {"ok": True}
            if method == "POST" and not item_id:
                return kstore.add_achievement(root, payload)
            if item_id and method == "PUT":
                return {"achievement": kstore.update_achievement(root, item_id, payload)}
            if item_id and method == "DELETE":
                kstore.remove_achievement(root, item_id)
                return {"ok": True}
        elif parts[:2] == ["finance", "entries"] and len(parts) == 3 and method == "PUT":
            try:
                return self._finance_service().edit(str(uuid.UUID(parts[2])), payload)
            except ValueError as exc:
                raise kstore.StoreError(str(exc)) from exc
        elif head == "finance" and parts == ["finance", "register"] and method == "POST":
            return self._ledger_add(payload, finance=self._finance_service())
        elif head == "ledger-entries":
            if method == "POST" and not item_id:
                return self._ledger_add(payload, finance=self._finance_service() if self.finance_primary else None)
        raise kstore.StoreError("不支持的接口：%s %s" % (method, "/".join(parts) or "(空)"))

    def _finance_client(self):
        if not (self.auth_check_url and self.finance_project_id and self.finance_workspace_id
                and self.finance_root and self.finance_origin) or self._task_authorization():
            raise PermissionError("当前账号无权访问报销单据")
        from invoice_tasks import FinanceTasks, http_json

        headers = {key: self.headers[key] for key in ("Cookie", "Authorization", "X-CSRF-Token")
                   if self.headers.get(key)}
        headers["X-Workspace-ID"] = self.finance_workspace_id
        upstream = urlparse(self.auth_check_url)
        base = upstream._replace(path="", params="", query="", fragment="").geturl()
        return FinanceTasks(self.finance_workspace_id, self.finance_project_id, self.finance_root,
                            self.finance_origin, http_json(base, headers))

    def _finance_service(self):
        expected = None
        if self.command not in ("GET", "HEAD"):
            expected = (self.headers.get("X-Finance-Viewer"), self.headers.get("X-Finance-Project"))
        return self._finance_client().for_viewer(expected)

    def _finance_route(self, path, with_body):
        from invoice_tasks import NEXT_STATUS, PDF_ROUTE

        voucher = None
        try:
            service = self._finance_service()

            records, _ = service.records()
            if path.startswith(PDF_ROUTE):
                voucher_id = path[len(PDF_ROUTE):]
                row = next((row for row, issue in records.values() if issue["voucher_id"] == voucher_id), None)
                if not row or not row["凭证文件"]:
                    raise FileNotFoundError("该单据的归档 PDF 不可用")
                voucher = service.voucher(row["凭证文件"])
            else:
                rows = service.workbook_rows(records)
                query = parse_qs(urlparse(self.path).query)
                filters = {key: query.get(key, [""])[0].strip() for key in invoice_dashboard.FINANCE_FILTER_KEYS}
                display_rows = invoice_dashboard.records_from_rows(rows, finance=True)
                today = dt.date.today()
                if path == invoice_dashboard.EXPORT_ROUTE:
                    period = query.get("period", ["all"])[0]
                    body = self._finance_export(service.origin, rows, display_rows, filters, period, today)
                    filename = quote("报销明细_%s.xlsx" % today.isoformat())
                    return self._send(body, MIME[".xlsx"], with_body, (
                        ("Content-Disposition", "attachment; filename=reimbursements.xlsx; filename*=UTF-8''" + filename),
                        ("X-Content-Type-Options", "nosniff"),
                    ))
                admin = service.can_edit_amount()
                for item in display_rows:
                    issue = records[item["serial"]][1]
                    item["edit"] = {"id": issue["id"], "revision": issue["revision"], "admin": admin,
                                    "next": NEXT_STATUS.get(item["status"], ())}
                page, _ = invoice_dashboard.build_records(
                    display_rows, "大组共享台账",
                    today=today, filters=filters, finance=True,
                    board_url="/docs/finance" if path == "/docs/finance" else "/docs")
                if service.viewer:
                    page = invoice_dashboard.bind_viewer(page, service.viewer[0], service.project_id, admin)
        except invoice_dashboard.FinanceFilterError as exc:
            return self._json(400, {"error": str(exc)})
        except PermissionError as exc:
            if path in ("", "/", "/docs", "/docs/", "/docs/finance"):
                page = invoice_dashboard.access_page(str(exc))
                return self._send(page.encode("utf-8"), "text/html; charset=utf-8", with_body)
            return self._json(403, {"error": str(exc)})
        except FileNotFoundError as exc:
            return self._json(404, {"error": str(exc)})
        except (OSError, ValueError, KeyError, TypeError):
            return self._json(503, {"error": "报销任务暂不可用，请稍后重试"})

        if voucher is not None:
            return self._stream_file(voucher, voucher.stat().st_size, voucher.name, "application/pdf", with_body)
        return self._send(page.encode("utf-8"), "text/html; charset=utf-8", with_body)

    @staticmethod
    def _finance_export(origin, rows, display_rows, filters, period, today):
        import invoice_ledger

        filtered = invoice_dashboard.apply_filters(display_rows, filters)
        periods = {key: items for key, _, items in invoice_dashboard.period_groups(filtered, today)}
        if period not in periods:
            raise invoice_dashboard.FinanceFilterError("无效的报销记录周期")
        by_serial = {int(row["序号"]): row for row in rows}
        export_rows = [by_serial[it["serial"]] for it in
                       sorted(periods[period], key=lambda rec: rec["serial"], reverse=True)]
        workbook = invoice_ledger.export_task_workbook(export_rows, origin)
        stream = io.BytesIO()
        workbook.save(stream)
        return stream.getvalue()

    def _ledger_add(self, payload, finance=None):
        content = str(payload.get("content") or "").strip()
        if not content or len(content) > 200:
            raise kstore.StoreError("报销内容必填且不超过 200 字")
        amount = None
        raw_amount = payload.get("amount")
        if raw_amount is not None and str(raw_amount).strip():
            try:
                amount = round(float(str(raw_amount)), 2)
            except ValueError:
                raise kstore.StoreError("票面金额必须是数字") from None
            if not (0 < amount <= 99999999):
                raise kstore.StoreError("票面金额必须在 0 < 金额 ≤ 99999999")
        date = str(payload.get("date") or "").strip()
        if date and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            raise kstore.StoreError("开票日期应为 YYYY-MM-DD")
        category = str(payload.get("category") or "").strip()
        if category and category not in invoice_dashboard.CATEGORY_TYPES:
            raise kstore.StoreError("类目必须是：" + " / ".join(invoice_dashboard.CATEGORY_ORDER))
        project = str(payload.get("project") or "").strip()
        seller = str(payload.get("seller") or "").strip()
        invoice_no = str(payload.get("invoice_no") or "").strip()
        applicant = str(payload.get("applicant") or "").strip()
        if finance and finance.viewer and (not applicant or finance.viewer[1] == "member"):
            applicant = finance.viewer[2][:40]
        for name, value, limit in (("所属项目", project, 60), ("销售方", seller, 100),
                                   ("发票号码", invoice_no, 60), ("报销申请人", applicant, 40)):
            if len(value) > limit:
                raise kstore.StoreError("「%s」超过 %d 字" % (name, limit))
        if not self.ledger_root and not finance:
            raise kstore.StoreError("服务未配置台账根目录，无法登记")
        row = {"发票号码": invoice_no, "开票日期": date, "价税合计": amount,
               "销售方": seller, "类目": category}
        fd, tmp = tempfile.mkstemp(suffix=".json", prefix="manual-", dir="/tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump([row], fh, ensure_ascii=False)
            if finance:
                import invoice_ledger

                args = argparse.Namespace(cmd="add", func=invoice_ledger.cmd_add, paths=[], json=tmp,
                                          root=str(finance.root), project=project, content=content, category=category,
                                          applicant=applicant, batch="", not_reimbursable="")
                try:
                    return {"report": finance.run(args, invoice_ledger)}
                except ValueError as exc:
                    raise kstore.StoreError(str(exc)) from exc
            cmd = [sys.executable, "/srv/invoice_ledger.py", "add", "--json", tmp,
                   "--root", self.ledger_root, "--content", content]
            if project:
                cmd += ["--project", project]
            if category:
                cmd += ["--category", category]
            if applicant:
                cmd += ["--applicant", applicant]
            with LEDGER_LOCK:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass
        if proc.returncode != 0:
            msg = "台账脚本执行失败"
            try:
                msg = json.loads(proc.stderr or "{}").get("message") or msg
            except ValueError:
                lines = [l for l in (proc.stderr or "").strip().splitlines() if l.strip()]
                if lines:
                    msg = lines[-1][:300]
            raise kstore.StoreError("登记失败：" + str(msg))
        try:
            report = json.loads(proc.stdout)
        except ValueError:
            report = {"raw": proc.stdout[:500]}
        return {"report": report}

    @classmethod
    def _log_exception(cls):
        import traceback
        traceback.print_exc()

    def _send(self, body, ctype, with_body, extra_headers=()):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for name, value in extra_headers:
            self.send_header(name, value)
        self.end_headers()
        if with_body:
            self.wfile.write(body)

    def _fail(self, code, message):
        body = message.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        if getattr(self, "path", "").startswith(project_schedule.BROWSE):
            return
        print("%s - %s" % (self.address_string(), fmt % args), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ledger", default="/data/finance/报销/报销台账.xlsx",
                    help="报销台账 xlsx 路径；留空表示纯静态服务")
    ap.add_argument("--sheet", default="明细")
    ap.add_argument("--root", default="/srv/dashboard",
                    help="静态回退目录（台账读不到时用这里的 index.html）")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--auth-check-url", default="http://backend:8080/api/me",
                    help="用于校验登录态的 Multica 后端接口；留空表示不校验")
    ap.add_argument("--login-path", default="/login", help="未登录时跳转到的路径")
    ap.add_argument("--knowledge-dir", default="/data/knowledge",
                    help="知识图谱与成果数据的 JSON 存储目录（papers/interpretations/achievements.json）")
    ap.add_argument("--ledger-root", default="",
                    help="手动登记支出的台账根目录（含 报销台账.xlsx）；默认取 --ledger 所在目录")
    args = ap.parse_args()
    DashboardHandler.root = args.root
    DashboardHandler.archive_review = os.environ.get("PI_ARCHIVE_REVIEW") == "1"
    if DashboardHandler.archive_review:
        DashboardHandler.archive_settings = {
            name: os.environ.get("PI_ARCHIVE_" + name, "") for name in (
                "PROJECT_ID", "ISSUE_ID", "SESSION_ID", "CREATOR_ID",
                "TASK_JSON", "TASK_SHA256", "CHAT_JSON", "CHAT_SHA256",
            )
        }
    DashboardHandler.member_review = os.environ.get("PI_MEMBER_REVIEW") == "1"
    DashboardHandler.member_snapshot = os.environ.get("PI_MEMBER_REVIEW_SNAPSHOT", "")
    DashboardHandler.knowledge_review = os.environ.get("PI_KNOWLEDGE_REVIEW") == "1"
    DashboardHandler.knowledge_snapshot = os.environ.get("PI_KNOWLEDGE_SNAPSHOT", "")
    DashboardHandler.knowledge_digest = os.environ.get("PI_KNOWLEDGE_SHA256", "")
    DashboardHandler.auth_check_url = args.auth_check_url
    DashboardHandler.login_path = args.login_path
    DashboardHandler.knowledge_dir = args.knowledge_dir
    DashboardHandler.graph_agent_id = os.environ.get("PI_GRAPH_CHAT_AGENT_ID", "")
    DashboardHandler.training_agent_id = os.environ.get("PI_TRAINING_CHAT_AGENT_ID", "")
    DashboardHandler.graph_workspace_id = os.environ.get("PI_GRAPH_CHAT_WORKSPACE_ID", "")
    DashboardHandler.calendar_workspace_id = os.environ.get(
        "PI_CALENDAR_WORKSPACE_ID", DashboardHandler.graph_workspace_id)
    DashboardHandler.task_archive_root = os.environ.get("PI_TASK_ARCHIVE_ROOT", "")
    DashboardHandler.graph_workspace_slug = os.environ.get("PI_GRAPH_CHAT_WORKSPACE_SLUG", "workspace")
    DashboardHandler.paper_archive = os.environ.get("PI_PAPER_ARCHIVE_DIR", "")
    zotero_queue = os.environ.get("PI_ZOTERO_QUEUE_DIR")
    zotero_storage = os.environ.get("PI_ZOTERO_STORAGE_DIR")
    if zotero_queue and not zotero_storage:
        ap.error("PI_ZOTERO_QUEUE_DIR requires PI_ZOTERO_STORAGE_DIR")
    if zotero_storage:
        DashboardHandler.zotero_archive = ZoteroArchive(zotero_queue, zotero_storage)
    DashboardHandler.ledger_root = (args.ledger_root or os.path.dirname(args.ledger)) if args.ledger else ""
    DashboardHandler.finance_project_id = os.environ.get("PI_FINANCE_PROJECT_ID", "")
    DashboardHandler.finance_workspace_id = os.environ.get(
        "PI_FINANCE_WORKSPACE_ID", DashboardHandler.graph_workspace_id)
    DashboardHandler.finance_root = os.environ.get("PI_FINANCE_ROOT", DashboardHandler.ledger_root)
    DashboardHandler.finance_origin = os.environ.get("PI_FINANCE_ORIGIN", "")
    DashboardHandler.finance_primary = os.environ.get("PI_FINANCE_PRIMARY") == "1"
    if DashboardHandler.finance_project_id or DashboardHandler.finance_primary:
        if not (DashboardHandler.finance_project_id and DashboardHandler.finance_workspace_id
                and DashboardHandler.finance_origin and DashboardHandler.finance_root and args.auth_check_url):
            ap.error("任务报销看板需要配置私有项目、工作区、同源地址、归档目录和身份校验")
    DashboardHandler.source = LedgerSource(args.ledger, args.sheet, args.root)
    if os.environ.get("PI_SKIP_WIKI_BOOTSTRAP") != "1":
        sync_default_wiki(DashboardHandler.knowledge_dir, DashboardHandler.paper_archive,
                          DashboardHandler.zotero_archive)
    print("serving %s on %s:%d (ledger=%s, knowledge=%s, ledger-root=%s, auth via %s)"
          % (args.root, args.host, args.port, args.ledger or "static",
             args.knowledge_dir, DashboardHandler.ledger_root or "unset",
             args.auth_check_url or "disabled"), flush=True)
    ThreadingHTTPServer((args.host, args.port), DashboardHandler).serve_forever()


if __name__ == "__main__":
    main()
