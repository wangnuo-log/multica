"""Private training plans and feedback for members of the PI workspace."""

from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from html import escape
import json
from pathlib import Path
import re
import sqlite3
from urllib.parse import urlencode
from uuid import UUID, uuid4

from invoice_dashboard import DASHBOARD_THEME_CSS


PAGE = "/docs/members/training"
PLAN = "/docs/api/member-training/plan"
FEEDBACK = "/docs/api/member-training/feedback"
CONTEXT = "/docs/api/member-training/context"
SELF = "/docs/api/member-training/self"
ROUTES = {SELF, PAGE, PLAN, FEEDBACK, CONTEXT}
FIELDS = {
    "role": ("课题组角色", 120), "description": ("角色描述", 1200),
    "stage": ("当前培养阶段", 120), "objectives": ("阶段目标与培养安排", 2400),
}
DATES = {"proposal": "计划开题", "review": "下次阶段考核", "graduation": "预计毕业"}
KINDS = {"milestone": "里程碑", "task": "阶段任务"}
STATUSES = {"todo": "待开始", "doing": "进行中", "done": "已完成"}
MAX_STEPS = 20
TZ = timezone(timedelta(hours=8))


class TrainingError(ValueError):
    pass


class Conflict(TrainingError):
    pass


def _date(value):
    if value == "":
        return ""
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise TrainingError("请填写有效日期。")
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        raise TrainingError("请填写有效日期。") from None


def clean_plan(payload, clean_text):
    if set(payload) - (set(FIELDS) | set(DATES) | {"steps", "revision"}):
        raise TrainingError("培养规划含有不支持的字段。")
    revision = payload.get("revision")
    if type(revision) is not int or revision < 0:
        raise TrainingError("请刷新后重新编辑培养规划。")
    steps = payload.get("steps", [])
    if not isinstance(steps, list) or len(steps) > MAX_STEPS:
        raise TrainingError("每份规划最多登记 20 项里程碑和阶段任务。")
    plan = {key: clean_text(payload.get(key, ""), limit) for key, (_, limit) in FIELDS.items()}
    plan.update({key: _date(payload.get(key, "")) for key in DATES})
    plan["steps"] = []
    for step in steps:
        if not isinstance(step, dict) or set(step) != {"kind", "title", "due", "status"}:
            raise TrainingError("阶段事项格式无效。")
        kind, status = step["kind"], step["status"]
        if not isinstance(kind, str) or kind not in KINDS or not isinstance(status, str) or status not in STATUSES:
            raise TrainingError("请选择有效的事项类别和进度。")
        title = clean_text(step["title"], 160)
        if not title:
            raise TrainingError("请填写阶段事项名称。")
        plan["steps"].append({"kind": kind, "title": title, "due": _date(step["due"]), "status": status})
    return revision, plan


def clean_feedback(payload, clean_text):
    if set(payload) != {"id", "text"} or not isinstance(payload["id"], str) or len(payload["id"]) != 36:
        raise TrainingError("反馈编号无效，请刷新后重试。")
    try:
        ident = str(UUID(payload["id"]))
    except ValueError:
        raise TrainingError("反馈编号无效，请刷新后重试。") from None
    text = clean_text(payload["text"], 2000)
    if not text:
        raise TrainingError("请填写反馈内容。")
    return ident, text


def _database(root):
    return Path(root) / ".member-training" / "plans.sqlite3"


def _now():
    return datetime.now(TZ).isoformat(timespec="microseconds")


