"""Render the calendar and store personal, group, and project meetings."""

import calendar
from collections import defaultdict
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from html import escape
import json
from pathlib import Path
import re
import sqlite3
from urllib.error import HTTPError
from urllib.parse import quote, urlencode, urlsplit
import uuid

import workbench


PAGE = "/docs/calendar"
API = "/docs/api/calendar/meetings"
DETAIL_API = "/docs/api/calendar/detail"
SCHEDULE_API = "/docs/api/calendar/schedule"
WORKSPACE_TZ = timezone(timedelta(hours=8))
VIEWS = {"all": "全部", "deadlines": "任务截止", "meetings": "会议"}
MEETING_TYPES = {"personal": "个人会议", "team": "组会", "project": "课题会议"}
BASE_FIELDS = {"id": 36, "title": 160, "day": 10, "start": 5, "end": 5,
               "location": 160, "url": 1200}
DETAIL_FIELDS = {"kind": 12, "project_id": 36, "agenda": 2400, "preparation": 1800,
                 "materials_url": 1200, "minutes": 2400, "minutes_url": 1200}


class CalendarError(ValueError):
    pass


def parse_day(raw):
    if not isinstance(raw, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", raw):
        raise CalendarError("请填写有效日期。")
    try:
        return date.fromisoformat(raw)
    except ValueError as exc:
        raise CalendarError("请填写有效日期。") from exc


def month_range(day):
    start = day.replace(day=1)
    end = day.replace(day=calendar.monthrange(day.year, day.month)[1])
    return start, end


def today():
    return datetime.now(WORKSPACE_TZ).date()


def load_todos(api_get, workspace, user):
    """Use the member’s native issue visibility for all directly assigned open tasks."""
    offset = 0
    found = {}
    while True:
        params = urlencode({"assignee_id": user, "assignee_types": "member",
                            "sort": "due_date", "direction": "asc", "limit": 100, "offset": offset})
        result = api_get("/api/issues?" + params)
        issues = result["issues"]
        if not isinstance(issues, list) or not isinstance(result["total"], int):
            raise ValueError("invalid issue list")
        for issue in issues:
            if (issue.get("workspace_id"), issue.get("assignee_type"),
                    issue.get("assignee_id")) != (workspace, "member", user):
                continue
            status = issue.get("status_category") or issue.get("status") or ""
            if status in {"done", "closed", "completed", "canceled", "cancelled", "duplicate"} or issue.get("archived_at"):
                continue
            due = issue.get("due_date")
            issue_id = str(uuid.UUID(issue["id"]))
            found[issue_id] = {"id": issue_id, "day": parse_day(due).isoformat() if due else "",
                               "title": issue["title"], "identifier": issue.get("identifier") or "",
                               "status": status, "status_name": issue.get("status_name") or status,
                               "project_id": issue.get("project_id"), "description": issue.get("description") or ""}
        offset += len(issues)
        if not issues or offset >= result["total"]:
            return list(found.values())


def _calendar_db(root):
    return Path(root) / ".personal-calendar" / "meetings.sqlite3"


def load_projects(api_get, workspace):
    projects = {}
    offset = 0
    while True:
        result = api_get("/api/projects?include_archived=true&limit=100&offset=%d" % offset)
        rows = result["projects"]
        for row in rows:
            if row["workspace_id"] == workspace:
                projects[str(uuid.UUID(row["id"]))] = row
        offset += len(rows)
        if not rows or offset >= result["total"]:
            return projects


def linked_tasks(api_get, workspace, ids, required=False):
    tasks = []
    for task_id in ids:
        try:
            issue = api_get("/api/issues/" + task_id)
        except HTTPError as exc:
            if exc.code not in (401, 403, 404):
                raise
            issue = {}
        if issue.get("id") == task_id and issue.get("workspace_id") == workspace:
            tasks.append(issue)
        elif required:
            raise CalendarError("只能关联当前账号可访问的本工作区任务。")
    return tasks


def clean_id(value, message):
    try:
        return str(uuid.UUID(value))
    except (ValueError, AttributeError, TypeError):
        raise CalendarError(message) from None


def _unpack(row):
    row = dict(row)
    details = json.loads(row.pop("details", "{}"))
    row.setdefault("revision", 1)
    # SQLite columns are authoritative, even for extension keys from older writers.
    columns = set(row)
    row.update({"kind": "personal", "project_id": "", "participants": [], "task_ids": [],
                "agenda": "", "preparation": "", "materials_url": "", "minutes": "", "minutes_url": ""})
    row.update({key: value for key, value in details.items() if key not in columns})
    return row


def list_meetings(root, workspace, user, start, end, projects=None):
    path = _calendar_db(root)
    if not path.is_file():
        return []
    with closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'meetings'").fetchone():
            return []
        rows = db.execute(
            """SELECT * FROM meetings WHERE workspace = ? AND day BETWEEN ? AND ?
               ORDER BY day, start, id""",
            (workspace, start.isoformat(), end.isoformat()),
        )
        visible = []
        for row in map(_unpack, rows):
            if ((row["kind"] == "personal" and row["user"] == user)
                    or (row["kind"] == "team" and (row["user"] == user or user in row["participants"]))
                    or (row["kind"] == "project" and row["project_id"] in (projects or {}))):
                visible.append(row)
        return visible


def ensure_detail_columns(db):
    columns = {row[1] for row in db.execute("PRAGMA table_info(meetings)")}
    if "details" not in columns:
        db.execute("ALTER TABLE meetings ADD COLUMN details TEXT NOT NULL DEFAULT '{}'")
    if "revision" not in columns:
        db.execute("ALTER TABLE meetings ADD COLUMN revision INTEGER NOT NULL DEFAULT 1")


def validated_tasks(payload, api_get, workspace):
    task_text = payload.get("tasks", "")
    if not isinstance(task_text, str) or len(task_text) > 3000:
        raise CalendarError("关联待办内容过长。")
    task_ids = []
    for item in re.split(r"[\s,，]+", task_text.strip()):
        if not item:
            continue
        try:
            path = urlsplit(item).path.rstrip("/") if "/issues/" in item else item
        except ValueError:
            raise CalendarError("请填写有效的 Multica 任务链接或 ID。") from None
        task_ids.append(clean_id(path.rsplit("/", 1)[-1], "请填写有效的 Multica 任务链接或 ID。"))
    task_ids = list(dict.fromkeys(task_ids))
    if len(task_ids) > 10:
        raise CalendarError("每场会议最多关联 10 项待办。")
    if task_ids:
        linked_tasks(api_get, workspace, task_ids, required=True)
    return task_ids


class MeetingConflict(CalendarError):
    pass


def meeting_detail(row, user, members, projects, api_get, workspace):
    tasks = linked_tasks(api_get, workspace, row["task_ids"])
    result = {key: row[key] for key in ("title", "day", "start", "end", "location", "agenda",
                                        "preparation", "minutes", "url", "materials_url", "minutes_url")}
    result.update(organizer=members.get(row["user"], ""),
                  participants=[members[uid] for uid in row["participants"] if uid in members],
                  project=projects.get(row["project_id"], {}).get("title", ""),
                  tasks=[{"id": task["id"], "title": task["title"]} for task in tasks])
    if row["user"] == user:
        result.update(revision=row["revision"], can_change_tasks=len(tasks) == len(row["task_ids"]))
    return result


def update_minutes(root, workspace, user, row, payload, api_get):
    if row["user"] != user:
        raise PermissionError("仅登记人可更新纪要。")
    if set(payload) - {"revision", "minutes", "tasks"}:
        raise CalendarError("纪要字段无效。")
    revision = payload.get("revision")
    if type(revision) is not int or revision != row["revision"]:
        raise MeetingConflict("会议已更新，请重新打开。")
    minutes = payload.get("minutes")
    if not isinstance(minutes, str) or len(minutes) > DETAIL_FIELDS["minutes"] or "\x00" in minutes:
        raise CalendarError("纪要内容无效或过长。")
    changes = {"minutes": minutes}
    if "tasks" in payload:
        # Recheck the old links before accepting a replacement after permission changes.
        linked_tasks(api_get, workspace, row["task_ids"], required=True)
        changes["task_ids"] = validated_tasks(payload, api_get, workspace)

    with closing(sqlite3.connect(_calendar_db(root))) as db, db:
        db.execute("BEGIN IMMEDIATE")
        ensure_detail_columns(db)
        key = (workspace, user, row["id"], revision)
        current = db.execute("SELECT details FROM meetings WHERE workspace=? AND user=? AND id=? AND revision=?",
                             key).fetchone()
        if not current:
            raise MeetingConflict("会议已更新，请重新打开。")
        details = json.loads(current[0])
        details.update(changes)
        db.execute("""UPDATE meetings SET details=?, revision=revision+1
                      WHERE workspace=? AND user=? AND id=? AND revision=?""",
                   (json.dumps(details, ensure_ascii=False),) + key)
    return {"revision": revision + 1}


def register_meeting(root, workspace, user, payload, members=None, projects=None, api_get=None,
                     *, schedule_only=False):
    fields = {}
    for key, limit in {**BASE_FIELDS, **DETAIL_FIELDS}.items():
        value = payload.get(key, "")
        if not isinstance(value, str) or len(value.strip()) > limit or "\x00" in value:
            raise CalendarError("登记内容无效或超出长度限制。")
        fields[key] = value.strip()
    fields["id"] = clean_id(fields["id"], "登记编号无效，请刷新日历后重试。")
    parse_day(fields["day"])
    if not fields["title"] or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", fields["start"]):
        raise CalendarError("请填写会议名称和开始时间。")
    if fields["end"] and (not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", fields["end"])
                          or fields["end"] <= fields["start"]):
        raise CalendarError("结束时间应晚于开始时间。")
    for name in ("url", "materials_url", "minutes_url"):
        if not fields[name]:
            continue
        try:
            url = urlsplit(fields[name])
            valid = (url.scheme in {"https", "http"} and url.hostname and not url.username
                     and not url.password and not any(c.isspace() or c == "\\" for c in fields[name]))
        except ValueError:
            valid = False
        if not valid:
            raise CalendarError("会议、材料和纪要链接须为有效的 HTTP 或 HTTPS 地址。")

    kind = fields["kind"] = fields["kind"] or "personal"
    if kind not in MEETING_TYPES:
        raise CalendarError("请选择有效的会议类型。")
    project_id = fields["project_id"]
    if kind == "project" and project_id not in (projects or {}):
        raise PermissionError("请选择当前账号有权访问的课题。")
    if kind != "project":
        fields["project_id"] = ""
    participants = payload.get("participants", [])
    if not isinstance(participants, list) or len(participants) > 100:
        raise CalendarError("参会人选择无效，最多可选择 100 人。")
    participants = list(dict.fromkeys(clean_id(uid, "参会人编号无效。") for uid in participants))
    if any(uid not in (members or {}) for uid in participants):
        raise CalendarError("请选择当前工作区的参会人。")
    if kind == "team" and not (schedule_only and payload.get("revision")) and not set(participants) - {user}:
        raise CalendarError("请为组会至少选择一位参会人。")
    if kind == "personal":
        participants = []
    task_ids = validated_tasks(payload, api_get, workspace)
    revision = payload.get("revision", "")
    if not isinstance(revision, str) or (revision and not re.fullmatch(r"[1-9][0-9]{0,9}", revision)):
        raise CalendarError("会议版本无效，请刷新后重试。")

    path = _calendar_db(root)
    checked_links = set(task_ids)
    if revision and not schedule_only and "tasks" in payload and path.is_file():
        # Verify removed links outside the write transaction. Compare again under lock.
        with closing(sqlite3.connect(path)) as reader:
            reader.row_factory = sqlite3.Row
            prior = reader.execute("SELECT * FROM meetings WHERE workspace=? AND user=? AND id=?",
                                   (workspace, user, fields["id"])).fetchone()
        if prior:
            removed = set(_unpack(prior)["task_ids"]) - checked_links
            if removed:
                if not api_get:
                    raise CalendarError("请重新验证关联任务。")
                linked_tasks(api_get, workspace, removed, required=True)
                checked_links.update(removed)

    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    values = tuple(fields[key] for key in BASE_FIELDS)
    content = {**{key: fields[key] for key in DETAIL_FIELDS},
               "participants": participants, "task_ids": task_ids}
    with closing(sqlite3.connect(path)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS meetings (
            workspace TEXT NOT NULL, user TEXT NOT NULL, id TEXT NOT NULL, title TEXT NOT NULL,
            day TEXT NOT NULL, start TEXT NOT NULL, end TEXT NOT NULL, location TEXT NOT NULL,
            url TEXT NOT NULL, details TEXT NOT NULL DEFAULT '{}', revision INTEGER NOT NULL DEFAULT 1,
            PRIMARY KEY (workspace, user, id)
        ) WITHOUT ROWID""")
        ensure_detail_columns(db)
        db.execute("CREATE INDEX IF NOT EXISTS meetings_by_day ON meetings(workspace, day)")
        db.execute("CREATE INDEX IF NOT EXISTS meetings_by_id ON meetings(workspace, id)")
        matching = db.execute("SELECT * FROM meetings WHERE workspace = ? AND id = ?",
                              (workspace, fields["id"])).fetchall()
        saved = next((row for row in matching if row["user"] == user), None)
        existing = _unpack(saved) if saved is not None else None
        if existing and "tasks" not in payload:
            content["task_ids"] = existing["task_ids"]
        if existing and not schedule_only:
            if "tasks" in payload and not checked_links.issuperset(existing["task_ids"]):
                raise CalendarError("请刷新并重新检查关联任务。")
            content = {**json.loads(saved["details"]), **content}
        details = json.dumps(content, ensure_ascii=False)
        if schedule_only and revision and existing:
            if (kind, project_id) != (existing["kind"], existing["project_id"]):
                raise PermissionError("会议范围已变化。")
            # Retain all fields outside the schedule, including unknown detail keys.
            values = values[:-1] + (saved["url"],)
            details = saved["details"]
        if saved is None:
            if revision or matching:
                raise PermissionError("当前账号无法保存这场会议。")
            if kind == "project" and projects[project_id].get("archived_at"):
                raise CalendarError("已归档的课题可以查看历史会议，请为新会议选择进行中的课题。")
            db.execute("""INSERT INTO meetings (workspace, user, id, title, day, start, end,
                                               location, url, details)
                          VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", (workspace, user) + values + (details,))
        elif tuple(saved[key] for key in BASE_FIELDS) != values or saved["details"] != details:
            if revision != str(saved["revision"]):
                raise CalendarError("会议已更新，请刷新详情后重试。")
            if (kind, fields["project_id"]) != (existing["kind"], existing["project_id"]):
                raise CalendarError("已登记会议的类型和所属课题不可更改。")
            db.execute("""UPDATE meetings SET title = ?, day = ?, start = ?, end = ?, location = ?,
                          url = ?, details = ?, revision = revision + 1
                          WHERE workspace = ? AND user = ? AND id = ?""",
                       values[1:] + (details, workspace, user, fields["id"]))
    return {"id": fields["id"], "day": fields["day"]}


def _day_link(day, view, meeting="", *, period="", project="", status=""):
    params = {"day": day.isoformat(), "view": view}
    params.update({key: value for key, value in (("period", period), ("project", project), ("status", status))
                   if value})
    if meeting:
        params["meeting"] = meeting
    return escape(PAGE + "?" + urlencode(params), quote=True)


def _external_link(url, label):
    return ('<a href="%s" rel="noopener noreferrer" target="_blank">%s</a>'
            % (escape(url, quote=True), escape(label))) if url else ""


def _task_url(slug, task_id):
    return "/%s/issues/%s" % (quote(slug, safe=""), task_id)


def _meeting_detail(item, day, view, members, projects, tasks, slug):
    names = "、".join(members[uid] for uid in item["participants"] if uid in members)
    project = projects.get(item["project_id"], {}).get("title", "")
    start = item["day"] + " " + item["start"]
    if item["end"]:
        start += "–" + item["end"]
    fields = [("时间", start), ("组织者", members.get(item["user"], "原登记人")),
              ("所属课题", project), ("参会人", names), ("地点", item["location"])]
    facts = "".join("<div><dt>%s</dt><dd>%s</dd></div>" % (label, escape(value))
                    for label, value in fields if value)

    def section(label, text="", links="", blank=""):
        paragraphs = f'<p class="meeting-copy">{escape(text)}</p>' if text else ""
        body = paragraphs + links or (f'<p class="no-events">{blank}</p>' if blank else "")
        return f'<section class="detail-section"><h3>{label}</h3>{body}</section>' if body else ""

    task_items = "".join('<li><a href="%s" target="_top">%s</a></li>'
                         % (_task_url(slug, task["id"]), escape(task["title"])) for task in tasks)
    return f'''<section class="panel meeting-detail" aria-labelledby="meeting-detail-title">
<a href="{_day_link(day, view)}">返回当天日程</a>
<p class="meeting-kind">{MEETING_TYPES[item["kind"]]}</p>
<h2 id="meeting-detail-title">{escape(item["title"])}</h2><dl>{facts}</dl>
{_external_link(item["url"], "打开会议链接")}
{section("会议议程", item["agenda"], blank="暂未填写议程。")}
{section("会前准备与材料", item["preparation"], _external_link(item["materials_url"], "打开会前材料"))}
{section("会议纪要", item["minutes"], _external_link(item["minutes_url"], "打开纪要"), blank="暂未关联纪要。")}
{section("关联待办", links=f"<ul>{task_items}</ul>" if task_items else "", blank="暂无可查看的关联待办。")}
</section>'''


def _meeting_form(day, members, projects, user, item=None, tasks=()):
    editing = item is not None
    values = item or {**dict.fromkeys(BASE_FIELDS, ""), **dict.fromkeys(DETAIL_FIELDS, ""),
                      "id": str(uuid.uuid4()), "day": day.isoformat(), "kind": "personal",
                      "revision": "", "participants": []}

    def field(name, label, input_type="text", required=False):
        value = escape(values[name], quote=True)
        limit = {**BASE_FIELDS, **DETAIL_FIELDS}[name]
        options = " required" if required else ""
        return (f'<label for="meeting-{name}">{label}</label><input id="meeting-{name}" type="{input_type}" '
                f'name="{name}" value="{value}" maxlength="{limit}"{options}>')

    def area(name, label):
        text = escape(values[name])
        return (f'<label for="meeting-{name}">{label}</label>'
                f'<textarea id="meeting-{name}" name="{name}" rows="3" maxlength="{DETAIL_FIELDS[name]}">{text}</textarea>')

    def option(key, label, selected=False):
        state = " selected" if selected else ""
        return f'<option value="{escape(key, quote=True)}"{state}>{escape(label)}</option>'

    kind_options = "".join(option(key, label, key == values["kind"]) for key, label in MEETING_TYPES.items())
    project_options = option("", "请选择课题") + "".join(
        option(key, project["title"], key == values["project_id"])
        for key, project in sorted(projects.items(), key=lambda pair: pair[1]["title"])
        if not project.get("archived_at") or key == values["project_id"]
    )
    people_options = "".join(option(uid, name, uid in values["participants"])
                             for uid, name in sorted(members.items(), key=lambda pair: pair[1]) if uid != user)
    heading = "编辑会议" if editing else "登记会议"
    locked = " disabled" if editing else ""
    state = f'<input type="hidden" name="revision" value="{values["revision"]}">' if editing else ""
    if editing:
        state += '<input type="hidden" name="kind" value="%s"><input type="hidden" name="project_id" value="%s">' % (
            escape(values["kind"], quote=True), escape(values["project_id"], quote=True))
    task_values = escape("\n".join(task["id"] for task in tasks))
    task_disabled = " disabled" if item and len(tasks) < len(item["task_ids"]) else ""
    task_hint = '<p class="field-hint">有待办暂不可查看，原关联会保留。</p>' if task_disabled else ""
    return f'''<dialog class="panel register meeting-dialog" id="meeting-registration"
aria-labelledby="meeting-form-title"><h2 id="meeting-form-title">{heading}</h2>
<form id="meeting-form" action="{API}" method="post">
<input type="hidden" name="id" value="{values["id"]}">{state}
{field("title", "会议名称", required=True)}
<label for="meeting-kind">会议类型</label><select id="meeting-kind" name="kind"{locked}>{kind_options}</select>
<div id="project-field" hidden><label for="meeting-project">所属课题</label>
<select id="meeting-project" name="project_id"{locked}>{project_options}</select></div>
{field("day", "日期", "date", True)}
<div class="times"><div>{field("start", "开始时间", "time", True)}</div>
<div>{field("end", "结束时间", "time")}</div></div>
{field("location", "地点")}{field("url", "会议链接", "url")}
<div id="participants-field" hidden><label for="meeting-participants">参会人</label>
<select id="meeting-participants" name="participants" multiple size="4" aria-describedby="participants-hint">{people_options}</select>
<p class="field-hint" id="participants-hint"></p></div>
{area("agenda", "会议议程")}{area("preparation", "会前准备")}{field("materials_url", "会前材料链接", "url")}
<details class="meeting-followup"><summary>会议纪要与关联待办</summary>
{area("minutes", "会议纪要")}{field("minutes_url", "纪要链接", "url")}
<label for="meeting-tasks">关联任务链接或 ID</label>
<textarea id="meeting-tasks" name="tasks" rows="2" maxlength="3000" placeholder="每行一项"{task_disabled}>{task_values}</textarea>
{task_hint}
</details>
<p id="form-message" role="status" aria-live="polite"></p>
<div class="meeting-dialog-actions"><button type="button" class="nav-button" data-close-meeting>取消</button>
<button type="submit">保存会议</button></div></form>
</dialog>'''


def render(day, deadlines, meetings, slug, deadline_error=False, *, view="all", user="",
           members=None, projects=None, selected=None, tasks=(), projects_error=False,
           period="week", project="", status=""):
    members, projects = members or {}, projects or {}
    now = today()
    first, last = month_range(day)
    statuses = {item["status"]: item["status_name"] for item in deadlines if item["status"]}
    deadlines = [item for item in deadlines
                 if (not project or item["project_id"] == project) and (not status or item["status"] == status)]
    meeting_days, task_days = defaultdict(list), defaultdict(list)
    for item in meetings:
        if not project or item["project_id"] == project:
            meeting_days[item["day"]].append(item)
    for item in deadlines:
        task_days[item["day"]].append(item)

    def link(value=day, mode="day", meeting=""):
        return _day_link(value, view, meeting, period=mode, project=project, status=status)

    def cell(number):
        if not number:
            return '<td class="empty"></td>'
        value = day.replace(day=number)
        key = value.isoformat()
        marks = (("deadline", len(task_days[key]) if view != "meetings" else 0),
                 ("meeting", len(meeting_days[key]) if view != "deadlines" else 0))
        dots = "".join(f'<i class="{kind}" aria-hidden="true"></i>' for kind, count in marks if count)
        count = sum(count for _, count in marks)
        classes = (" selected" if value == day and period == "day" else "") + (" today" if value == now else "")
        selected_attr = ' aria-current="date"' if value == day and period == "day" else ""
        return (f'<td class="day{classes}"><a href="{link(value)}" aria-label="{key}，{count} 项工作"{selected_attr}>'
                f'<b>{number}</b><span class="dots">{dots}</span></a></td>')

    weeks = "".join("<tr>" + "".join(cell(number) for number in week) + "</tr>"
                    for week in calendar.Calendar().monthdayscalendar(day.year, day.month))
    weekdays = "".join(f'<th scope="col">{weekday}</th>' for weekday in "一二三四五六日")

    def task_card(item):
        project_name = projects.get(item["project_id"], {}).get("title") or (
            "所属课题暂不可查看" if item["project_id"] else "无所属课题")
        meta = " · ".join(part for part in (item["identifier"], project_name, item["status_name"],
                                          item["day"] or "未设截止日") if part)
        body = escape(item["description"]) or "原任务暂无工作说明。"
        url = _task_url(slug, item["id"])
        return (f'<li class="deadline"><span>{escape(meta)}</span><strong>'
                f'<a href="{url}" target="_top">{escape(item["title"])}</a></strong>'
                f'<details><summary>工作内容</summary><div class="meeting-copy">{body}</div></details></li>')

    def meeting_card(item, value):
        time_range = item["start"] + ("–" + item["end"] if item["end"] else "")
        info = " · ".join(part for part in (time_range, MEETING_TYPES[item["kind"]], item["location"]) if part)
        return (f'<li class="meeting"><span>{escape(info)}</span><strong>'
                f'<a href="{link(value, meeting=item["id"])}">{escape(item["title"])}</a></strong></li>')

    late = sorted((item for item in deadlines if item["day"] and item["day"] < now.isoformat()),
                  key=lambda item: (item["day"], item["title"]))
    undated = sorted(task_days[""], key=lambda item: item["title"])
    titles = {"week": "未来 7 天", "day": day.isoformat(), "overdue": "已逾期", "undated": "未设截止日"}
    agenda = []
    if selected:
        agenda.append(_meeting_detail(selected, day, view, members, projects, tasks, slug))
    elif period in ("overdue", "undated"):
        agenda.append("<ul>" + "".join(task_card(item) for item in (late if period == "overdue" else undated)) + "</ul>"
                      if (late if period == "overdue" else undated) else '<p class="no-events">没有符合条件的待办。</p>')
    else:
        days = [now + timedelta(days=offset) for offset in range(7)] if period == "week" else [day]
        for value in days:
            key = value.isoformat()
            cards = []
            if view != "deadlines":
                cards.extend(meeting_card(item, value) for item in meeting_days[key])
            if view != "meetings":
                cards.extend(task_card(item) for item in task_days[key])
            if cards or period == "day":
                body = "<ul>" + "".join(cards) + "</ul>" if cards else '<p class="no-events">当天没有符合条件的事项。</p>'
                agenda.append(f'<section class="agenda-day"><h3>{value.month} 月 {value.day} 日</h3>{body}</section>')
        if not agenda:
            agenda.append('<p class="no-events">未来 7 天没有符合条件的事项。</p>')

    def month_button(value, label, arrow):
        return f'<a class="nav-button" href="{link(value)}" aria-label="{label}">{arrow}</a>' if value else ""

    previous = (first - timedelta(days=1)).replace(day=1) if first != date.min else None
    following = last + timedelta(days=1) if last != date.max else None
    prev_link = month_button(previous, "上个月", "‹")
    next_link = month_button(following, "下个月", "›")
    warning = '<p class="warning" role="status">待办暂时无法读取，已登记的会议仍可查看。</p>' if deadline_error else ""
    if projects_error:
        warning += '<p class="warning" role="status">课题暂时无法读取，仍可查看个人会议和组会。</p>'
    week_link = _day_link(now, "all" if period in {"overdue", "undated"} else view,
                          period="week", project=project, status=status)
    period_tabs = "".join(f'<a class="nav-button" href="{week_link if mode == "week" else link(day, mode)}" '
                          f'aria-current="{"page" if mode == period else "false"}">{label}</a>'
                          for mode, label in (("week", "未来 7 天"), ("overdue", f"已逾期 {len(late)}"),
                                              ("undated", f"未设截止日 {len(undated)}")))

    def option(key, label, selected_key):
        return f'<option value="{escape(key, quote=True)}"{" selected" if key == selected_key else ""}>{escape(label)}</option>'

    fields = (("view", "事项类型", view, VIEWS),
              ("project", "所属课题", project, {"": "全部课题", **{key: row.get("title") or "未命名课题"
                                                            for key, row in projects.items()}}),
              ("status", "任务状态", status, {"": "全部状态", **statuses}))
    selectors = "".join(f'<label>{label}<select name="{key}">'
                        + "".join(option(v, t, chosen) for v, t in choices.items()) + "</select></label>"
                        for key, label, chosen, choices in fields)
    editable = selected if selected and selected["user"] == user else None
    form = _meeting_form(day, members, projects, user, editable, tasks) if not selected or editable else ""
    register_link = _day_link(day, "meetings") + "#meeting-registration" if selected else "#meeting-registration"
    open_dialog = ' data-open-meeting aria-haspopup="dialog"' if not selected else ""
    if editable:
        agenda.append('<button type="button" class="nav-button meeting-edit" data-open-meeting '
                      'aria-haspopup="dialog">编辑会议</button>')
    action = f'<a class="new-meeting" href="{register_link}"{open_dialog}>登记会议</a>'
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>我的待办 · 工作台</title>
<style>{STYLE}{TODO_STYLE}{workbench.STYLE}</style></head><body><main class="wb">
{workbench.header("calendar", slug, user, action)}
{warning}<nav class="view-tabs" aria-label="待办范围">{period_tabs}<span style="align-self:center;margin-left:auto;color:var(--board-muted);font-size:12px">北京时间</span></nav>
<form class="todo-filters" method="get" action="{PAGE}">
<input type="hidden" name="day" value="{day.isoformat()}"><input type="hidden" name="period" value="{period}">
{selectors}<button type="submit">筛选</button></form>
<div class="layout">
<section class="panel agenda" aria-labelledby="agenda-title"><h2 id="agenda-title">{titles[period]}</h2>
{"".join(agenda)}</section>
<aside class="column"><section class="panel month" aria-labelledby="month-title">
<div class="month-head"><h2 id="month-title">{day.year} 年 {day.month} 月</h2>
<nav aria-label="月份切换">{prev_link}<a class="nav-button" href="{link(now)}">今天</a>{next_link}</nav></div>
<div class="legend"><span class="deadline">任务截止</span><span class="meeting">会议</span></div>
<table aria-labelledby="month-title"><thead><tr>{weekdays}</tr></thead><tbody>{weeks}</tbody></table>
</section></aside></div>{form}</main><script>{FORM_SCRIPT}</script></body></html>"""


TODO_STYLE = """
.todo-filters{display:flex;flex-wrap:wrap;align-items:end;gap:8px;margin:0 0 14px}
.todo-filters select{min-width:110px}.todo-filters button{padding:6px 12px;margin-bottom:2px}
.agenda-day{margin-top:14px}.agenda-day h3{font-size:14px;margin:0}.agenda details{margin-top:3px}
.agenda details summary{cursor:pointer;color:var(--board-accent)}
.agenda details .meeting-copy{margin:7px 0 2px;overflow-wrap:anywhere}
.month td{height:42px}.month .day a{text-align:center;padding:3px 1px}
.dots{display:flex;justify-content:center;gap:4px;margin:3px 0;min-height:5px}
.dots i{width:5px;height:5px;border-radius:50%;background:var(--event-ink)}
.meeting-dialog{width:min(660px,calc(100% - 24px));max-height:calc(100dvh - 32px);padding:20px;overflow:auto}
.meeting-dialog::backdrop{background:#132d26a6}
.meeting-dialog-actions{position:sticky;bottom:-20px;display:flex;justify-content:flex-end;gap:8px;
background:white;border-top:1px solid var(--board-line);margin-top:12px;padding:10px 0}
.meeting-dialog-actions button{margin:0;width:auto}
.meeting-dialog-actions .nav-button,.meeting-edit{background:white;border-color:var(--board-line);color:var(--ink)}
.meeting-edit{margin-top:12px}
@media(max-width:780px){.column{grid-template-columns:1fr}.month{max-width:360px}.register{max-width:none}}
"""


STYLE = """
*{box-sizing:border-box} :root{--board-accent:#146854;--board-muted:#566761;--board-line:#dce6e0;
--board-width:1440px;--board-gutter:clamp(12px,3vw,36px);--ink:#1d342e;--paper:#fff}
body{margin:0;background:#f4f7f3;color:var(--ink);font:14px/1.5 "PingFang SC","Microsoft YaHei",system-ui,sans-serif}
main{max-width:var(--board-width);margin:auto;padding:0 var(--board-gutter) 32px}
a{color:var(--board-accent)} :is(a,button,input,select,textarea,summary):focus-visible{outline:2px solid #10715b;outline-offset:2px}
.hero{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:24px 0 19px}
h1,h2,p{margin:0} h1{font-size:clamp(26px,5vw,34px);line-height:1.25} h2{font-size:18px}
.hero p,.no-events{color:var(--board-muted);margin-top:5px}
.layout{display:grid;grid-template-columns:minmax(0,1fr) minmax(230px,315px);gap:16px;align-items:start}
.column{display:grid;gap:14px;min-width:0}.panel{background:var(--paper);border:1px solid var(--board-line);border-radius:12px;overflow:hidden}
.month-head{display:flex;justify-content:space-between;align-items:center;gap:8px;padding:15px 17px 5px}
.month-head nav{display:flex;gap:5px;align-items:center;flex-shrink:0}
.nav-button,.new-meeting,button{display:inline-block;text-decoration:none;border:1px solid var(--board-line);border-radius:7px;
background:var(--paper);padding:5px 10px;color:var(--ink);text-align:center;font:inherit}
.nav-button:hover{background:#eef6f0}.new-meeting,button{background:#146854;color:white;border-color:#146854;padding:8px 13px;white-space:nowrap}
.view-tabs{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:12px}
.view-tabs [aria-current=page]{background:#edf6f0;border-color:#a8cbbc;color:var(--board-accent);font-weight:600}
.legend{display:flex;gap:12px;padding:7px 17px 11px;font-size:12px;color:var(--board-muted)}
.legend span::before{content:"";display:inline-block;width:7px;height:7px;background:var(--event-ink);border-radius:50%;margin-right:5px}
.deadline{--event-bg:#e5f3eb;--event-ink:#145f4c}.meeting{--event-bg:#f8eddf;--event-ink:#80501f}
table{width:100%;border-collapse:collapse;table-layout:fixed} th{padding:8px 0;color:var(--board-muted);font-size:12px;background:#f6f9f6}
td{vertical-align:top;height:100px;border-top:1px solid var(--board-line);border-right:1px solid var(--board-line)}
td:last-child{border-right:0}.empty{background:#fafbf9}.day a{display:block;height:100%;padding:6px;text-decoration:none;color:var(--ink)}
.day a:hover,.day.selected{background:#eff8f1}.day.selected a{box-shadow:inset 0 0 0 2px var(--board-accent)}
.day.today b{background:#146854;color:#fff}.day b{display:inline-grid;min-width:23px;height:23px;place-items:center;border-radius:50%;font-size:12px}
.chips{display:grid;gap:3px;margin-top:3px}.chip{display:block;background:var(--event-bg);color:var(--event-ink);
padding:2px 4px;border-radius:4px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:11px}
.more{font-size:11px;color:var(--board-muted);line-height:1}.agenda,.register,.meeting-detail{padding:15px}
.agenda ul{list-style:none;padding:0;margin:9px 0 0;display:grid;gap:7px}.agenda li{border-left:3px solid var(--event-ink);background:var(--event-bg);
padding:7px 9px;border-radius:4px;display:grid;gap:2px;overflow-wrap:anywhere}
.agenda li span{color:var(--event-ink);font-size:12px}.agenda a{font-weight:600}
form{margin-top:8px}label{display:block;margin:5px 0 2px;color:#3e554c;font-size:13px}
input,select,textarea{width:100%;min-width:0;border:1px solid #cbd9d0;background:#fbfdfb;color:var(--ink);border-radius:6px;padding:6px 8px;font:inherit}
textarea{min-height:3rem;resize:vertical}
.field-hint,.meeting-kind{font-size:12px;color:var(--board-muted);margin-top:5px}
.meeting-detail{overflow-wrap:anywhere}
.meeting-detail dl{margin:10px 0}
.meeting-detail dl div{display:grid;grid-template-columns:64px minmax(0,1fr);gap:6px;padding:2px 0}
.meeting-detail dt{color:var(--board-muted)} .meeting-detail dd{margin:0}
.detail-section{margin-top:12px;padding-top:10px;border-top:1px solid var(--board-line)}
.detail-section h3{font-size:14px;margin:0 0 4px}.meeting-copy{white-space:pre-wrap}
.meeting-followup{margin-top:10px}.meeting-followup summary{cursor:pointer;color:var(--board-accent)}
.times{display:grid;grid-template-columns:1fr 1fr;gap:8px}.register button{margin-top:10px;cursor:pointer;width:100%}
.register button:disabled{opacity:.65}#form-message:not(:empty),.warning{color:#713e17;background:#fff3e5;padding:8px;border-radius:6px;margin-top:6px}
.warning{margin:0 0 12px}#meeting-title{scroll-margin-top:12px}
@media(max-width:780px){.layout{grid-template-columns:1fr}.column{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:540px){.column{grid-template-columns:1fr}.hero{padding:17px 0}
td{height:51px}.day a{padding:3px 2px}.chips{display:flex;align-items:center;justify-content:center;gap:3px}
.day b{display:grid;margin:auto}.chip{font-size:0;padding:0;width:7px;height:7px;background:var(--event-ink);border-radius:50%}}
"""


FORM_SCRIPT = """
const form = document.querySelector('#meeting-form');
const kind = document.querySelector('#meeting-kind');
const dialog = document.querySelector('#meeting-registration');
const submitButton = form?.querySelector('button[type="submit"]');
const cancelButton = dialog?.querySelector('[data-close-meeting]');
function setMeetingFields() {
  const project = kind.value === 'project';
  const personal = kind.value === 'personal';
  const picker = document.querySelector('#meeting-project');
  document.querySelector('#project-field').hidden = !project;
  if (!kind.disabled) {
    picker.disabled = !project;
    picker.required = project;
  }
  document.querySelector('#participants-field').hidden = personal;
  document.querySelector('#meeting-participants').disabled = personal;
  document.querySelector('#participants-hint').textContent = project
    ? '课题会议对有课题访问权限的成员可见。' : '组会对组织者和所选参会人可见。';
}
if (form) {
  function openMeeting() {
    if (dialog.open) return;
    dialog.showModal();
    document.querySelector('#meeting-title').focus();
  }
  document.querySelectorAll('[data-open-meeting]').forEach(button => {
    button.addEventListener('click', event => {
      event.preventDefault();
      openMeeting();
    });
  });
  cancelButton.addEventListener('click', () => dialog.close());
  dialog.addEventListener('cancel', event => {
    if (submitButton.disabled) event.preventDefault();
  });
  if (window.location.hash === '#meeting-registration') openMeeting();
  kind.addEventListener('change', setMeetingFields);
  setMeetingFields();
}
form?.addEventListener('submit', async (event) => {
  event.preventDefault();
  const button = submitButton;
  const message = document.querySelector('#form-message');
  button.disabled = true;
  cancelButton.disabled = true;
  message.textContent = '';
  try {
    const fields = new FormData(form);
    const payload = Object.fromEntries(fields);
    payload.participants = fields.getAll('participants');
    const response = await fetch(form.action, {
      method: 'POST', redirect: 'manual',
      headers: {'Content-Type': 'application/json', 'X-Requested-With': 'pi-calendar'},
      body: JSON.stringify(payload),
    });
    if (response.type === 'opaqueredirect') throw new Error('登录已失效，请刷新页面重新登录。');
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || '会议登记失败。');
    const query = new URLSearchParams({day: result.day, view: 'meetings', meeting: result.id});
    window.location.assign('/docs/calendar?' + query);
  } catch (error) {
    message.textContent = error.message || '保存失败，请重试。';
    button.disabled = false;
    cancelButton.disabled = false;
  }
});
"""
