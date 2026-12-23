"""Read-only projection of the member-visible Multica issues into an eight-week chart."""
from collections import defaultdict
from datetime import timedelta
import workbench
import task_detail
from html import escape
import json
import task_access
from pathlib import Path
from urllib.parse import quote
from uuid import UUID

import personal_calendar
import project_schedule as schedule


def state(issue, due, today):
    status = schedule.status(issue)
    if status in schedule.DONE:
        return "done"
    if "blocked" in (status, issue.get("status")) or "阻塞" in (issue.get("status_name") or ""):
        return "blocked"
    if due is not None and due < today:
        return "risk"
    return "active" if status in ("started", "in_progress", "in_review") else "planned"


def render(projects, issues, project, mine, first, members, slug, user, now):
    anchor = now - timedelta(days=14) if first == now.replace(day=1) else first
    origin = anchor - timedelta(days=anchor.weekday())
    today = (now - origin).days
    grouped = defaultdict(list)
    for item in issues:
        if schedule.status(item) not in schedule.CANCELED:
            grouped[item.get("project_id")].append(item)
    bound = task_access.bindings()
    result = []
    for key, row in sorted(projects.items(), key=lambda pair: (pair[0] is None, pair[1]["title"])):
        if project and project != key:
            continue
        if not grouped[key] and (mine or key is None):
            continue
        tasks, points, milestones, directories = [], [], [], []
        unscheduled = defaultdict(list)
        for item in sorted(grouped[key], key=lambda x: x.get("due_date") or "9999-12-31"):
            start, due = [(d-origin).days if d else None for d in schedule.dates(item)]
            status = state(item, due, today)
            owner = ("待分配" if not item.get("assignee_id") else
                     "智能体" if item.get("assignee_type") == "agent" else
                     members.get(item["assignee_id"], "工作区成员"))
            label = escape(((item.get("identifier") or "") + " " + item["title"]).strip())
            uid = str(UUID(item["id"]))
            if item.get("_directory"):
                directories.append(uid)
            index = len(tasks)
            tasks.append([label, escape(owner), start, due, status, uid,
                          escape(task_detail.workflow(item)),
                          schedule.PRIORITIES.get(item.get("priority"), "未设置"),
                          item.get("assignee_type") == "member" and item.get("assignee_id") == user])
            stage = item.get("stage")
            phase = ("阶段 %s · " % stage if isinstance(stage, int) else "") + label
            if start is not None and due is not None and start <= due:
                points.append([start, due+1, phase, status, [index]])
            elif due is not None and start is None:
                milestones.append([due, phase, status, [index]])
            else:
                group = ("阶段 %s" % stage if isinstance(stage, int) else tasks[-1][6] or "待排期")
                unscheduled[group, status].append(index)
        pending = [t for t in tasks if t[4] != "done"]
        dated = [t for t in pending if t[3] is not None]
        next_due = ("最近截止 " + (origin+timedelta(days=dated[0][3])).isoformat()
                    if dated else "截止日待定" if pending else "")
        result.append(dict(directories=directories, archive=key in bound and not row.get("archived_at"), id=key or "none", name=escape(row["title"]) + ("（已归档）" if row.get("archived_at") else ""), tasks=tasks,
                           phase=pending[0][6] if pending else ("已完成" if tasks else "暂无任务"),
                           next=next_due, points=points, milestones=milestones,
                           unscheduled=[[label + " · %d 项" % len(ids), status, ids]
                                        for (label, status), ids in unscheduled.items()]))
    config = dict(projects=result, mine=bool(mine), today=today, origin=origin.isoformat(),
                  month=first.isoformat()[:7], project=project, slug=quote(slug, safe=""),
                  pref=workbench.preference_key(slug, user))
    data = json.dumps(config, ensure_ascii=False).replace("<", "\\u003c")
    checked = " checked" if mine else ""
    actions = f'<label><input id="scope" type="checkbox"{checked}>仅看我的任务</label>'
    template = Path(__file__).with_name("project_gantt.html").read_text(encoding="utf8")
    return (template.replace("/*WORKBENCH_STYLE*/", workbench.STYLE)
            .replace("<!--WORKBENCH_HEADER-->", workbench.header("projects", slug, user, actions))
            .replace("/*GANTT_DATA*/", data, 1))
