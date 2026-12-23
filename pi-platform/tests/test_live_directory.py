"""Exercise the directory handler against disposable synthetic fixtures."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

import project_schedule as schedule
from serve_dashboard import DashboardHandler


class DirectoryTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.workspace, self.project, self.issue, self.user = [str(uuid4()) for _ in range(4)]
        self.path = Path(tmp.name) / self.workspace / self.issue
        self.path.mkdir(parents=True)
        self.target = SimpleNamespace(task_archive_root=tmp.name, _json=lambda status, data: (status, data),
                                      _send=lambda data, *_: (200, data.decode()))
        self.record = dict(id=self.issue, workspace_id=self.workspace, project_id=self.project,
                           title="Synthetic", status="todo")
        self.env = patch.dict(os.environ, PI_WORKSPACE_PROJECT=self.project, PI_TASK_FINDER_FOLDER="")
        self.env.start()
        self.addCleanup(self.env.stop)

    def get(self, route=schedule.TASK, query="&listing=1", *, revoke=False):
        self.target.path = route + "?issue=" + self.issue + query
        reads = []
        def fetch(url):
            if url == "/api/me":
                return {"id": self.user}
            self.assertEqual(url, "/api/issues/" + self.issue)
            reads.append(url)
            if revoke and len(reads) > 1:
                return dict(self.record, project_id=None)
            return self.record
        return DashboardHandler._schedule_route(self.target, route, fetch,
            {"id": self.workspace, "slug": "lab"}, self.user, True, {})

    def test_live_update(self):
        status, page = self.get(query="")
        self.assertEqual(status, 200)
        self.assertIn("setInterval(refresh, 10000)", page)
        self.assertIn("目录为空", self.get()[1]["html"])
        result = self.path / "figure<1>.png"
        result.write_text("private data")
        status, data = self.get()
        self.assertEqual(status, 200)
        self.assertIn("figure&lt;1&gt;", data["html"])
        self.assertNotIn("private data", str(data))
        self.assertNotIn(str(self.path), str(data))
        result.rename(self.path / "renamed.png")
        self.assertIn("renamed.png", self.get()[1]["html"])
        self.assertNotIn("figure", self.get()[1]["html"])

    def test_private_and_links(self):
        for name in (".env", "key.pem", "secrets", "id_ed25519", "manifest.json", "credentials.json"):
            (self.path / name).write_text("private")
            self.assertEqual(self.get(schedule.DOWNLOAD, "&path=" + name)[0], 404)
        (self.path / "link").symlink_to(self.path / "key.pem")
        os.link(self.path / "key.pem", self.path / "alias")
        self.assertIn("目录为空", self.get()[1]["html"])
        self.assertEqual(self.get(query="&path=../outside")[0], 404)

    def test_scope(self):
        (self.path / "secret-result.png").write_text("")
        self.assertEqual(self.get(query="&project=" + str(uuid4()))[0], 404)
        self.assertEqual(self.get(revoke=True)[0], 403)
        for field in ({"project_id": None}, {"workspace_id": None}, {"archived_at": "2026"}):
            with patch.dict(self.record, field):
                self.assertEqual(self.get()[0], 404)
