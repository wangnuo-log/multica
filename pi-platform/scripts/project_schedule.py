"""Project progress, shared date validation, and issue archive views."""

from collections import defaultdict
from datetime import date
from html import escape
from urllib.parse import quote, urlencode
from uuid import UUID

import personal_calendar


PAGE = "/docs/projects"
TASK = "/docs/projects/task"
DOWNLOAD = "/docs/projects/file"
DETAIL = "/docs/projects/detail"
ROUTES = {PAGE, TASK, DOWNLOAD, DETAIL}
SCHEDULE_FIELDS = {"start_date": "开始日", "due_date": "截止日", "priority": "优先级"}
PRIORITIES = {"urgent": "紧急", "high": "高", "medium": "中", "low": "低"}
DONE = {"done", "completed"}
CANCELED = {"canceled", "cancelled", "duplicate"}


def dates(fields):
    return tuple(personal_calendar.parse_day(fields[key]) if fields.get(key) else None
                 for key in ("start_date", "due_date"))


def pending(fields):
    return [key for key in SCHEDULE_FIELDS
            if not fields.get(key) or (key == "priority" and fields[key] == "none")]


def missing_fields(issue):
    return pending(issue) + ([] if issue.get("assignee_id") else ["assignee_id"])


def field_names(missing):
    names = dict(SCHEDULE_FIELDS, assignee_id="负责人")
    return "、".join(names[key] for key in missing)


def pending_property(issue):
    missing = missing_fields(issue)
    return "待确认 · " + field_names(missing) if missing else ""


def status(issue):
    return issue.get("status_category") or issue.get("status") or ""


def load_issues(api_get, workspace, projects, project="", user=""):
    params = {"limit": 100, "sort": "created_at", "direction": "asc"}
    if project:
        params["project_id"] = project
    if user:
        params.update(assignee_id=user, assignee_types="member")
    found, offset = {}, 0
    while True:
        result = api_get("/api/issues?" + urlencode(dict(params, offset=offset)))
        rows, total = result["issues"], result["total"]
        if not isinstance(rows, list) or not isinstance(total, int):
            raise ValueError("invalid issue list")
        for issue in rows:
            if (issue.get("workspace_id") != workspace or issue.get("project_id") not in projects
                    or (project and issue.get("project_id") != project)
                    or issue.get("archived_at")):
                continue
            if user and ((issue.get("assignee_type"), issue.get("assignee_id")) != ("member", user)
                         or status(issue) in DONE | CANCELED):
                continue
            found[str(UUID(issue["id"]))] = issue
        offset += len(rows)
        if offset >= total:
            return list(found.values())
        if not rows:
            raise ValueError("incomplete issue list")


def url(route, **params):
    query = urlencode({key: value for key, value in params.items() if value})
    return escape(route + ("?" + query if query else ""), quote=True)


def link(href, label, *, top=False):
    target = ' target="_top"' if top else ""
    return f'<a href="{href}"{target}>{escape(label)}</a>'


CSS = """
*{box-sizing:border-box}body{margin:0;font:15px/1.5 system-ui,sans-serif;background:#f6f8fa;color:#17252c}
main{max-width:1240px;margin:auto;padding:28px}h1{font-size:28px;margin:12px 0}
h2{font-size:18px;margin-top:0}p{margin:8px 0}a{color:#155b75}nav,form{display:flex;gap:14px;flex-wrap:wrap;align-items:center}
section,aside{background:white;border:1px solid #dce4e8;border-radius:10px;padding:18px;margin-top:14px;min-width:0}
.quiet{color:#52646d}.scroll{overflow-x:auto}.gantt{min-width:700px}
.row{display:grid;grid-template-columns:minmax(190px,32%) 1fr;gap:12px;align-items:center;padding:6px 0}
.days,.track{display:grid;grid-template-columns:repeat(var(--days),minmax(0,1fr));align-items:center}
.days span{text-align:center;font-size:11px}.track{background:#f0f4f6;min-height:22px;border-radius:4px}
.bar{background:#146877;color:white;border-radius:4px;padding:1px 5px;text-overflow:ellipsis;overflow:hidden;white-space:nowrap}
.bar.done{background:#496557}.split{display:grid;grid-template-columns:minmax(0,1fr) minmax(230px,35%);gap:14px}
.copy{white-space:pre-wrap;overflow-wrap:anywhere}li{overflow-wrap:anywhere;margin-bottom:6px}
input,select,button{font:inherit;padding:4px 8px}@media(max-width:620px){main{padding:14px}.split{display:block}}
"""


def page(title, body):
    return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{escape(title)}</title><style>{CSS}</style></head><body><main>{body}</main></body></html>')


def _schedule_row(issue, first, last, days, project, mine):
    task_link = link(url(TASK, issue=issue["id"], project=project, mine=mine,
                         month=first.isoformat()[:7]),
                     " ".join(filter(None, (issue.get("identifier"), issue["title"]))))
    missing = field_names(missing_fields(issue))
    state = issue.get("status_name") or status(issue)
    task = f'{task_link}<br><small class="quiet">{escape(state)}</small>'
    if missing:
        task += f'<br><small>待确认 · {escape(missing)}</small>'
    try:
        start, due = dates(issue)
        if start and due and start > due:
            raise ValueError
    except ValueError:
        return "", f"<li>{task} · 排期无效</li>"
    if not start or not due:
        return "", f"<li>{task} · {start or '未设开始日'} → {due or '未设截止日'}</li>"
    if due < first or start > last:
        return "", ""
    begin = (max(start, first) - first).days + 1
    end = (min(due, last) - first).days + 2
    bar_style = f"grid-column:{begin}/{end}"
    css = "bar done" if status(issue) in DONE else "bar"
    dates_text = f"{start} 至 {due}"
    return (f'<div class="row"><div>{task}</div><div class="track" style="--days:{days}">'
            f'<span class="{css}" style="{bar_style}" title="{dates_text}">{dates_text}</span></div></div>'), ""


