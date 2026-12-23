"""Synthetic workspace filesystem and permission boundaries."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import urlencode
from uuid import uuid4

import workspace_browser as browser


class BrowseTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.w, self.u, self.p, self.i, self.other = (str(uuid4()) for _ in range(5))
        self.root = Path(tmp.name) / self.w / self.i
        self.root.mkdir(parents=True)
        self.handler = SimpleNamespace(task_archive_root=tmp.name, _json=lambda status, obj: (status, obj))
        self.user = self.u
        self.role = "member"
        self.member = True
        self.issue = dict(id=self.i, title="Synthetic", project_id=self.p, workspace_id=self.w,
                          assignee_type="member", assignee_id=self.u)
        self.revoking = False
        self.project_reads = 0
        env = patch.dict(os.environ, PI_WORKSPACE_PROJECT=self.p, PI_TASK_FINDER_FOLDER="", PI_TASK_ARCHIVE_PROJECTS="[]")
        env.start()
        self.addCleanup(env.stop)

    def get(self, url):
        project = dict(id=self.p, title="Lab", visibility="private", workspace_id=self.w)
        if url == "/api/me":
            return {"id": self.user}
        if url == "/api/workspaces/" + self.w + "/members":
            return [dict(user_id=self.u, workspace_id=self.w, role=self.role)]
        if url.startswith("/api/projects?"):
            return dict(projects=[project], total=1)
        if url.startswith("/api/issues?"):
            return dict(issues=[self.issue, dict(self.issue, id=self.other, workspace_id=self.other)], total=2)
        if url == "/api/projects/" + self.p:
            return project
        if url == "/api/projects/" + self.p + "/members":
            self.project_reads += 1
            ok = self.member and not (self.revoking and self.project_reads > 1)
            return {"members": [dict(project_id=self.p, user_id=self.u)] if ok else []}
        self.assertEqual(url, "/api/issues/" + self.i)
        return self.issue

    def browse(self, catalog=False, extra="", **values):
        params = dict(user=self.u, workspace=self.w)
        if not catalog:
            params.update(project=self.p, issue=self.i)
        params.update(values)
        self.handler.path = "/docs/projects/browse?" + urlencode(params) + extra
        return browser.handle(self.handler, self.get, self.w, self.u)

    def test_access(self):
        self.assertEqual(self.browse(True), (200, {"projects": [
            {"id": self.p, "title": "Lab", "tasks": [{"id": self.i, "title": "Synthetic"}]}]}))
        self.issue["assignee_id"] = self.other
        self.assertEqual(self.browse(True), (200, {"projects": []}))
        self.assertEqual(self.browse()[0], 403)
        self.role = "owner"
        self.assertEqual(self.browse(), (200, {"entries": []}))
        self.member = False
        self.assertEqual(self.browse()[0], 403)

    def test_listing_and_text(self):
        (self.root / "folder").mkdir()
        source = self.root / "folder" / "study.md"
        source.write_text("<script>plain</script>")
        for name in (".env", "api-key.txt", "private", "manifest.json"):
            (self.root / name).touch()
        (self.root / "sym.md").symlink_to(source)
        self.assertEqual(self.browse(), (200, {"entries": [dict(name="folder", dir=True, preview=False)]}))
        self.assertEqual(self.browse(path="folder")[1]["entries"], [dict(name="study.md", dir=False, preview=True)])
        self.assertEqual(self.browse(path="folder/study.md", preview=1), (200, {"text": "<script>plain</script>"}))
        source.write_bytes(b"a" * (browser.LIMIT + 1))
        self.assertEqual(self.browse(path="folder/study.md", preview=1)[0], 413)
        source.write_bytes(b"\x00")
        self.assertEqual(self.browse(path="folder/study.md", preview=1)[0], 415)

    def test_revoke(self):
        (self.root / "note.txt").write_text("before")
        self.revoking = True
        for values in (dict(catalog=True), {}, dict(path="note.txt", preview=1)):
            self.project_reads = 0
            status, result = self.browse(**values)
            self.assertEqual(status, 403)
            self.assertEqual(set(result), {"error"})
        self.revoking = False
        self.user = self.other
        self.assertEqual(self.browse(path="note.txt", preview=1)[0], 403)

    def test_invalid_requests(self):
        (self.root / "sym.md").symlink_to(self.root / "file.md")
        for value in ("../note.md", "a//b.md", "/etc/hosts", "a\\b.md", ".env", "secret.txt", "sym.md"):
            self.assertIn(self.browse(path=value, preview=1)[0], (400, 404))
        self.assertEqual(self.browse(extra="&user=x")[0], 400)
        self.assertEqual(self.browse(unknown="x")[0], 400)
        self.assertEqual(self.browse(user=self.other)[0], 403)
        self.assertEqual(self.browse(workspace=self.other)[0], 403)
        self.assertEqual(self.browse(project=self.other)[0], 403)
        self.assertEqual(self.browse(path="missing")[0], 404)
