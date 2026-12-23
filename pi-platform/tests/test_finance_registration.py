"""Synthetic private project. No network, files or real credentials required."""
import io
import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from finance_registration import handle
from invoice_properties import FIELDS
from invoice_tasks import FinanceTasks, STATUS_CATEGORIES


class ManualTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.workspace, self.user, self.project = [str(uuid4()) for _ in range(3)]
        self.role, self.visible = "admin", True
        self.rows = []
        self.headers = {"Cookie": "test", "X-Finance-Viewer": self.user, "X-Finance-Project": self.project,
                        "X-Workspace-ID": self.workspace, "X-Requested-With": "pi-finance",
                        "X-CSRF-Token": "test", "Content-Type": "application/json"}
        switch = patch.dict(os.environ, PI_FINANCE_REGISTRATION="1")
        switch.start()
        self.addCleanup(switch.stop)

    def fetch(self, path, method="GET", payload=None):
        if method != "GET":
            self.assertEqual((path, method), ("/api/issues", "POST"))
            item = dict(payload, workspace_id=self.workspace, id=str(uuid4()), identifier="TEST-1")
            self.rows.append(item)
            return item
        if path == "/api/me":
            return {"id": self.user}
        if path.startswith("/api/workspaces/"):
            return [{"user_id": self.user, "workspace_id": self.workspace, "role": self.role}]
        if path.endswith("/members"):
            return {"members": [{"user_id": self.user, "project_id": self.project}] if self.visible else []}
        if path.startswith("/api/projects/"):
            return {"workspace_id": self.workspace, "id": self.project, "visibility": "private",
                    "workflow_id": self.project}
        if path == "/api/properties":
            return {"properties": [{"name": k, "id": k, "type": v[0], "config": {
                "options": [{"name": "其他", "id": "other"}]}} for k, v in FIELDS.items()]}
        if path.startswith("/api/issue-workflows/"):
            return {"steps": [{"status_key": k} for k in STATUS_CATEGORIES]}
        if path == "/api/issue-statuses":
            return [{"key": k, "name": k} for k in STATUS_CATEGORIES]
        if path.startswith("/api/issues?"):
            return {"issues": self.rows, "total": len(self.rows)}
        self.fail(path)

    def request(self, method="POST", **changes):
        raw = json.dumps(dict({"amount": "10.00", "content": "合成支出"}, **changes)).encode()
        client = FinanceTasks(self.workspace, self.project, self.directory.name, "https://example.org", self.fetch)
        handler = SimpleNamespace(_finance_client=lambda: client, finance_primary=True,
                                  headers={**self.headers, "Content-Length": str(len(raw))},
                                  rfile=io.BytesIO(raw), finance_project_id=self.project,
                                  _json=lambda code, body: (code, body))
        return handle(handler, method)

    def test_receipt_duplicate_and_distinct(self):
        self.assertEqual(self.request("GET"), (200, {"project_id": self.project}))
        self.assertEqual(self.request(), (200, {"serial": 1, "duplicate": False}))
        self.assertEqual(self.rows[0]["status"], "待开票")
        self.assertEqual(self.request(amount="10"), (200, {"serial": 1, "duplicate": True}))
        self.assertEqual(self.request(project="课题"), (200, {"serial": 2, "duplicate": False}))
        self.assertEqual(len(self.rows), 2)
        self.assertEqual([p.name for p in Path(self.directory.name).iterdir()], [".multica-finance.lock"])

    def test_concurrent(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda _: self.request(), range(2)))
        self.assertCountEqual(responses, [(200, {"serial": 1, "duplicate": d}) for d in [False, True]])
        self.assertEqual(len(self.rows), 1)

    def test_fail_closed(self):
        with patch.dict(os.environ, PI_FINANCE_REGISTRATION="0"):
            self.assertEqual(self.request()[0], 404)
        for key in self.headers:
            with patch.dict(self.headers, {key: ""}):
                self.assertIn(self.request()[0], (400, 403))
        self.role = "member"
        self.assertEqual(self.request()[0], 403)
        self.role, self.visible = "owner", False
        self.assertEqual(self.request()[0], 403)
        self.assertFalse(self.rows)

    def test_input(self):
        for values in [dict(amount=v) for v in ["0", "1e1", "NaN", "10.234", 10]] + [
                {"applicant": "other"}, {"content": "=1"}, {"content": " "}, {"file": "x"}]:
            self.assertEqual(self.request(**values)[0], 400)
        self.assertFalse(self.rows)

    def test_revocation_during_scan(self):
        fetch = self.fetch

        def revoke(path, *args):
            if path.startswith("/api/issues?"):
                self.visible = False
            return fetch(path, *args)

        self.fetch = revoke
        self.assertEqual(self.request(), (403, {"error": "denied"}))
        self.assertFalse(self.rows)

    def test_unconfirmed_readback_never_claims_success(self):
        fetch = self.fetch

        def stale(path, *args):
            if path.startswith("/api/issues?") and self.rows:
                return {"issues": [], "total": 0}
            return fetch(path, *args)

        self.fetch = stale
        self.assertEqual(self.request(), (503, {"error": "unconfirmed"}))
        self.assertEqual(len(self.rows), 1)
