"""Workspace member capabilities, self-authored onboarding profiles and matching."""

from collections import Counter
from contextlib import closing
from html import escape
import json
from pathlib import Path
import re
import sqlite3
import unicodedata
from urllib.parse import quote, urlencode

from invoice_dashboard import DASHBOARD_THEME_CSS
from member_training import PAGE as TRAINING_PAGE


PAGE = "/docs/members"
GUIDE = PAGE + "/guide.md"
PROFILE = "/docs/api/member-profile"
TAGS = "/docs/api/member-tags"
DIRECTORY = "/docs/api/member-directory"
TRAINING_TAGS = "/docs/api/member-training/tags"
ROUTES = {PAGE, GUIDE, PROFILE, TAGS, DIRECTORY, TRAINING_TAGS}
ADMINS = {"owner", "admin"}
HUMAN_ROLES = ADMINS | {"member"}
QUESTIONS = (
    ("strengths", "我擅长什么", "例如：用 R 整理数据和做差异分析"),
    ("help", "我能协助什么", "例如：检查统计图、复核表格"),
    ("current", "我正在做什么", "例如：整理某课题的文献与方法笔记"),
    ("goals", "我想学习什么", "例如：练习图表呈现和科研写作"),
)
SECRET = re.compile(r"\b(?:mul|mat|mcn|sk|ghp)[_-][A-Za-z0-9_-]{12,}\b")


class DirectoryError(ValueError):
    pass


