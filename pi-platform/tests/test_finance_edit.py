import datetime
import json
from pathlib import Path
import sys
import tempfile
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/invoice-ledger/scripts"))
import invoice_dashboard as board
from invoice_properties import FIELDS, InvoiceProperties
from invoice_tasks import FinanceTasks, STATUS_CATEGORIES, WorkflowChanged, WorkflowMappingError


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

    def test_empty_select_omitted_by_go(self):
        definitions = self.fetch("/api/properties")
        category = next(f for f in definitions["properties"] if f["name"] == "类目")
        category["config"] = {}
        fields = InvoiceProperties(lambda path: definitions)
        self.assertEqual(fields.category_names, {})
        with self.assertRaises(ValueError):
            fields.values({"类目": "未知"}, "")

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
                    "workflow_id": self.project}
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

    def test_preflight_project_gate(self):
        from unittest.mock import patch

        def run():
            return self.service.preflight(self.workspace, self.user)

        with patch.object(self.service, "_records_for_statuses") as records:
            with self.assertRaises(PermissionError):
                run()
            self.role = "owner"
            with self.assertRaises(PermissionError):
                self.service.preflight(str(uuid4()), self.user)
            with self.assertRaises(PermissionError):
                self.service.preflight(self.workspace, str(uuid4()))
            for state in ("archived", "public", "unjoined"):
                def lookup(path):
                    if path == "/api/projects/" + self.project + "/members":
                        return {"members": []}
                    value = self.fetch(path)
                    if path == "/api/projects/" + self.project:
                        if state == "archived":
                            value["archived_at"] = "2026-01-01"
                        if state == "public":
                            value["visibility"] = "workspace"
                    return value

                with patch.object(self.service, "fetch", lookup), self.assertRaises(PermissionError):
                    run()
            records.assert_not_called()

    def test_preflight_read_only(self):
        self.role = "admin"
        issues = []
        for serial, (number, filename) in enumerate([
                ("A", "x.pdf"), ("A", "y.pdf"), ("B", "x.pdf"),
                ("", "other/x.pdf"), ("", ""), ("", "")], 1):
            row = {"序号": serial, "报销内容": "hidden" if not filename else str(serial),
                   "凭证文件": filename, "开票状态": "待开票", "报销情况": "可报销"}
            props = {"金额": 10, "发票号": number, "所属课题": "fixture"}
            if filename:
                props["归档 PDF"] = "https://example.invalid/test"
            issues.append(dict(self.item, id=str(uuid4()), workspace_id=self.workspace,
                               description=self.service.description(row, str(uuid4())), properties=props))

        def lookup(path):
            if path.endswith(self.project + "/members"):
                return {"members": [{"project_id": self.project, "user_id": self.user}]}
            if path.startswith("/api/issues?"):
                return {"total": len(issues), "issues": issues[::-1]}
            return self.fetch(path)

        self.service.fetch = lookup
        expected = {"records": 6, "by_number": 1, "by_file": 1, "by_manual": 1}
        for _ in range(2):
            self.assertEqual(self.service.preflight(self.workspace, self.user), expected)
        issues[0]["workspace_id"] = str(uuid4())
        with self.assertRaises(PermissionError):
            self.service.preflight(self.workspace, self.user)
        self.assertFalse(self.writes)

    def test_overview_synthetic_invoices_and_workflow(self):
        from invoice_ledger import parse_invoice_text

        self.role = "owner"
        text = ("合成电子发票\n发票号码：00000001\n开票日期：2024年02月29日\n"
                "名称：模拟购买方\n名称：模拟销售方\n合计 ¥10.00 ¥1.00\n小写）￥11.00")
        parsed = parse_invoice_text(text)
        self.assertEqual(parsed["缺失字段"], [])
        self.assertEqual(parsed["开票日期"], "2024-02-29")
        self.assertIn("金额不平衡", parse_invoice_text(text.replace("11.00", "12.00"))["缺失字段"])
        self.assertIn("发票号码", parse_invoice_text(text.replace("00000001", ""))["缺失字段"])
        stages = {"s" + str(i): name for i, name in enumerate(STATUS_CATEGORIES)}
        issues = []
        for i, key in enumerate([*stages, "retired", "todo", "done", "cancelled"], 1):
            row = {"序号": i, "报销内容": "合成", "开票状态": "已报销", "报销情况": "可报销",
                   "凭证文件": "a/test.pdf" if i < 6 else ""}
            values = {"金额": parsed["价税合计"], "开票日期": parsed["开票日期"],
                      "所属课题": "X" if i != 9 else "Y"}
            if i < 6:
                values["归档 PDF"] = "https://example.invalid/test"
            if i < 4:
                values["发票号"] = parsed["发票号码"]
            if i == 5:
                values["开票日期"] = "2024-03-01"
            issues.append(dict(self.item, workspace_id=self.workspace, id=str(uuid4()), status=key,
                               description=self.service.description(row, str(uuid4())), properties=values))

        membership = [True, True]
        def lookup(path):
            if path.endswith(self.project + "/members"):
                return {"members": [{"user_id": self.user, "project_id": self.project}]
                        if membership.pop(0) else []}
            if path.startswith("/api/issue-workflows/"):
                return {"steps": [{"status_key": key} for key in stages]}
            if path == "/api/issue-statuses":
                return [{"key": k, "name": v} for k, v in stages.items()]
            if path.startswith("/api/issues?"):
                return {"issues": issues[::-1], "total": len(issues)}
            return self.fetch(path)

        self.service.fetch = lookup
        snapshot = json.dumps(issues)
        def overview():
            return self.service.preflight(self.workspace, self.user, overview=True)

        self.assertEqual(overview(), {
            "records": 9, "by_number": 2, "by_file": 1, "by_manual": 3,
            "workflow": {"pending": 2, "issued": 1, "submitted": 1, "reimbursed": 2,
                         "unavailable": 2, "unmapped": 1}})
        membership[:] = [True, False]
        with self.assertRaises(PermissionError):
            overview()
        membership[:] = [True]
        stages["ambiguous"] = "已开票"
        with self.assertRaises(WorkflowMappingError):
            overview()
        del stages["ambiguous"]
        membership[:] = [True]
        del stages["s1"]
        with self.assertRaises(WorkflowMappingError):
            overview()
        stages["s1"] = "已开票"

        def reconfigure(path):
            result = lookup(path)
            if path.startswith("/api/issues?") and "s1" in stages:
                stages["new-issued"] = stages.pop("s1")
            return result

        self.service.fetch = reconfigure
        membership[:] = [True, True]
        with self.assertRaises(WorkflowChanged):
            overview()
        membership[:] = [True, True]
        refreshed = overview()["workflow"]
        self.assertEqual((refreshed["issued"], refreshed["unmapped"]), (0, 2))
        # If a valid mapping becomes invalid during the scan, discard
        # the snapshot as changed. The next fresh scan diagnoses the mapping.
        def invalidate(path):
            result = lookup(path)
            if path.startswith("/api/issues?"):
                stages.pop("new-issued", None)
            return result

        self.service.fetch = invalidate
        membership[:] = [True, True]
        with self.assertRaises(WorkflowChanged):
            overview()
        membership[:] = [True]
        with self.assertRaises(WorkflowMappingError):
            overview()
        self.assertEqual(snapshot, json.dumps(issues))
        self.assertFalse(self.writes)
        self.assertFalse(list(Path(self.tmp.name).iterdir()))

    def test_missing_binding_and_duplicate_steps(self):
        from unittest.mock import patch
        with self.assertRaises(WorkflowMappingError):
            self.service.statuses({}, strict=True)
        steps = [{"status_key": k} for k in STATUS_CATEGORIES]
        for extra in (steps[0], {"status_key": "missing-from-catalog"}):
            def lookup(path):
                if path.startswith("/api/issue-workflows/"):
                    return {"steps": steps + [extra]}
                return self.fetch(path)

            with patch.object(self.service, "fetch", lookup), self.assertRaises(WorkflowMappingError):
                self.service.statuses({"workflow_id": str(uuid4())}, strict=True)
        self.assertFalse(self.writes)

    def test_preflight_http(self):
        from http.client import HTTPConnection
        from http.server import ThreadingHTTPServer
        from threading import Thread
        from unittest.mock import Mock
        from serve_dashboard import DashboardHandler

        class Handler(DashboardHandler):
            finance_primary = True

            def _finance_client(handler):
                return self.service

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            client = HTTPConnection(*server.server_address, timeout=5)
            headers = {"Cookie": "synthetic", "X-Workspace-ID": self.workspace,
                       "X-Finance-Viewer": self.user}

            def get():
                client.request("GET", "/docs/api/finance/preflight", headers=headers)
                response = client.getresponse()
                self.assertEqual(response.getheader("Cache-Control"), "no-store")
                return response.status, json.loads(response.read())

            try:
                self.assertEqual(get()[0], 403)
                headers["Authorization"] = "Bearer synthetic"
                self.service.preflight = Mock(side_effect=ValueError("confidential"))
                self.assertEqual(get()[0], 403)
                self.service.preflight.assert_not_called()
                del headers["Authorization"]
                code, data = get()
                self.assertEqual(code, 503)
                self.assertNotIn("confidential", str(data))
                self.service.preflight = Mock(return_value={"records": 0})
                self.assertEqual(get(), (200, {"records": 0}))
                self.service.preflight.assert_called_once_with(self.workspace, self.user)
                Handler.finance_primary = False
                self.assertEqual(get()[0], 403)
            finally:
                client.close()
                server.shutdown()
                worker.join(timeout=5)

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

    def test_group_ignores_old_personal_binding(self):
        personal = Path(self.tmp.name) / ".personal" / self.workspace / self.user / "project"
        personal.parent.mkdir(parents=True)
        private_id = str(uuid4())
        personal.write_text(private_id)
        viewer = self.user
        for role in ("member", "owner"):
            self.role = role
            ledger = self.service.for_viewer((viewer, self.project))
            self.assertEqual(ledger.project_id, self.project)
            self.assertEqual(ledger.records()[0][1][1]["id"], self.issue)
            self.assertEqual(ledger.can_edit_amount(), role == "owner")
        with self.assertRaises(PermissionError):
            self.service.for_viewer((viewer, private_id))
        self.user = str(uuid4())
        with self.assertRaisesRegex(PermissionError, "账号或台账已切换"):
            self.service.for_viewer((viewer, self.project))
        self.assertEqual(personal.read_text(), private_id)
        self.assertFalse(self.writes)

    def test_http_permissions_and_reload(self):
        from http.client import HTTPConnection
        from http.server import ThreadingHTTPServer
        from threading import Thread
        from serve_dashboard import DashboardHandler

        class Handler(DashboardHandler):
            def _finance_client(handler):
                return self.service

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                client = HTTPConnection(*server.server_address, timeout=5)
                url = "/docs/api/finance/entries/" + self.issue
                headers = {"X-Requested-With": "pi-knowledge", "X-Finance-Viewer": self.user,
                           "X-Finance-Project": self.project}
                for expected, fields, sent in [
                        (403, {"status": "已报销"}, {}),
                        (403, {"status": "已开票"}, {"X-Requested-With": "pi-knowledge"}),
                        (403, {"amount": 20}, headers),
                        (400, {"status": "unknown"}, headers),
                        (200, {"status": "已开票", "content": "试验材料"}, headers)]:
                    client.request("PUT", url, json.dumps(dict(fields, revision=1)), sent)
                    response = client.getresponse()
                    self.assertEqual(response.status, expected, response.read())
                client.request("GET", "/docs/finance")
                page = client.getresponse().read().decode()
                self.assertIn("试验材料", page)
                self.assertIn("大组共享台账", page)
                self.assertNotIn("启用个人台账", page)
                self.assertIn('data-project="' + self.project + '"', page)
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
                    handler._finance_client().fetch("/edit", "PUT", {})
                handler.headers["X-CSRF-Token"] = "session-test"
                service = handler._finance_client()
                self.assertEqual(service.fetch("/edit", "PUT", {}), {"ok": True})
                with self.assertRaisesRegex(PermissionError, "无权"):
                    service.fetch("/denied", "PUT", {})
                handler.headers.clear()
                with self.assertRaisesRegex(PermissionError, "登录已失效"):
                    handler._finance_client().fetch("/edit", "PUT", {})
            finally:
                backend.shutdown()
                worker.join()
