"""Exercise the retained calendar entry without a service or a live database."""
from datetime import timedelta
import io
import json
import tempfile
import unittest
import uuid
from unittest.mock import Mock, patch

import personal_calendar
import serve_dashboard


class CalendarAccessTests(unittest.TestCase):
    def setUp(self):
        self.ws = str(uuid.uuid4())
        self.user = str(uuid.uuid4())
        self.handler = object.__new__(serve_dashboard.DashboardHandler)
        self.handler.path = personal_calendar.PAGE
        self.handler.calendar_workspace_id = self.ws
        self.handler.auth_check_url = "https://example.invalid/api/me"
        self.handler.headers = {"Cookie": "session=fixture"}
        self.handler._json = Mock()
        self.handler._send = Mock()
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.handler.knowledge_dir = root.name

    def open_calendar(self, roster, projects=()):
        responses = [{"id": self.user}, {"id": self.ws, "slug": "demo"}, roster,
                     {"projects": projects, "total": len(projects)}, {"issues": [], "total": 0}]
        with patch.object(serve_dashboard.INTERNAL_HTTP, "open",
                          side_effect=[io.BytesIO(json.dumps(r).encode()) for r in responses]) as api:
            self.handler._calendar_route("GET", self.handler.path, True)
            for call in api.call_args_list:
                request = call.args[0]
                self.assertEqual(request.get_header("X-workspace-id"), self.ws)
                self.assertEqual(request.get_header("Cookie"), "session=fixture")
            return api.call_count

    def test_member_can_reach_meeting_form(self):
        self.assertEqual(self.open_calendar([
            {"workspace_id": self.ws, "user_id": self.user, "role": "member"}]), 5)
        self.assertIn(b"data-open-meeting", self.handler._send.call_args.args[0])

    def test_other_workspace_cannot_read_projects_or_calendar(self):
        self.assertEqual(self.open_calendar([
            {"workspace_id": str(uuid.uuid4()), "user_id": self.user, "role": "member"}]), 3)
        self.assertEqual(self.handler._json.call_args.args[0], 403)
        self.handler._send.assert_not_called()

    def test_closed_workflow_is_not_a_todo(self):
        issue = {"workspace_id": self.ws, "assignee_type": "member", "assignee_id": self.user,
                 "status_category": "closed", "status": "custom", "id": str(uuid.uuid4()),
                 "title": "Closed"}
        api = Mock(return_value={"issues": [issue], "total": 1})
        self.assertEqual(personal_calendar.load_todos(api, self.ws, self.user), [])

    def test_meeting_list_is_bound_to_session_and_workspace(self):
        self.handler.path = personal_calendar.API
        roster = [{"workspace_id": self.ws, "user_id": self.user, "role": "member"}]
        for workspace, user in [(self.ws, "other"), ("other", self.user)]:
            self.handler.headers.update({"X-Workspace-ID": workspace, "X-Calendar-Member": user})
            self.assertEqual(self.open_calendar(roster), 3)
            self.assertEqual(self.handler._json.call_args.args[0], 403)

    def test_meeting_list_scopes_dates_participants_projects_and_fields(self):
        self.handler.path = personal_calendar.API
        self.handler.headers.update({"X-Workspace-ID": self.ws, "X-Calendar-Member": self.user})
        other, project, hidden = [str(uuid.uuid4()) for _ in range(3)]
        roster = [{"workspace_id": self.ws, "user_id": self.user, "role": "member"}]

        def add(title, owner, offset=0, **fields):
            payload = dict(id=str(uuid.uuid4()), title=title, start="09:30",
                           day=(personal_calendar.today() + timedelta(days=offset)).isoformat(),
                           minutes="private", **fields)
            personal_calendar.register_meeting(self.handler.knowledge_dir, self.ws, owner,
                                               payload, {self.user: "Viewer", other: "Other"},
                                               {project: {}, hidden: {}})

        add("mine", self.user)
        add("private", other)
        add("past", self.user, -1)
        add("later", self.user, 7)
        add("invited", other, 6, kind="team", participants=[self.user])
        add("visible", other, kind="project", project_id=project)
        add("restricted", other, kind="project", project_id=hidden)
        self.assertEqual(self.open_calendar(roster, [{"workspace_id": self.ws, "id": project}]), 4)
        code, data = self.handler._json.call_args.args
        self.assertEqual(code, 200)
        self.assertEqual({m["title"] for m in data["meetings"]}, {"mine", "visible", "invited"})
        for meeting in data["meetings"]:
            keys = {"id", "title", "day", "start", "end"}
            if meeting["title"] == "mine":
                keys.add("edit")
                self.assertEqual(set(meeting["edit"]), {"revision", "kind", "location", "project_id"})
            self.assertEqual(set(meeting), keys)

    def test_list_does_not_change_write_or_token_guards(self):
        with patch.object(serve_dashboard.INTERNAL_HTTP, "open") as api:
            self.handler._calendar_route("POST", personal_calendar.API, True)
            self.assertEqual(self.handler._json.call_args.args[0], 403)
            for prefix in ("mat_", "mcn_"):
                self.handler.headers["Authorization"] = "Bearer " + prefix + "fixture"
                self.handler._calendar_route("GET", personal_calendar.API, True)
                self.assertEqual(self.handler._json.call_args.args[0], 403)
            api.assert_not_called()

    def test_schedule_edit_preserves_private_details_and_rejects_stale_changes(self):
        root = self.handler.knowledge_dir
        other = str(uuid.uuid4())
        task = str(uuid.uuid4())
        day = personal_calendar.today()
        payload = dict(id=str(uuid.uuid4()), day=day.isoformat(), title="Original",
                       start="09:00", kind="team", participants=[other],
                       minutes="Notes", agenda="Agenda", tasks=task, url="https://example.invalid/")
        personal_calendar.register_meeting(root, self.ws, self.user, payload, {other: "Member"},
                                           api_get=lambda _: {"id": task, "workspace_id": self.ws})
        change = dict(id=payload["id"], day=payload["day"], start="10:00", end="11:00",
                      location="Room", title="Updated", kind="team", revision="1")

        def edit(user, **patch):
            return personal_calendar.register_meeting(root, self.ws, user, {**change, **patch},
                                                       schedule_only=True)

        with self.assertRaises(PermissionError):
            edit(other)
        with self.assertRaises(PermissionError):
            edit(self.user, kind="personal")
        edit(self.user)
        edit(self.user)
        with self.assertRaises(personal_calendar.CalendarError):
            edit(self.user, title="Stale")
        rows = personal_calendar.list_meetings(root, self.ws, other, day, day)
        self.assertEqual(len(rows), 1)
        record = rows[0]
        for name in ("minutes", "agenda", "participants", "url"):
            self.assertEqual(record[name], payload[name])
        self.assertEqual(record["task_ids"], [task])
        self.assertEqual(record["revision"], 2)
        self.assertEqual(record["title"], "Updated")
        self.assertEqual(record["location"], "Room")

    def test_workbench_create_is_scoped_and_idempotent(self):
        from email.message import Message
        body = json.dumps(dict(id=str(uuid.uuid4()), title="Review", start="09:00",
                               day=personal_calendar.today().isoformat())).encode()
        headers = self.handler.headers = Message()
        headers["Content-Type"] = "application/json"
        headers["Content-Length"] = str(len(body))
        headers["Cookie"] = "session=fixture"
        headers["X-Requested-With"] = "pi-calendar"
        headers["X-Workspace-ID"] = self.ws
        roster = [{"user_id": self.user, "workspace_id": self.ws, "role": "member"}]

        def post():
            self.handler.rfile = io.BytesIO(body)
            responses = [{"id": self.user}, {"id": self.ws}, roster]
            with patch.object(serve_dashboard.INTERNAL_HTTP, "open",
                              side_effect=[io.BytesIO(json.dumps(r).encode()) for r in responses]):
                self.handler._calendar_route("POST", personal_calendar.SCHEDULE_API, True)
            return self.handler._json.call_args.args[0]

        self.assertEqual(post(), 403)
        headers["X-Calendar-Member"] = self.user
        self.assertEqual(post(), 200)
        self.assertEqual(post(), 200)
        day = personal_calendar.today()
        self.assertEqual(len(personal_calendar.list_meetings(
            self.handler.knowledge_dir, self.ws, self.user, day, day)), 1)

    def test_project_edit_requires_current_project_access(self):
        root = self.handler.knowledge_dir
        project = str(uuid.uuid4())
        payload = dict(id=str(uuid.uuid4()), day=personal_calendar.today().isoformat(),
                       title="Research", start="13:00", project_id=project, kind="project")
        personal_calendar.register_meeting(root, self.ws, self.user, payload, projects={project: {}},
                                           schedule_only=True)
        with self.assertRaises(PermissionError):
            personal_calendar.register_meeting(root, self.ws, self.user,
                                               dict(payload, revision="1", title="Changed"),
                                               projects={}, schedule_only=True)
