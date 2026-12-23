"""Member review HTTP boundary, using only synthetic profiles."""
import json
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import serve_dashboard as server
import member_directory as directory
import member_training as training
from test_member_preflight import W, U, V, P

PATH = "/docs/api/member-review"
HEADERS = {"Cookie": "sid=synthetic", "X-Workspace-ID": W, "X-Member-Viewer": U}


def fixture(base):
    root = base / ("synthetic-" + W)
    directory.save(root, W, V, tags=["secret"])
    directory.save(root, W, V, profile={"strengths": "private"})
    training.save_plan(root, W, U, 0, {"goal": "private"})
    training.add_feedback(root, W, U, "1", "private")
    return root


class MemberReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.root = fixture(base)

        class Handler(server.DashboardHandler):
            auth_check_url = "http://127.0.0.1/api/me"
            graph_workspace_id = W
            member_snapshot = str(base)

        self.handler = Handler
        http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = http.server_port
        self.addCleanup(http.server_close)
        self.addCleanup(http.shutdown)
        threading.Thread(target=http.serve_forever, kwargs={"poll_interval": .01}, daemon=True).start()
        self.members = [dict(user_id=x, project_id=P) for x in (U, V)]
        self.revoke = False
        self.archived = False
        self.steps = 0
        mock = patch.object(server.INTERNAL_HTTP, "open", side_effect=self.upstream)
        self.api = mock.start()
        self.addCleanup(mock.stop)

    def upstream(self, req, timeout):
        self.assertEqual(req.get_method(), "GET")
        self.assertEqual(req.get_header("Cookie"), HEADERS["Cookie"])
        self.assertEqual(req.get_header("X-workspace-id"), W)
        if req.selector.endswith(P + "/members"):
            self.steps += 1
            if self.revoke and self.steps == 2:
                self.members = self.members[1:]
        data = {
            "/api/me": {"id": U},
            "/api/workspaces/" + W + "/members": [
                dict(workspace_id=W, user_id=x, role="member") for x in (U, V)],
            "/api/projects/" + P: dict(id=P, workspace_id=W, archived_at="past" if self.archived else None),
            "/api/projects/" + P + "/members": dict(members=self.members, total=len(self.members)),
        }
        return BytesIO(json.dumps(data[req.selector]).encode())

    def request(self, status, query="", method="GET", headers=HEADERS):
        client = HTTPConnection("127.0.0.1", self.port, timeout=4)
        try:
            client.request(method, PATH + query, headers=headers)
            response = client.getresponse()
            self.assertEqual(response.status, status)
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            body = json.load(response)
            if status != 200:
                self.assertEqual(set(body), {"error"})
            return body
        finally:
            client.close()

    def test_default_off_and_reject_writes(self):
        self.request(404)
        self.handler.member_review = True
        for method in ("POST", "PUT", "DELETE"):
            self.request(405, method=method)
        self.api.assert_not_called()

    def test_scopes_and_credentials(self):
        self.handler.member_review = True
        for query in ("?member=" + V, "?project_id=", "?project_id=" + P + "&project_id=" + P):
            self.request(400, query)
        for headers in ({}, {"Authorization": "test", **HEADERS}, {**HEADERS, "X-Workspace-ID": V}):
            self.request(403, headers=headers)
        self.api.assert_not_called()
        self.request(403, headers={**HEADERS, "X-Member-Viewer": V})

    def test_only_counts_and_no_writes(self):
        self.handler.member_review = True
        def snapshot():
            return {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.root.rglob("*") if p.is_file()}
        before = snapshot()
        self.assertEqual(self.request(200), dict(profile_present=False, plan_revision=1, feedback_count=1))
        self.assertEqual(self.request(200, "?project_id=" + P), dict(members=2, tagged_members=1))
        self.assertEqual(snapshot(), before)

    def test_archived_project_is_not_selectable_by_id(self):
        self.handler.member_review = self.archived = True
        self.request(403, "?project_id=" + P)
        self.assertEqual(self.steps, 0)

    def test_revoked_during_count(self):
        self.handler.member_review = self.revoke = True
        self.request(403, "?project_id=" + P)
        self.assertEqual(self.steps, 2)

    def test_no_fallback_to_legacy_directory(self):
        self.handler.member_review = True
        self.handler.member_snapshot = ""
        self.request(503)
        self.api.assert_not_called()