def render(projects, issues, project, mine, first, last):
    days = (last - first).days + 1
    ticks = "".join(f"<span>{day}</span>" for day in range(1, days + 1))
    month = first.isoformat()[:7]
    calendar = link(url(personal_calendar.PAGE, project=project), "个人待办", top=True)
    nav = link(url(PAGE, month=month, mine=mine), "跨项目甘特图") + " " + calendar
    options = '<option value="">全部项目</option>'
    ordered = sorted(projects.items(), key=lambda item: (item[1]["title"], item[0]))
    for key, item in ordered:
        selection = " selected" if key == project else ""
        options += f'<option value="{key}"{selection}>{escape(item["title"])}</option>'
    checked = " checked" if mine else ""
    body = (f'<nav>{nav}</nav><h1>项目排期</h1><form action="{PAGE}">'
            f'<label>项目 <select name="project">{options}</select></label>'
            f'<label>月份 <input type="month" name="month" value="{month}" required></label>'
            f'<label><input name="mine" type="checkbox" value="1"{checked}> 仅我的开放待办</label>'
            '<button>查看</button></form>')
    by_project = defaultdict(list)
    for issue in issues:
        by_project[issue["project_id"]].append(issue)
    if mine:
        body += '<p class="quiet">甘特图显示直接指派给你的开放任务。</p>'
    body += '<p class="quiet">项目进度按可见、未取消任务计算，统计范围覆盖所有月份。</p>'
    for key, item in ordered:
        if project and key != project:
            continue
        all_tasks = by_project[key]
        total = sum(status(issue) not in CANCELED for issue in all_tasks)
        complete = sum(status(issue) in DONE for issue in all_tasks)
        title = link(url(PAGE, project=key, month=month), item["title"])
        progress, source = f'已完成 {complete} / {total}', "项目进度"
        if mine:
            progress, source = f'我的开放任务 {len(all_tasks)} 项', "我的待办"
        mine_link = link(url(PAGE, project=key, month=month, mine="1"), "我的任务")
        todo_link = link(url(personal_calendar.PAGE, project=key), "个人待办", top=True)
        body += (f'<section><h2>{title}</h2><nav><span>{source} · {progress}</span>'
                 f'{mine_link} {todo_link}</nav>')
        rows, undated = [], []
        for issue in sorted(all_tasks, key=lambda row: (row.get("start_date") or "", row["id"])):
            row, no_dates = _schedule_row(issue, first, last, days, project, mine)
            if row:
                rows.append(row)
            if no_dates:
                undated.append(no_dates)
        if rows:
            body += (f'<div class="scroll"><div class="gantt"><div class="row"><b>任务</b>'
                     f'<div class="days" style="--days:{days}">{ticks}</div></div>{"".join(rows)}</div></div>')
        else:
            body += "<p>本月暂无有完整排期的任务。</p>"
        if undated:
            body += f'<h3>待排期及日期异常</h3><ul>{"".join(undated)}</ul>'
        body += "</section>"
    if not ordered:
        body += "<p>暂无可查看的项目。</p>"
    return page("项目排期", body)


def render_task(issue, slug, parts, entries, archive_status, return_query, uploads=()):
    identifier, title = issue.get("identifier") or "", issue["title"]
    issue_id = issue["id"]
    back = link(url(PAGE, **return_query), "返回项目进度")
    native = link(personal_calendar._task_url(slug, issue_id), "在 Multica 打开原任务", top=True)
    base = dict(return_query, issue=issue_id)
    missing = field_names(missing_fields(issue))
    description = escape(issue.get("description") or "暂无任务说明。")
    details = (f'<p>开始日 {escape(issue.get("start_date") or "待确认")}'
               f' · 截止日 {escape(issue.get("due_date") or "待确认")}</p>'
               f'<p>优先级 {escape(PRIORITIES.get(issue.get("priority"), "待确认"))}</p>')
    if missing:
        details += f'<p>待确认 · {escape(missing)}</p>'
    directory = ""
    if parts:
        parent = "/".join(parts[:-1])
        directory = f'<p>{link(url(TASK, **base, path=parent), "返回上级")}</p>'
        directory += f'<p class="quiet">{escape("/".join(parts))}</p>'
    files = "".join(
        f'<li>{link(url(TASK if folder else DOWNLOAD, **base, path="/".join((*parts, name))), name + ("/" if folder else ""))}</li>'
        for name, folder in entries
    )
    if files:
        directory += f"<ul>{files}</ul>"
    if uploads:
        archived = "".join(f'<li>{link(url(DOWNLOAD, **base, path="/".join(path)), name)}</li>'
                           for name, path in uploads)
        directory += f"<h3>任务附件</h3><ul>{archived}</ul>"
    if not files and not uploads:
        directory += f"<p>{escape(archive_status or '目录为空。')}</p>"
    body = (f'<nav>{back} {native}</nav><h1>{escape(identifier)} {escape(title)}</h1>'
            f'<div class="split"><section><h2>任务详情</h2>{details}<div class="copy">{description}</div>'
            f'</section><aside><h2>归档目录</h2>{directory}</aside></div>')
    return page(title, body)
