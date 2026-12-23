import json
import tempfile
import unittest
from pathlib import Path
from uuid import UUID

from knowledge_preflight import review_snapshot

W, P, U, OTHER = [str(UUID(int=i)) for i in range(1, 5)]
A, B, C, D, E = ("a-00000001", "p-00000002", "p-00000003", "p-00000004", "e-00000005")


class KnowledgePreflightTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.bound = {key: (W, P) for key in (A, B, C, E)}
        self.bound[D] = (OTHER, P)
        self.project = dict(id=P, workspace_id=W, visibility="private")
        self.member = dict(workspace_id=W, user_id=U, role="admin")
        self.group = [dict(project_id=P, user_id=U)]
        self.api = {
            "/api/me": dict(id=U),
            f"/api/workspaces/{W}/members": [self.member],
            f"/api/projects/{P}": self.project,
            f"/api/projects/{P}/members": dict(members=self.group),
        }
        self.docs = [
            dict(id=B, title="One", notes="[[One]][[Two]][[SECRET]][[term]]"),
            dict(id=C, title="Two"), dict(id=D, title="SECRET", notes="[[One]]")]
        self.write("papers", self.docs, citations=[
            dict(zip(("from", "to"), pair)) for pair in
            [(B, C), (B, C), (C, C), (B, D), (D, B), (B, "absent")]])
        self.write("entries", [dict(id=E, title="term", content="[[One]][[ ONE ]]")])
        self.write("achievements", [dict(id=A), dict(id="a-00000007", project=P)])

    def write(self, name, items, **kwargs):
        (self.root / (name + ".json")).write_text(json.dumps(dict(items=items, **kwargs)))

    def review(self, get=None):
        return review_snapshot(self.root, W, P, U, self.bound, get or self.api.__getitem__)

    def test_only_visible_edges_and_no_writes(self):
        def snapshot():
            return {p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in self.root.iterdir()}
        before = snapshot()
        self.assertEqual(self.review(), dict(
            achievements=1, papers=2, entries=1, citations=1, wiki_links=3,
            doi_pairs=0, title_year_pairs=0, attachments=dict(matched=0, changed=0, unsafe=0, missing=0)))
        self.assertEqual(before, snapshot())

    def test_other_project_not_counted(self):
        self.bound[D] = (W, OTHER)
        for doc in self.docs:
            doc.update(doi="10.1234/test", year=2020, title="same")
        self.write("papers", self.docs)
        self.assertEqual(self.review()["doi_pairs"], 1)
        self.docs[1].pop("doi")
        self.write("papers", self.docs)
        self.assertEqual(self.review()["title_year_pairs"], 1)

    def test_ambiguous_title(self):
        self.docs[1]["title"] = " On E"
        self.write("papers", self.docs)
        self.assertEqual(self.review()["wiki_links"], 1)

    def test_attachment_metadata(self):
        folder = self.root / "files" / A
        folder.mkdir(parents=True)
        (folder / "ok").write_bytes(b"x")
        (folder / "changed").write_bytes(b"xx")
        (folder / "link").symlink_to("ok")
        files = [dict(name=n, size=1) for n in ("ok", "changed", "lost", "link", "../ok")]
        self.write("achievements", [dict(id=A, files=files)])
        self.assertEqual(self.review()["attachments"], dict(matched=1, changed=1, missing=1, unsafe=2))
        folder.rename(folder.parent / "other")
        folder.symlink_to("other")
        self.assertEqual(self.review()["attachments"]["unsafe"], 5)

    def test_duplicate_id_and_symlink_index(self):
        self.write("entries", [dict(id=E), dict(id=E)])
        with self.assertRaises(ValueError):
            self.review()
        path = self.root / "entries.json"
        path.rename(self.root / "copy")
        path.symlink_to("copy")
        with self.assertRaises(ValueError):
            self.review()

    def test_private_admin_requires_membership(self):
        self.group[0]["project_id"] = OTHER
        with self.assertRaises(PermissionError):
            self.review()
        self.project["visibility"] = "workspace"
        self.member["role"] = "member"
        self.assertEqual(self.review()["papers"], 2)

    def test_scope_rejected(self):
        for obj, key, value in [(self.project, "workspace_id", OTHER),
                                (self.project, "archived_at", "yesterday"),
                                (self.project, "visibility", "unknown"),
                                (self.api["/api/me"], "id", OTHER),
                                (self.member, "user_id", OTHER),
                                (self.member, "role", "guest")]:
            before = obj.copy()
            obj[key] = value
            with self.subTest(key=key), self.assertRaises(PermissionError):
                self.review()
            obj.clear()
            obj.update(before)

    def test_revoke_before_return(self):
        calls = []
        def get(path):
            if path == "/api/me" and calls:
                self.group.clear()
            calls.append(path)
            return self.api[path]
        with self.assertRaises(PermissionError):
            self.review(get)
        self.assertEqual(calls.count("/api/me"), 2)


class DuplicatePairsTest(unittest.TestCase):
    def check_pairs(self, rows, doi=0, title=0):
        from knowledge_preflight import _duplicate_pairs
        expected = dict(doi_pairs=doi, title_year_pairs=title)
        self.assertEqual(_duplicate_pairs(rows), expected)
        self.assertEqual(_duplicate_pairs(reversed(rows)), expected)

    def test_aliases_and_precedence(self):
        self.check_pairs([
            dict(title="Test", year=2020, doi="  DOI: 10.1234/Ab.C "),
            dict(title="Test", year=2020, doi="https://doi.org/10.1234/AB.C"),
            dict(doi="http://dx.doi.org/10.1234/ab.c")], doi=3)

    def test_title_year_and_conflicting_dois(self):
        rows = [dict(title="Test paper", year=2020, doi="10.1234/a"),
                dict(title="Test paper", year=2020, doi="10.1234/b"),
                dict(title="Test paper", year=2021)]
        self.check_pairs(rows)
        self.check_pairs(rows + [dict(title=" TEST  Paper ", year="2020"),
                                 dict(title="Test paper", year=2020, doi="")], title=5)

    def test_insufficient_or_malformed(self):
        self.check_pairs([{}, {}, dict(title="Test"), dict(title="Test", year="n/a"),
                          dict(title="Test", year="2020", doi="bad"),
                          dict(title="Test", year=2020), dict(title=" ", year=2020),
                          dict(year=2020), dict(title="Test", year=202)])