def _text(value, limit):
    if (not isinstance(value, str) or len(value) > limit or SECRET.search(value)
            or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", value)):
        raise DirectoryError("内容无效、过长或含有令牌，请检查后重新填写。")
    return value.strip()


def _tag_key(value):
    return unicodedata.normalize("NFKC", value).casefold()


def clean_tags(values):
    if not isinstance(values, list) or len(values) > 16:
        raise DirectoryError("每人最多设置 16 个标签。")
    tags = {}
    for value in values:
        cleaned = " ".join(_text(value, 32).split())
        if cleaned:
            tags.setdefault(_tag_key(cleaned), cleaned)
    return list(tags.values())


def clean_profile(payload):
    fields = {field for field, _, _ in QUESTIONS} | {"skills", "shared"}
    if set(payload) - fields or not isinstance(payload.get("shared", False), bool):
        raise DirectoryError("个人简介含有无效字段。")
    result = {field: _text(payload.get(field, ""), 400) for field, _, _ in QUESTIONS}
    result["skills"] = clean_tags(payload.get("skills", []))
    result["shared"] = payload.get("shared", False)
    return result


def _db_path(root):
    return Path(root) / ".member-directory" / "members.sqlite3"


def records(root, workspace):
    path = _db_path(root)
    if not path.is_file():
        return {}
    with closing(sqlite3.connect(path)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name = 'members' AND type = 'table'").fetchone():
            return {}
        rows = db.execute("SELECT user_id, tags, profile FROM members WHERE workspace = ?", (workspace,))
        return {user: {"tags": json.loads(tags), "profile": json.loads(profile)}
                for user, tags, profile in rows}


def tags_for_member(root, workspace, user):
    path = _db_path(root)
    if not path.is_file():
        return []
    with closing(sqlite3.connect(path)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name = 'members' AND type = 'table'").fetchone():
            return []
        row = db.execute("SELECT tags FROM members WHERE workspace = ? AND user_id = ?",
                         (workspace, user)).fetchone()
        return json.loads(row[0]) if row else []


def save(root, workspace, user, tags=None, profile=None):
    path = _db_path(root)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS members (
            workspace TEXT NOT NULL, user_id TEXT NOT NULL,
            tags TEXT NOT NULL DEFAULT '[]', profile TEXT NOT NULL DEFAULT '{}',
            PRIMARY KEY (workspace, user_id)
        ) WITHOUT ROWID""")
        column, value = ("tags", tags) if tags is not None else ("profile", profile)
        db.execute(f"""INSERT INTO members (workspace, user_id, {column}) VALUES (?, ?, ?)
                    ON CONFLICT (workspace, user_id) DO UPDATE SET {column} = excluded.{column}""",
                   (workspace, user, json.dumps(value, ensure_ascii=False)))


def load_workload(api_get, workspace, member=None):
    counts = Counter()
    seen = set()
    offset = 0
    while offset < 2000:
        query = {"assignee_types": "member", "status_categories": "unstarted,started",
                 "sort": "created_at", "direction": "desc", "limit": 100, "offset": offset}
        if member:
            query["assignee_id"] = member
        result = api_get("/api/issues?" + urlencode(query))
        rows = result["issues"]
        for item in rows:
            if (item["id"] not in seen and item.get("workspace_id") == workspace
                    and item.get("assignee_type") == "member" and (not member or item.get("assignee_id") == member)
                    and item.get("status_category") in {"unstarted", "started"}):
                counts[item["assignee_id"]] += 1
                seen.add(item["id"])
        offset += len(rows)
        if offset >= result["total"]:
            return counts
        if not rows:
            break
    return None


def candidates(roster, stored, requested, workload, project_members=None):
    rows = []
    needs = {_tag_key(tag) for tag in requested}
    for member in roster:
        user = member["user_id"]
        if member["role"] not in HUMAN_ROLES or (project_members is not None and user not in project_members):
            continue
        data = stored.get(user, {})
        tags = data.get("tags", [])
        profile = data.get("profile", {})
        shared = profile.get("shared", False)
        admin_matches = [tag for tag in tags if _tag_key(tag) in needs]
        self_matches = [tag for tag in profile.get("skills", [])
                        if shared and _tag_key(tag) in needs]
        matches = {_tag_key(tag) for tag in admin_matches + self_matches}
        if needs and not matches:
            continue
        result = {"user_id": user, "name": member["name"], "tags": tags,
                  "matched_admin_tags": admin_matches, "matched_self_tags": self_matches,
                  "match_count": len(matches), "visible_open_tasks": None if workload is None else workload[user]}
        if shared:
            result["self_profile"] = {key: value for key, value in profile.items() if key != "shared"}
        rows.append(result)
    return sorted(rows, key=lambda row: (-row["match_count"], -len(row["matched_admin_tags"]),
                                         row["visible_open_tasks"] or 0, row["name"].casefold(), row["user_id"]))


def guide(workspace, user):
    return f"""# 成员入组引导

管理员开户后，用邮箱和密码登录 Multica。

## 完善本人简介

在「成员入组」填写以下内容。先预览 Markdown，再保存。愿意将简介用于团队分工时，勾选分享选项。

""" + "\n\n".join(f"### {label}\n\n{example}" for _, label, example in QUESTIONS) + f"""

### 我的技能关键词

例如 R、生信、统计分析。管理员标签由工作区管理员维护。生成的 Markdown 也可用于 Multica 原生个人简介。

## 连接个人 super-agent

1. 在 Multica「设置 → 个人访问令牌」为自己的设备创建令牌，保存到个人终端。
2. 用实际站点地址替换 `<Multica站点>`，执行 `multica --server-url <Multica站点> login --token`，按提示输入令牌。
3. 执行下面的只读查询。刚加入时，查询结果可以为空。

```sh
multica --workspace-id {workspace} issue list --assignee-id {user} --limit 5 --output json
```

从课题组提供的 super-agent 技能包安装 `multica-agent-router`，沿用这次登录。
令牌留在个人终端配置里。通过原生设置可撤销旧设备的令牌。
"""


def render(viewer, stored, workspace, slug):
    user = viewer["user_id"]
    profile = stored.get(user, {}).get("profile", {})
    own_tags = stored.get(user, {}).get("tags", [])
    settings = "/" + quote(slug, safe="") + "/settings"
    questions = "".join(
        f'<label>{escape(label)}<textarea name="{key}" rows="2" maxlength="400" placeholder="{escape(example)}">'
        f'{escape(profile.get(key, ""))}</textarea></label>' for key, label, example in QUESTIONS)
    checked = " checked" if profile.get("shared") else ""
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>成员入组</title>
<style>{DASHBOARD_THEME_CSS}{STYLE}</style></head><body>
<header class="board-head board-shell"><div class="top"><div><h1>成员入组</h1>
<p class="meta">{escape(viewer["name"])}</p></div>
<div class="actions"><a href="{TRAINING_PAGE}">成员培养</a><a href="{settings}" target="_top">原生设置</a></div></div></header>
<main class="board-shell"><div class="columns"><div class="stack">
<section class="panel"><h2>我的简介</h2>
<p>管理员标签 · {escape("、".join(own_tags) or "待设置")}</p>
<form id="profile" data-endpoint="{PROFILE}">
<div class="questions">{questions}</div>
<label>我的技能关键词<input name="skills" maxlength="560" value="{escape("，".join(profile.get("skills", [])))}"
placeholder="例如：R，数据清洗"></label>
<label class="share"><input type="checkbox" name="shared"{checked}>允许本工作区成员和助手将这份简介用于分工</label>
<div class="actions"><button type="button" class="ghost" id="preview-button">预览 Markdown</button>
<button type="submit">保存简介</button><span role="status"></span></div>
<div id="profile-markdown" hidden><pre id="preview" tabindex="0"></pre>
<div class="actions"><button type="button" class="ghost" id="copy-preview">复制 Markdown</button>
<a href="{settings}?tab=profile" target="_top">打开原生个人简介</a></div></div></form></section>
</div><section class="panel setup"><h2>连接个人 super-agent</h2>
<ol><li><a href="{settings}?tab=tokens" target="_top">在原生设置创建个人访问令牌</a>。</li>
<li>在个人终端执行下方登录命令，按提示输入令牌。</li>
<li>运行待办查询，验证当前账号的连接。</li></ol>
<pre id="login-command">multica login --token</pre>
<pre>multica --workspace-id {workspace} issue list --assignee-id {user} --limit 5 --output json</pre>
<a href="{GUIDE}" download="成员入组引导.md">下载 Markdown 入组引导</a>
</section></div></main><script>{FORM_SCRIPT}</script></body></html>"""


STYLE = """
main { padding-bottom: 32px }
.columns { display:grid; grid-template-columns:minmax(0,1.8fr) minmax(0,1fr); gap:16px; align-items:start }
.stack, .questions { display:grid; gap:12px }
.questions { grid-template-columns:repeat(2,minmax(0,1fr)) }
.panel { min-width:0; padding:17px }
h2 { margin:0 0 8px; font-size:18px } p { margin:0 0 9px; color:var(--board-muted) }
a { color:var(--board-accent); text-underline-offset:3px }
form { display:grid; gap:12px }
label { display:grid; gap:4px; min-width:0 } textarea { resize:vertical }
.share { display:flex; align-items:baseline; gap:6px }
.actions { display:flex; flex-wrap:wrap; gap:7px; align-items:center }
.setup ol { padding-left:20px }
pre { margin:8px 0; padding:10px; border-radius:8px; background:var(--board-soft); white-space:pre-wrap; overflow-wrap:anywhere }
[role=status] { color:var(--board-accent) }
@media(max-width:760px) { .columns,.questions { grid-template-columns:minmax(0,1fr) } }
"""


FORM_SCRIPT = r"""
(() => {
  const profile = document.getElementById('profile');
  const preview = document.getElementById('preview');
  const tags = value => value.split(/[,，、\n]/).map(text => text.trim()).filter(Boolean);
  const profileData = () => {
    const form = new FormData(profile);
    return {...Object.fromEntries(form), skills:tags(form.get('skills')), shared:form.has('shared')};
  };
  document.getElementById('login-command').textContent = 'multica --server-url "' + location.origin + '" login --token';
  document.getElementById('preview-button').addEventListener('click', () => {
    const data = profileData();
    const sections = Array.from(profile.querySelectorAll('textarea'), field =>
      ['## ' + field.closest('label').firstChild.textContent.trim(), data[field.name] || '（待填写）'].join('\n\n'));
    sections.push('## 我的技能关键词\n\n' + (data.skills.join('、') || '（待填写）'));
    preview.textContent = ['# 我的简介', ...sections].join('\n\n');
    document.getElementById('profile-markdown').hidden = false;
    preview.focus();
  });
  document.getElementById('copy-preview').addEventListener('click', async () => {
    const status = profile.querySelector('[role=status]');
    try {
      await navigator.clipboard.writeText(preview.textContent);
      status.textContent = 'Markdown 已复制。';
    } catch (error) {
      status.textContent = '可选中预览文字手动复制。';
    }
  });
  profile.addEventListener('submit', async event => {
    event.preventDefault();
    const status = profile.querySelector('[role=status]');
    const button = profile.querySelector('button[type=submit]');
    button.disabled = true;
    status.textContent = '保存中…';
    try {
      const response = await fetch(profile.dataset.endpoint, {method:'PUT', redirect:'manual',
        headers:{'Content-Type':'application/json','X-Requested-With':'pi-members'}, body:JSON.stringify(profileData())});
      const result = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(result.error || '保存失败，请刷新页面后重试。');
      status.textContent = '已保存。';
    } catch (error) {
      status.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  });
})();
"""
