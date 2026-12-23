"""Disposable SQLite -> PostgreSQL -> SQLite rehearsal. Never accepts a DSN."""
import json
import sqlite3
import subprocess
import tempfile
import time
import unittest
import uuid
from contextlib import closing
from datetime import date
from pathlib import Path

import meeting_transfer as transfer
import personal_calendar as cal


SERVER = Path(__file__).resolve().parents[2] / "server"
WS, OTHER, OWNER, STUDENT, ADMIN, OUTSIDE, PROJECT, TASK, HIDDEN, PERSONAL, TEAM, RESEARCH = [
    str(uuid.UUID(int=i)) for i in range(1, 13)]
DAY = "2024-02-29"


def docker(*args, sql=None, check=True):
    return subprocess.run(["docker", *args], input=sql, capture_output=True, text=True,
                          timeout=180, check=check)


def literal(rows):
    data = json.dumps(rows, ensure_ascii=False).encode().hex()
    return "convert_from(decode('%s','hex'),'UTF8')::jsonb" % data


class StorageRehearsal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        container = docker("run", "--pull=never", "--rm", "--detach", "--network=none",
                           "--tmpfs", "/var/lib/postgresql/data:rw", "-e", "POSTGRES_HOST_AUTH_METHOD=trust",
                           "pgvector/pgvector:pg17", "-c", "listen_addresses=").stdout.strip()
        cls.container = container
        cls.addClassCleanup(docker, "stop", "-t", "2", container)
        for _ in range(60):
            if docker("exec", container, "cat", "/proc/1/comm").stdout.strip() != "postgres":
                time.sleep(.5)
                continue
            if docker("exec", container, "pg_isready", "-U", "postgres", check=False).returncode == 0:
                break
            time.sleep(.5)
        else:
            raise RuntimeError("Isolated PostgreSQL did not start")
        cls.migrate()
        cls.seed()

    @classmethod
    def migrate(cls):
        for name in ("001_init", "020_issue_number", "034_projects", "616_member_pinned", "630_project_visibility", "631_project_member", "658_project_archive"):
            cls.sql((SERVER / "migrations" / (name + ".up.sql")).read_text())

    @classmethod
    def seed(cls):
        cls.sql((SERVER / "internal/meetings/storage.sql").read_text())
        cls.sql(f"""
        CREATE ROLE untrusted NOLOGIN;
        INSERT INTO workspace(id,name,slug) VALUES ('{WS}','Lab','lab'),('{OTHER}','Other','other');
        INSERT INTO "user"(id,name,email) VALUES
          ('{OWNER}','Owner','o@example.invalid'),('{STUDENT}','Student','s@example.invalid'),
          ('{ADMIN}','Admin','a@example.invalid'),('{OUTSIDE}','Outside','x@example.invalid');
        INSERT INTO member(workspace_id,user_id,role) VALUES
          ('{WS}','{OWNER}','owner'),('{WS}','{STUDENT}','member'),('{WS}','{ADMIN}','admin'),
          ('{OTHER}','{OUTSIDE}','member');
        INSERT INTO project(id,workspace_id,title,visibility) VALUES ('{PROJECT}','{WS}','Study','private');
        INSERT INTO project_member(workspace_id,project_id,user_id) VALUES ('{WS}','{PROJECT}','{OWNER}');
        INSERT INTO issue(id,workspace_id,number,title,creator_type,creator_id,project_id) VALUES
          ('{TASK}','{WS}',1,'Shared','member','{OWNER}',NULL),
          ('{HIDDEN}','{WS}',2,'Restricted','member','{OWNER}','{PROJECT}'),
          ('00000000-0000-0000-0000-000000000015','{OTHER}',2,'Foreign','member','{OUTSIDE}',NULL);
        """)

    @classmethod
    def sql(cls, statement, error=None):
        p = docker("exec", "-i", cls.container, "psql", "-XqAt", "-v", "ON_ERROR_STOP=1",
                   "-U", "postgres", "-d", "postgres", sql=statement, check=False)
        if error:
            if p.returncode == 0 or error not in p.stderr:
                raise AssertionError(p.stderr or "Unexpected success")
        elif p.returncode:
            raise AssertionError(p.stderr)
        return p.stdout.strip()

    def setUp(self):
        self.sql("TRUNCATE pi_meeting")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        src = self.root / "synthetic.sqlite"
        self.copy = self.root / "snapshot.sqlite"
        with closing(sqlite3.connect(src)) as db, closing(sqlite3.connect(self.copy)) as backup:
            db.execute("""CREATE TABLE meetings(workspace TEXT,user TEXT,id TEXT,title TEXT,day TEXT,
                start TEXT,end TEXT,location TEXT,url TEXT,details TEXT,revision INTEGER,
                PRIMARY KEY(workspace,user,id)) WITHOUT ROWID""")
            for mid, details in [(PERSONAL, {}), (TEAM, dict(kind="team", participants=[STUDENT],
                 task_ids=[HIDDEN, TASK], minutes="记录\n'模拟'", extension={"retained": 1})),
                 (RESEARCH, dict(kind="project", project_id=PROJECT))]:
                db.execute("INSERT INTO meetings VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                           (WS, OWNER, mid, "Meeting", DAY, "09:00", "", "Room", "",
                            json.dumps(details), 4))
            db.execute("INSERT INTO meetings VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                       (OTHER, OUTSIDE, PERSONAL, "Other", DAY, "12:00", "13:00", "", "", "{}", 1))
            db.commit()
            db.backup(backup)
        self.before = self.copy.read_bytes()
        self.rows = transfer.read_copy(self.copy, WS)
        self.assertEqual(len(self.rows), 3)
        self.assertEqual(self.load(self.rows), "3")

    def tearDown(self):
        self.assertEqual(self.copy.read_bytes(), self.before)

    def load(self, rows, error=None):
        return self.sql(f"SELECT pi_meeting_import('{WS}',{literal(rows)})", error)

    def export(self):
        return json.loads(self.sql(f"SELECT jsonb_agg(to_jsonb(m) ORDER BY id) FROM pi_meeting m WHERE workspace_id='{WS}'"))

    def view(self, viewer):
        data = self.sql(f"SELECT * FROM pi_meeting_day('{WS}','{viewer}','{DAY}')")
        return {item["id"]: item for item in map(json.loads, data.splitlines())}

    def test_repeat_and_conflicting_import_are_atomic(self):
        self.assertEqual(self.export(), self.rows)
        self.assertEqual(self.load(self.rows), "0")
        fresh = dict(self.rows[0], id=str(uuid.uuid4()))
        self.load([fresh, dict(self.rows[1], title="Conflict")], "conflicts")
        self.load([fresh, fresh], "Ambiguous")
        self.load([fresh, dict(self.rows[0], workspace_id=OTHER)], "Invalid meeting scope")
        self.load([dict(fresh, organizer_id=OUTSIDE)], "Invalid meeting scope")
        self.assertEqual(self.export(), self.rows)

    def test_visibility_and_live_permission_changes(self):
        self.assertEqual(set(self.view(OWNER)), {PERSONAL, TEAM, RESEARCH})
        self.assertEqual(self.view(OUTSIDE), {})
        self.assertEqual(self.view(ADMIN), {})
        student = self.view(STUDENT)
        self.assertEqual(set(student), {TEAM})
        self.assertEqual(student[TEAM]["organizer"], "Owner")
        self.assertEqual(student[TEAM]["participants"], ["Student"])
        self.assertNotIn(HIDDEN, json.dumps(student))
        self.assertNotIn("Restricted", json.dumps(student))
        self.assertNotIn("extension", json.dumps(student))
        self.assertNotIn("revision", student[TEAM])
        self.assertEqual([t["id"] for t in student[TEAM]["tasks"]], [TASK])
        self.sql(f"INSERT INTO project_member(workspace_id,project_id,user_id) VALUES ('{WS}','{PROJECT}','{STUDENT}')")
        try:
            student = self.view(STUDENT)
            self.assertEqual(student[RESEARCH]["project"], "Study")
            self.assertEqual([t["id"] for t in student[TEAM]["tasks"]], [HIDDEN, TASK])
        finally:
            self.sql(f"DELETE FROM project_member WHERE user_id='{STUDENT}'")
        self.assertNotIn(RESEARCH, self.view(STUDENT))

    def test_rollback_keeps_post_import_edits_and_hidden_links(self):
        def edit(user, revision, error=None):
            return self.sql(f"SELECT pi_meeting_minutes('{WS}','{user}','{TEAM}',{revision},'Updated')", error)
        edit(STUDENT, 4, "unavailable")
        self.sql(f"DELETE FROM project_member WHERE user_id='{OWNER}'")
        try:
            self.assertFalse(self.view(OWNER)[TEAM]["can_change_tasks"])
            self.assertEqual(edit(OWNER, 4), "5")
            edit(OWNER, 4, "unavailable")
            self.load(self.rows, "conflicts")
            rows = self.export()
            root = self.root / "recovered"
            dest = cal._calendar_db(root)
            dest.parent.mkdir(parents=True)
            transfer.restore_copy(dest, WS, rows)
            with self.assertRaises(FileExistsError):
                transfer.restore_copy(dest, WS, self.rows)
            self.assertEqual(transfer.read_copy(dest, WS), rows)
            day = date.fromisoformat(DAY)
            row, = cal.list_meetings(root, WS, STUDENT, day, day)
            self.assertEqual((row["minutes"], row["revision"]), ("Updated", 5))
            self.assertEqual(row["task_ids"], [HIDDEN, TASK])
            self.assertEqual(row["extension"], {"retained": 1})
            self.assertEqual(self.load(transfer.read_copy(dest, WS)), "0")
        finally:
            self.sql(f"INSERT INTO project_member(workspace_id,project_id,user_id) VALUES ('{WS}','{PROJECT}','{OWNER}')")

    def test_pre_details_snapshot_and_missing_task(self):
        raw = dict(workspace=WS, user=OWNER, id=str(uuid.uuid4()), title="Early", day=DAY,
                   start="08:00", end="09:00", location="", url="")
        path = self.root / "early.sqlite"
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE meetings(workspace,user,id,title,day,start,end,location,url)")
            db.execute("INSERT INTO meetings VALUES(:workspace,:user,:id,:title,:day,:start,:end,:location,:url)", raw)
        before = path.read_bytes()
        legacy, = transfer.read_copy(path, WS)
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual((legacy["revision"], legacy["kind"]), (1, "personal"))
        missing = str(uuid.uuid4())
        self.assertEqual(self.load([dict(legacy, issue_ids=[missing])]), "1")
        self.assertNotIn(missing, json.dumps(self.view(OWNER)))
        with self.assertRaises(ValueError):
            transfer.native_row(dict(raw, details='{"user":"shadow"}'))
        with self.assertRaises(ValueError):
            transfer.native_row(dict(raw, details='{"kind":"team","kind":"personal"}'))

    def test_scope_and_untrusted_access(self):
        foreign = str(uuid.uuid4())
        self.sql(f"""INSERT INTO issue(id,workspace_id,number,title,creator_type,creator_id)
                     VALUES ('{foreign}','{OTHER}',1,'Other','member','{OUTSIDE}')""")
        fresh = dict(self.rows[1], id=str(uuid.uuid4()))
        self.load([dict(fresh, issue_ids=[foreign])], "Invalid meeting scope")
        self.load([dict(fresh, participant_ids=[OUTSIDE])], "Invalid meeting scope")
        self.assertEqual(self.export(), self.rows)
        self.sql("SET ROLE untrusted; SELECT * FROM pi_meeting", "permission denied")
        self.sql(f"SET ROLE untrusted; SELECT * FROM pi_meeting_day('{WS}','{OWNER}','{DAY}')",
                 "permission denied")

    def test_invalid_export_does_not_publish_partial_file(self):
        path = self.root / "rollback.sqlite"
        with self.assertRaises(ValueError):
            transfer.restore_copy(path, WS, [self.rows[0], dict(self.rows[1], workspace_id=OTHER)])
        self.assertFalse(path.exists())
        transfer.restore_copy(path, WS, self.rows)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(transfer.read_copy(path, WS), self.rows)
