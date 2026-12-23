"""Project progress, shared date validation, and issue archive views."""

from collections import defaultdict
from datetime import date
from html import escape
from urllib.parse import quote, urlencode
from uuid import UUID
import re

import personal_calendar


PAGE = "/docs/projects"
TASK = "/docs/projects/task"
DOWNLOAD = "/docs/projects/file"
DETAIL = "/docs/projects/detail"
PREVIEW = "/docs/projects/preview"
BROWSE = "/docs/projects/browse"
ROUTES = {BROWSE, PAGE, TASK, DOWNLOAD, DETAIL, PREVIEW}
TEXT_TYPES = (".py",".r",".rmd",".sh",".js",".ts",".sql",".nf",".md",".txt",".yaml",".yml",
              ".json",".csv",".tsv",".log",".toml",".ipynb",".html",".xml",".css",".wdl",".smk")
NAMES = dict(zip(("01_raw","02_references","03_scripts","04_processed","05_results","06_figures",
                  "07_reports","08_runs","09_archive"),
                 ("原始数据","参考资料","分析脚本","中间数据","分析结果","图表","报告","执行记录","历史版本")))
NAMES.update({"TASK.md":"任务定义","PROGRESS.md":"工作交接","MEMORY.md":"任务记忆","manifest.json":"文件索引"})


def file_link(name, folder, parts, base):
    path = "/".join((*parts, name))
    label = (NAMES[name] + " · " if name in NAMES and not parts else "") + name
    if folder:
        return link(url(TASK, **base, path=path), label+" /")
    download = link(url(DOWNLOAD, **base, path=path), "下载")
    if name.lower().endswith(TEXT_TYPES):
        return link(url(PREVIEW, **base, path=path), label) + "　" + download
    return escape(label) + "　" + download


