import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler

from serve_dashboard import DashboardHandler
from test_knowledge_review import serve, W, P, U, OTHER, HEADERS

FIELDS = dict(title="Synthetic study", date="2024-02-29", kind="报告")
ROUTE = "/docs/api/knowledge/register"


class Access(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.calls.append(self.path)
        user = U if self.headers["Cookie"] != "sid=other" else OTHER
        allowed = self.headers["Cookie"] != "sid=lost" or len(self.server.calls) <= 4
        data = {
            "/api/me": dict(id=user),
            f"/api/workspaces/{W}/members": [dict(workspace_id=W, user_id=U,
                role="member" if self.headers["Cookie"] == "sid=member" else "admin")],
            f"/api/projects/{P}": dict(id=P, workspace_id=W, visibility="private"),
            f"/api/projects/{P}/members": dict(members=[dict(project_id=P, user_id=U)] if allowed else []),
        }
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(data[self.path]).encode())

    def log_message(self, *args):
        pass


class Registration(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="t22-knowledge-", dir="/tmp")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "binding.json").write_text(json.dumps(dict(workspace=W, project=P, synthetic=True)))
        env = patch.dict(os.environ, PI_KNOWLEDGE_REGISTER="1",
                         PI_KNOWLEDGE_REGISTER_ROOT=tmp.name,
                         PI_KNOWLEDGE_REGISTER_WORKSPACE_ID=W,
                         PI_KNOWLEDGE_REGISTER_PROJECT_ID=P)
        env.start()
        self.addCleanup(env.stop)
        self.access = serve(Access)

        class Handler(DashboardHandler):
            auth_check_url = f"http://127.0.0.1:{self.access.server_port}/api/me"

        self.server = serve(Handler)
        for server in (self.access, self.server):
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)

    def request(self, code, fields=None, sid="admin", **extra):
        self.access.calls.clear()
        headers = {**HEADERS, "Cookie": "sid=" + sid, "Content-Type": "application/json",
                   "X-Requested-With": "pi-knowledge", **extra}
        client = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        self.addCleanup(client.close)
        client.request("GET" if fields is None else "POST", ROUTE,
                       None if fields is None else json.dumps(fields), headers=headers)
        response = client.getresponse()
        self.assertEqual(response.status, code)
        self.assertEqual(response.getheader("Cache-Control"), "no-store")
        data = json.loads(response.read())
        if code >= 400:
            self.assertEqual(list(data), ["error"])
        return data

    def test_commit_and_read(self):
        self.assertEqual(self.request(200)["items"], [])
        item, = self.request(201, FIELDS)["items"]
        self.assertEqual(item, dict(FIELDS, id=item["id"]))
        self.request(409, dict(FIELDS, title="syntheticSTUDY"))
        self.request(201, dict(FIELDS, kind="论文"))
        data = self.request(200, sid="member")
        self.assertFalse(data["can_register"])
        self.assertEqual(data["items"][1], item)

    def test_denied_never_publishes(self):
        self.request(403, FIELDS, sid="member")
        self.request(403, FIELDS, sid="other")
        self.request(403, FIELDS, sid="lost")
        self.request(403, FIELDS, **{"X-Requested-With": ""})
        self.request(403, FIELDS, **{"X-Workspace-ID": OTHER})
        self.assertFalse((self.root / "achievements.json").exists())
        self.request(201, FIELDS)
        self.request(403, sid="lost")

    def test_validation(self):
        for bad in (dict(date="2023-02-29"), dict(kind="fake"), dict(title=" "),
                    dict(project=OTHER), dict(title="a"*301), dict(files=[])):
            self.request(400, dict(FIELDS, **bad))
        self.assertFalse((self.root / "achievements.json").exists())

    def test_configuration(self):
        with patch.dict(os.environ, PI_KNOWLEDGE_REGISTER="0"):
            self.request(404, FIELDS)
        with patch.dict(os.environ, PI_KNOWLEDGE_REGISTER_PROJECT_ID=OTHER):
            self.request(503, FIELDS)
        (self.root / "achievements.json").symlink_to(self.root / "binding.json")
        self.request(503, FIELDS)
