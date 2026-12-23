"""Exercise the directory handler against disposable synthetic fixtures."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

import project_schedule as schedule
import task_access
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
                           title="Synthetic", identifier="SYN-1", status="todo")
        self.role = "owner"
        self.member = True
        self.visibility = "private"
        self.archived = False
        self.env = patch.dict(os.environ, PI_WORKSPACE_PROJECT=self.project, PI_TASK_FINDER_FOLDER="")
        self.env.start()
        self.addCleanup(self.env.stop)

    def get(self, route=schedule.TASK, query="&listing=1", *, revoke=False):
        self.target.path = route + "?issue=" + self.issue + query
        reads = []
        def fetch(url):
            if url == "/api/me":
                return {"id": self.user}
            if url == "/api/workspaces/" + self.workspace + "/members":
                return [dict(workspace_id=self.workspace, user_id=self.user, role=self.role)]
            if url == "/api/projects/" + self.project:
                return dict(id=self.project, workspace_id=self.workspace, archived_at=self.archived,
                            visibility=self.visibility)
            if url == "/api/projects/" + self.project + "/members":
                return {"members": [dict(project_id=self.project, user_id=self.user)] if self.member else []}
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

    def test_bound_projects_do_not_share_roots(self):
        import json
        (self.path / "legacy.png").touch()
        first = self.project
        other = str(uuid4())
        root = self.path.parent.parent / "mounts"
        second = root / other / self.workspace / self.issue
        second.mkdir(parents=True)
        (second / "elsewhere.png").touch()
        with patch.object(task_access, "PROJECTS", root), patch.dict(
                os.environ, PI_TASK_ARCHIVE_PROJECTS=json.dumps([other])):
            self.assertIn("legacy.png", self.get()[1]["html"])
            self.project = other
            self.record["project_id"] = other
            with patch.dict(os.environ, PI_TASK_FINDER_FOLDER="existing"):
                data = self.get()[1]["html"]
                self.assertIn("elsewhere.png", data)
                self.assertNotIn("legacy.png", data)
            self.assertEqual(self.get(query="&project=" + first)[0], 404)
            for bad in ["", "[]", json.dumps([first, other]), json.dumps([other, other]),
                        json.dumps([other, "../tmp"])]:
                with patch.dict(os.environ, PI_TASK_ARCHIVE_PROJECTS=bad):
                    self.assertEqual(self.get()[0], 404)

    def test_project_membership_and_assignee(self):
        self.member = False
        self.assertEqual(self.get()[0], 404)
        self.visibility = "workspace"
        self.assertEqual(self.get()[0], 200)
        for role in ("member", "admin"):
            self.role = role
            self.member = True
            for t, uid in [("agent", self.user), ("member", str(uuid4()))]:
                self.record.update(assignee_type=t, assignee_id=uid)
                self.assertEqual(self.get()[0], 404)
            self.record.update(assignee_type="member", assignee_id=self.user)
            self.assertEqual(self.get()[0], 200)
            self.member = False
            self.assertEqual(self.get()[0], 404)
        self.member = True
        self.archived = True
        self.assertEqual(self.get()[0], 404)

    def test_recheck(self):
        (self.path / "document.txt").write_text("synthetic")
        for route, path in [(schedule.DOWNLOAD, "&path=document.txt"),
                            (schedule.PREVIEW, "&path=document.txt"), (schedule.TASK, "&listing=1")]:
            with patch.object(task_access, "authorized", side_effect=[True, False]):
                self.assertEqual(self.get(route, path)[0], 403)