def preview(issue, parts, stream, size, query):
    raw = stream.read(256*1024)
    back = link(url(TASK, issue=issue["id"], path="/".join(parts[:-1]), **query), "‹ 返回工作目录")
    download = link(url(DOWNLOAD, issue=issue["id"], path="/".join(parts), **query), "下载原件")
    message = "仅显示前 256 KiB" if size > len(raw) else ""
    source = escape(raw.decode("utf-8-sig", "replace"))
    return page(parts[-1], f'<nav>{back} {download}</nav><h1>{escape(parts[-1])}</h1>'
                f'<p>{escape(issue["identifier"])} · {size} 字节 {message}</p>'
                f'<section><pre class="copy">{source}</pre></section>')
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
*{box-sizing:border-box}body{overflow-wrap:anywhere;margin:0;font:15px/1.5 system-ui,sans-serif;background:#f6f8fa;color:#17252c}
main{max-width:1240px;margin:auto;padding:28px}h1{font-size:28px;margin:12px 0}
h2{font-size:18px;margin-top:0}p{margin:8px 0}a{color:#146854}nav,form{display:flex;gap:14px;flex-wrap:wrap;align-items:center}
section,aside{background:white;border:1px solid #dce4e8;border-radius:10px;padding:18px;margin-top:14px;min-width:0}
.quiet{color:#52646d}.scroll{overflow-x:auto}.gantt{min-width:700px}
.row{display:grid;grid-template-columns:minmax(190px,32%) 1fr;gap:12px;align-items:center;padding:6px 0}
.days,.track{display:grid;grid-template-columns:repeat(var(--days),minmax(0,1fr));align-items:center}
.days span{text-align:center;font-size:11px}.track{background:#f0f4f6;min-height:22px;border-radius:4px}
.bar{background:#146877;color:white;border-radius:4px;padding:1px 5px;text-overflow:ellipsis;overflow:hidden;white-space:nowrap}
.bar.done{background:#496557}.split{display:grid;grid-template-columns:minmax(0,1fr) minmax(230px,42%);gap:14px}
.copy{white-space:pre-wrap;overflow-wrap:anywhere}li{overflow-wrap:anywhere;padding:9px 0;border-bottom:1px solid #e3ece7}ul{list-style:none;padding:0}pre{font-size:14px;tab-size:4}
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


def render_task(issue, slug, parts, entries, archive_status, return_query, uploads=(), *, members=None, snapshots=None, scope=""):
    identifier, title = issue.get("identifier") or "", issue["title"]
    issue_id = issue["id"]
    back = link(url(PAGE, **return_query), "返回项目进度")
    native = link(personal_calendar._task_url(slug, issue_id), "在 Multica 打开原任务", top=True)
    base = dict(return_query, issue=issue_id)
    panel = task_panel(issue, members or {}, snapshots or {}, native)
    directory = render_directory(parts, entries, archive_status, base, uploads)
    body = (f'<nav>{back}</nav><h1>{escape(identifier)} {escape(title)}</h1>'
            f'<div class="split workspace"><section aria-label="工作目录" tabindex="0"><h2>工作目录</h2>'
            f'<p class="quiet">只读 · 每 10 秒更新 <button id="refresh" type="button">刷新</button> '
            f'<span id="updated" role="status"></span></p><div id="listing" data-scope="{escape(scope)}">{directory}</div>'
            f'</section>{panel}</div>')
    return page(title, body + (LIVE_DIRECTORY if scope else ""))


def render_directory(parts, entries, archive_status, base, uploads):
    directory = ""
    if parts:
        parent = "/".join(parts[:-1])
        directory = f'<p>{link(url(TASK, **base, path=parent), "返回上级")}</p>'
        directory += f'<p class="quiet">{escape("/".join(parts))}</p>'
    files = "".join("<li>"+file_link(name, folder, parts, base)+"</li>" for name,folder in entries
                    if not name.startswith("."))
    if files:
        directory += f"<ul>{files}</ul>"
    if uploads:
        archived = "".join("<li>"+file_link(name, False, path[:-1], base)+"</li>"
                           for name, path in uploads)
        directory += f"<h3>任务附件</h3><ul>{archived}</ul>"
    if not files and not uploads:
        directory += f"<p>{escape(archive_status or '目录为空。')}</p>"
    return directory


def visible_name(name):
    # Keep private files out of listings, direct links and archived attachments.
    return bool(name and "/" not in name and "\\" not in name and not name.startswith(".")
                and name.casefold() != "manifest.json"
                and not re.search(r"(?:^|[._ -])(?:secrets?|credentials?|private|passwords?|tokens?|api[_-]?keys?|"
                                  r"id_rsa|id_ed25519|env|pem|key|pfx|p12|kdbx|keystore|ssh|aws|gnupg)(?:$|[._ -])"
                                  r"|密钥|私钥|密码|凭据", name, re.I))


LIVE_DIRECTORY = """
<script>
(() => {
  const listing = document.getElementById('listing');
  const url = new URL(location.href);
  url.searchParams.set('listing', '1');
  let pending, stopped = false;
  function clear() {
    stopped = true;
    pending?.abort();
    document.title = '工作目录';
    const main = document.querySelector('main');
    const back = document.createElement('a');
    back.href = '/docs/projects';
    back.textContent = '返回项目进度';
    main.replaceChildren(back, '无法核实当前访问权限，请返回项目进度。');
  }
  async function refresh() {
    if (pending || stopped || document.hidden) return;
    pending = new AbortController();
    const timeout = setTimeout(() => pending.abort(), 10000);
    try {
      const response = await fetch(url, {cache: 'no-store', redirect: 'error', signal: pending.signal});
      if (!response.ok) throw new Error();
      const data = await response.json();
      if (data.scope !== listing.dataset.scope || typeof data.html !== 'string') throw new Error();
      if (stopped) return;
      if (pending.signal.aborted) throw new Error();
      if (data.html !== previous) listing.innerHTML = data.html;
      previous = data.html;
      document.getElementById('updated').textContent = '已更新 ' + new Date().toLocaleTimeString();
    } catch { if (!stopped) clear(); }
    finally { clearTimeout(timeout); pending = undefined; }
  }
  let previous;
  document.getElementById('refresh').onclick = refresh;
  setInterval(refresh, 10000);
  window.addEventListener('pagehide', clear);
  window.addEventListener('pageshow', e => { if (e.persisted) location.reload(); });
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) { pending?.abort(); document.body.hidden = true; }
    else location.reload();
  });
})();
</script>
"""


def task_panel(issue, members, snapshots, native):
    import task_detail

    owner_id = issue.get("assignee_id")
    owner = members.get(owner_id) or ("智能体" if issue.get("assignee_type") == "agent" and owner_id
                                      else "工作区成员" if owner_id else "待确认")
    fields = [("负责人", owner), ("优先级", PRIORITIES.get(issue.get("priority"), "待确认")),
              ("开始日期", issue.get("start_date")), ("截止日期", issue.get("due_date"))]
    meta = "".join(f'<div><dt>{key}</dt><dd>{escape(value or "未设置")}</dd></div>'
                   for key, value in fields)
    status_html = f'<span>{escape(task_detail.workflow(issue))}</span>'
    if issue.get("due_date") and status(issue) not in DONE | CANCELED:
        try:
            days = (personal_calendar.today() - personal_calendar.parse_day(issue["due_date"])).days
            if days > 0:
                status_html += f'<span class="late">已逾期 {days} 天</span>'
        except personal_calendar.CalendarError:
            pass

    def snapshot(name):
        if name not in snapshots:
            return '<p class="quiet">暂无同步记录，请稍后刷新。</p>'
        text, clipped = snapshots[name]
        lines = text.splitlines()
        if lines and lines[0] == '<!-- multica-task-workspace:v1 -->':
            lines = lines[1:]
        content = task_detail.markdown("\n".join(lines)) or '<p>暂无内容</p>'
        if clipped:
            content += '<p>仅展示前 64 KiB。</p>' + link(url(DOWNLOAD, issue=issue["id"], path=name), "下载完整记录")
        return content

    description = task_detail.markdown(issue.get("description") or "暂无任务说明。", workspace=True)
    panes = [("任务详情", f'<div class="badges">{status_html}</div><dl>{meta}</dl>{description}'),
             ("工作进度", snapshot("PROGRESS.md")), ("任务记忆", snapshot("MEMORY.md"))]
    tabs = "".join(f'<input type="radio" name="task-view" id="tab{i}" aria-controls="pane{i}"'
                   f'{" checked" if i == 0 else ""}><label for="tab{i}" id="label{i}">{label}</label>'
                   for i, (label, _) in enumerate(panes))
    contents = "".join(f'<div class="read" id="pane{i}" role="region" tabindex="0" '
                       f'aria-labelledby="label{i}">{content}</div>' for i, (_, content) in enumerate(panes))
    return (f'<aside aria-label="任务信息"><header>{native}</header>'
            f'<div class="views">{tabs}{contents}</div></aside>')


CSS += """
body{background:#f4f7f3;color:#1d342e;font:14px/1.55 system-ui,sans-serif}
main{max-width:1440px;padding:clamp(12px,2.5vw,32px)}
h1{font-size:clamp(21px,2.1vw,28px)}
.workspace{grid-template-columns:minmax(0,3fr) minmax(320px,2fr);gap:18px;align-items:start}
.workspace>section,.workspace>aside{border-radius:14px;border-color:#dce6e0;margin:0}
.workspace>aside{padding:0;overflow:hidden}
.workspace header{display:flex;justify-content:flex-end;padding:12px 18px 4px;font-size:13px}
.workspace header a{text-decoration:none}
.workspace header a:after{content:" ↗"}
.views{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));position:relative}
.views>input{position:absolute;opacity:0;width:1px;height:1px}
.views>label{text-align:center;cursor:pointer;padding:10px 0;color:#566761;border-bottom:2px solid #e4ece7}
.views>input:checked+label{color:#146854;border-color:#146854;font-weight:650}
.views>input:focus-visible+label,.read:focus-visible{outline:2px solid #146854;outline-offset:-3px}
.read{display:none;grid-column:1/-1;padding:18px 20px 24px;min-width:0;line-height:1.7}
#tab0:checked~#pane0,#tab1:checked~#pane1,#tab2:checked~#pane2{display:block}
.badges{display:flex;gap:8px;flex-wrap:wrap}
.badges span{color:#146854;background:#e5f3eb;padding:3px 10px;border-radius:20px;font-weight:600;font-size:13px}
.badges .late{color:#a43830;background:#fff0ec}
.read dl{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px 16px;background:#f5f8f6;padding:12px 14px;border-radius:10px}
.read dt{color:#566761;font-size:12px}.read dd{margin:1px 0 0;font-weight:550}
.read h4,.read summary{font-size:15px;margin:18px 0 6px;padding-top:14px;border-top:1px solid #e3ebe6;font-weight:650}
.read h4:first-child{margin-top:0;border:0;padding-top:0}
.read summary{cursor:pointer;color:#146854}
.read small{float:right;color:#146854;font-variant-numeric:tabular-nums}
.read progress{width:100%;height:7px;display:block;margin:6px 0 12px;accent-color:#146854}
.read p{margin:5px 0}.read input{accent-color:#146854;margin:0 8px 0 0}
@media(min-width:801px) and (min-height:550px){
  main:has(.workspace){height:100dvh;display:flex;flex-direction:column}
  main:has(.workspace)>h1{max-height:16dvh;overflow:auto;flex-shrink:0}
  .workspace{flex:1;min-height:0;grid-template-rows:minmax(0,1fr);align-items:stretch}
  .workspace>section,.read{overflow:auto;overscroll-behavior:contain}
  .workspace>aside{display:flex;flex-direction:column}
  .views{flex:1;min-height:0;grid-template-rows:auto minmax(0,1fr)}
}
@media(max-width:800px){
  .workspace{display:flex;flex-direction:column-reverse;align-items:stretch}
  .read{padding:14px;max-height:58dvh;overflow:auto}
}
"""
