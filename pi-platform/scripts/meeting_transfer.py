"""Lossless meeting conversion for offline, single-workspace staging copies."""
import json
import os
import re
import sqlite3
import tempfile
import uuid
from contextlib import closing
from pathlib import Path

import personal_calendar as calendar


def identifier(value):
    if str(uuid.UUID(value)) != value:
        raise ValueError("Expected canonical meeting reference")
    return value


def clock(value):
    if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9](?::00)?", value):
        raise ValueError("Invalid meeting time")
    return value[:5] + ":00"


def references(values):
    if not isinstance(values, list) or len(set(values)) != len(values):
        raise ValueError("Invalid or duplicate meeting references")
    return [identifier(v) for v in values]


def unique_fields(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate meeting field")
    return obj


def native_row(row):
    content = json.loads(row.get("details", "{}"), object_pairs_hook=unique_fields)
    if not isinstance(content, dict) or set(content).intersection(set(row) | {"revision", "details"}):
        raise ValueError("Ambiguous legacy meeting fields")
    kind = content.pop("kind", "personal")
    project = content.pop("project_id", "")
    if kind not in calendar.MEETING_TYPES or (kind == "project") != bool(project):
        raise ValueError("Invalid meeting scope")
    revision = row.get("revision", 1)
    if type(revision) is not int or revision < 1:
        raise ValueError("Invalid meeting version")
    return dict(workspace_id=identifier(row["workspace"]), id=identifier(row["id"]),
                organizer_id=identifier(row["user"]), title=row["title"],
                meeting_day=calendar.parse_day(row["day"]).isoformat(),
                starts_at=clock(row["start"]), ends_at=clock(row["end"]) if row["end"] else None,
                location=row["location"], url=row["url"], kind=kind,
                project_id=identifier(project) if project else None,
                participant_ids=references(content.pop("participants", [])),
                issue_ids=references(content.pop("task_ids", [])),
                content=content, revision=revision)


def read_copy(path, workspace):
    """Read only an explicit snapshot. Never upgrade the SQLite input."""
    uri = Path(path).resolve(strict=True).as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Invalid SQLite snapshot")
        columns = {r[1] for r in db.execute("PRAGMA table_info(meetings)")}
        base = {"workspace", "user", *calendar.BASE_FIELDS}
        if not base <= columns or columns - base - {"details", "revision"}:
            raise ValueError("Unsupported meeting schema")
        rows = [native_row(dict(r)) for r in db.execute(
            "SELECT * FROM meetings WHERE workspace=? ORDER BY id", (identifier(workspace),))]
    if len({r["id"] for r in rows}) != len(rows):
        raise ValueError("Ambiguous meeting ID within workspace")
    return rows


def restore_copy(path, workspace, rows):
    """Write a new recovery file only. Never replace existing data."""
    restore_workspaces(path, [workspace], rows)


def restore_workspaces(path, workspaces, rows):
    """Require the entire declared set for multi-workspace recovery before publication."""
    workspaces = references(workspaces)
    path = Path(path)
    rows = list(rows)
    if not workspaces or ((rows or len(workspaces) > 1) and
                          set(workspaces) != {r["workspace_id"] for r in rows}):
        raise ValueError("Recovery workspace mismatch")
    with tempfile.TemporaryDirectory(dir=path.parent) as staging:
        candidate = Path(staging) / "verified.sqlite"
        _write_copy(candidate, rows)
        verified = [r for ws in sorted(workspaces) for r in read_copy(candidate, ws)]
        if verified != sorted(rows, key=lambda r: (r["workspace_id"], r["id"])):
            raise ValueError("Recovery verification failed")
        os.link(candidate, path)


def _write_copy(path, rows):
    os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE meetings (
            workspace TEXT NOT NULL, user TEXT NOT NULL, id TEXT NOT NULL, title TEXT NOT NULL,
            day TEXT NOT NULL, start TEXT NOT NULL, end TEXT NOT NULL, location TEXT NOT NULL,
            url TEXT NOT NULL, details TEXT NOT NULL DEFAULT '{}', revision INTEGER NOT NULL DEFAULT 1,
            PRIMARY KEY(workspace, user, id)) WITHOUT ROWID""")
        seen = set()
        for r in rows:
            workspace = r["workspace_id"]
            key = (workspace, r["id"])
            if key in seen:
                raise ValueError("Recovery workspace or meeting key mismatch")
            seen.add(key)
            details = dict(r["content"], kind=r["kind"], project_id=r["project_id"] or "",
                           participants=r["participant_ids"], task_ids=r["issue_ids"])
            record = dict(workspace=workspace, user=r["organizer_id"], id=r["id"], title=r["title"],
                          day=r["meeting_day"], start=clock(r["starts_at"])[:5],
                          end=clock(r["ends_at"])[:5] if r["ends_at"] else "",
                          location=r["location"], url=r["url"],
                          details=json.dumps(details, ensure_ascii=False), revision=r["revision"])
            if native_row(record) != r:
                raise ValueError("Lossy recovery mapping")
            db.execute("""INSERT INTO meetings VALUES
                (:workspace,:user,:id,:title,:day,:start,:end,:location,:url,:details,:revision)""", record)
