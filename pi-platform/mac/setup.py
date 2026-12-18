"""One-shot bootstrap on the private Compose network."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sys
import time
import urllib.request
import uuid

import psycopg
from invoice_ledger import open_ledger


def encode(raw):
    return base64.b64encode(raw).decode().rstrip("=")


def provision(email, password):
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or not 12 <= len(password) <= 128:
        raise ValueError("Invalid email or password length")
    with psycopg.connect(os.environ["DATABASE_URL"]) as db:
        db.execute('LOCK TABLE "user" IN EXCLUSIVE MODE')
        if not db.execute('SELECT 1 FROM "user" LIMIT 1').fetchone():
            salt = secrets.token_bytes(16)
            digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 600000)
            value = f"pbkdf2-sha256$v1$600000${encode(salt)}${encode(digest)}"
            uid = uuid.uuid4()
            db.execute('INSERT INTO "user"(id,name,email) VALUES (%s,%s,%s)',
                       (uid, "PI", email))
            db.execute("INSERT INTO password_credential(user_id,password_hash,is_instance_admin) "
                       "VALUES (%s,%s,true)", (uid, value))
        if not db.execute('SELECT 1 FROM "user" u JOIN password_credential p ON p.user_id=u.id '
                          'WHERE u.email=%s AND p.is_instance_admin', (email,)).fetchone():
            raise RuntimeError("Resume with the original administrator")

    def post(path, payload, token=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        req = urllib.request.Request("http://backend:8080" + path, json.dumps(payload).encode(), headers)
        with urllib.request.urlopen(req, timeout=15) as response:
            return json.load(response)

    token = post("/auth/password", {"email": email, "password": password})["token"]
    with psycopg.connect(os.environ["DATABASE_URL"]) as db:
        row = db.execute("SELECT id FROM workspace WHERE slug='pi-local'").fetchone()
    workspace = row[0] if row else post("/api/workspaces", {
        "slug": "pi-local", "name": "Multica PI", "issue_prefix": "MPI"}, token)["id"]
    path = Path("/data/finance/报销/报销台账.xlsx")
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        tmp = path.with_suffix(".new.xlsx")
        open_ledger(str(path)).save(tmp)
        tmp.rename(path)
    print(uuid.UUID(str(workspace)))


if __name__ == "__main__":
    credentials = json.load(sys.stdin)
    for attempt in range(90):
        try:
            with urllib.request.urlopen("http://backend:8080/health", timeout=2):
                break
        except OSError:
            if attempt == 89:
                raise
            time.sleep(1)
    provision(credentials["email"].strip().lower(), credentials["password"])
