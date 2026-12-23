import json
import unittest
from urllib.parse import quote

import test_knowledge_review as fixture
from knowledge_preflight import _search, search_terms


class SearchTest(unittest.TestCase):
    def test_missing_fields(self):
        rows = [dict(id="a", doi="DOI: 10.1234/z"), dict(id="b", title=" 合成 文献 "),
                dict(id="c", year=2020), dict(id="d", year="bad", title=None)]
        for query in [dict(doi="https://doi.org/10.1234/Z"), dict(title="成文"), dict(year="2020")]:
            self.assertEqual(_search(rows, search_terms(query), "source")["total"], 1)
        self.assertEqual(_search(rows, search_terms(dict(year="2020", title="文")), "source")["total"], 0)

    def test_stable_limit(self):
        rows = [dict(id=f"{i:03}", title=f"Test {i}") for i in range(64)]
        terms = search_terms(dict(title="TEST"))
        result = _search(rows, terms, "source")
        self.assertEqual(result, _search(reversed(rows), terms, "source"))
        self.assertEqual(result["total"], 64)
        self.assertEqual(len(result["items"]), 50)
        self.assertEqual(result["items"][-1]["title"], "Test 49")


class SearchHTTPTest(unittest.TestCase):
    setUp = fixture.KnowledgeHTTPTest.setUp
    request = fixture.KnowledgeHTTPTest.request

    def search(self, status, query, **headers):
        return self.request(status, path="/docs/api/knowledge/search",
                            **{"X-Paper-Query": quote(json.dumps(query)), **headers})

    def test_invalid_and_disabled(self):
        self.search(404, {"title": "Alpha"})
        self.handler.knowledge_review = True
        for query in [{}, {"title": "  "}, {"title": "x"*161}, {"year": "202"},
                      {"year": 2020}, {"doi": "bad"}, {"doi": "10.1234/" + "x"*160},
                      {"workspace": fixture.OTHER}, {"title": ["Alpha"]}]:
            self.search(400, query)
        self.assertEqual(self.upstream.calls, [])

    def test_project_only_and_evidence(self):
        self.handler.knowledge_review = True
        self.handler.knowledge_digest = fixture.synthetic(self.root, duplicates=True)
        before = {p: (fixture.digest(p), p.stat().st_mtime_ns) for p in self.root.iterdir()}
        query = dict(title="AL pha", doi="https://dx.doi.org/10.1234/SYNTHETIC", year="2020")
        self.assertEqual(self.search(200, query), dict(
            source="SYN-abcdef123456", matched=["title", "doi", "year"], total=1,
            items=[dict(title="Alpha", doi="10.1234/synthetic", year="2020")]))
        self.assertEqual(self.search(200, dict(title="Secret"))["items"], [])
        self.assertEqual(self.search(200, dict(doi=query["doi"]))["total"], 2)
        self.assertEqual(self.search(200, dict(title="Alpha"))["total"], 2)
        self.assertEqual(self.search(200, dict(query, year="2021"))["total"], 0)
        self.assertEqual(before, {p: (fixture.digest(p), p.stat().st_mtime_ns) for p in self.root.iterdir()})

    def test_changed_access_and_index(self):
        self.handler.knowledge_review = True
        query = dict(title="Alpha")
        self.search(403, query, Cookie="sid=during")
        self.assertEqual(len(self.upstream.calls), 8)
        self.search(403, query, **{"X-Workspace-ID": fixture.OTHER})
        self.search(403, query, **{"X-Knowledge-Viewer": fixture.OTHER})
        (self.root / "papers.json").write_text("{}")
        self.search(503, query)
