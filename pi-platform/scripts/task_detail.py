"""Read-only task drawer. Only render a small allowlist of Markdown elements."""
from datetime import datetime
from html import escape
import re
from urllib.parse import quote
from uuid import UUID

import personal_calendar
import project_schedule as schedule

STATES = {"todo": "待开始", "backlog": "待安排", "in_progress": "进行中",
          "in_review": "待审核", "done": "已完成", "completed": "已完成",
          "blocked": "阻塞", "started": "进行中", "canceled": "已取消"}


def workflow(issue):
    raw = issue.get("status_name") or schedule.status(issue)
    return STATES.get(raw.lower(), raw or "待确认")


def inline(line):
    safe = escape(line)
    safe = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", safe)
    safe = re.sub(r"`([^`]+)`", r"<code>\1</code>", safe)
    return re.sub(r"\[([^\]]+)\]\((https?://[^\s<>()]+)\)",
                  r'<a href="\2" target="_blank" rel="noopener noreferrer">\1 ↗</a>', safe)


def markdown(text, *, workspace=False):
    output = []
    checklist = re.compile(r"^[-*+]\s+\[([ xX])\]\s*(.*)")
    lines = [line.strip() for line in text.splitlines()]
    done = total = 0
    heading = None
    folded = False

    def finish():
        if heading is not None and total:
            output[heading] = output[heading].replace("</h4>", f"<small>{done}/{total}</small></h4>")

            if workspace:
                output[heading] += f'<progress aria-label="清单完成数量" value="{done}" max="{total}"></progress>'
        if folded:
            output.append("</details>")

    for line in lines:
        title = re.match(r"^#{1,6}\s+(.+)", line)
        item = checklist.match(line)
        if title:
            finish()
            done = total = 0
            folded = workspace and title[1].strip(" ：:") == "会议依据"
            heading = None if folded else len(output)
            if folded:
                output.append("<details><summary>会议依据</summary>")
            else:
                output.append("<h4>" + inline(title[1]) + "</h4>")
        elif item:
            checked = item[1].lower() == "x"
            done += int(checked)
            total += 1
            output.append('<p class="td-check"><input type="checkbox" disabled' +
                          (' checked' if checked else '') + '>' + inline(item[2]) + '</p>')
        elif re.match(r"^[-*+]\s+", line):
            output.append('<p class="td-bullet">• ' + inline(line[2:]) + '</p>')
        elif line and line != "---":
            output.append("<p>" + inline(line) + "</p>")
    finish()
    return "".join(output)


def stamp(value):
    if not value:
        return "暂无记录"
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(
        personal_calendar.WORKSPACE_TZ).strftime("%Y-%m-%d %H:%M")


def panels(issue, comments, members, slug, entries, uploads, archive_status):
    uid = str(UUID(issue["id"]))
    timeline = []
    files = {}
    for row in issue.get("attachments") or []:
        if row.get("issue_id") == uid and row.get("workspace_id") == issue["workspace_id"]:
            files[str(UUID(row["id"]))] = row["filename"]
    for c in comments or []:
        if c.get("issue_id") != uid or c.get("deleted_at"):
            continue
        author = "智能体" if c.get("author_type") == "agent" else members.get(c.get("author_id"), "成员")
        timeline.append((stamp(c.get("created_at")), escape(author), markdown(c.get("content") or "")))
        for row in c.get("attachments") or []:
            if (row.get("comment_id") == c.get("id") and c.get("id")
                    and row.get("workspace_id", issue["workspace_id"]) == issue["workspace_id"]):
                files[str(UUID(row["id"]))] = row["filename"]
    activity = '<p class="pg-context">最近更新 · ' + stamp(issue.get("updated_at")) + '（北京时间）</p>'
    activity += "".join(f'<article><b>{author}</b> · {date}{content}</article>'
                        for date, author, content in sorted(timeline, reverse=True))
    warning = '<p>评论暂时无法读取，请打开原任务查看。</p>' if comments is None else ''
    if not timeline:
        activity += warning or '<p>暂无评论</p>'
    attachments = []
    for aid, name in files.items():
        if not schedule.visible_name(name):
            continue
        preview = f'/{quote(slug,safe="")}/attachments/{aid}/preview'
        attachments.append(f'<article>{escape(name)}<p><a target="_top" href="{preview}">预览</a> · '
                           f'<a download href="/api/attachments/{aid}/download">下载</a></p></article>')
    for name, path in uploads:
        if path[1] not in files:
            attachments.append(schedule.file_link(name, False, path[:-1], {"issue":uid}))
    for name, folder in entries:
        if not name.startswith("."):
            attachments.append(schedule.file_link(name, folder, (), {"issue":uid}))
    listing = "".join("<div>" + item + "</div>" for item in attachments)
    return dict(details=markdown(issue.get("description") or "暂无任务说明。"),
                activity=activity, files=warning + (listing or "<p>暂无附件</p>") + escape(archive_status))
