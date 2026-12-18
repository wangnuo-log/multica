"""Explicit opt-in smoke test for an isolated desktop fixture only."""
import json
from pathlib import Path
import ssl
import sys
import urllib.request
from urllib.error import HTTPError

site = Path(sys.argv[1])
assert site.name == "check"
ctx = ssl.create_default_context(cafile=str(site / "tls/server.crt"))
headers = {"Content-Type": "application/json", "X-Requested-With": "pi-knowledge"}


def api(path, body=None, status=200):
    request = urllib.request.Request("https://127.0.0.1:24131" + path,
                                     json.dumps(body).encode() if body else None, headers)
    try:
        response = urllib.request.urlopen(request, context=ctx, timeout=30)
    except HTTPError as error:
        response = error
    data = response.read().decode()
    print(path, response.code, len(data))
    assert response.code == status and response.url == request.full_url, data[:180]
    return json.loads(data) if data.startswith(("{", "[")) else data


api("/api/me", status=401)
credentials = json.loads((site / "credentials").read_text())
api("/auth/password", dict(credentials, password="invalid"), 401)
headers["Authorization"] = "Bearer " + api("/auth/password", credentials)["token"]
headers["X-Workspace-ID"] = (site / "workspace").read_text().strip()
assert api("/api/me")["email"] == credentials["email"]
for suffix in ["", "/calendar", "/projects", "/graph", "/achievements", "/results", "/chat-files"]:
    api("/docs" + suffix)
if sys.argv[2] == "seed":
    project = api("/api/projects", {"title": "Desktop QA"}, 201)
    issue = api("/api/issues", {"title": "Desktop QA", "project_id": project["id"]}, 201)
    (site / "issue").write_text(issue["id"])
    api("/api/issues/" + issue["id"] + "/comments", {"content": "QA comment"}, 201)
    api("/docs/api/entries", {"title": "QA entry", "content": "QA text"})
    api("/docs/api/ledger-entries", {"content": "QA item", "amount": 12.34, "category": "耗材",
                                     "applicant": "QA", "project": "Desktop QA"})
path = "/api/issues/" + (site / "issue").read_text()
assert api(path)["title"] == "Desktop QA"
assert "QA comment" in str(api(path + "/comments"))
assert "QA entry" in str(api("/docs/api/entries"))
assert "QA item" in api("/docs")
