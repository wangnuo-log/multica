import hashlib
import json
import unittest
from unittest.mock import Mock
from urllib.error import HTTPError
from uuid import UUID

from archive_preflight import preflight


W, P, U, I, S, A, B, C, OTHER = (str(UUID(int=i)) for i in range(1, 10))
TASK = dict(workspace_id=W, project_id=P, issue_id=I)
CHAT = dict(workspace_id=W, creator_id=U, session_id=S)


def manifest(scope):
    def row(aid, name="same.pdf"):
        return dict(scope=dict(scope), attachment_id=aid, name=name)
    return dict(synthetic=True, scope=dict(scope), expected=[row(A), row(B)],
                indexed=[row(B), row(C)])


class ArchivePreflightTests(unittest.TestCase):
    def setUp(self):
        self.me = {"id": U}
        self.project = dict(id=P, workspace_id=W)
        self.issue = dict(id=I, project_id=P, workspace_id=W, title="same")
        self.session = dict(id=S, workspace_id=W, creator_id=U, title="same")
        self.paths = {"/api/me": self.me, "/api/projects/" + P: self.project,
                      "/api/issues/" + I: self.issue, "/api/chat/sessions/" + S: self.session}

    def get(self, path):
        if path not in self.paths:
            raise AssertionError("unexpected endpoint")
        if self.paths[path] is None:
            raise HTTPError(path, 404, "hidden", {}, None)
        return self.paths[path]

    def check(self, data, chat=False, during=None, digest=None):
        raw = data if isinstance(data, bytes) else json.dumps(data).encode()
        def load():
            if during:
                during()
            return raw
        kwargs = dict(session=S) if chat else dict(project=P, issue=I)
        return preflight(self.get, load, digest or hashlib.sha256(raw).hexdigest(),
                         workspace=W, viewer=U, **kwargs)

    def test_same_name_never_repairs_missing_id(self):
        for chat, scope in [(False, TASK), (True, CHAT)]:
            data = manifest(scope)
            before = json.dumps(data)
            self.assertEqual(self.check(data, chat), dict(expected=2, indexed=2,
                                                          missing=1, unexpected=1, name_mismatch=0))
            self.assertEqual(json.dumps(data), before)

    def test_missing_all_and_renamed(self):
        data = manifest(TASK)
        data["indexed"][0]["name"] = "renamed.pdf"
        self.assertEqual(self.check(data)["name_mismatch"], 1)
        data["indexed"] = []
        self.assertEqual(self.check(data)["missing"], 2)

    def test_reject_mixed_and_foreign_rows(self):
        for patch in (dict(project_id=OTHER), dict(workspace_id=OTHER),
                      dict(issue_id=OTHER), dict(session_id=S), dict(creator_id=U)):
            for field in ("expected", "indexed"):
                data = manifest(TASK)
                data[field][1]["scope"].update(patch)
                with self.assertRaisesRegex(ValueError, "^invalid archive snapshot$"):
                    self.check(data)
        with self.assertRaises(ValueError):
            self.check(manifest(CHAT))
        with self.assertRaises(ValueError):
            self.check(manifest(TASK), True)

    def test_ambiguous_request_not_read(self):
        get, load = Mock(), Mock()
        for args in ({}, dict(project=P), dict(project=P, issue=I, session=S),
                     dict(issue="../bad", project=P)):
            with self.assertRaises(ValueError):
                preflight(get, load, "", workspace=W, viewer=U, **args)
        get.assert_not_called()
        load.assert_not_called()

    def test_bad_names_are_not_gaps(self):
        for name in ("", "../private", "x/y", "/tmp/x", "C:\\x", ".hidden", "a\0b",
                     "%2e%2e", "a／b", "x\u202eb", "a" * 256):
            data = manifest(TASK)
            data["indexed"][0]["name"] = name
            with self.assertRaisesRegex(ValueError, "^invalid archive snapshot$"):
                self.check(data)

    def test_duplicate_or_untrusted(self):
        data = manifest(TASK)
        data["indexed"].append(data["indexed"][0])
        with self.assertRaises(ValueError):
            self.check(data)
        with self.assertRaises(ValueError):
            self.check(manifest(TASK), digest="0" * 64)
        with self.assertRaises(ValueError):
            self.check(dict(manifest(TASK), synthetic=False))
        with self.assertRaises(ValueError):
            self.check(b'{"synthetic":false,' + json.dumps(manifest(TASK)).encode()[1:])

    def test_hidden_archived_and_wrong_task_denied_before_load(self):
        read = Mock()
        for patch in (dict(id=OTHER), dict(project_id=OTHER), dict(workspace_id=OTHER),
                      dict(archived_at="past")):
            self.paths["/api/issues/" + I] = dict(self.issue, **patch)
            with self.assertRaises(PermissionError):
                self.check(manifest(TASK), during=read)
        self.paths["/api/issues/" + I] = None
        with self.assertRaises(PermissionError):
            self.check(manifest(TASK), during=read)
        read.assert_not_called()

    def test_private_session_needs_creator_and_live_access(self):
        read = Mock()
        for patch in (dict(id=OTHER), dict(workspace_id=OTHER), dict(creator_id=OTHER),
                      dict(channel_source={"channel": "test"}), None):
            self.paths["/api/chat/sessions/" + S] = dict(self.session, **patch) if patch else None
            with self.assertRaises(PermissionError):
                self.check(manifest(CHAT), True, read)
        read.assert_not_called()

    def test_revoke_before_return_even_on_invalid_manifest(self):
        for path, chat in (("/api/issues/" + I, False), ("/api/projects/" + P, False),
                           ("/api/chat/sessions/" + S, True), ("/api/me", True)):
            for data in (manifest(CHAT if chat else TASK), b"bad"):
                old = self.paths[path]
                with self.assertRaises(PermissionError):
                    self.check(data, chat, lambda: self.paths.update({path: None}))
                self.paths[path] = old
