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
            self.assertEqual(set(meeting), {"id", "title", "day", "start", "end"})

    def test_list_does_not_change_write_or_token_guards(self):
        with patch.object(serve_dashboard.INTERNAL_HTTP, "open") as api:
            self.handler._calendar_route("POST", personal_calendar.API, True)
            self.assertEqual(self.handler._json.call_args.args[0], 403)
            for prefix in ("mat_", "mcn_"):
                self.handler.headers["Authorization"] = "Bearer " + prefix + "fixture"
                self.handler._calendar_route("GET", personal_calendar.API, True)
                self.assertEqual(self.handler._json.call_args.args[0], 403)
            api.assert_not_called()
