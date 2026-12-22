"""Exercise the retained calendar entry without a service or a live database."""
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

    def open_calendar(self, roster):
        responses = [{"id": self.user}, {"id": self.ws, "slug": "demo"}, roster,
                     {"projects": [], "total": 0}, {"issues": [], "total": 0}]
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
