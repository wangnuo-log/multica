"""Offline checks against trusted, quiescent copies. No HTTP route or writes."""

from contextlib import closing
import json
import sqlite3
from uuid import UUID

import member_directory as directory
import member_training as training


def _canonical(value):
    try:
        valid = isinstance(value, str) and str(UUID(value)) == value
    except ValueError:
        valid = False
    if not valid:
        raise PermissionError
    return value


def _scope(fetch, workspace, viewer, project):
    if fetch("/api/me")["id"] != viewer:
        raise PermissionError
    roster = fetch("/api/workspaces/" + workspace + "/members")
    roles = {}
    for row in roster:
        if row["workspace_id"] != workspace:
            continue
        user = _canonical(row["user_id"])
        if user in roles:
            raise PermissionError
        roles[user] = row["role"]
    if roles.get(viewer) not in directory.HUMAN_ROLES:
        raise PermissionError
    if project is None:
        return {viewer: roles[viewer]}

    path = "/api/projects/" + project
    info = fetch(path)
    if (info["workspace_id"], info["id"]) != (workspace, project) or info.get("archived_at"):
        raise PermissionError
    response = fetch(path + "/members")
    rows = response["members"]
    if response["total"] != len(rows):
        raise PermissionError
    users = set()
    for row in rows:
        user = _canonical(row["user_id"])
        if row["project_id"] != project or user in users:
            raise PermissionError
        users.add(user)
    if viewer not in users:
        raise PermissionError
    return {u: roles[u] for u in users if roles.get(u) in directory.HUMAN_ROLES}


def _open(path):
    # Only static snapshots: ignore sidecar creation, never open a live WAL.
    if path.is_symlink() or any(path.with_name(path.name + suffix).exists()
                                for suffix in ("-wal", "-journal")):
        raise ValueError("expected a standalone SQLite snapshot")
    return closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True))


def _personal(root, workspace, viewer):
    args = (workspace, viewer)
    result = {"profile_present": False, "plan_revision": None, "feedback_count": 0}
    path = directory._db_path(root)
    if path.is_file():
        with _open(path) as db:
            row = db.execute("SELECT profile FROM members WHERE workspace=? AND user_id=?", args).fetchone()
            result["profile_present"] = bool(row and json.loads(row[0]))
    path = training._database(root)
    if path.is_file():
        with _open(path) as db:
            row = db.execute("SELECT revision FROM plans WHERE workspace=? AND member=?", args).fetchone()
            if row:
                result["plan_revision"] = int(row[0])
            result["feedback_count"] = db.execute(
                "SELECT count(*) FROM feedback WHERE workspace=? AND member=?", args).fetchone()[0]
    return result


def _project(root, workspace, users):
    tagged = 0
    path = directory._db_path(root)
    if path.is_file():
        with _open(path) as db:
            for user in users:
                row = db.execute("SELECT tags FROM members WHERE workspace=? AND user_id=?",
                                 (workspace, user)).fetchone()
                if row and directory.clean_tags(json.loads(row[0])):
                    tagged += 1
    return {"members": len(users), "tagged_members": tagged}


def preflight(root, fetch, workspace, viewer, project=None):
    """Use an authenticated, workspace-bound GET function; reject changed scope."""
    _canonical(workspace)
    _canonical(viewer)
    if project is not None:
        _canonical(project)
    scope = _scope(fetch, workspace, viewer, project)
    result = (_personal(root, workspace, viewer) if project is None
              else _project(root, workspace, scope))
    if _scope(fetch, workspace, viewer, project) != scope:
        raise PermissionError
    return result
