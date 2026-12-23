"""Explicit integration rehearsal with the platform migration runner and Go test binary."""
import json
import os
from datetime import date
from pathlib import Path

import meeting_postgres_probe as fixture
from meeting_postgres_probe import WS, OTHER, OUTSIDE, PERSONAL, OWNER, docker
import meeting_transfer as transfer


class FullChain(fixture.StorageRehearsal):
    @classmethod
    def migrate(cls):
        cls.bin_dir = Path(os.environ["MEETING_PROBE_BIN"]).resolve(strict=True)
        for binary in ("migrate", "meetings.test"):
            if not os.access(cls.bin_dir / binary, os.X_OK):
                raise RuntimeError("Build both probe binaries before rehearsal")
        for src in (cls.bin_dir / "migrate", fixture.SERVER / "migrations"):
            docker("cp", str(src), cls.container + ":/tmp/")
        result = docker("exec", "-w", "/tmp", "-e",
                        "DATABASE_URL=postgres:///postgres?host=/var/run/postgresql&user=postgres&sslmode=disable",
                        cls.container, "./migrate", "up", check=False)
        print(result.stdout + result.stderr, flush=True)
        if result.returncode:
            raise RuntimeError("Migration failed")
        expected = {p.name[:-7] for p in (fixture.SERVER / "migrations").glob("*.up.sql")}
        actual = set(cls.sql("SELECT version FROM schema_migrations").splitlines())
        if not expected or expected != actual:
            raise AssertionError(expected ^ actual)
        print("Verified migration versions:", len(actual), flush=True)

    def test_workspace_recovery(self):
        other = transfer.read_copy(self.copy, OTHER)
        self.assertEqual(self.sql(f"SELECT pi_meeting_import('{OTHER}',{fixture.literal(other)})"), "1")
        self.assertEqual(self.sql(f"SELECT pi_meeting_minutes('{OTHER}','{OUTSIDE}','{PERSONAL}',1,'Other notes')"), "2")
        self.sql(f"SELECT pi_meeting_minutes('{OTHER}','{OWNER}','{PERSONAL}',2,'Wrong')", "unavailable")
        self.assertEqual(self.sql(f"SELECT * FROM pi_meeting_day('{OTHER}','{OWNER}','{fixture.DAY}')"), "")
        self.assertEqual(self.export(), self.rows)
        rows = json.loads(self.sql("SELECT jsonb_agg(to_jsonb(m) ORDER BY workspace_id,id) FROM pi_meeting m"))
        path = fixture.cal._calendar_db(self.root)
        path.parent.mkdir(parents=True)
        transfer.restore_workspaces(path, [WS, OTHER], rows)
        self.assertEqual(transfer.read_copy(path, WS), self.rows)
        day = date.fromisoformat(fixture.DAY)
        visible, = fixture.cal.list_meetings(self.root, OTHER, OUTSIDE, day, day)
        self.assertEqual((visible["id"], visible["minutes"]), (PERSONAL, "Other notes"))
        self.assertFalse(fixture.cal.list_meetings(self.root, WS, OUTSIDE, day, day))
        recovered, = transfer.read_copy(path, OTHER)
        self.assertEqual((recovered["content"]["minutes"], recovered["revision"]), ("Other notes", 2))
        with self.assertRaises(ValueError):
            transfer.restore_workspaces(self.root / "wrong.sqlite", [WS], rows)
        self.assertFalse((self.root / "wrong.sqlite").exists())
        with self.assertRaises(ValueError):
            transfer.restore_workspaces(path, [WS, OTHER], self.rows)

    def test_go_http(self):
        docker("cp", str(self.bin_dir / "meetings.test"), self.container + ":/tmp/")
        result = docker("exec", "-e", "MEETING_PROBE=synthetic", self.container,
                        "/tmp/meetings.test", "-test.v", "-test.run", "^TestMeetingHTTP$", check=False)
        print(result.stdout, flush=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--- PASS: TestMeetingHTTP", result.stdout)
