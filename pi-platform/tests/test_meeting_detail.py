"""Isolated detail and notes tests against a temporary calendar."""
import io
import json
import sqlite3
import tempfile
import unittest
import uuid
from contextlib import closing
from email.message import Message
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.parse import urlsplit

import personal_calendar as calendar
import serve_dashboard


def uid():
    return str(uuid.uuid4())


class MeetingDetailTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.ws, self.owner, self.viewer, self.outsider = [uid() for _ in range(4)]
        self.a, self.b, self.project = uid(), uid(), uid()
        self.access = {self.a, self.b}
        self.projects = []
        self.day = calendar.today()
        self.meeting = dict(id=uid(), day=self.day.isoformat(), title="Lab", start="08:00",
                            location="A", minutes="Original", agenda="Agenda", kind="team",
                            participants=[self.viewer], tasks=self.a + " " + self.b)
        self.create()

    def create(self, **changes):
        calendar.register_meeting(self.root, self.ws, self.owner, dict(self.meeting, **changes),
                                  {self.viewer: "Student"}, {self.project: {}}, self.api)

    def api(self, path):
        task = path.split("/")[-1]
        if task not in self.access:
            raise HTTPError(path, 403, "private", None, None)
        return {"id": task, "workspace_id": self.ws, "title": "Task-" + task, "description": "private"}

    def request(self, user, payload=None, member=None, workspace=None, guard=True, disconnect=False):
        handler = object.__new__(serve_dashboard.DashboardHandler)
        handler.knowledge_dir = self.root
        handler.auth_check_url = "https://example.invalid/api/me"
        handler.calendar_workspace_id = self.ws
        handler.path = calendar.DETAIL_API + "?day=%s&id=%s" % (self.day, self.meeting["id"])
        handler._json = Mock(side_effect=BrokenPipeError if disconnect else None)
        headers = handler.headers = Message()
        headers["Content-Type"] = "application/json"
        headers["Cookie"] = "session=fixture"
        headers["X-Workspace-ID"] = workspace or self.ws
        headers["X-Calendar-Member"] = member or user
        if guard:
            headers["X-Requested-With"] = "pi-calendar"
        body = json.dumps(payload).encode()
        headers["Content-Length"] = str(len(body))
        handler.rfile = io.BytesIO(body)
        roster = [dict(workspace_id=self.ws, role="member", user_id=i, name="Member")
                  for i in (self.owner, self.viewer, self.outsider)]

        def respond(req, **kwargs):
            path = urlsplit(req.full_url).path
            self.assertEqual(req.get_header("X-workspace-id"), self.ws)
            self.assertEqual(req.get_header("Cookie"), "session=fixture")
            routes = {"/api/me": {"id": user}, "/api/workspaces/" + self.ws: {"id": self.ws},
                      "/api/workspaces/" + self.ws + "/members": roster,
                      "/api/projects": {"projects": self.projects, "total": len(self.projects)}}
            return io.BytesIO(json.dumps(routes[path] if path in routes else self.api(path)).encode())

        with patch.object(serve_dashboard.INTERNAL_HTTP, "open", side_effect=respond):
            handler._calendar_route("GET" if payload is None else "POST", calendar.DETAIL_API, True)
        handler._json.assert_called_once()
        return handler._json.call_args.args

    def test_member_scope_and_owner_only_write(self):
        self.assertEqual(self.request(self.outsider)[0], 404)
        self.assertEqual(self.request(self.viewer, member=self.owner)[0], 403)
        self.assertEqual(self.request(self.owner, workspace=uid())[0], 403)
        self.assertEqual(self.request(self.viewer, dict(minutes="x", revision=1))[0], 403)
        self.assertEqual(self.request(self.owner, dict(minutes="x", revision=1), guard=False)[0], 403)
        code, data = self.request(self.viewer)
        self.assertEqual(code, 200)
        self.assertNotIn("revision", data)
        self.assertEqual(data["minutes"], "Original")

    def test_revoked_task_is_hidden_and_cannot_be_overwritten(self):
        self.access.remove(self.b)
        code, data = self.request(self.owner)
        self.assertEqual(code, 200)
        self.assertFalse(data["can_change_tasks"])
        self.assertNotIn(self.b, json.dumps(data))
        self.assertNotIn("private", json.dumps(data))
        self.assertEqual(self.request(self.owner, dict(minutes="Lost", revision=1, tasks=self.a))[0], 400)
        self.assertEqual(self.request(self.owner, dict(minutes="Saved", revision=1))[0], 200)
        self.access.add(self.b)
        data = self.request(self.owner)[1]
        self.assertEqual([t["id"] for t in data["tasks"]], [self.a, self.b])
        self.assertEqual(data["minutes"], "Saved")

    def test_changed_links_checked_and_notes_versioned(self):
        payload = dict(minutes="New", revision=1, tasks=uid())
        self.assertEqual(self.request(self.owner, payload)[0], 400)
        payload["tasks"] = "https://example.invalid/team/issues/" + self.a + "\n" + self.a
        self.assertEqual(self.request(self.owner, payload), (200, {"revision": 2}))
        self.assertEqual(self.request(self.owner, dict(minutes="Stale", revision=1))[0], 409)
        data = self.request(self.owner)[1]
        self.assertEqual([t["id"] for t in data["tasks"]], [self.a])
        self.assertEqual((data["agenda"], data["location"], data["minutes"]), ("Agenda", "A", "New"))

    def test_project_access_rechecked_even_for_owner(self):
        self.meeting["id"] = uid()
        self.create(kind="project", project_id=self.project)
        self.projects = [{"id": self.project, "title": "Study", "workspace_id": self.ws}]
        self.assertEqual(self.request(self.viewer)[1]["project"], "Study")
        self.projects = []
        self.assertEqual(self.request(self.owner, dict(minutes="x", revision=1))[0], 404)

    def test_wrong_workspace_task_not_exposed(self):
        with patch.object(self, "api", side_effect=lambda path: {
                "workspace_id": uid(), "id": path.split("/")[-1], "title": "foreign"}):
            self.assertEqual(self.request(self.owner)[1]["tasks"], [])
            self.assertEqual(self.request(self.owner, dict(minutes="x", revision=1, tasks=""))[0], 400)

    def test_transaction_detects_concurrent_change(self):
        row = calendar.list_meetings(self.root, self.ws, self.owner, self.day, self.day)[0]
        with closing(sqlite3.connect(calendar._calendar_db(self.root))) as db, db:
            db.execute("UPDATE meetings SET revision = revision + 1")
        with self.assertRaises(calendar.MeetingConflict):
            calendar.update_minutes(self.root, self.ws, self.owner, row, dict(minutes="x", revision=1), self.api)
        self.assertEqual(self.request(self.owner)[1]["minutes"], "Original")

    def test_invalid_updates_leave_original(self):
        for payload in [dict(minutes="x" * 2401, revision=1), dict(revision=1),
                        dict(minutes="x", revision=1, title="bad"), dict(minutes="x", revision=True)]:
            self.assertIn(self.request(self.owner, payload)[0], (400, 409))
        self.assertEqual(self.request(self.owner)[1]["minutes"], "Original")

    def test_disconnect_after_commit_does_not_emit_a_second_response(self):
        status, result = self.request(self.owner, dict(minutes="Saved", revision=1), disconnect=True)
        self.assertEqual((status, result["revision"]), (200, 2))
        self.assertEqual(self.request(self.owner)[1]["minutes"], "Saved")
