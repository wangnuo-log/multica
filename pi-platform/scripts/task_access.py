"""Task directory access. Extra projects must have separate read-only mounts."""
import json
import os
from pathlib import Path
from uuid import UUID

PROJECTS = Path("/data/task-projects")


def bindings():
    legacy = os.environ.get("PI_WORKSPACE_PROJECT")
    projects = {legacy} if legacy else set()
    try:
        extra = json.loads(os.environ.get("PI_TASK_ARCHIVE_PROJECTS", "[]"))
        if (isinstance(extra, list) and all(isinstance(p, str) and str(UUID(p)) == p for p in extra)
                and len(extra) == len(set(extra)) and legacy not in extra):
            projects.update(extra)
    except (ValueError, RecursionError):
        pass
    return projects


def authorized(get, workspace, user, issue):
    project = issue.get("project_id")
    if (project not in bindings() or issue.get("workspace_id") != workspace or issue.get("archived_at")
            or issue.get("deleted_at")):
        return False
    roles = [row["role"] for row in get("/api/workspaces/" + workspace + "/members")
             if row.get("user_id") == user and row.get("workspace_id") == workspace]
    if len(roles) != 1 or roles[0] not in {"owner", "admin", "member"}:
        return False
    owner = roles[0] == "owner"
    if not owner and (issue.get("assignee_type"), issue.get("assignee_id")) != ("member", user):
        return False
    path = "/api/projects/" + project
    row = get(path)
    if (row.get("id") != project or row.get("workspace_id") != workspace or row.get("archived_at")
            or row.get("visibility") not in {"private", "workspace"}):
        return False
    if owner and row["visibility"] == "workspace":
        return True
    return any(m.get("user_id") == user and m.get("project_id") == project
               for m in get(path + "/members")["members"])
