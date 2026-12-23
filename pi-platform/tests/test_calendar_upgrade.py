"""Rehearse upgrades only on newly created synthetic SQLite copies."""
import json
import sqlite3
import tempfile
import unittest
import uuid
from contextlib import closing
from datetime import date
from pathlib import Path
from urllib.error import HTTPError

import personal_calendar as cal


def connect(root):
    return closing(sqlite3.connect(cal._calendar_db(root)))


def snapshot(source, dest):
    path = cal._calendar_db(dest)
    path.parent.mkdir(parents=True)
    with connect(source) as src, connect(dest) as dst:
        src.backup(dst)
        assert dst.execute("PRAGMA integrity_check").fetchone() == ("ok",)


def dump(root):
    with connect(root) as db:
        return list(db.iterdump())


class UpgradeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.src, self.live, self.restore = [Path(tmp.name) / n for n in ("source", "copy", "restore")]
        self.ws, self.user, self.mid, self.hidden = [str(uuid.uuid4()) for _ in range(4)]
        self.day = date(2024, 2, 29)
        self.payload = dict(id=self.mid, title="Legacy", day=self.day.isoformat(),
                            start="09:00", end="10:00", location="A", url="https://example.invalid")

    def seed(self, details=None):
        cal._calendar_db(self.src).parent.mkdir(parents=True)
        with connect(self.src) as db, db:
            db.execute("""CREATE TABLE meetings (
                workspace TEXT NOT NULL, user TEXT NOT NULL, id TEXT NOT NULL, title TEXT NOT NULL,
                day TEXT NOT NULL, start TEXT NOT NULL, end TEXT NOT NULL, location TEXT NOT NULL,
                url TEXT NOT NULL, PRIMARY KEY(workspace,user,id)) WITHOUT ROWID""")
            for ws in (self.ws, str(uuid.uuid4())):
                db.execute("INSERT INTO meetings VALUES(?,?,?,?,?,?,?,?,?)",
                           (ws, self.user) + tuple(self.payload.values()))
            if details is not None:
                db.execute("ALTER TABLE meetings ADD COLUMN details TEXT NOT NULL DEFAULT '{}'")
                db.execute("UPDATE meetings SET details=?", (json.dumps(details),))
        self.original = dump(self.src)
        snapshot(self.src, self.live)

    def row(self, root=None):
        rows = cal.list_meetings(root or self.live, self.ws, self.user, self.day, self.day)
        self.assertEqual(len(rows), 1)
        return rows[0]

    @staticmethod
    def denied(path):
        raise HTTPError(path, 403, "denied", None, None)

    def test_baseline_upgrade_restore_and_replay(self):
        self.seed()
        before = self.row()
        self.assertEqual((before["revision"], before["minutes"]), (1, ""))
        self.assertEqual(dump(self.live), self.original)
        for root in (self.live, self.restore):
            if root == self.restore:
                snapshot(self.src, self.restore)
                self.assertEqual(dump(self.restore), self.original)
            cal.update_minutes(root, self.ws, self.user, self.row(root),
                               {"revision": 1, "minutes": "New"}, self.denied)
            self.assertEqual(self.row(root)["revision"], 2)
            with connect(root) as db:
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(), ("ok",))
                self.assertEqual(db.execute("SELECT details,revision FROM meetings WHERE workspace<>?",
                                            (self.ws,)).fetchone(), ("{}", 1))
                cal.ensure_detail_columns(db)
        self.assertEqual(dump(self.live), dump(self.restore))
        self.assertEqual(dump(self.src), self.original)

    def test_failed_first_write_rolls_back_schema_too(self):
        self.seed()
        with connect(self.live) as db, db:
            db.execute("CREATE TRIGGER stop BEFORE UPDATE ON meetings BEGIN SELECT RAISE(ABORT,'fixture'); END")
        original = dump(self.live)
        with self.assertRaises(sqlite3.IntegrityError):
            cal.update_minutes(self.live, self.ws, self.user, self.row(),
                               {"revision": 1, "minutes": "Rejected"}, self.denied)
        self.assertEqual(dump(self.live), original)
        self.assertEqual(dump(self.src), self.original)

    def test_hidden_links_survive_upgrade_conflict_and_legacy_form(self):
        self.seed({"task_ids": [self.hidden], "extension": {"flag": True}, "minutes": "Old"})
        old = self.row()
        view = cal.meeting_detail(old, self.user, {}, {}, self.denied, self.ws)
        self.assertNotIn(self.hidden, json.dumps(view))
        self.assertFalse(view["can_change_tasks"])
        cal.update_minutes(self.live, self.ws, self.user, old,
                           {"revision": 1, "minutes": "Current"}, self.denied)
        upgraded = dump(self.live)
        with self.assertRaises(cal.MeetingConflict):
            cal.update_minutes(self.live, self.ws, self.user, old,
                               {"revision": 1, "minutes": "Stale"}, self.denied)
        with self.assertRaises(cal.CalendarError):
            cal.register_meeting(self.live, self.ws, self.user, dict(self.payload, revision="1"))
        self.assertEqual(dump(self.live), upgraded)
        cal.register_meeting(self.live, self.ws, self.user,
                             dict(self.payload, revision="2", minutes="Current", location="B"))
        row = self.row()
        self.assertEqual(row["task_ids"], [self.hidden])
        self.assertEqual(row["extension"], {"flag": True})
        self.assertEqual(row["revision"], 3)
        self.assertEqual(dump(self.src), self.original)

    def test_legacy_form_cannot_remove_a_now_hidden_link(self):
        self.seed({"task_ids": [self.hidden]})
        with self.assertRaises(cal.CalendarError):
            cal.register_meeting(self.live, self.ws, self.user,
                                 dict(self.payload, revision="1", tasks=""), api_get=self.denied)
        self.assertEqual(dump(self.live), self.original)

    def test_extension_fields_cannot_override_identity_or_revision(self):
        self.seed({"user": "wrong", "revision": 78, "id": "wrong"})
        row = self.row()
        self.assertEqual((row["id"], row["user"], row["revision"]), (self.mid, self.user, 1))

    def test_visible_removal_allowed_and_conflicting_writer_preserved(self):
        self.seed({"task_ids": [self.hidden]})

        def concurrent(_):
            cal.update_minutes(self.live, self.ws, self.user, self.row(),
                               {"revision": 1, "minutes": "Concurrent"}, self.denied)
            return {"id": self.hidden, "workspace_id": self.ws}

        with self.assertRaises(cal.CalendarError):
            cal.register_meeting(self.live, self.ws, self.user,
                                 dict(self.payload, revision="1", tasks=""), api_get=concurrent)
        self.assertEqual(self.row()["task_ids"], [self.hidden])
        self.assertEqual(self.row()["minutes"], "Concurrent")
        cal.register_meeting(self.live, self.ws, self.user,
                             dict(self.payload, revision="2", tasks="", minutes="Concurrent"),
                             api_get=lambda _: {"id": self.hidden, "workspace_id": self.ws})
        self.assertEqual(self.row()["task_ids"], [])
        self.assertEqual(self.row()["revision"], 3)
        self.assertEqual(dump(self.src), self.original)

    def test_history_day_filters_scope_and_validates_dates(self):
        from io import BytesIO
        from unittest.mock import Mock, patch
        import serve_dashboard
        self.seed({"task_ids": [self.hidden], "minutes": "Not for list"})
        handler = object.__new__(serve_dashboard.DashboardHandler)
        handler.knowledge_dir = self.live
        handler.calendar_workspace_id = self.ws
        handler.auth_check_url = "https://example.invalid/api/me"
        handler._json = Mock()

        def request(query, user):
            handler.headers = {"X-Workspace-ID": self.ws, "X-Calendar-Member": user, "Cookie": "fixture"}
            handler.path = cal.API + query
            responses = [{"id": user}, {"id": self.ws},
                         [{"workspace_id": self.ws, "user_id": user, "role": "member"}],
                         {"projects": [], "total": 0}]
            with patch.object(serve_dashboard.INTERNAL_HTTP, "open",
                              side_effect=[BytesIO(json.dumps(r).encode()) for r in responses]):
                handler._calendar_route("GET", cal.API, True)
            return handler._json.call_args.args

        for query in ("?day=2023-02-29", "?day=", "?day=2024-02-29&day=2024-03-01"):
            self.assertEqual(request(query, self.user)[0], 400)
        self.assertEqual(request("?day=2024-02-28", self.user)[1]["meetings"], [])
        self.assertEqual(request("?day=2024-02-29", str(uuid.uuid4()))[1]["meetings"], [])
        status, result = request("?day=2024-02-29", self.user)
        self.assertEqual(status, 200)
        self.assertEqual([m["id"] for m in result["meetings"]], [self.mid])
        self.assertNotIn(self.hidden, json.dumps(result))
        self.assertNotIn("Not for list", json.dumps(result))
        self.assertEqual(dump(self.live), self.original)