def _init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS plans (
        workspace TEXT NOT NULL, member TEXT NOT NULL, revision INTEGER NOT NULL,
        content TEXT NOT NULL, updated_at TEXT NOT NULL, PRIMARY KEY (workspace, member)
    ) WITHOUT ROWID""")
    db.execute("""CREATE TABLE IF NOT EXISTS feedback (
        workspace TEXT NOT NULL, member TEXT NOT NULL, id TEXT NOT NULL, text TEXT NOT NULL,
        created_at TEXT NOT NULL, PRIMARY KEY (workspace, member, id)
    ) WITHOUT ROWID""")


def read(root, workspace, member):
    record = {"plan": {}, "revision": 0, "updated_at": "", "feedback": []}
    path = _database(root)
    if not path.is_file():
        return record
    with closing(sqlite3.connect(path)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'plans'").fetchone():
            return record
        row = db.execute("SELECT content, revision, updated_at FROM plans WHERE workspace = ? AND member = ?",
                         (workspace, member)).fetchone()
        if row:
            record.update(plan=json.loads(row["content"]), revision=row["revision"], updated_at=row["updated_at"])
        record["feedback"] = [dict(item) for item in db.execute(
            """SELECT text, created_at FROM feedback WHERE workspace = ? AND member = ?
               ORDER BY created_at DESC, id DESC""", (workspace, member))]
        return record


def save_plan(root, workspace, member, revision, plan):
    path = _database(root)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    content = json.dumps(plan, ensure_ascii=False)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        _init(db)
        row = db.execute("SELECT content, revision FROM plans WHERE workspace = ? AND member = ?",
                         (workspace, member)).fetchone()
        current = row[1] if row else 0
        if row and row[0] == content:
            return current
        if revision != current:
            raise Conflict("这份规划已有更新。请刷新后核对最新版本再保存。")
        db.execute("""INSERT INTO plans VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT (workspace, member) DO UPDATE SET revision = excluded.revision,
                    content = excluded.content, updated_at = excluded.updated_at""",
                   (workspace, member, current + 1, content, _now()))
        return current + 1


def add_feedback(root, workspace, member, ident, text):
    path = _database(root)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        _init(db)
        db.execute("INSERT OR IGNORE INTO feedback VALUES (?, ?, ?, ?, ?)",
                   (workspace, member, ident, text, _now()))
        saved = db.execute("SELECT text FROM feedback WHERE workspace = ? AND member = ? AND id = ?",
                           (workspace, member, ident)).fetchone()
        if saved[0] != text:
            raise Conflict("这条反馈已提交。请刷新后填写下一条。")


def _options(options, selected=""):
    return "".join(f'<option value="{escape(key, quote=True)}"'
                   f'{" selected" if key == selected else ""}>{escape(label)}</option>'
                   for key, label in options.items())


def _day_label(stamp):
    return stamp[:16].replace("T", " ") + "（北京时间）"


def _step_editor(step):
    return f'''<div class="step-edit" data-step>
<label class="step-title">事项名称<input name="title" maxlength="160" required value="{escape(step.get("title", ""))}"></label>
<label>类别<select name="kind">{_options(KINDS, step.get("kind", ""))}</select></label>
<label>截止日期<input name="due" type="date" value="{escape(step.get("due", ""))}"></label>
<label>进度<select name="status">{_options(STATUSES, step.get("status", ""))}</select></label>
<button data-remove type="button" class="ghost">移除事项</button></div>'''


def _plan_editor(record, endpoint):
    plan = record["plan"]

    def field(key, multiline=False):
        label, limit = FIELDS[key]
        value = escape(plan.get(key, ""))
        control = (f'<textarea name="{key}" rows="4" maxlength="{limit}">{value}</textarea>' if multiline
                   else f'<input name="{key}" maxlength="{limit}" value="{value}">')
        return f'<label>{label}{control}</label>'

    dates = "".join(f'<label>{label}<input type="date" name="{key}" value="{escape(plan.get(key, ""))}"></label>'
                    for key, label in DATES.items())
    steps = "".join(_step_editor(step) for step in plan.get("steps", []))
    return f'''<details class="panel editor"{"" if record["revision"] else " open"}><summary>维护培养规划</summary>
<form id="plan-form" data-endpoint="{endpoint}" data-limit="{MAX_STEPS}">
<input type="hidden" name="revision" value="{record["revision"]}">
<section class="editor-group" aria-labelledby="plan-role-heading">
<h3 id="plan-role-heading">角色与培养目标</h3>
<div class="plan-fields">
{field("role")}{field("stage")}{field("description", True)}{field("objectives", True)}
</div></section>
<section class="editor-group" aria-labelledby="plan-dates-heading">
<h3 id="plan-dates-heading">关键日期</h3><div class="plan-dates">{dates}</div>
</section>
<section class="editor-group" aria-labelledby="plan-steps-heading">
<div class="editor-group-head"><h3 id="plan-steps-heading">里程碑与阶段任务</h3>
<button type="button" class="ghost" id="add-step">添加阶段事项</button></div>
<div id="steps">{steps}</div>
<template id="step-template">{_step_editor({})}</template>
</section>
<div class="editor-actions"><p role="status"></p><button type="submit">保存培养规划</button></div>
</form></details>'''


def _plan_summary(record):
    plan = record["plan"]
    facts = "".join(f'<div><dt>{label}</dt><dd>{escape(plan[key])}</dd></div>'
                    for key, (label, _) in FIELDS.items() if plan.get(key))
    timeline = [(plan[key], label, "", "") for key, label in DATES.items() if plan.get(key)]
    timeline.extend((step["due"], step["title"], KINDS[step["kind"]], STATUSES[step["status"]])
                    for step in plan.get("steps", []))
    items = "".join(f'<li><time>{escape(due) if due else "日期待定"}</time>'
                    f'<div><strong>{escape(title)}</strong><small>{escape(" · ".join(filter(None, (kind, status))))}</small></div></li>'
                    for due, title, kind, status in sorted(timeline, key=lambda item: item[0] or "9999-12-31"))
    updated = f'<p class="muted">更新于 {_day_label(record["updated_at"])}</p>' if record["updated_at"] else ""
    summary = f"<dl>{facts}</dl>" if facts else '<p class="muted">暂未填写培养目标和角色描述。</p>'
    dates = f'<ol class="timeline">{items}</ol>' if items else '<p class="muted">暂无阶段事项。</p>'
    return f'<section class="panel"><h2>培养规划</h2>{updated}{summary}<h3>培养时间线</h3>{dates}</section>'


def render(viewer, members, target, record, embedded_workspace=""):
    pi = viewer["role"] == "owner"
    selector = ""
    if pi and not embedded_workspace:
        names = {"": "请选择成员", **{uid: member["name"] for uid, member in
                                     sorted(members.items(), key=lambda row: row[1]["name"])}}
        selector = f'''<form class="pick panel" method="get" action="{PAGE}">
<label>选择成员<select name="member">{_options(names, target)}</select></label>
<button type="submit">查看规划</button></form>'''
    if target:
        params = {"member": target}
        if embedded_workspace:
            params["workspace_id"] = embedded_workspace
        query = escape("?" + urlencode(params), quote=True)
        feedback = "".join(f'<article><time>{_day_label(row["created_at"])}</time><p>{escape(row["text"])}</p></article>'
                           for row in record["feedback"]) or '<p class="muted">暂无反馈。</p>'
        form = f'''<form id="feedback-form" data-endpoint="{FEEDBACK}{query}">
<input type="hidden" name="id" value="{uuid4()}">
<label>阶段进展、困难或需要支持的事项<textarea name="text" rows="4" maxlength="2000" required></textarea></label>
<button type="submit">提交反馈</button><p role="status"></p></form>''' if target == viewer["user_id"] else ""
        body = f'''<h2 class="member-name">{escape(members[target]["name"])}</h2>
{_plan_summary(record)}
<details class="panel" id="work-context" data-endpoint="{CONTEXT}{query}"><summary>参与课题与任务量</summary>
<p class="muted">按当前 Multica 账号可访问的课题和任务统计。</p><div id="work-result" role="status"></div></details>
{_plan_editor(record, PLAN + query) if pi else ""}
<section class="panel feedback"><h2>成员反馈</h2>{form}{feedback}</section>'''
    else:
        body = '<p class="muted">选择一位成员即可查看和维护培养规划。</p>'
    header = '''<header class="board-shell board-head"><a href="/docs/members">成员入组</a><h1>成员培养</h1>
<p class="muted">培养规划和反馈仅工作区所有者及记录对应的成员可见。</p></header>'''
    css_class = " embedded" if embedded_workspace else ""
    return f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>成员培养</title>
<style>{DASHBOARD_THEME_CSS}{STYLE}</style></head><body>
{"" if embedded_workspace else header}
<main class="board-shell stack{css_class}">{selector}{body}</main><script>{SCRIPT}</script></body></html>'''


STYLE = """
.stack { display:grid; gap:16px; padding-bottom:32px }
.stack.embedded { padding:16px }
.panel { padding:18px; min-width:0 }
h2,h3,p,dl { margin:0 0 10px } h3 { font-size:15px }
a { color:var(--board-accent); text-underline-offset:3px }
form { display:grid; gap:12px } label { display:grid; gap:4px; min-width:0 }
textarea { resize:vertical } summary { cursor:pointer; font-weight:600 }
details[open] > summary { margin-bottom:12px }
.editor > summary { font-size:16px }
#plan-form { gap:18px }
.editor-group { min-width:0; border-top:1px solid var(--board-line); padding-top:14px }
.editor-group label { color:var(--board-muted); font-size:13px; font-weight:600 }
.editor-group :is(input,select,textarea) { width:100%; min-width:0; font-size:14px; font-weight:400 }
.editor-group-head { display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:8px }
.editor-group-head h3 { margin:0 }
.plan-fields,.plan-dates,.step-edit { display:grid; gap:10px 12px }
.plan-fields { grid-template-columns:repeat(2,minmax(0,1fr)) }
.plan-dates { grid-template-columns:repeat(3,minmax(0,1fr)) }
#steps { display:grid; gap:10px }
#steps:not(:empty) { margin-top:10px }
.step-edit {
  grid-template-columns:minmax(0,2fr) minmax(95px,1fr) minmax(130px,1fr) minmax(95px,1fr) auto;
  align-items:end; padding:12px; border:1px solid var(--board-line); border-radius:10px;
  background:var(--board-bg);
}
.step-edit button { justify-self:end; white-space:nowrap }
.editor-actions {
  position:sticky; bottom:0; z-index:1; display:flex; justify-content:flex-end; align-items:center;
  flex-wrap:wrap; gap:8px 14px; padding:10px 0 4px; border-top:1px solid var(--board-line);
  background:var(--board-surface);
}
.editor-actions p { min-width:0; flex:1 1 190px; overflow-wrap:anywhere }
.editor-actions p:empty { display:none }
.pick { display:grid; grid-template-columns:minmax(0,1fr) auto; align-items:end }
.actions { display:flex; flex-wrap:wrap; gap:10px } .member-name { margin:0 }
dl div { display:grid; grid-template-columns:minmax(110px,150px) 1fr; gap:8px; padding:4px 0 }
dd { margin:0 } dd,.feedback article p { white-space:pre-wrap; overflow-wrap:anywhere }
time,dt,.muted,small { color:var(--board-muted) } small { display:block }
.timeline { list-style:none; margin:0; padding:0 }
.timeline li { display:grid; grid-template-columns:112px 1fr; gap:10px; padding:7px 0; border-top:1px solid var(--board-line) }
.feedback article { margin-top:12px; padding-top:12px; border-top:1px solid var(--board-line) }
[role=status] { margin:0 }
@media(max-width:780px) {
  .step-edit { grid-template-columns:repeat(3,minmax(0,1fr)) }
  .step-title,.step-edit button { grid-column:1 / -1 }
}
@media(max-width:520px) {
  .plan-fields,.plan-dates { grid-template-columns:minmax(0,1fr) }
  .step-edit { grid-template-columns:repeat(2,minmax(0,1fr)) }
  .step-edit button { grid-column:auto }
  .editor-actions button { width:100% }
}
"""


SCRIPT = """
(() => {
  const plan = document.querySelector('#plan-form');
  const feedback = document.querySelector('#feedback-form');
  async function save(form, payload) {
    const status = form.querySelector('[role=status]');
    const button = form.querySelector('button[type=submit]');
    button.disabled = true;
    status.textContent = '保存中…';
    try {
      const response = await fetch(form.dataset.endpoint, {method:'PUT', redirect:'manual',
        headers:{'Content-Type':'application/json','X-Requested-With':'pi-members'}, body:JSON.stringify(payload)});
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.error || '保存失败，请刷新后重试。');
      location.reload();
    } catch (error) {
      status.textContent = error.message;
      button.disabled = false;
    }
  }
  if (plan) {
    const steps = document.querySelector('#steps');
    document.querySelector('#add-step').addEventListener('click', () => {
      if (steps.children.length >= Number(plan.dataset.limit)) {
        plan.querySelector('[role=status]').textContent = '每份规划最多登记 20 项阶段事项。';
        return;
      }
      steps.append(document.querySelector('#step-template').content.cloneNode(true));
      steps.lastElementChild.querySelector('input[name=title]').focus();
    });
    steps.addEventListener('click', event => {
      const button = event.target.closest('[data-remove]');
      if (button) button.closest('[data-step]').remove();
    });
    plan.addEventListener('submit', event => {
      event.preventDefault();
      const data = Object.fromEntries(new FormData(plan));
      const keys = ['role','description','stage','objectives','proposal','review','graduation'];
      const values = Object.fromEntries(keys.map(key => [key, data[key]]));
      const rows = Array.from(steps.querySelectorAll('[data-step]'), row =>
        Object.fromEntries(Array.from(row.querySelectorAll('[name]'), field => [field.name, field.value])));
      save(plan, {...values, revision:Number(data.revision), steps:rows});
    });
  }
  if (feedback) feedback.addEventListener('submit', event => {
    event.preventDefault();
    save(feedback, Object.fromEntries(new FormData(feedback)));
  });
  const context = document.querySelector('#work-context');
  if (context) context.addEventListener('toggle', async () => {
    if (!context.open || context.dataset.loaded) return;
    context.dataset.loaded = 'true';
    const result = document.querySelector('#work-result');
    result.textContent = '正在读取…';
    try {
      const response = await fetch(context.dataset.endpoint);
      if (!response.ok) throw new Error();
      const data = await response.json();
      result.textContent = data.workload === null ? '任务量暂不可用。'
        : '未开始和进行中的任务共 ' + data.workload + ' 项。';
      const list = document.createElement('ul');
      for (const project of data.projects) {
        const row = document.createElement('li');
        const link = document.createElement('a');
        link.href = project.url;
        link.target = '_top';
        link.textContent = project.title;
        row.append(link);
        list.append(row);
      }
      result.append(data.projects.length ? list : document.createTextNode(' 暂无可查看的关联课题。'));
    } catch (error) {
      delete context.dataset.loaded;
      result.textContent = '课题或任务量暂时无法读取，重新展开可重试。';
    }
  });
})();
"""
