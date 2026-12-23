"""Shared navigation and visual styles for the two server-rendered workbench views."""
from hashlib import sha256


def preference_key(slug, user):
    return sha256((slug + ":" + user).encode()).hexdigest()[:20]


def header(active, slug, user, actions):
    tabs = (("calendar", "我的待办"), ("projects", "项目进度"))
    links = "".join(
        '<a href="/docs/%s" data-tab="%s"%s>%s</a>' %
        (key, key, ' aria-current="page"' if key == active else "", title)
        for key, title in tabs)
    if slug == "workspace":
        actions = '<a target="_top" href="/workspace/calendar/overview">任务与会议</a>' + actions
    return f"""<header class="wb-header">
      <div class="wb-top"><h1>工作台</h1><div class="wb-actions">{actions}</div></div>
      <nav class="wb-tabs" aria-label="工作台视图" data-scope="{preference_key(slug, user)}">{links}</nav>
    </header><script>{TAB_STATE}</script>"""


# Persist only filters, never meeting drafts, task content, or an arbitrary return URL.
TAB_STATE = """
(() => {
  const nav = document.querySelector('.wb-tabs');
  const allowed = {calendar:['period','day','view','project','status'],projects:['month','mine','project']};
  for (const tab of nav.querySelectorAll('a')) {
    const name = tab.dataset.tab;
    const storageKey = 'pi.workbench.' + nav.dataset.scope + '.' + name;
    const active = tab.hasAttribute('aria-current');
    try {
      const input = new URLSearchParams(active ? location.search : sessionStorage.getItem(storageKey) || '');
      const params = new URLSearchParams();
      for (const field of allowed[name]) if (input.get(field)) params.set(field,input.get(field));
      if (active) sessionStorage.setItem(storageKey,params.toString());
      tab.search = params.toString();
    } catch {}
  }
})();
"""

STYLE = """
:root{color-scheme:light;--wb-accent:#146854;--wb-border:#dce6e0;--wb-ink:#1d342e;--wb-muted:#566761}
body{margin:0;padding:0;background:#f4f7f3;color:var(--wb-ink);font:14px/1.5 "PingFang SC","Microsoft YaHei",system-ui,sans-serif}
main.wb{box-sizing:border-box;max-width:1440px;margin:auto;padding:0 clamp(12px,3vw,36px) 32px}
.wb-header{margin-bottom:18px}
.wb-top,.wb-actions,.wb-tabs{display:flex;align-items:center;flex-wrap:wrap;gap:10px}
.wb-top{justify-content:space-between;padding:24px 0 12px;min-height:44px}
.wb-top h1{font:700 28px/1.3 "PingFang SC","Microsoft YaHei",system-ui,sans-serif;margin:0}
.wb-actions{min-height:39px}
.wb-actions a,.wb-actions label{box-sizing:border-box;display:inline-flex;align-items:center;gap:6px;padding:7px 12px;
  border:1px solid var(--wb-border);border-radius:8px;background:white;color:var(--wb-ink);text-decoration:none;cursor:pointer}
.wb-actions a.new-meeting{background:var(--wb-accent);border-color:var(--wb-accent);color:white}
.wb-actions input{accent-color:var(--wb-accent);margin:0;width:15px;height:15px}
.wb-tabs{border-bottom:1px solid var(--wb-border);gap:24px}
.wb-tabs a{padding:10px 2px;margin-bottom:-1px;text-decoration:none;font-weight:500;font-size:15px;color:var(--wb-muted);border-bottom:3px solid transparent}
.wb-tabs a[aria-current],.wb-tabs a:hover{border-color:var(--wb-accent);color:var(--wb-accent);font-weight:650}
.wb a:focus-visible,.wb input:focus-visible{outline:2px solid var(--wb-accent);outline-offset:2px}
.wb .todo-filters{background:white;border:1px solid var(--wb-border);border-radius:12px;padding:12px 16px}
.wb .todo-filters label,.wb .todo-filters select{min-width:0;max-width:100%}
.wb #pi-gantt-preview{color-scheme:light;--ink:var(--wb-ink);--line:var(--wb-border);--muted:var(--wb-muted);--soft:#f6f9f6;
  font:inherit;border-radius:12px}
.wb #pi-gantt-preview .pg-toolbar{padding:12px 16px}
.wb #pi-gantt-preview button.pg-mode{background:var(--wb-accent);color:white;border-color:var(--wb-accent);padding-inline:12px}
.wb #pi-gantt-preview .pg-active{--mark:var(--wb-accent)}
@media(max-width:520px){.wb-top{padding-top:16px}.wb-top h1{font-size:24px}.wb-actions{gap:6px}.wb-actions a,.wb-actions label{padding:7px 9px}}
"""
