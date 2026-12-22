"""Loopback-only synthetic team for the native client integration check."""
import json
import secrets
import ssl
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

issues = [dict(id="scheduled", title="Plan", status="in_progress", assignee_id="u1", assignee_type="user",
               start_date="2026-12-01", due_date="2026-12-07"),
          dict(id="unscheduled", title="Later", status="done", assignee_id="a1", assignee_type="agent")]
invite = "12345678-1111-4444-8888-123456789012"
spaces = [{"id": "one", "name": "Synthetic"}]
comments = []
threads = {}
notifications = []
executed = set()
credentials = {"email": "tester@example.invalid", "password": secrets.token_hex(18)}
token = secrets.token_hex(24)


class Server(BaseHTTPRequestHandler):
    def respond(self):
        payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        if self.path == "/api/me" and not self.headers.get("Authorization"):
            assert not payload and not self.headers.get("Cookie")
            self.send_error(401)
            return
        if self.path == "/auth/password":
            assert payload == credentials
            result = {"token": token}
        else:
            assert self.headers["Authorization"] == "Bearer " + token
            space = self.headers.get("X-Workspace-ID")
            if self.path == "/api/invitations":
                result = [{"id": invite, "workspace_name": "Two"}]
            elif self.path == f"/api/invitations/{invite}/accept":
                assert self.command == "POST"
                spaces.append({"id": "two", "name": "Two"})
                result = {}
            elif space == "two":
                if self.command == "POST":
                    self.send_error(403)
                    return
                result = {"/api/issues": {"issues": []}, "/api/projects": {"projects": []}}[self.path]
            elif self.command == "PUT":
                assert space == "one" and self.path == "/api/issues/student" and payload == {"status": "in_review"}
                result = next(i for i in issues if i["id"] == "student")
                result.update(payload)
            elif self.path.startswith("/api/issues/") and self.path.endswith("/comments") and self.path.split("/")[3] in threads:
                key = self.path.split("/")[3]
                assert space == "one"
                result = threads[key]
                if self.command == "POST":
                    reply = dict(payload, id="reply"+str(len(result)))
                    result.append(reply)
                    if key == "agent" and payload["content"] == "scope confirmed" and key not in executed:
                        executed.add(key)
                        row = next(i for i in issues if i["id"] == key)
                        row["status"] = "in_progress"
                        result.append(dict(id="progress",content="running"))
                        result.append(dict(id="result",content="simulated result: 2 + 3 = " + str(2+3)))
                        row["status"] = "in_review"
                    if key == "student":
                        assert "mention://agent/a1" in payload["content"]
                        result.append(dict(id="feedback",content="simulated review"))
                    result = reply
            elif self.command == "POST":
                assert space == "one"
                if self.path == "/api/issues" and "assignee_type" in payload:
                    assert payload["project_id"] == "project" and payload["due_date"] == "2027-01-04"
                    assert "Private analysis" not in payload["description"] and "Approved text" in payload["description"]
                    assert "验收标准" in payload["description"] and "权限边界" in payload["description"]
                    key = "agent" if payload["assignee_type"] == "agent" else "student"
                    assert (payload["assignee_type"],payload["assignee_id"]) in [("member","test"),("agent","a1")]
                    assert key not in notifications
                    notifications.append(key)
                    result = dict(payload,id=key,status="todo")
                    issues.append(result)
                    threads[key] = [dict(id="question",content="confirm scope")] if key == "agent" else []
                elif self.path == "/api/issues":
                    assert set(payload) == {"title", "description", "project_id"}
                    assert payload["title"].startswith("Shared QA ") and payload["description"] == "Approved text"
                    assert payload["project_id"] == "project"
                    result = dict(payload, id="task" if len(issues)==2 else "task"+str(len(issues)))
                    issues.append(result)
                else:
                    assert self.path == "/api/issues/task/comments" and payload == {"content": "Team reply"}
                    result = dict(payload, id="comment")
                    comments.append(result)
            else:
                assert not payload
                result = {
                    "/api/me": {"id": "test"},
                    "/api/workspaces": spaces,
                    "/api/projects": {"projects": [{"id": "project", "title": "Test"}]},
                    "/api/issues": {"issues": issues[:1], "total": len(issues)},
                    "/api/issues?offset=1": {"issues": issues[1:], "total": len(issues)},
                    "/api/workspaces/one/members": [{"user_id": "u1", "name": "Alice"},{"user_id":"test","name":"Student"}],
                    "/api/agents": [{"id":"a1", "name":"Agent"}],
                    "/api/issues/task/comments": comments,
                }[self.path]
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(result).encode())

    do_GET = do_POST = do_PUT = respond


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "check"
        tls = root / "tls"
        tls.mkdir(parents=True)
        (root / "credentials").write_text(json.dumps(credentials))
        cfg = tls / "openssl.cnf"
        cfg.write_text("[req]\ndistinguished_name=dn\nx509_extensions=ext\n[dn]\n[ext]\n"
                       "subjectAltName=IP:127.0.0.1\nextendedKeyUsage=serverAuth\n")
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-sha256", "-nodes",
                        "-subj", "/CN=127.0.0.1", "-days", "1", "-keyout", "key", "-out", "cert",
                        "-config", str(cfg)], cwd=tls, check=True, stderr=subprocess.PIPE)
        subprocess.run(["openssl", "x509", "-in", "cert", "-outform", "DER", "-out", "server.der"],
                       cwd=tls, check=True)
        binary = root / "client"
        subprocess.run(["swiftc", "-D", "TEAM_FIXTURE", "Library.swift", "Team.swift", "StudentTasks.swift", "LocalChat.swift",
                        "Model.swift", "Personal.swift", "tests/TeamCheck.swift", "-o", str(binary)], check=True,
                       cwd=Path(__file__).resolve().parent.parent)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(tls / "cert", tls / "key")
        with HTTPServer(("127.0.0.1", 24131), Server) as http:
            http.socket = context.wrap_socket(http.socket, server_side=True)
            threading.Thread(target=http.serve_forever, daemon=True).start()
            subprocess.run([str(binary), str(root)], check=True, timeout=40)
            assert notifications == ["agent","student"] and executed == {"agent"}
            assert len(threads["student"]) == 2
            http.shutdown()
        subprocess.run([str(binary), str(root), "offline"], check=True, timeout=10)


if __name__ == "__main__":
    main()
