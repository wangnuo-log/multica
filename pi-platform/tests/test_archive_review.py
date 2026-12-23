"""Exercise the gated archive HTTP adapter with synthetic metadata only."""
import hashlib
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from io import BytesIO
import json
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import serve_dashboard as server
from test_archive_preflight import W, P, U, I, S, OTHER, CHAT, TASK, manifest

HEADERS = {"Cookie": "sid=fixture", "X-Workspace-ID": W, "X-Member-Viewer": U}


def settings(issue=I, session=S):
    values = dict(PROJECT_ID=P, ISSUE_ID=issue, CREATOR_ID=U, SESSION_ID=session)
    for kind, scope in [("TASK", dict(TASK, issue_id=issue)), ("CHAT", dict(CHAT, session_id=session))]:
        data = manifest(scope)
        if kind == "CHAT":
            data["indexed"] = []
        raw = json.dumps(data)
        values[kind + "_JSON"] = raw
        values[kind + "_SHA256"] = hashlib.sha256(raw.encode()).hexdigest()
    return values


class ArchiveHTTPTests(unittest.TestCase):
    def setUp(self):
        class Handler(server.DashboardHandler):
            auth_check_url = "http://127.0.0.1/api/me"
            graph_workspace_id = W
            archive_settings = settings()

        self.handler = Handler
        http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = http.server_port
        self.addCleanup(http.server_close)
        self.addCleanup(http.shutdown)
        threading.Thread(target=http.serve_forever, args=(.01,), daemon=True).start()
        self.responses = {
            "/api/me": {"id": U},
            "/api/projects/" + P: dict(id=P, workspace_id=W),
            "/api/issues/" + I: dict(id=I, workspace_id=W, project_id=P),
            "/api/chat/sessions/" + S: dict(id=S, workspace_id=W, creator_id=U),
        }
        self.revoke = None
        self.seen = []
        mock = patch.object(server.INTERNAL_HTTP, "open", side_effect=self.fetch)
        mock.start()
        self.addCleanup(mock.stop)

    def fetch(self, request, timeout):
        self.assertEqual(request.get_method(), "GET")
        self.assertEqual(request.get_header("Cookie"), HEADERS["Cookie"])
        self.assertEqual(request.get_header("X-workspace-id"), W)
        path = request.selector
        if self.revoke == path and path in self.seen:
            raise HTTPError(path, 404, "gone", {}, None)
        self.seen.append(path)
        return BytesIO(json.dumps(self.responses[path]).encode())

    def call(self, status, query="scope=task", method="GET", headers=HEADERS):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request(method, "/docs/api/archive-review?" + query, headers=headers)
            response = conn.getresponse()
            self.assertEqual(response.status, status)
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            data = json.load(response)
            if status != 200:
                self.assertEqual(list(data), ["error"])
            return data
        finally:
            conn.close()

    def test_off_and_ambiguous_requests(self):
        self.call(404)
        self.handler.archive_review = True
        for verb in ("POST", "PUT", "DELETE"):
            self.call(405, method=verb)
        for query in ("", "scope=chat&scope=task", "scope=task&issue=1", "path=/tmp"):
            self.call(400, query)
        for h in ({}, {**HEADERS, "Authorization": "test"}, {**HEADERS, "X-Workspace-ID": OTHER}):
            self.call(403, headers=h)
        self.assertFalse(self.seen)

    def test_only_counts(self):
        self.handler.archive_review = True
        self.assertEqual(self.call(200), dict(expected=2, indexed=2, missing=1, unexpected=1, name_mismatch=0))
        self.assertEqual(self.call(200, "scope=chat"),
                         dict(expected=2, indexed=0, missing=2, unexpected=0, name_mismatch=0))

    def test_no_fallback_or_mixed_binding(self):
        self.handler.archive_review = True
        valid = settings()
        for override in ({"TASK_JSON": ""}, {"TASK_SHA256": "0" * 64},
                         {"TASK_JSON": valid["CHAT_JSON"], "TASK_SHA256": valid["CHAT_SHA256"]}):
            self.handler.archive_settings = {**valid, **override}
            self.call(503)

    def test_revocation_on_second_read(self):
        self.handler.archive_review = True
        for kind, path in [("task", "/api/issues/" + I), ("chat", "/api/chat/sessions/" + S)]:
            self.revoke = path
            self.call(403, "scope=" + kind)
            self.assertIn(path, self.seen)

    def test_other_member_and_channel(self):
        self.handler.archive_review = True
        self.call(403, "scope=chat", headers={**HEADERS, "X-Member-Viewer": OTHER})
        self.responses["/api/chat/sessions/" + S]["channel_source"] = {"source": "test"}
        self.call(403, "scope=chat")
