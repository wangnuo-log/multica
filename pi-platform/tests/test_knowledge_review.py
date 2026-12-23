"""Local-only HTTP rehearsal using invented IDs and a synthetic project."""
import hashlib
import json
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from serve_dashboard import DashboardHandler
from test_knowledge_preflight import W, P, U, OTHER, A, B, C, D, E

ROUTE = "/docs/api/knowledge/review"
HEADERS = {"Cookie": "sid=member", "X-Workspace-ID": W, "X-Knowledge-Viewer": U}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def synthetic(root, *, duplicates=False):
    papers = [dict(id=B, title="Alpha", notes="[[Beta]][[Gamma]][[Secret]]"),
              dict(id=C, title="Beta"), dict(id=D, title="Secret")]
    records = [A, B, C, E, "a-ffffffff"]
    if duplicates:
        for row in papers:
            row.update(doi="10.1234/synthetic", year=2020)
        records.append("p-00000006")
        papers.append(dict(id=records[-1], title="Alpha", year="2020"))
    indexes = {
        "achievements": dict(items=[dict(id=A, files=[dict(name="lost.txt", size=1)])]),
        "papers": dict(items=papers, citations=[{"from": B, "to": k} for k in (C, C, D)]),
        "entries": dict(items=[dict(id=E, title="Gamma", content="[[Alpha]]")]),
    }
    hashes = {}
    for name, data in indexes.items():
        path = root / (name + ".json")
        path.write_text(json.dumps(data))
        hashes[name] = digest(path)
    manifest = root / "manifest.json"
    manifest.write_text(json.dumps(dict(
        synthetic=True, workspace=W, project=P, source="SYN-abcdef123456",
        records=records, indexes=hashes,
        citations=[[B, C], [B, D]], wiki_links=[[B, E], [B, D]])))
    return digest(manifest)


class Membership(BaseHTTPRequestHandler):
    def do_GET(self):
        sid = self.headers["Cookie"]
        self.server.calls.append((sid, self.path, self.headers.get("X-Workspace-ID")))
        if sid == "sid=invalid":
            return self.send_error(401)
        members = [dict(project_id=P, user_id=U)]
        if sid == "sid=revoked" or (sid == "sid=during" and len(self.server.calls) > 4):
            members = []
        data = {
            "/api/me": dict(id=U),
            f"/api/workspaces/{W}/members": [dict(workspace_id=W, user_id=U, role="member")],
            f"/api/projects/{P}": dict(id=P, workspace_id=W, visibility="private"),
            f"/api/projects/{P}/members": dict(members=members),
        }
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(data[self.path]).encode())

    def log_message(self, *args):
        pass


def serve(handler, port=0):
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    server.calls = []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class KnowledgeHTTPTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.upstream = serve(Membership)
        self.addCleanup(self.upstream.server_close)
        self.addCleanup(self.upstream.shutdown)

        class Review(DashboardHandler):
            auth_check_url = f"http://127.0.0.1:{self.upstream.server_port}/api/me"
            knowledge_snapshot = str(self.root)
            knowledge_digest = synthetic(self.root)

        self.handler = Review
        self.server = serve(Review)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, status, method="GET", path=ROUTE, **headers):
        conn = HTTPConnection(*self.server.server_address, timeout=5)
        self.addCleanup(conn.close)
        conn.request(method, path, headers={**HEADERS, **headers})
        response = conn.getresponse()
        self.assertEqual(response.status, status)
        self.assertEqual(response.getheader("Cache-Control"), "no-store")
        data = json.loads(response.read())
        if status != 200:
            self.assertEqual(list(data), ["error"])
        return data

    def test_off_and_rejected_inputs(self):
        self.request(404)
        self.handler.knowledge_review = True
        for method in ("POST", "PUT", "DELETE"):
            self.request(405, method)
        self.request(403, Cookie="")
        self.request(403, Authorization="Bearer test")
        self.request(403, path=ROUTE + "?root=other")
        self.request(403, **{"X-Workspace-ID": OTHER})
        self.assertEqual(self.upstream.calls, [])

    def test_scoped_and_read_only(self):
        self.handler.knowledge_review = True
        before = {p: digest(p) for p in self.root.iterdir()}
        self.assertEqual(self.request(200), dict(
            source="SYN-abcdef123456", project=P, achievements=1, entries=1, papers=2,
            citations=1, wiki_links=1, missing_records=1,
            doi_pairs=0, title_year_pairs=0, attachments=dict(matched=0, changed=0, unsafe=0, missing=1)))
        self.assertEqual(before, {p: digest(p) for p in self.root.iterdir()})
        calls = self.upstream.calls
        self.assertEqual(len(calls), 8)
        self.assertEqual(calls[:4], calls[4:])
        self.assertTrue(all(c == "sid=member" and w == W for c, _, w in calls))

    def test_duplicates_scope_and_revocation(self):
        self.handler.knowledge_review = True
        self.handler.knowledge_digest = synthetic(self.root, duplicates=True)
        before = {p: (digest(p), p.stat().st_mtime_ns) for p in self.root.iterdir()}
        self.request(403, Cookie="sid=during")
        self.assertEqual(len(self.upstream.calls), 8)
        result = self.request(200)
        self.assertEqual((result["papers"], result["doi_pairs"], result["title_year_pairs"]),
                         (3, 1, 1))
        self.assertNotRegex(json.dumps(result), "10[.]1234|Alpha|Secret|p-0000")
        self.assertEqual(before, {p: (digest(p), p.stat().st_mtime_ns) for p in self.root.iterdir()})

    def test_stale_identity_or_access(self):
        self.handler.knowledge_review = True
        self.request(403, Cookie="sid=during")
        self.assertEqual(len(self.upstream.calls), 8)
        self.request(403, Cookie="sid=revoked")
        self.request(403, Cookie="sid=invalid")
        self.request(403, **{"X-Knowledge-Viewer": OTHER})

    def test_tampering_and_ambiguous_bindings(self):
        self.handler.knowledge_review = True
        manifest = self.root / "manifest.json"
        data = json.loads(manifest.read_text())
        data["records"].append(A)
        manifest.write_text(json.dumps(data))
        self.request(503)
        self.handler.knowledge_digest = digest(manifest)
        self.request(503)
        self.handler.knowledge_digest = synthetic(self.root)
        manifest.write_text('{"synthetic":false,' + manifest.read_text()[1:])
        self.handler.knowledge_digest = digest(manifest)
        self.request(503)
        self.handler.knowledge_digest = synthetic(self.root)
        (self.root / "papers.json").write_text("{}")
        self.request(503)
