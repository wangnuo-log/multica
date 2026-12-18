import datetime
import json
from pathlib import Path
import sys
import tempfile
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/invoice-ledger/scripts"))
import invoice_dashboard as board
from invoice_properties import FIELDS
from invoice_tasks import FinanceTasks, STATUS_CATEGORIES


class FinanceEditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.user, self.workspace, self.project, self.issue = [str(uuid4()) for _ in range(4)]
        self.role = "member"
        self.service = FinanceTasks(self.workspace, self.project, self.tmp.name, "https://example.org", self.fetch)
        row = {"序号": 1, "报销内容": "运输", "开票状态": "待开票", "报销情况": "可报销",
               "不可报销原因": "", "凭证文件": "", "记录时间": datetime.date.today().isoformat()}
        self.item = {"id": self.issue, "identifier": "TEST-1", "project_id": self.project,
                     "revision": 1, "description": self.service.description(row, str(uuid4())),
                     "status": "待开票", "properties": {"金额": 10, "报销金额": 10, "不可报销金额": 0}}
        self.writes = []

    def fetch(self, path, method="GET", payload=None):
        if method != "GET":
            self.writes.append(payload)
            self.item["revision"] += 1
            if path == "/api/issues/batch-update":
                self.assertEqual(payload["issue_ids"], [self.issue])
                self.item["properties"].update(payload["properties"]["set"])
                return {"updated": 1}
            self.assertEqual(path, "/api/issues/" + self.issue)
            self.item.update(payload)
            return self.item
        if path.startswith("/api/projects/"):
            return {"workspace_id": self.workspace, "id": self.project, "visibility": "private",
                    "workflow_id": str(uuid4())}
        if path == "/api/me":
            return {"id": self.user}
        if path.endswith("/members"):
            return [{"user_id": self.user, "workspace_id": self.workspace, "role": self.role}]
        if path.startswith("/api/workspaces/"):
            return {"slug": "sample"}
        if path == "/api/properties":
            return {"properties": [{"name": k, "id": k, "type": v[0], "config": {"options": []}}
                                   for k, v in FIELDS.items()]}
        if path.startswith("/api/issue-workflows/"):
            return {"steps": [{"status_key": k} for k in STATUS_CATEGORIES]}
        if path == "/api/issue-statuses":
            return [{"key": k, "name": k} for k in STATUS_CATEGORIES]
        if path.startswith("/api/issues?"):
            return {"issues": [self.item], "total": 1}
        self.fail(path)

    def page(self):
        rows = self.service.workbook_rows(self.service.records()[0])
        items = board.records_from_rows(rows, finance=True)
        items[0]["edit"] = {"id": self.issue, "revision": self.item["revision"],
                            "admin": self.service.can_edit_amount()}
        return board.build_records(items, "sample", finance=True)

    def test_member(self):
        self.service.edit(self.issue, {"revision": 1, "status": "已开票", "content": "快递 <样品>"})
        self.assertNotIn("properties", self.writes[0])
        page, data = self.page()
        self.assertNotIn('data-field="amount"', page)
        self.assertIn('data-field="content"', page)
        self.assertIn("快递 &lt;样品&gt;", page)
        self.assertEqual(data["records"][0]["status"], "已开票")
        self.assertEqual(data["periods"][-1]["summary"]["face"], 10)

    def test_status_and_search(self):
        page, data = self.page()
        self.assertIn('<th scope="col">发票状态</th>', page)
        self.assertIn('<details class="more-filters">', page)
        self.assertIn('name="status"', page)
        self.assertIn('type="search" name="q"', page)
        self.assertIn('href="/docs/finance">清空', page)
        for status in STATUS_CATEGORIES:
            filters = {"q": "运输", "status": status, "amount_min": "5"}
            page, filtered = board.build_records(data["records"], "sample", finance=True, filters=filters)
            self.assertEqual(len(filtered["records"]), int(status == "待开票"))
            self.assertIn('<details class="more-filters" open>', page)
            self.assertIn(f'value="{status}" selected', page)
        self.assertFalse(board.apply_filters(data["records"], {"q": "不存在"}))

    def test_permissions(self):
        for patch in ({"amount": 5}, {"admin": True}, {"properties": {}}, {"applicant": "X"},
                      {"报销金额": 45}, {"voucher_id": "x"}, {"amount": None}):
            with self.assertRaises(PermissionError):
                self.service.edit(self.issue, dict(patch, revision=1, status="已报销"))
        with self.assertRaises(PermissionError):
            self.service.edit(str(uuid4()), {"revision": 1, "status": "已开票"})
        self.role = "guest"
        with self.assertRaises(PermissionError):
            self.service.edit(self.issue, {"revision": 1, "status": "已开票"})
        self.assertFalse(self.writes)

    def test_amount_and_status(self):
        self.role = "admin"
        self.assertIn('data-field="amount"', self.page()[0])
        for amount in ("NaN", -5, 0, "1.111", True, "100000000"):
            with self.assertRaises(ValueError):
                self.service.edit(self.issue, {"revision": 1, "amount": amount})
        self.service.edit(self.issue, {"revision": 1, "amount": "25.35"})
        self.role = "member"
        with self.assertRaises(ValueError):
            self.service.edit(self.issue, {"revision": 1, "status": "已报销"})
        with self.assertRaises(PermissionError):
            self.service.edit(self.issue, {"revision": 2, "status": "已报销"})
        for revision, status in enumerate(("已开票", "提交报销", "已报销"), 2):
            self.service.edit(self.issue, {"revision": revision, "status": status})
            self.assertEqual(set(self.writes[-1]), {"expected_revision", "status", "suppress_run"})
            summary = self.page()[1]["periods"][-1]["summary"]
            self.assertEqual(summary["face"], 25.35)
            self.assertEqual(summary["reimb"], 25.35)
            self.assertEqual(summary["not_reimb"] + summary["reimb"], 25.35)

        with self.assertRaises(PermissionError):
            self.service.edit(self.issue, {"revision": 5, "status": "待开票"})
        self.role = "owner"
        self.service.edit(self.issue, {"revision": 5, "status": "待开票"})
        self.role = "member"
        self.service.edit(self.issue, {"revision": 6, "status": "无法开票"})
        self.assertEqual(self.page()[1]["periods"][-1]["summary"]["not_reimb"], 25.35)

    def test_personal_project_and_account_switch(self):
        from invoice_tasks import NoLedger
        from urllib.error import HTTPError

        personal, workflow = str(uuid4()), str(uuid4())
        created = []

        def fetch(path, method="GET", payload=None):
            if path == "/api/projects/" + self.project:
                raise PermissionError() from HTTPError(path, 404, "", {}, None)
            if path == "/api/projects" and method == "POST":
                self.assertEqual(payload["visibility"], "private")
                self.assertEqual(payload["member_ids"], [self.user])
                self.assertEqual(payload["workflow_id"], workflow)
                created.append(personal)
                return {"id": personal}
            if path == "/api/projects/" + personal:
                return {"workspace_id": self.workspace, "id": personal, "visibility": "private"}
            return self.fetch(path, method, payload)

        self.service.fetch = fetch
        with self.assertRaises(NoLedger):
            self.service.for_viewer(workflow)
        self.assertFalse(created)
        viewer = self.user
        for _ in range(2):
            service = self.service.for_viewer(workflow, viewer, create=True)
            self.assertEqual(service.project_id, personal)
            self.assertNotEqual(service.root, self.service.root)
        self.assertEqual(created, [personal])
        self.user = str(uuid4())
        with self.assertRaisesRegex(PermissionError, "账号已切换"):
            self.service.for_viewer(workflow, viewer, create=True)
        with self.assertRaises(NoLedger):
            self.service.for_viewer(workflow)
        self.assertEqual(created, [personal])

    def test_http_permissions_and_reload(self):
        from http.client import HTTPConnection
        from http.server import ThreadingHTTPServer
        from threading import Thread
        from serve_dashboard import DashboardHandler

        class Handler(DashboardHandler):
            def _finance_service(handler):
                return self.service

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                client = HTTPConnection(*server.server_address, timeout=5)
                url = "/docs/api/finance/entries/" + self.issue
                headers = {"X-Requested-With": "pi-knowledge"}
                for expected, fields, sent in [
                        (403, {"status": "已报销"}, {}),
                        (403, {"amount": 20}, headers),
                        (400, {"status": "unknown"}, headers),
                        (200, {"status": "已开票", "content": "试验材料"}, headers)]:
                    client.request("PUT", url, json.dumps(dict(fields, revision=1)), sent)
                    response = client.getresponse()
                    self.assertEqual(response.status, expected, response.read())
                client.request("GET", "/docs/finance")
                page = client.getresponse().read().decode()
                self.assertIn("试验材料", page)
                self.assertIn('class="status issued" data-field="status"', page)
                self.assertIn('title="修改发票状态">已开票</button>', page)
                self.assertNotIn('data-field="amount"', page)
                self.role = "owner"
                client.request("PUT", url, json.dumps({"amount": "37.50", "revision": 2}), headers)
                self.assertEqual(client.getresponse().status, 200)
                client.request("GET", "/docs/finance")
                page = client.getresponse().read().decode()
                self.assertIn("37.50", page)
                self.assertIn('data-field="amount"', page)
                client.close()
            finally:
                server.shutdown()
                worker.join()

    def test_session_headers_and_errors(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from threading import Thread
        from serve_dashboard import DashboardHandler

        class Backend(BaseHTTPRequestHandler):
            def do_PUT(self):
                if self.headers.get("Cookie") != "multica_auth=example":
                    status, result = 401, {}
                elif self.headers.get("X-CSRF-Token") != "session-test":
                    status, result = 403, {"error": "CSRF validation failed"}
                elif self.path == "/denied":
                    status, result = 403, {"error": "forbidden"}
                else:
                    status, result = 200, {"ok": True}
                self.send_response(status)
                self.end_headers()
                self.wfile.write(json.dumps(result).encode())

        with ThreadingHTTPServer(("127.0.0.1", 0), Backend) as backend:
            worker = Thread(target=backend.serve_forever, daemon=True)
            worker.start()
            try:
                handler = DashboardHandler.__new__(DashboardHandler)
                handler.auth_check_url = "http://127.0.0.1:%d/api/me" % backend.server_port
                handler.finance_workspace_id = self.workspace
                handler.finance_project_id = self.project
                handler.finance_root = self.tmp.name
                handler.finance_origin = "https://example.org"
                handler.headers = {"Cookie": "multica_auth=example"}
                with self.assertRaisesRegex(PermissionError, "会话校验失败"):
                    handler._finance_service().fetch("/edit", "PUT", {})
                handler.headers["X-CSRF-Token"] = "session-test"
                service = handler._finance_service()
                self.assertEqual(service.fetch("/edit", "PUT", {}), {"ok": True})
                with self.assertRaisesRegex(PermissionError, "无权"):
                    service.fetch("/denied", "PUT", {})
                handler.headers.clear()
                with self.assertRaisesRegex(PermissionError, "登录已失效"):
                    handler._finance_service().fetch("/edit", "PUT", {})
            finally:
                backend.shutdown()
                worker.join()
