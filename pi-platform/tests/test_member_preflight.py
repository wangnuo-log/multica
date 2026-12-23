from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import UUID

import member_directory as directory
import member_training as training
from member_preflight import preflight

W, P, U, V, OTHER, OUTSIDE = (str(UUID(int=i)) for i in range(1, 7))


class MemberPreflightTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.roster = [dict(workspace_id=W, user_id=u, role="member", name="Same")
                       for u in (U, V, OUTSIDE)]
        self.people = [dict(project_id=P, user_id=u) for u in (U, V)]
        self.info = dict(workspace_id=W, id=P)

    def get(self, path):
        return {
            "/api/me": {"id": U},
            "/api/workspaces/" + W + "/members": self.roster,
            "/api/projects/" + P: self.info,
            "/api/projects/" + P + "/members": {"members": self.people, "total": len(self.people)},
        }[path]

    def check(self, project=None):
        return preflight(self.root, self.get, W, U, project)

    def snapshot(self):
        return [(p, p.stat().st_mtime_ns, p.read_bytes())
                for p in sorted(self.root.rglob("*")) if p.is_file()]

    def test_empty_no_creation(self):
        self.assertEqual(self.check(), dict(profile_present=False, plan_revision=None, feedback_count=0))
        self.assertEqual(self.check(P), dict(members=2, tagged_members=0))
        self.assertFalse(list(self.root.iterdir()))

    def test_names_are_not_bindings(self):
        for w, user in [(W, V), (OTHER, U), (W, OUTSIDE)]:
            directory.save(self.root, w, user, tags=["private"])
            directory.save(self.root, w, user, profile={"shared": True, "goals": "private"})
            training.add_feedback(self.root, w, user, "one", "private")
        training.save_plan(self.root, W, U, 0, {"goal": "private"})
        before = self.snapshot()
        self.assertEqual(self.check(), dict(profile_present=False, plan_revision=1, feedback_count=0))
        with patch.object(training, "_database", side_effect=AssertionError):
            self.assertEqual(self.check(P), dict(members=2, tagged_members=1))
        self.assertEqual(self.snapshot(), before)

    def test_mismatched_identity_and_missing_project_member(self):
        self.roster[0]["role"] = "owner"
        with self.assertRaises(PermissionError):
            preflight(self.root, self.get, W, V)
        self.people.pop(0)
        with self.assertRaises(PermissionError):
            self.check(P)

    def test_wrong_scope(self):
        self.info["workspace_id"] = OTHER
        with self.assertRaises(PermissionError):
            self.check(P)
        self.info["workspace_id"] = W
        self.people[0]["project_id"] = OTHER
        with self.assertRaises(PermissionError):
            self.check(P)

    def test_access_change_during_read(self):
        for mutate in (lambda: self.roster[0].update(role="admin"),
                       lambda: self.people.pop(), lambda: self.roster.clear()):
            with patch("member_preflight._project", side_effect=lambda *_: mutate()):
                with self.assertRaises(PermissionError):
                    self.check(P)

    def test_ambiguous_or_incomplete(self):
        self.people.append(self.people[0])
        with self.assertRaises(PermissionError):
            self.check(P)
        self.people.pop()
        self.roster.append(self.roster[0])
        with self.assertRaises(PermissionError):
            self.check(P)

    def test_reject_uncheckpointed_copy(self):
        directory.save(self.root, W, U, tags=["test"])
        Path(str(directory._db_path(self.root)) + "-wal").touch()
        with self.assertRaises(ValueError):
            self.check(P)
