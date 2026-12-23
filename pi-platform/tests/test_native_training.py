"""HTTP tests with temporary training records and synthetic identities."""
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from io import BytesIO
import json
import os
import tempfile
import threading
import unittest
from unittest.mock import patch

import member_training as training
import serve_dashboard as server
from test_member_preflight import W, U, V, P


class NativeTraining(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name

        class Handler(server.DashboardHandler):
            auth_check_url = "http://127.0.0.1/api/me"
            graph_workspace_id = W
            knowledge_dir = tmp.name

        http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = http.server_port
        self.addCleanup(http.server_close)
        self.addCleanup(http.shutdown)
        threading.Thread(target=http.serve_forever, kwargs={"poll_interval": .01}, daemon=True).start()
        self.viewer = U
        self.checks = 0
        self.revoke = False
        for mock in (patch.dict(os.environ, PI_NATIVE_TRAINING="1"),
                     patch.object(server.INTERNAL_HTTP, "open", side_effect=self.upstream)):
            mock.start()
            self.addCleanup(mock.stop)

    def upstream(self, req, timeout):
        if req.selector == "/api/me":
            data = {"id": self.viewer}
        else:
            self.assertEqual(req.selector, "/api/workspaces/" + W + "/members")
            self.checks += 1
            data = [dict(workspace_id=W, user_id=u, role="member") for u in (U, V)]
            if self.revoke and self.checks > 1:
                data = []
        return BytesIO(json.dumps(data).encode())

    def request(self, code, body=None, user=U, ws=W, marker="pi-members"):
        h = {"X-Member-Viewer": user, "X-Workspace-ID": ws, "Cookie": "sid=synthetic",
             "Content-Type": "application/json", "X-Requested-With": marker}
        c = HTTPConnection("127.0.0.1", self.port, timeout=3)
        self.addCleanup(c.close)
        c.request("PUT" if body else "GET", training.SELF, json.dumps(body) if body else None, h)
        r = c.getresponse()
        self.assertEqual(r.status, code)
        self.assertEqual(r.getheader("Cache-Control"), "no-store")
        return json.loads(r.read())

    def test_readback(self):
        training.save_plan(self.root, W, U, 0, {"stage": "first"})
        training.add_feedback(self.root, W, V, P, "private")
        payload = {"id": P, "text": "hello"}
        for _ in range(2):
            self.assertEqual(self.request(200, payload), {"id": P})
        self.request(409, dict(payload, text="different"))
        r = self.request(200)
        self.assertEqual(r["plan"], {"stage": "first"})
        self.assertEqual([f["text"] for f in r["feedback"]], ["hello"])

    def test_fail_closed(self):
        self.request(403, user=V)
        self.request(403, ws=P)
        self.request(403, {"id": P, "text": "private"}, marker="")
        self.request(400, {"id": P, "text": "private", "member": V})
        with patch.dict(os.environ, PI_NATIVE_TRAINING="0"):
            self.request(404)

    def test_revoked_during_read_and_write(self):
        self.revoke = True
        self.assertNotIn("feedback", self.request(403))
        self.checks = 0
        self.request(403, {"id": P, "text": "late"})
        self.assertEqual(training.read(self.root, W, U)["feedback"], [])
