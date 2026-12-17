#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""知识图谱与成果看板的页面生成（无第三方依赖，无 CDN）。

graph_page(data)        文献知识图谱：论文/作者节点、引用与作者关系边，
                        客户端用原生 JS 做力导向布局，点节点看详情，
                        登记/编辑/删除、加引用、写解读都在页面上完成。
achievements_page(data) 成果展示看板：按类型/年份/项目/成员统计 + 逐条明细
                        + 筛选，登记/编辑/删除成果。

数据由 serve_dashboard.py 从 knowledge_store 读出后传入；页面对数据的
所有修改都走 /docs/api/* JSON 接口，改完整页刷新。
"""
import collections
import datetime as dt
import hashlib
import html
import json
import os
from urllib.parse import quote

from invoice_dashboard import DASHBOARD_THEME_CSS, PALETTE
from knowledge_store import (
    PAPER_FILE_LIMIT_MIB, WEB_ARCHIVE_DIR, _doi_key, _key_of, available_paper_pdfs,
    entry_web_sources, paper_http_url, paper_pdf_names,
)
from zotero_archive import attachment_url

ACHIEVE_KINDS = ("论文", "专利", "软著", "报告", "获奖", "其他")
STATUS_HINTS = ("在投", "在审", "已接收", "已发表", "已授权", "进行中", "已完成")

FILTER_KEYS = ("kind", "project", "member", "q")

TRUNC = 26


def _cut(text, limit=TRUNC):
    text = str(text or "")
    return text if len(text) <= limit else text[:limit] + "…"


def _esc(value):
    return html.escape(str(value if value is not None else ""), quote=True)


def _json_for_script(data):
    """嵌进 <script> 的 JSON：转义 < 防止 </script> 截断页面。"""
    text = json.dumps(data, ensure_ascii=False)
    return text.replace("<", "\\u003c")


def _select(name, options, current, all_label="全部"):
    parts = ['<select name="%s"><option value="">%s</option>' % (name, all_label)]
    for opt in options:
        mark = " selected" if opt == current else ""
        parts.append('<option value="%s"%s>%s</option>'
                     % (_esc(opt), mark, _esc(opt)))
    parts.append("</select>")
    return "".join(parts)


def hbars(items, unit=""):
    items = [(str(k), v) for k, v in items if v]
    if not items:
        return '<p class="empty">暂无数据</p>'
    top = max(v for _, v in items) or 1
    rows = []
    for i, (label, value) in enumerate(items):
        pct = value / top * 100
        rows.append(
            '<div class="hbar"><span class="hlabel">%s</span>'
            '<span class="htrack"><span class="hfill" style="width:%.1f%%;background:%s"></span></span>'
            '<span class="hvalue">%s%s</span></div>'
            % (_esc(label), pct, PALETTE[i % len(PALETTE)], value, unit))
    return "".join(rows)


def card(label, value, hint="", prominent=False):
    classes = "card primary" if prominent else "card"
    detail = '<div class="chint">%s</div>' % _esc(hint) if hint else ""
    return ('<div class="%s"><div class="clabel">%s</div><div class="cvalue">%s</div>%s</div>'
            % (classes, _esc(label), _esc(value), detail))


def _stat_tabs(prefix, items):
    tabs, panels = [], []
    for index, (key, label, content) in enumerate(items):
        tab_id = "%s-tab-%s" % (prefix, key)
        panel_id = "%s-panel-%s" % (prefix, key)
        inactive = ' aria-selected="false" tabindex="-1"' if index else ' aria-selected="true" tabindex="0"'
        hidden = " hidden" if index else ""
        tabs.append('<button type="button" id="%s" role="tab" aria-controls="%s"%s>%s</button>'
                    % (tab_id, panel_id, inactive, _esc(label)))
        panels.append('<div id="%s" role="tabpanel" aria-labelledby="%s" tabindex="0"%s>%s</div>'
                      % (panel_id, tab_id, hidden, content))
    return "".join(tabs), "".join(panels)


STAT_TABS_CSS = """
.stat-tabs { display: flex; flex-wrap: wrap; gap: 3px; padding: 3px;
  background: var(--board-soft); border: 1px solid var(--board-line); border-radius: 10px }
.stat-tabs button { border: 0; min-height: 32px; padding: 4px 12px;
  background: transparent; color: var(--board-muted); font-size: 13px }
.stat-tabs button[aria-selected="true"] {
  background: var(--board-surface); color: var(--board-accent); font-weight: 600;
  box-shadow: 0 1px 3px #162b2418;
}
"""

STAT_TABS_SCRIPT = """
document.querySelectorAll('[data-stat-tabs]').forEach(function(list){
  var tabs = Array.from(list.querySelectorAll('[role="tab"]'));
  var key = list.dataset.statTabs;
  function selectTab(selected){
    tabs.forEach(function(tab){
      var active = tab === selected;
      tab.setAttribute('aria-selected', String(active));
      tab.tabIndex = active ? 0 : -1;
      document.getElementById(tab.getAttribute('aria-controls')).hidden = !active;
    });
  }
  function activate(tab){
    selectTab(tab);
    try { sessionStorage.setItem(key, tab.id); } catch(e) {}
  }
  tabs.forEach(function(tab){
    tab.addEventListener('click', function(){ activate(tab); });
  });
  list.addEventListener('keydown', function(event){
    var index = tabs.indexOf(event.target);
    if (index === -1) return;
    switch (event.key) {
      case 'ArrowLeft': index = (index + tabs.length - 1) % tabs.length; break;
      case 'ArrowRight': index = (index + 1) % tabs.length; break;
      case 'Home': index = 0; break;
      case 'End': index = tabs.length - 1; break;
      default: return;
    }
    event.preventDefault();
    activate(tabs[index]);
    tabs[index].focus();
  });
  try {
    var saved = document.getElementById(sessionStorage.getItem(key));
    if (tabs.includes(saved)) selectTab(saved);
  } catch(e) {}
});
"""


H_BAR_CSS = """
.hbar {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(30px, 1.6fr) auto;
  align-items: center;
  gap: 10px;
  padding: 6px 0;
  font-size: 13px;
}
.hlabel { overflow: hidden; text-overflow: ellipsis; white-space: nowrap }
.htrack { background: #edf2ed; border-radius: 8px; height: 8px; overflow: hidden }
.hfill { display: block; height: 100%; border-radius: 8px }
.hvalue { color: var(--board-muted); text-align: right; font-variant-numeric: tabular-nums }
.empty { margin: 0; color: var(--board-muted); font-size: 13px }
"""


FORM_CSS = """
textarea { width: 100%; min-height: 70px; resize: vertical }
dialog h2 { margin: 0 0 14px; font-size: 20px }
dialog .row { display: flex; flex-direction: column; gap: 4px; margin-bottom: 10px;
  font-size: 12px; color: var(--board-muted) }
dialog .actions { display: flex; flex-wrap: wrap; gap: 8px; justify-content: flex-end; margin-top: 14px }
dialog .row2 { display: flex; flex-wrap: wrap; gap: 8px }
dialog .row2 .row { flex: 1 1 150px; min-width: 0 }
"""

# ================================================================ 知识图谱

GRAPH_HTML = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>知识库</title><style>{{CSS}}{{GRAPH_CSS}}</style></head>
<body>
<header class="kb-header board-head board-shell">
  <div class="top">
    <div>
      <h1>知识库</h1>
      <p class="meta">默认知识库</p>
    </div>
    <div class="ctl">
      <button type="button" class="ghost" onclick="kg.openEntry()">新建主题</button>
      <button type="button" class="ghost" onclick="kg.openImport()">导入资料</button>
      {{PDF_BUTTON}}
    </div>
  </div>
  {{OVERVIEW}}
  <div class="kb-toolbar">
    <div class="kg-views" role="group" aria-label="查看模式">
      <button type="button" id="kg-view-list" class="on" aria-pressed="true">阅读</button>
      <button type="button" id="kg-view-graph" aria-pressed="false">知识图谱</button>
    </div>
    <div class="kb-search"><span aria-hidden="true">⌕</span><input id="kg-search" type="search"
      aria-label="搜索知识库" placeholder="搜索标题、关键词或正文"></div>
  </div>
</header>
<main class="kg-layout board-shell" data-view="list">
  <aside class="kb-index" aria-label="知识目录">
    <div class="kb-index-head">
      <h2>目录</h2><span id="kb-count" aria-live="polite"></span>
    </div>
    <div id="kb-filters" class="kb-filters" role="group" aria-label="资料类型">
      <button type="button" data-group="all" aria-pressed="true">全部</button>
      <button type="button" data-group="entry" aria-pressed="false">主题</button>
      <button type="button" data-group="paper" aria-pressed="false">文献</button>
      <button type="button" data-group="keyword" aria-pressed="false">关键词</button>
    </div>
    <nav id="kg-list" class="kg-list" aria-label="匹配资料"></nav>
  </aside>
  <section class="kg-stage" aria-label="知识图谱">
    <div class="kb-graph-filters" id="kb-graph-filters" role="group" aria-label="筛选图谱节点">
      <button type="button" data-graph-type="all" aria-pressed="true">全部</button>
      <button type="button" data-graph-type="paper" aria-pressed="false"><i class="dot p" aria-hidden="true"></i>文献</button>
      <button type="button" data-graph-type="entry" aria-pressed="false"><i class="dot e" aria-hidden="true"></i>主题</button>
      <button type="button" data-graph-type="keyword" aria-pressed="false"><i class="dot k" aria-hidden="true"></i>关键词</button>
      <button type="button" data-graph-type="author" aria-pressed="false"><i class="dot a" aria-hidden="true"></i>作者</button>
    </div>
    <div class="kb-graph-canvas">
      <div class="kb-graph-controls">
        <div class="kb-zoom-controls" role="group" aria-label="图谱缩放">
          <button type="button" class="ghost mini" id="kb-zoom-out" aria-label="缩小图谱" title="缩小" disabled>−</button>
          <button type="button" class="ghost mini" id="kb-zoom-reset" aria-label="恢复原始比例" title="恢复原始比例" disabled>100%</button>
          <button type="button" class="ghost mini" id="kb-zoom-in" aria-label="放大图谱" title="放大">+</button>
          <span id="kb-zoom-status" class="kb-zoom-status" role="status"></span>
        </div>
        <button type="button" class="ghost mini" id="kb-graph-scope" aria-pressed="false">仅看当前关联</button>
      </div>
      <svg id="kg-svg" aria-label="知识关系网络" viewBox="0 0 1200 760" preserveAspectRatio="xMidYMid meet"></svg>
      <p id="kg-empty" class="kg-empty" hidden></p>
    </div>
    <p class="kb-graph-meta" id="kb-graph-count" role="status"></p>
  </section>
  <article class="kg-side" id="kg-detail" tabindex="-1" aria-label="当前资料">
    <div class="kb-empty"><h2>开始整理资料</h2><p>导入文献，或新建一个主题记录读到的内容。</p>
      <button type="button" onclick="kg.openImport()">导入第一份资料</button></div>
  </article>
  <aside class="kb-related" id="kb-related" aria-label="来源与关联" hidden></aside>
</main>

<dialog id="paper-dialog">
  <h2 id="paper-dialog-title">登记文献</h2>
  <form method="dialog" onsubmit="return false">
    <div class="row"><label>标题 *</label><input id="pf-title" maxlength="300"></div>
    <div class="row"><label>作者（逗号分隔）</label><input id="pf-authors" placeholder="张三, 李四"></div>
    <div class="row2">
      <div class="row"><label>年份</label><input id="pf-year" maxlength="4" placeholder="2026"></div>
      <div class="row"><label>期刊 / 会议</label><input id="pf-venue" maxlength="200"></div>
    </div>
    <div class="row"><label>DOI</label><input id="pf-doi" maxlength="200"></div>
    <div class="row"><label>原文网页</label><input id="pf-url" type="url" placeholder="https://…" maxlength="400"></div>
    <div class="row"><label>标签（逗号分隔）</label><input id="pf-tags" maxlength="200" placeholder="转录组, 方法学"></div>
    <div class="row"><label>备注</label><textarea id="pf-notes" maxlength="2000"></textarea></div>
    <div class="actions">
      <button type="button" class="ghost" onclick="kg.closeDialog()">取消</button>
      <button type="button" id="paper-save">保存</button>
    </div>
  </form>
</dialog>

<dialog id="entry-dialog">
  <h2 id="entry-dialog-title">新建词条</h2>
  <form method="dialog" onsubmit="return false">
    <div class="row"><label>标题 *</label><input id="ef-title" maxlength="200"></div>
    <div class="row"><label>标签（逗号分隔）</label><input id="ef-tags" maxlength="200" placeholder="概念, 方法"></div>
    <div class="row"><label>正文（用 [[标题]] 链接其他词条或文献标题，未创建的会自动生成空词条）</label><textarea id="ef-content" maxlength="20000" style="min-height:150px"></textarea></div>
    <div class="actions">
      <button type="button" class="ghost" onclick="kg.closeEntry()">取消</button>
      <button type="button" id="entry-save">保存</button>
    </div>
  </form>
</dialog>

<dialog id="graph-import-dialog" aria-labelledby="graph-import-heading">
  <h2 id="graph-import-heading">导入资料</h2>
  <div class="kb-import-actions">
    {{PDF_ENTRY}}
    <button type="button" class="ghost" onclick="kg.closeImport();kg.openPaper()">手动登记文献</button>
  </div>
  <p class="kb-import-note">在这里预览并保存已有图谱草稿。</p>
  <div class="row"><label for="ki-plan">粘贴「知识图谱助手」生成的 JSON 草稿</label>
    <textarea id="ki-plan" rows="8" placeholder='{"papers":[],"entries":[],"citations":[]}' spellcheck="false"></textarea>
  </div>
  <div class="row"><label for="ki-file">或选择 JSON 文件</label>
    <input id="ki-file" type="file" accept=".json,application/json">
  </div>
  <p id="ki-status" role="status"></p>
  <div id="ki-preview" class="ki-preview" hidden></div>
  <div class="actions">
    <button type="button" class="ghost" onclick="kg.closeImport()">关闭</button>
    <button type="button" id="ki-check">预览</button>
    <button type="button" id="ki-apply" disabled>确认入库</button>
  </div>
</dialog>
{{PDF_DIALOG}}

<script>var DATA = {{DATA}};</script>
<script>
{{STAT_TABS_SCRIPT}}
var kg = (function(){
  var api = {};
  var svg = document.getElementById('kg-svg');
  var NS = 'http://www.w3.org/2000/svg';
  var W = 1200, H = 760;
  var nodes = DATA.nodes, links = DATA.links;
  var byId = Object.create(null); nodes.forEach(function(n){ byId[n.id] = n; });
  var layout = document.querySelector('.kg-layout');
  function rad(n){ return n.type === 'paper' ? 19 : n.type === 'entry' ? 14 : n.type === 'keyword' ? 12 : 10; }

  // ---- wiki 双链渲染：[[标题]] → 可点击链接（未创建的显示为死链样式） ----
  var titleMap = Object.create(null);
  var sourceFiles = new Map();
  nodes.forEach(function(n){
    if (n.type === 'entry' || n.type === 'paper') titleMap[key_of(n.label)] = n.id;
    (n.files || []).forEach(function(file){
      if (!file.url) return;
      pdfNames(file).forEach(function(key){
        if (!sourceFiles.has(key)) sourceFiles.set(key, file);
        else {
          var previous = sourceFiles.get(key);
          if (previous && previous.url.split('/').pop() !== file.url.split('/').pop()) {
            sourceFiles.set(key, null);
          }
        }
      });
    });
  });
  var regexSyntax = '.*+?^$()[]{}|' + String.fromCharCode(92);
  var sourceNames = Array.from(sourceFiles.keys()).sort(function(a, b){ return b.length - a.length; });
  var sourcePattern = sourceNames.length ? new RegExp(sourceNames.map(function(name){
    return Array.from(name, function(ch){
      return regexSyntax.includes(ch) ? String.fromCharCode(92) + ch : ch;
    }).join('');
  }).join('|'), 'gi') : null;

  function key_of(s){ return String(s || '').replace(/\\s+/g, '').toLowerCase(); }
  function sourceLink(url, label){
    var href = esc(url).replace(/"/g, '&quot;');
    return '<a class="wl" href="' + href + '" target="_blank" rel="noopener noreferrer">' +
           esc(label) + '</a>';
  }
  function pdfNames(file){
    return [file.name.toLowerCase(), file.archive_name.toLowerCase()];
  }
  function pdfLink(file){
    var label = file.archive_name;
    if (file.name !== label) label += ' · ' + file.name;
    return file.url ? sourceLink(file.url, label) : '';
  }
  function renderPdfSources(text, localFiles){
    text = String(text || '');
    if (!sourcePattern) return esc(text);
    var cursor = 0, output = '';
    for (var match of text.matchAll(sourcePattern)){
      var name = match[0], start = match.index, end = start + name.length;
      if (/[a-z0-9_.-]/i.test(text.charAt(start - 1)) ||
          /[a-z0-9_.-]/i.test(text.charAt(end))) continue;
      var key = name.toLowerCase();
      var local = (localFiles || []).filter(function(f){ return pdfNames(f).includes(key); });
      var file = local.length === 1 ? local[0] : local.length ? null : sourceFiles.get(key);
      if (!file || !file.url) continue;
      var cue = text.slice(end).match(/^[ (（·：:，,]*(?:PDF *)?第 *([0-9]{1,4}) *页/i);
      var pageUrl = cue && Number(cue[1]) > 0 ? file.url + '#page=' + Number(cue[1]) : file.url;
      output += esc(text.slice(cursor, start)) + sourceLink(pageUrl, name);
      cursor = end;
    }
    return output + esc(text.slice(cursor));
  }
  function externalHttpUrl(value){
    if (!/^https?:\\/\\//i.test(value) || /[\\\\\\s]/.test(value)) return '';
    try {
      var url = new URL(value);
      return url.hostname && !url.username && !url.password ? url.href : '';
    } catch (_) {
      return '';
    }
  }
  function renderSources(text, localFiles){
    text = String(text || '');
    var tokens = /\\[([^\\]\\n]+)\\]\\(<?(https?:\\/\\/[^\\s<>]+?)>?\\)|<(https?:\\/\\/[^\\s<>]+)>|(https?:\\/\\/[^\\s<>"“”‘’（）【】〔〕，。；：、！？]+)/gi;
    var cursor = 0, output = '';
    for (var match of text.matchAll(tokens)){
      var raw = match[4] || '';
      var value = match[2] || match[3] || raw.replace(/[.,;!?)\\]}]+$/, '');
      var url = externalHttpUrl(value);
      if (!url) continue;
      output += renderPdfSources(text.slice(cursor, match.index), localFiles);
      output += sourceLink(url, match[1] || value);
      if (raw) output += esc(raw.slice(value.length));
      cursor = match.index + match[0].length;
    }
    return output + renderPdfSources(text.slice(cursor), localFiles);
  }
  function renderWiki(text, localFiles){
    return String(text || '').split(/(\\[\\[[^\\[\\]]+\\]\\])/).map(function(part){
      var m = part.match(/^\\[\\[([^\\[\\]]+)\\]\\]$/);
      if (!m) return renderSources(part, localFiles);
      var t = m[1].trim();
      var id = titleMap[key_of(t)];
      if (id) return '<a class="wl" href="javascript:void(0)" onclick="kg.select(\\'' + id + '\\')">' + esc(t) + '</a>';
      return '<span class="wl dead" title="词条未创建（保存含此链接的正文后会自动生成）">' + esc(t) + '</span>';
    }).join('');
  }
  function outLinks(id){
    return DATA.links.filter(function(l){ return l.kind === 'wiki' && l.source === id; })
      .map(function(l){ return byId[l.target]; }).filter(Boolean);
  }
  function backLinks(id){
    return DATA.links.filter(function(l){ return l.kind === 'wiki' && l.target === id; })
      .map(function(l){ return byId[l.source]; }).filter(Boolean);
  }
  function linkList(items){
    if (!items.length) return '<span class="muted"> 无</span>';
    return '<ul>' + items.map(function(n){
      return '<li><a href="javascript:void(0)" onclick="kg.select(\\'' + n.id + '\\')">' +
             esc(n.label) + '</a>' + (n.type === 'paper' ? ' <span class="muted">(文献)</span>' : '') + '</li>';
    }).join('') + '</ul>';
  }

  function articleBody(value, files){
    var blocks = [], pending = [], listType = '';
    function flush(){
      if (!pending.length) return;
      if (listType) {
        blocks.push('<' + listType + '><li>' + pending.join('</li><li>') + '</li></' + listType + '>');
      } else {
        blocks.push('<p>' + pending.join('<br>') + '</p>');
      }
      pending = [];
      listType = '';
    }
    String(value || '').split(String.fromCharCode(10)).forEach(function(raw){
      var line = raw.trim();
      var heading = line.match(/^#{1,6} +(.+)/);
      var bullet = line.match(/^[-*+] +(.+)/);
      var numbered = line.match(/^[0-9]+[.)] +(.+)/);
      if (!line || heading) {
        flush();
        if (heading) blocks.push('<h3>' + renderWiki(heading[1], files) + '</h3>');
        return;
      }
      var type = bullet ? 'ul' : numbered ? 'ol' : '';
      if (type !== listType) flush();
      listType = type;
      pending.push(renderWiki((bullet || numbered || [line, line])[1], files));
    });
    flush();
    return '<div class="wiki-body">' + blocks.join('') + '</div>';
  }

  function tagList(n){
    var tags = (n.indexed_tags || []).map(function(tag){
      return '<button type="button" class="kb-tag" data-open="' + esc(tag.id) + '">' + esc(tag.label) + '</button>';
    });
    return tags.length ? '<div class="kb-tags">' + tags.join('') + '</div>' : '';
  }

  function el(tag, attrs){
    var e = document.createElementNS(NS, tag);
    for (var k in attrs) e.setAttribute(k, attrs[k]);
    return e;
  }
  function label_of(n){
    if (n.type === 'author') return n.label;
    return n.label.length > 18 ? n.label.slice(0, 17) + '…' : n.label;
  }

  // ---- 建图元 ----
  svg.appendChild(el('defs', {})).innerHTML =
    '<marker id="arrow" viewBox="0 0 10 10" refX="26" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">' +
    '<path d="M0,0 L10,5 L0,10 z" fill="#94a3b8"/></marker>';
  var edgeG = el('g', {}), nodeG = el('g', {}), labelG = el('g', {});
  svg.appendChild(edgeG); svg.appendChild(nodeG); svg.appendChild(labelG);
  var edges = links.map(function(l){
    var line = el('line', {stroke: l.kind === 'cite' ? '#94a3b8' : l.kind === 'tag' ? '#c7b8a4' : '#dce4e9',
                           'stroke-width': l.kind === 'cite' ? 1.6 : 2});
    if (l.kind === 'cite') line.setAttribute('marker-end', 'url(#arrow)');
    if (l.kind === 'tag') line.setAttribute('stroke-dasharray', '4 4');
    edgeG.appendChild(line);
    return {data: l, line: line};
  });
  var shapes = nodes.map(function(n){
    var r = rad(n);
    var fill = n.type === 'paper' ? '#237865' : n.type === 'entry' ? (n.stub ? '#a5b4fc' : '#6261a4') :
      n.type === 'keyword' ? '#ae653e' : '#b99448';
    var c = el('circle', {r: r, fill: fill, stroke: '#fff', 'stroke-width': 2, style: 'cursor:pointer',
                          tabindex: 0, role: 'button', 'aria-label': n.label});
    c.addEventListener('pointerdown', function(ev){ startDrag(n, ev); });
    c.addEventListener('click', function(){ select(n.id); });
    c.addEventListener('keydown', function(ev){
      if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); select(n.id); }
    });
    nodeG.appendChild(c);
    var t = el('text', {'text-anchor': 'middle', 'font-size': 11, fill: '#334155',
                        style: 'pointer-events:none'});
    labelG.appendChild(t);
    return {node: n, circle: c, text: t, r: r};
  });
  // ---- 布局 ----
  shapes.forEach(function(s, i){
    var a = 2 * Math.PI * i / shapes.length;
    if (s.node.type === 'paper') {
      s.node.x = W/2 + Math.cos(a) * 240; s.node.y = H/2 + Math.sin(a) * 220;
    } else if (s.node.type === 'entry') {
      s.node.x = W/2 + Math.cos(a) * 165; s.node.y = H/2 + Math.sin(a) * 150;
    } else {
      s.node.x = W/2 + Math.cos(a) * 90;  s.node.y = H/2 + Math.sin(a) * 80;
    }
    s.node.vx = 0; s.node.vy = 0; s.node.fixed = false;
  });
  var frames = 0, animation = null;
  function tick(){
    var i, j, a, b, dx, dy, d2, f;
    for (i = 0; i < nodes.length; i++) for (j = i+1; j < nodes.length; j++) {
      a = nodes[i]; b = nodes[j];
      dx = a.x - b.x; dy = a.y - b.y; d2 = dx*dx + dy*dy;
      if (d2 < 1) d2 = 1;
      var rep = (a.type === 'paper' && b.type === 'paper') ? 5200
              : (a.type === 'entry' || b.type === 'entry') ? 3600 : 2600;
      f = rep / d2;
      if (d2 > 250*250) f = 0;
      f = Math.min(f, 6);
      dx = dx / Math.sqrt(d2) * f; dy = dy / Math.sqrt(d2) * f;
      a.vx += dx; a.vy += dy; b.vx -= dx; b.vy -= dy;
    }
    links.forEach(function(l){
      a = byId[l.source]; b = byId[l.target];
      if (!a || !b) return;
      dx = b.x - a.x; dy = b.y - a.y;
      d2 = Math.sqrt(dx*dx + dy*dy) || 1;
      var rest = l.kind === 'cite' ? 130 : (l.kind === 'wiki' ? 110 : 80);
      f = (d2 - rest) * (l.kind === 'cite' ? 0.012 : (l.kind === 'wiki' ? 0.02 : 0.03)) / d2;
      a.vx += dx * f; a.vy += dy * f; b.vx -= dx * f; b.vy -= dy * f;
    });
    nodes.forEach(function(n){
      n.vx += (W/2 - n.x) * 0.012; n.vy += (H/2 - n.y) * 0.018;
      n.vx *= 0.82; n.vy *= 0.82;
      if (!n.fixed && !n.drag) {
        n.x += Math.max(-14, Math.min(14, n.vx));
        n.y += Math.max(-14, Math.min(14, n.vy));
      }
      n.x = Math.max(40, Math.min(W-40, n.x));
      n.y = Math.max(30, Math.min(H-30, n.y));
    });
  }
  function draw(){
    edges.forEach(function(e){
      var a = byId[e.data.source], b = byId[e.data.target];
      if (!a || !b) return;
      var dx = b.x - a.x, dy = b.y - a.y, d = Math.sqrt(dx*dx+dy*dy) || 1;
      var off_a = rad(a) + 3, off_b = rad(b) + 4;
      e.line.setAttribute('x1', a.x + dx/d*off_a); e.line.setAttribute('y1', a.y + dy/d*off_a);
      e.line.setAttribute('x2', b.x - dx/d*off_b); e.line.setAttribute('y2', b.y - dy/d*off_b);
    });
    shapes.forEach(function(s){
      s.circle.setAttribute('cx', s.node.x); s.circle.setAttribute('cy', s.node.y);
      s.text.setAttribute('x', s.node.x); s.text.setAttribute('y', s.node.y + s.r + 13);
      s.text.textContent = label_of(s.node);
    });
  }
  function animate(){
    if (animation === null && frames < 320 && layout.dataset.view === 'graph') {
      animation = requestAnimationFrame(function(){
        animation = null;
        if (layout.dataset.view !== 'graph') return;
        tick();
        draw();
        frames++;
        animate();
      });
    }
  }
  draw();

  // ---- 拖动 ----
  var drag = null;
  function startDrag(n, ev){
    if (ev.button !== 0 || drag || pan) return;
    ev.preventDefault(); ev.stopPropagation();
    drag = {node: n, id: ev.pointerId};
    n.drag = true; frames = 200; animate();
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
    window.addEventListener('pointercancel', onUp);
  }
  function onMove(ev){
    if (!drag || drag.id !== ev.pointerId) return;
    var pt = svgPoint(ev);
    drag.node.x = pt.x; drag.node.y = pt.y;
    draw();
  }
  function onUp(ev){
    if (!drag || drag.id !== ev.pointerId) return;
    drag.node.drag = false;
    drag = null;
    window.removeEventListener('pointermove', onMove);
    window.removeEventListener('pointerup', onUp);
    window.removeEventListener('pointercancel', onUp);
  }
  function svgPoint(ev){
    var point = svg.createSVGPoint();
    point.x = ev.clientX;
    point.y = ev.clientY;
    return point.matrixTransform(svg.getScreenCTM().inverse());
  }

  // ---- 图谱视口：缩放与平移共用 SVG 坐标，节点坐标不变 ----
  var camera = {x: 0, y: 0, scale: 1};
  var zoomOut = document.getElementById('kb-zoom-out');
  var zoomIn = document.getElementById('kb-zoom-in');
  var zoomReset = document.getElementById('kb-zoom-reset');
  var zoomStatus = document.getElementById('kb-zoom-status');
  var pan = null;
  var maxZoom = 4;

  function renderCamera(){
    var width = W / camera.scale, height = H / camera.scale;
    camera.x = Math.max(0, Math.min(W - width, camera.x));
    camera.y = Math.max(0, Math.min(H - height, camera.y));
    svg.setAttribute('viewBox', [camera.x, camera.y, width, height].join(' '));
  }

  function zoomTo(scale, anchor){
    scale = Math.max(1, Math.min(maxZoom, Math.round(scale * 100) / 100));
    if (scale === camera.scale) return;
    var width = W / camera.scale, height = H / camera.scale;
    var x = anchor ? Math.max(0, Math.min(1, (anchor.x - camera.x) / width)) : 0.5;
    var y = anchor ? Math.max(0, Math.min(1, (anchor.y - camera.y) / height)) : 0.5;
    camera.x += x * (width - W / scale);
    camera.y += y * (height - H / scale);
    camera.scale = scale;
    renderCamera();
    svg.toggleAttribute('data-zoomed', scale > 1);
    zoomOut.disabled = zoomReset.disabled = scale === 1;
    zoomIn.disabled = scale === maxZoom;
    zoomReset.textContent = Math.round(scale * 100) + '%';
    zoomStatus.textContent = '图谱缩放比例 ' + zoomReset.textContent;
  }

  zoomIn.addEventListener('click', function(){ zoomTo(camera.scale + 0.25); });
  zoomOut.addEventListener('click', function(){ zoomTo(camera.scale - 0.25); });
  zoomReset.addEventListener('click', function(){ zoomTo(1); });
  svg.addEventListener('wheel', function(ev){
    if (!(ev.ctrlKey || ev.metaKey) || drag || pan) return;
    ev.preventDefault();
    var delta = ev.deltaY * (ev.deltaMode === 0 ? 1 : ev.deltaMode === 1 ? 16 : svg.clientHeight);
    zoomTo(camera.scale * Math.exp(-delta / 450), svgPoint(ev));
  }, {passive: false});
  svg.addEventListener('pointerdown', function(ev){
    if (camera.scale === 1 || ev.button !== 0 || pan || drag) return;
    var matrix = svg.getScreenCTM();
    ev.preventDefault();
    pan = {id: ev.pointerId, x: camera.x, y: camera.y, clientX: ev.clientX, clientY: ev.clientY,
           scaleX: matrix.a, scaleY: matrix.d};
    svg.setPointerCapture(ev.pointerId);
    svg.setAttribute('data-panning', '');
  });
  svg.addEventListener('pointermove', function(ev){
    if (!pan || pan.id !== ev.pointerId) return;
    camera.x = pan.x - (ev.clientX - pan.clientX) / pan.scaleX;
    camera.y = pan.y - (ev.clientY - pan.clientY) / pan.scaleY;
    renderCamera();
  });
  svg.addEventListener('lostpointercapture', function(ev){
    if (!pan || pan.id !== ev.pointerId) return;
    pan = null;
    svg.removeAttribute('data-panning');
  });

  // ---- 详情面板 ----
  var panel = document.getElementById('kg-detail');
  function interp_of(pid){
    return DATA.interpretations.filter(function(i){ return i.paper_id === pid; });
  }
  function paper_html(p){
    var cites = DATA.links.filter(function(l){ return l.kind === 'cite' && l.source === p.id; })
                         .map(function(l){ return citationItem(l.target, l.evidence, p.files); });
    var cited = DATA.links.filter(function(l){ return l.kind === 'cite' && l.target === p.id; })
                          .map(function(l){ return citationItem(l.source, l.evidence, byId[l.source].files); });
    var ips = interp_of(p.id);
    var back = backLinks(p.id);
    var rows = ips.map(function(i){
      return '<div class="interp"><div class="ih"><span>' + esc(i.date) + '</span><span>' +
             esc(i.analyst || '未署名') + '</span>' +
             '<button class="mini danger" onclick="kg.delInterp(\\'' + i.id + '\\')">删除</button></div>' +
             '<p>' + renderSources(i.summary, p.files) + '</p></div>';
    }).join('');
    return '<div class="kb-document-type">文献来源</div><h2 class="pt">' + esc(p.label) + '</h2>' +
      '<p class="pm">' + esc((p.authors || []).join('、')) + '</p>' +
      '<p class="pm muted">' + esc([p.year, p.venue].filter(Boolean).join(' · ')) +
      (p.doi ? ' ｜ ' + esc(p.doi) : '') + '</p>' +
      tagList(p) +
      paperLinks(p) +
      '<div class="sec"><b>文献笔记</b>' + (p.notes ? articleBody(p.notes, p.files) :
        '<p class="muted">这篇文献还没有笔记。</p>') + '</div>' +
      (back.length ? '<div class="sec"><b>反向链接 (' + back.length + ')</b>' + linkList(back) + '</div>' : '') +
      '<div class="sec"><b>引用 (' + cites.length + ')</b>' +
      (cites.length ? '<ul class="kb-citation-list">' + cites.join('') + '</ul>' : '<span class="muted"> 无</span>') +
      '</div><div class="sec"><b>被引 (' + cited.length + ')</b>' +
      (cited.length ? '<ul class="kb-citation-list">' + cited.join('') + '</ul>' : '<span class="muted"> 无</span>') +
      '</div>' +
      '<div class="sec"><b>解读记录 (' + ips.length + ')</b>' + (rows || '<p class="muted">暂无</p>') +
      '<div class="iadd"><div class="row2">' +
      '<input id="if-date" type="date" style="flex:1"><input id="if-analyst" placeholder="解读人" style="flex:1"></div>' +
      '<textarea id="if-summary" placeholder="解读要点…"></textarea>' +
      '<button class="mini" onclick="kg.addInterp(\\'' + p.id + '\\')">添加解读</button></div></div>' +
      '<div class="sec"><label class="kb-cite-label" for="cf-target">引用其他文献</label>' +
      '<div class="kb-cite-form">' +
      '<select id="cf-target"><option value="">选择文献…</option>' +
      nodes.filter(function(n){ return n.type === 'paper' && n.id !== p.id; })
           .map(function(n){ return '<option value="' + n.id + '">' + esc(n.label) + '</option>'; }).join('') +
      '</select><button type="button" class="mini" onclick="kg.addCite(\\'' + p.id + '\\')">添加引用</button></div></div>' +
      '<div class="actions"><button class="ghost mini" onclick="kg.openPaper(\\'' + p.id + '\\')">编辑</button>' +
      '<button class="danger mini" onclick="kg.delPaper(\\'' + p.id + '\\')">删除文献</button></div>';
  }
  function author_html(a){
    var ps = DATA.links.filter(function(l){ return l.kind === 'author' && l.target === a.id; })
                      .map(function(l){ return byId[l.source]; });
    return '<h2 class="pt">' + esc(a.label) + '</h2>' +
      '<p class="pm muted">作者 · ' + ps.length + ' 篇文献</p>' +
      '<ul>' + ps.map(function(p){
        return '<li><a href="javascript:void(0)" onclick="kg.select(\\'' + p.id + '\\')">' + esc(p.label) + '</a></li>';
      }).join('') + '</ul>';
  }
  function entry_html(e){
    var outs = outLinks(e.id), back = backLinks(e.id);
    var updated = e.updated_at || e.added_at;
    return '<div class="kb-document-type">Wiki 主题</div><h2 class="pt">' + esc(e.label) + '</h2>' +
      (updated ? '<p class="pm muted">最后整理 · ' + esc(updated) + '</p>' : '') +
      tagList(e) +
      entryWebSources(e) +
      (e.content ? articleBody(e.content) : '<p class="muted">此主题待补充。</p>') +
      '<div class="sec"><b>链接到 (' + outs.length + ')</b>' + linkList(outs) + '</div>' +
      '<div class="sec"><b>反向链接 (' + back.length + ')</b>' + linkList(back) + '</div>' +
      '<div class="actions"><button class="ghost mini" onclick="kg.openEntry(\\'' + e.id + '\\')">编辑</button>' +
      '<button class="danger mini" onclick="kg.delEntry(\\'' + e.id + '\\')">删除词条</button></div>';
  }
  function entryWebSources(e){
    var sources = e.web_sources || [];
    if (!sources.length) return '';
    var items = sources.map(function(source){
      var original = sourceLink(source.url, '打开公众号原文');
      var files = source.pdfs.map(function(file, index){
        var label = source.pdfs.length > 1 ? '查看归档 PDF ' + (index + 1) : '查看归档 PDF';
        return '<li>' + sourceLink(file.pdf_url, label) + ' <small>归档于 ' + esc(file.saved_at) + '</small></li>';
      }).join('');
      return '<li>' + original + (files ? '<ul>' + files + '</ul>' : '') + '</li>';
    }).join('');
    return '<div class="sec"><b>网页来源</b><ul>' + items + '</ul></div>';
  }
  function connected(n, acceptedKinds){
    var ids = new Set();
    links.forEach(function(link){
      if (!acceptedKinds.includes(link.kind)) return;
      if (link.source === n.id) ids.add(link.target);
      if (link.target === n.id) ids.add(link.source);
    });
    return Array.from(ids).map(function(id){ return byId[id]; }).filter(Boolean);
  }
  function taggedDocuments(n){
    return (n.tagged || []).filter(function(id){ return id !== n.id; })
                           .map(function(id){ return byId[id]; }).filter(Boolean);
  }
  function sourcesFor(n){
    if (n.type === 'paper') return [n];
    var related = new Map();
    connected(n, ['wiki', 'author']).concat(taggedDocuments(n)).forEach(function(item){
      if (item.type === 'paper') related.set(item.id, item);
    });
    return Array.from(related.values());
  }
  function keyword_html(n){
    var documents = taggedDocuments(n);
    var papers = documents.filter(function(item){ return item.type === 'paper'; });
    var entries = documents.filter(function(item){ return item.type === 'entry'; });
    return '<div class="kb-document-type">关键词</div><h2 class="pt">' + esc(n.label) + '</h2>' +
      '<div class="sec"><b>关联文献 · ' + papers.length + '</b>' + linkList(papers) + '</div>' +
      '<div class="sec"><b>相关主题 · ' + entries.length + '</b>' + linkList(entries) + '</div>';
  }
  function sourcePanel(n){
    var papers = sourcesFor(n);
    var references = papers.map(function(p){
      var title = '<button type="button" class="kb-source-title" data-open="' + esc(p.id) + '">' +
                  esc(p.label) + '</button>';
      var files = (p.files || []).map(pdfLink).join('');
      if (!files && p.source_url) files = sourceLink(p.source_url, '打开原文网页');
      return '<li>' + title + (p.year ? '<small>' + esc(p.year) + '</small>' : '') + files + '</li>';
    }).join('');
    return '<h2>文献来源</h2>' +
      (references ? '<ul>' + references + '</ul>' : '<p class="muted">还没有关联文献。</p>') +
      '<button type="button" class="ghost kb-focus-graph" id="kb-show-related">在图谱中查看</button>';
  }
  var relatedPanel = document.getElementById('kb-related');
  var selectedId = '';
  function select(id){
    var n = byId[id]; if (!n) return;
    selectedId = id;
    if (group !== 'all' && !groupContains(n)) changeGroup('all');
    panel.innerHTML = n.type === 'paper' ? paper_html(n)
                    : n.type === 'entry' ? entry_html(n)
                    : n.type === 'keyword' ? keyword_html(n) : author_html(n);
    relatedPanel.hidden = false;
    relatedPanel.innerHTML = sourcePanel(n);
    syncLocation();
    renderIndex();
    updateGraph();
    shapes.forEach(function(s){
      s.circle.setAttribute('stroke', s.node.id === id ? '#0f172a' : '#fff');
      s.circle.setAttribute('stroke-width', s.node.id === id ? 3.5 : 2);
      s.circle.setAttribute('aria-pressed', String(s.node.id === id));
    });
  }
  function esc(s){
    var d = document.createElement('div');
    d.textContent = s == null ? '' : String(s);
    return d.innerHTML.replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  // ---- 阅读目录、关键词和图谱共用同一选中项 ----
  var listView = document.getElementById('kg-list');
  var filterBar = document.getElementById('kb-filters');
  var search = document.getElementById('kg-search');
  var btnGraph = document.getElementById('kg-view-graph');
  var btnList = document.getElementById('kg-view-list');
  var scopeButton = document.getElementById('kb-graph-scope');
  var graphFilterBar = document.getElementById('kb-graph-filters');
  var graphTypes = new Set();
  var graphCount = document.getElementById('kb-graph-count');
  var graphEmpty = document.getElementById('kg-empty');
  var focusedGraph = false;
  var group = 'all';
  var keywordSet = new Set(Object.values(DATA.keywords));
  var labels = {entry: '主题', paper: '文献', keyword: '关键词', author: '作者'};
  var searchable = new Map();
  nodes.forEach(function(n){
    searchable.set(n.id, [n.label, n.year, n.doi, n.venue, n.content, n.notes]
      .concat(n.authors || [], n.tags || []).filter(Boolean).join(' ').toLowerCase());
  });

  function updateGraph(){
    var query = search.value.trim().toLowerCase();
    var selection = byId[selectedId];
    var local = focusedGraph && selection ? new Set([selection.id].concat(
      connected(selection, ['wiki', 'cite', 'tag', 'author']).map(function(n){ return n.id; }))) : null;
    var shown = new Set();
    var matches = new Set();
    shapes.forEach(function(shape){
      var node = shape.node;
      var typeMatches = !graphTypes.size || graphTypes.has(node.type) ||
                        (graphTypes.has('keyword') && keywordSet.has(node.id));
      var visible = typeMatches && (!local || local.has(node.id));
      if (visible) shown.add(node.id);
      if (visible && (!query || searchable.get(node.id).includes(query))) matches.add(node.id);
      shape.circle.toggleAttribute('hidden', !visible);
      shape.text.toggleAttribute('hidden', !visible);
      var opacity = matches.has(node.id) ? 1 : 0.12;
      shape.circle.setAttribute('opacity', opacity);
      shape.text.setAttribute('opacity', opacity);
    });
    edges.forEach(function(edge){
      var a = edge.data.source, b = edge.data.target;
      edge.line.toggleAttribute('hidden', !shown.has(a) || !shown.has(b));
      edge.line.setAttribute('opacity', !query || matches.has(a) || matches.has(b) ? 1 : 0.08);
    });
    graphCount.textContent = shown.size + ' 个节点' + (query ? ' · 搜索命中 ' + matches.size + ' 个' : '');
    graphEmpty.hidden = shown.size > 0;
    if (!shown.size) graphEmpty.textContent = nodes.length ? '当前筛选下没有节点，请调整类型或关联范围。' :
      '导入文献或新建主题后，关系会在这里显示。';
    scopeButton.disabled = !selection;
    scopeButton.setAttribute('aria-pressed', String(focusedGraph));
    scopeButton.textContent = focusedGraph ? '退出关联视图' : '仅看当前关联';
  }

  function renderIndex(){
    var query = search.value.trim().toLowerCase();
    var visible = nodes.filter(function(n){
      if (!groupContains(n) || (group === 'all' && n.type === 'author' && !query)) return false;
      if (!query || searchable.get(n.id).includes(query)) return true;
      return group === 'keyword' && taggedDocuments(n).some(function(item){
        return searchable.get(item.id).includes(query);
      });
    });
    document.getElementById('kb-count').textContent = visible.length + ' 项';
    var contents = visible.map(function(n){
      var keywordView = group === 'keyword' || n.type === 'keyword';
      var type = keywordView ? 'keyword' : n.type;
      var detail = keywordView ? sourcesFor(n).length + ' 篇关联文献' :
        n.type === 'paper' ? [n.year, n.venue].filter(Boolean).join(' · ') :
        n.stub ? '待补充' : '';
      var current = n.id === selectedId ? ' aria-current="true"' : '';
      return '<button type="button" class="kl-row" data-open="' + esc(n.id) + '"' + current + '>' +
        '<span class="kb-kind ' + type + '">' + labels[type] + '</span>' +
        '<span class="kl-title">' + esc(n.label) + '</span>' +
        (detail ? '<span class="kl-meta">' + esc(detail) + '</span>' : '') + '</button>';
    });
    listView.innerHTML = contents.join('') ||
      '<p class="kb-list-empty">' + (query ? '没有匹配的资料。' : '此处还没有资料。') + '</p>';
  }

  function groupContains(n){
    return group === 'all' || (group === 'keyword' ? keywordSet.has(n.id) : n.type === group);
  }

  function changeGroup(next){
    group = next;
    filterBar.querySelectorAll('[data-group]').forEach(function(button){
      button.setAttribute('aria-pressed', String(button.dataset.group === group));
    });
  }

  function syncLocation(){
    var url = new URL(location.href);
    if (layout.dataset.view === 'graph') url.searchParams.set('view', 'graph');
    else url.searchParams.delete('view');
    url.hash = selectedId ? encodeURIComponent(selectedId) : '';
    try { history.replaceState(null, '', url); } catch(e) {}
  }

  function setView(mode){
    layout.dataset.view = mode;
    btnList.classList.toggle('on', mode === 'list');
    btnGraph.classList.toggle('on', mode === 'graph');
    btnList.setAttribute('aria-pressed', String(mode === 'list'));
    btnGraph.setAttribute('aria-pressed', String(mode === 'graph'));
    syncLocation();
    if (mode === 'graph') animate();
  }

  btnGraph.addEventListener('click', function(){ setView('graph'); });
  btnList.addEventListener('click', function(){ setView('list'); });
  search.addEventListener('input', function(){ renderIndex(); updateGraph(); });
  filterBar.addEventListener('click', function(event){
    var choice = event.target.closest('[data-group]');
    if (!choice) return;
    changeGroup(choice.dataset.group);
    renderIndex();
  });
  layout.addEventListener('click', function(event){
    var action = event.target.closest('[data-open]');
    if (action) {
      if (action.classList.contains('kb-tag')) changeGroup('keyword');
      select(action.dataset.open);
      panel.focus({preventScroll: true});
      if (layout.dataset.view === 'list' && window.matchMedia('(max-width:760px)').matches) {
        panel.scrollIntoView({block: 'start'});
      }
    }
    if (event.target.closest('#kb-show-related')) {
      focusedGraph = true;
      updateGraph();
      setView('graph');
      scopeButton.focus();
    }
  });
  scopeButton.addEventListener('click', function(){
    focusedGraph = !focusedGraph;
    updateGraph();
  });
  graphFilterBar.addEventListener('click', function(event){
    var choice = event.target.closest('[data-graph-type]');
    if (!choice) return;
    var type = choice.dataset.graphType;
    if (type === 'all') graphTypes.clear();
    else if (graphTypes.has(type)) graphTypes.delete(type);
    else graphTypes.add(type);
    graphFilterBar.querySelectorAll('[data-graph-type]').forEach(function(button){
      var kind = button.dataset.graphType;
      button.setAttribute('aria-pressed', String(kind === 'all' ? !graphTypes.size : graphTypes.has(kind)));
    });
    updateGraph();
  });

  var params = new URLSearchParams(location.search);
  var initialView = params.get('view') || (params.has('workspace') ? 'graph' : 'list');
  var initial = '';
  try { initial = decodeURIComponent(location.hash.slice(1)); } catch(e) {}
  var initialNode = byId[initial] || nodes.find(function(n){ return n.type === 'entry' && !n.stub; }) || nodes[0];
  if (initialNode) select(initialNode.id);
  else { renderIndex(); updateGraph(); }
  setView(initialView === 'graph' ? 'graph' : 'list');

  // ---- API ----
  function citationItem(id, evidence, files){
    return '<li><button type="button" class="kb-citation-title" data-open="' + esc(id) + '">' +
      esc(byId[id].label) + '</button>' +
      (evidence ? '<span class="kb-citation-evidence muted">来源：' + renderSources(evidence, files) + '</span>' : '') + '</li>';
  }

  function paperLinks(p){
    var links = (p.files || []).map(function(file){
      return '<li>' + (pdfLink(file) || '<span class="muted">' + esc(file.name) + '（原件待补）</span>') +
        (file.zotero_url ? ' · ' + sourceLink(file.zotero_url, '在 Zotero 中打开') : '') + '</li>';
    });
    if(p.source_url){
      links.push('<li>' + sourceLink(p.source_url, '打开原文网页') + '</li>');
    }
    return links.length ? '<div class="sec"><b>原文</b><ul>' + links.join('') + '</ul></div>' : '';
  }

  var importer = document.getElementById('graph-import-dialog');
  var importInput = document.getElementById('ki-plan');
  var importStatus = document.getElementById('ki-status');
  var importPreview = document.getElementById('ki-preview');
  var importCheck = document.getElementById('ki-check');
  var importApply = document.getElementById('ki-apply');
  var approvedPreview = null;
  var importBusy = false;

  api.openImport = function(){ importer.showModal(); };
  api.closeImport = function(){ if(!importBusy) importer.close(); };
  importer.addEventListener('cancel', function(e){ if(importBusy) e.preventDefault(); });
  function clearImportPreview(){
    approvedPreview = null;
    importPreview.hidden = true;
    importPreview.replaceChildren();
    importApply.disabled = true;
    importStatus.textContent = '';
  }
  importInput.addEventListener('input', clearImportPreview);
  document.getElementById('ki-file').addEventListener('change', async function(){
    var file = this.files[0];
    this.value = '';
    if(!file || importBusy) return;
    clearImportPreview();
    if(file.size > 240 * 1024){
      importStatus.textContent = '草稿文件过大，请分批导入。';
      return;
    }
    try {
      importInput.value = await file.text();
      clearImportPreview();
    } catch(e) {
      importStatus.textContent = '读取草稿文件失败。';
    }
  });

  function previewRows(rows, heading){
    if(!rows.length) return;
    var title = document.createElement('h3');
    title.textContent = heading;
    importPreview.appendChild(title);
    var list = document.createElement('ul');
    rows.forEach(function(item){
      var row = document.createElement('li');
      var label = document.createElement('strong');
      label.textContent = item.kind + ' · ' + item.title;
      row.appendChild(label);
      var details = [item.content || item.notes || item.source,
        item.authors && item.authors.length ? '作者：' + item.authors.join('、') : '',
        item.year, item.venue, item.doi ? 'DOI：' + item.doi : '',
        item.url ? '原文网页：' + item.url : '',
        item.files && item.files.length ? '归档 PDF：' + item.files.map(function(f){ return f.name; }).join('、') : '',
        item.tags && item.tags.length ? '标签：' + item.tags.join('、') : '',
        item.matched && item.matched !== item.title ? '匹配：' + item.matched : ''];
      var text = details.filter(Boolean).join(String.fromCharCode(10));
      if(text){
        var description = document.createElement('p');
        description.textContent = text;
        row.appendChild(description);
      }
      list.appendChild(row);
    });
    importPreview.appendChild(list);
    importPreview.hidden = false;
  }

  async function submitImport(mode){
    if(importBusy || (mode === 'apply' && !approvedPreview)) return;
    var plan, revision;
    try {
      if(mode === 'apply'){
        plan = approvedPreview.plan;
        revision = approvedPreview.revision;
      } else {
        clearImportPreview();
        plan = JSON.parse(importInput.value.trim());
      }
    } catch(e) {
      importStatus.textContent = '请填写有效的 JSON 草稿，复制时去掉代码块标记。';
      return;
    }
    importBusy = true;
    importInput.disabled = importCheck.disabled = importApply.disabled = true;
    document.getElementById('ki-file').disabled = true;
    try {
      var response = await fetch('/docs/api/graph-import', {
        method: 'POST',
        headers: {'Content-Type': 'application/json', 'X-Requested-With': 'pi-knowledge'},
        body: JSON.stringify({mode: mode, plan: plan, revision: revision})
      });
      if(response.redirected) throw new Error('登录已失效，请刷新页面后重试。');
      var result = await response.json();
      if(!response.ok) throw new Error(result.error || '导入失败');
      if(mode === 'apply'){
        location.reload();
        return;
      }
      previewRows(result.added, '将新增');
      previewRows(result.existing, '已存在，将跳过');
      importStatus.textContent = '待新增 ' + result.added.length + ' 项，跳过 ' + result.existing.length + ' 项。';
      if(result.added.length) approvedPreview = {plan:plan, revision:result.revision};
    } catch(e) {
      clearImportPreview();
      importStatus.textContent = e.message || '无法完成导入，请重试。';
    } finally {
      importBusy = false;
      importInput.disabled = importCheck.disabled = false;
      document.getElementById('ki-file').disabled = false;
      importApply.disabled = !approvedPreview;
    }
  }
  importCheck.addEventListener('click', function(){ submitImport('preview'); });
  importApply.addEventListener('click', function(){ submitImport('apply'); });

  function call(path, method, body, done){
    fetch('/docs/api/' + path, {method: method || 'POST',
      headers: {'Content-Type': 'application/json', 'X-Requested-With': 'pi-knowledge'},
      body: body ? JSON.stringify(body) : undefined
    }).then(function(r){ return r.json().then(function(j){ return {ok: r.ok, j: j}; }); })
      .then(function(r){
        if (!r.ok) { alert(r.j.error || '操作失败'); return; }
        if (done) done(r.j); else location.reload();
      });
  }
  var dlg = document.getElementById('paper-dialog');
  var editing = null;
  api.openPaper = function(pid){
    editing = pid || null;
    document.getElementById('paper-dialog-title').textContent = pid ? '编辑文献' : '登记文献';
    var p = pid ? byId[pid] : {};
    document.getElementById('pf-title').value = p.label || '';
    document.getElementById('pf-authors').value = (p.authors || []).join(', ');
    document.getElementById('pf-year').value = p.year || '';
    document.getElementById('pf-venue').value = p.venue || '';
    document.getElementById('pf-doi').value = p.doi || '';
    document.getElementById('pf-url').value = p.url || '';
    document.getElementById('pf-tags').value = (p.tags || []).join(', ');
    document.getElementById('pf-notes').value = p.notes || '';
    dlg.showModal();
  };
  api.closeDialog = function(){ dlg.close(); };
  document.getElementById('paper-save').addEventListener('click', function(){
    var body = {title: document.getElementById('pf-title').value,
                authors: document.getElementById('pf-authors').value,
                year: document.getElementById('pf-year').value,
                venue: document.getElementById('pf-venue').value,
                doi: document.getElementById('pf-doi').value,
                url: document.getElementById('pf-url').value,
                tags: document.getElementById('pf-tags').value,
                notes: document.getElementById('pf-notes').value};
    if (!body.title.trim()) { alert('标题必填'); return; }
    if (editing) call('papers/' + editing, 'PUT', body);
    else call('papers', 'POST', body);
  });
  api.delPaper = function(pid){
    if (!confirm('删除这篇文献？相关引用边会一并删除（有解读记录时会被拒绝）。')) return;
    call('papers/' + pid, 'DELETE');
  };
  api.addCite = function(src){
    var dst = document.getElementById('cf-target').value;
    if (!dst) { alert('先在下面选择被引的文献'); return; }
    call('citations', 'POST', {from: src, to: dst});
  };
  api.addInterp = function(pid){
    var body = {paper_id: pid,
                date: document.getElementById('if-date').value,
                analyst: document.getElementById('if-analyst').value,
                summary: document.getElementById('if-summary').value};
    if (!body.summary.trim()) { alert('解读内容必填'); return; }
    call('interpretations', 'POST', body);
  };
  api.delInterp = function(iid){
    if (!confirm('删除这条解读记录？')) return;
    call('interpretations/' + iid, 'DELETE');
  };
  var edlg = document.getElementById('entry-dialog');
  var editingEntry = null;
  api.openEntry = function(eid){
    editingEntry = eid || null;
    document.getElementById('entry-dialog-title').textContent = eid ? '编辑词条' : '新建词条';
    var e = eid ? byId[eid] : {};
    document.getElementById('ef-title').value = e.label || '';
    document.getElementById('ef-tags').value = (e.tags || []).join(', ');
    document.getElementById('ef-content').value = e.content || '';
    edlg.showModal();
  };
  api.closeEntry = function(){ edlg.close(); };
  document.getElementById('entry-save').addEventListener('click', function(){
    var body = {title: document.getElementById('ef-title').value,
                tags: document.getElementById('ef-tags').value,
                content: document.getElementById('ef-content').value};
    if (!body.title.trim()) { alert('词条标题必填'); return; }
    if (editingEntry) call('entries/' + editingEntry, 'PUT', body);
    else call('entries', 'POST', body);
  });
  api.delEntry = function(eid){
    if (!confirm('删除这个词条？别人指向它的 [[链接]] 会变成死链样式，不会自动删除。')) return;
    call('entries/' + eid, 'DELETE');
  };
  api.select = select;
  return api;
})();

</script>
</body></html>
"""

GRAPH_CSS = """
.kb-primary-link { background: var(--board-accent); color: #fff }
.kb-filters button, .kl-row, .kb-tag, .kb-source-title { min-height: 0 }
.kb-overview { margin-top: 17px }
.kb-overview h2 { margin: 0 0 8px; font-size: 15px }
.kb-metrics { display: grid; grid-template-columns: repeat(4,minmax(0,1fr)); gap: 10px }
.kb-metrics .card { padding: 9px 13px }
.kb-metrics .cvalue { line-height: 1.2 }
.kb-metrics .chint { color: var(--board-muted); font-size: 12px; margin-top: 3px }
.kb-breakdown summary { width: fit-content; margin-top: 8px; padding: 2px 4px; cursor: pointer;
  color: var(--board-accent); font-size: 13px }
.kb-breakdown .panel { margin-top: 8px; padding: 12px 14px }
.kb-breakdown .stat-tabs { width: fit-content; max-width: 100%; margin-bottom: 10px }
.kb-chart-grid { display: grid; grid-template-columns: minmax(0,1fr); gap: 12px }
.kb-chart { min-width: 0; padding: 12px; border: 1px solid var(--board-line); border-radius: 10px }
.kb-chart h3 { margin: 0 0 10px; font-size: 14px }
.kb-pie-chart { display: flex; flex-wrap: wrap; gap: 10px 14px; align-items: center; margin: 0 }
.kb-pie { width: min(100%, 146px); aspect-ratio: 1; border-radius: 50% }
.kb-pie-legend { flex: 1 1 190px; min-width: 0; list-style: none; margin: 0; padding: 0; font-size: 13px }
.kb-pie-legend li { display: grid; grid-template-columns: 9px minmax(0,1fr) auto;
  align-items: start; gap: 8px; padding: 4px 2px }
.kb-pie-swatch { width: 9px; height: 9px; margin-top: 5px; border-radius: 50% }
.kb-pie-label { overflow-wrap: anywhere }
.kb-pie-value { color: var(--board-muted); font-variant-numeric: tabular-nums; white-space: nowrap }
.kb-pie-note { display: block; flex-basis: 100%; color: var(--board-muted); font-size: 12px }
.kb-chart .hlabel { overflow: visible; text-overflow: clip; white-space: normal; overflow-wrap: anywhere }
.kb-chart .hvalue { white-space: nowrap }
@media (min-width: 860px) {
  .kb-chart-grid { grid-template-columns: repeat(2,minmax(0,1fr)) }
}
@media (max-width: 640px) {
  .kb-metrics { grid-template-columns: repeat(2,minmax(0,1fr)) }
}
.kb-toolbar { margin-top: 14px; display: flex; align-items: center; gap: 13px; flex-wrap: wrap }
.kg-views { display: inline-flex; padding: 3px; gap: 3px; align-items: center;
  background: #e8eee9; border: 1px solid var(--board-line); border-radius: 11px }
.kb-header .kg-views button { border: 0; background: transparent; color: var(--board-muted);
  padding: 5px 17px; min-height: 34px; font-weight: 600 }
.kb-header .kg-views button.on { background: #fff; color: var(--board-ink);
  box-shadow: 0 1px 3px #162b2418 }
.kb-search { display: flex; flex: 1 1 280px; max-width: 450px; align-items: center;
  padding: 0 11px; gap: 7px; background: #fff; color: var(--board-muted);
  border: 1px solid var(--board-line); border-radius: 10px }
.kb-search:focus-within { border-color: var(--board-accent) }
.kb-search span { font-size: 21px; line-height: 1 }
.kb-search input { border: 0; background: transparent; padding: 8px 2px;
  min-width: 0; min-height: 40px; flex: 1; font-size: 14px }
.kb-search input:focus-visible { outline: none }
.kg-layout { padding-block: 0 30px; display: grid; gap: 14px; align-items: start;
  grid-template-columns: minmax(205px, 258px) minmax(0, 1fr) minmax(175px, 225px) }
.kb-index, .kb-related, .kg-side, .kg-stage {
  background: var(--board-surface); border: 1px solid var(--board-line);
  border-radius: 13px; min-width: 0;
}
.kb-index { padding: 13px 10px 11px; position: sticky; top: 10px; display: flex; flex-direction: column;
  max-height: calc(100vh - 35px) }
.kb-index-head { display:flex; align-items: baseline; justify-content:space-between; gap:8px; padding: 0 5px }
.kb-index-head h2, .kb-related h2 { font-size: 15px; margin: 0; color: var(--board-ink) }
.kb-index-head span { font-size: 12px; color: var(--board-muted) }
.kb-filters { display: flex; gap: 2px; flex-wrap: wrap; margin: 9px 0 }
.kb-filters button { border: 0; background: transparent; color: var(--board-muted); font-size: 12px;
  border-radius: 6px; padding: 5px 7px; }
.kb-filters button[aria-pressed="true"] { background: var(--board-soft); color: var(--board-accent); font-weight: 650 }
.kb-index-head, .kb-filters { flex-shrink: 0 }
.kg-list { display: flex; flex-direction: column; gap: 2px; min-height: 0; overflow-y: auto }
.kl-row { flex: none; text-align: left; border: 1px solid transparent; background: transparent; color: var(--board-ink);
  border-radius: 8px; display: grid; grid-template-columns: minmax(0,1fr); gap: 1px; padding: 8px 9px; }
.kl-row:hover { background: #f5f8f5 }
.kl-row[aria-current] { border-color: #cfe5d8; background: var(--board-soft) }
.kb-kind { color: #4d5b89; font-size: 11px; line-height: 1.4 }
.kb-kind.paper { color: var(--board-accent) }
.kb-kind.keyword, .kb-kind.author { color: #81512f }
.kl-title { overflow-wrap: anywhere; font-weight: 600; font-size: 13px; line-height: 1.45 }
.kl-meta, .kb-list-empty { color: var(--board-muted); font-size: 12px; overflow-wrap: anywhere }
.kb-list-empty { padding-inline: 8px }
.kg-stage { position: relative; overflow: hidden }
.kg-layout[data-view="list"] .kg-stage { display: none }
.kg-layout[data-view="graph"] { grid-template-columns: minmax(0,1fr) minmax(305px, 370px) }
.kg-layout[data-view="graph"] .kb-index, .kg-layout[data-view="graph"] .kb-related { display: none }
.kb-graph-filters { display: flex; flex-wrap: wrap; gap: 3px; padding: 9px 12px;
  border-bottom: 1px solid var(--board-line) }
.kb-graph-filters button { min-height: 32px; padding: 4px 9px; font-size: 12px;
  border-color: transparent; background: transparent; color: var(--board-muted) }
.kb-graph-filters button:hover { background: var(--board-bg) }
.kb-graph-filters button[aria-pressed="true"] { border-color: #cfe5d8;
  background: var(--board-soft); color: var(--board-accent); font-weight: 600 }
.kb-graph-canvas { position: relative }
.kg-stage svg { width: 100%; height: clamp(440px, calc(100vh - 250px), 800px); display: block }
.kb-graph-controls { position: absolute; inset: 12px 12px auto; z-index: 1;
  display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 6px; pointer-events: none }
.kb-graph-controls button { pointer-events: auto }
.kb-graph-controls button:disabled { opacity: .55; cursor: default }
.kb-zoom-controls { display: flex; align-items: center; gap: 3px }
.kb-zoom-controls button { min-width: 34px; min-height: 32px; font-variant-numeric: tabular-nums }
#kb-zoom-reset { min-width: 56px }
.kb-zoom-status { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%) }
.kg-stage svg[data-zoomed] { cursor: grab; touch-action: none }
.kg-stage svg[data-panning] { cursor: grabbing }
.kb-graph-meta { margin: 0; padding: 7px 14px 11px;
  font-size: 12px; color: var(--board-muted); border-top: 1px solid var(--board-line) }
.dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block;
  margin-right: 4px; vertical-align: 1px }
.dot.p{background:#237865} .dot.e{background:#6261a4} .dot.a{background:#b99448} .dot.k{background:#ae653e}
.kg-empty { position:absolute; inset:0; display:grid; place-content:center; text-align:center;
  margin: 0; padding: 18px; color: var(--board-muted); pointer-events: none }
.kg-side { padding: clamp(17px, 3vw, 32px); overflow-wrap: anywhere; min-height: 440px }
.kg-side h2.pt { font-size: clamp(23px, 3vw, 33px); line-height: 1.3; margin: 4px 0 11px }
.kg-side h3 { margin: 18px 0 5px; font-size: 17px; color: var(--board-ink) }
.kg-side .kb-document-type { color: var(--board-accent); font-size: 12px; font-weight: 650 }
.kg-side .pm { font-size: 13px; margin: 3px 0 }
.kg-side .muted, .kb-related .muted { color: var(--board-muted) }
.kg-side .sec { border-top: 1px solid #e9efeb; margin-top: 17px; padding-top: 12px; font-size: 14px }
.kg-side .sec b { font-weight: 650; color: var(--board-ink) }
.kg-side ul, .kg-side ol { margin-block: 7px; padding-inline-start: 22px }
.kg-side li { margin: 4px 0 }
.kg-side a, .kb-related a { color: var(--board-accent); text-decoration: underline; text-underline-offset: 3px }
.kg-side .wl.dead { color: var(--board-muted); text-decoration: underline dotted; cursor: help }
.wiki-body { margin-block: 13px; font-size: 15px; line-height: 1.8; color: #283b37 }
.wiki-body p { margin: 0 0 12px }
.kb-tags { display: flex; flex-wrap: wrap; gap: 6px; margin: 12px 0 }
.kg-side button.kb-tag { border: 1px solid #d1e6d8; border-radius: 999px; background: #edf6ef;
  color: var(--board-accent); font-size: 12px; padding: 3px 9px; overflow-wrap:anywhere }
.kg-side button.kb-tag:hover { background: #dfefe3 }
.kg-side .actions, .kb-import-actions { display:flex; gap:8px; flex-wrap:wrap }
.kg-side .actions { margin-top:16px }
.kg-side .iadd { margin-top: 8px; display:grid; gap:7px }
.kg-side input, .kg-side select, .kg-side textarea { min-width:0; max-width:100%; }
.kg-side .iadd input { width:100% }
.kb-cite-label { display: block; margin-bottom: 8px; font-weight: 650 }
.kb-cite-form { display: flex; flex-wrap: wrap; align-items: center; gap: 8px }
.kb-cite-form select { flex: 1 1 220px; width: 100%; min-height: 38px;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap }
.kb-cite-form button { flex: none; min-height: 38px; white-space: nowrap }
.kb-citation-list li + li { margin-top: 10px }
.kb-citation-title, .kb-citation-evidence { display: block; overflow-wrap: anywhere }
.kb-citation-title { min-height: 0; padding: 0; border: 0; background: transparent;
  color: var(--board-accent); text-align: left }
.kb-citation-title:hover { text-decoration: underline }
.kb-citation-evidence { margin-top: 2px; font-size: 13px }
.row2 { display:flex; flex-wrap:wrap; gap:8px }
.interp { background: #f5f8f6; border-radius: 8px; padding: 8px 11px; margin: 7px 0 }
.interp .ih { display:flex; gap:8px; align-items:center; color:var(--board-muted); font-size:12px }
.interp .ih button { margin-left:auto }
.interp p { margin:5px 0 0; white-space:pre-wrap }
.kb-related { padding: 14px 13px; position: sticky; top: 10px }
.kb-related ul { padding: 0; list-style: none; margin: 5px 0 11px }
.kb-related li { display: grid; gap: 2px; padding-block: 8px; border-bottom: 1px solid #edf0ed; }
.kb-related a, .kb-related small { font-size: 12px; color: var(--board-muted); overflow-wrap:anywhere }
.kb-related button.kb-source-title { background: transparent; border: 0; color: var(--board-ink);
  padding: 0; text-align: left; font-weight: 600; line-height: 1.45; font-size: 13px; overflow-wrap: anywhere }
.kb-related p { font-size: 13px }
.kb-related .kb-focus-graph { width:100%; font-size: 12px; padding: 6px }
.kb-empty { max-width: 480px; padding-block: 30px; color: var(--board-muted) }
.kb-empty h2 { margin: 0; color: var(--board-ink) }
.kb-primary-link { text-decoration: none; padding: 7px 12px; border: 1px solid var(--board-accent);
  border-radius: 8px; display: inline-flex; align-items: center }
.kb-import-note { font-size: 13px; color: var(--board-muted); margin: 10px 0 14px }
#graph-import-dialog { width:min(640px, calc(100% - 24px)); max-width:none }
#graph-import-dialog .actions { flex-wrap: wrap }
#graph-import-dialog button:disabled { opacity:.5; cursor:default }
#graph-pdf-dialog { width:min(490px, calc(100% - 24px)); max-width:none }
#graph-pdf-dialog button:disabled { opacity:.5; cursor:default }
#kb-pdf-status:not(:empty) { margin:10px 0; color:var(--board-muted) }
.ki-preview { max-height:30vh; overflow:auto; border:1px solid var(--board-line); padding:10px; border-radius:8px }
.ki-preview h3 { margin:6px 0 }
.ki-preview ul { margin:0 0 12px; padding-inline-start:22px }
.ki-preview p { white-space:pre-wrap; overflow-wrap:anywhere; margin:2px 0 8px }
@media (max-width:1110px) {
  .kg-layout { grid-template-columns: minmax(185px, 220px) minmax(0,1fr) }
  .kb-related { grid-column: 2; position: static }
}
@media (max-width:760px) {
  .kg-layout, .kg-layout[data-view="graph"] { grid-template-columns: minmax(0, 1fr) }
  .kb-index, .kb-related { position: static; grid-column: auto }
  .kb-index { max-height: 270px }
  .kg-side { min-height: 260px }
  .kg-stage svg { height: 410px }
}
"""


def _keyword_nodes(nodes, links):
    """用现有标签建立索引，同名主题沿用原有节点。"""
    documents = [n for n in nodes if n["type"] in ("paper", "entry")]
    topics = {_key_of(n["label"]): n for n in documents if n["type"] == "entry"}
    keywords = {}
    pairs = {(link["source"], link["target"]) for link in links if link["kind"] == "wiki"}
    for document in documents:
        indexed_tags = {}
        for tag in document["tags"] or []:
            key = _key_of(tag)
            if not key:
                continue
            if key not in keywords:
                topic = topics.get(key)
                if topic is None:
                    topic = {"id": "k-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:24],
                             "type": "keyword", "label": tag.strip()}
                    nodes.append(topic)
                keywords[key] = topic
            keyword = keywords[key]
            indexed_tags[keyword["id"]] = {"id": keyword["id"], "label": keyword["label"]}
            keyword.setdefault("tagged", [])
            if document["id"] not in keyword["tagged"]:
                keyword["tagged"].append(document["id"])
            pair = (document["id"], keyword["id"])
            if pair[0] != pair[1] and pair not in pairs and pair[::-1] not in pairs:
                pairs.add(pair)
                links.append({"source": pair[0], "target": pair[1], "kind": "tag"})
        document["indexed_tags"] = list(indexed_tags.values())
    return {key: node["id"] for key, node in keywords.items()}


PDF_UPLOAD_BUTTON = (
    '<button type="button" aria-haspopup="dialog" '
    'onclick="document.getElementById(\'graph-pdf-dialog\').showModal()">上传 PDF</button>'
)
PDF_IMPORT_BUTTON = (
    '<button type="button" aria-haspopup="dialog" onclick="kg.closeImport();'
    'document.getElementById(\'graph-pdf-dialog\').showModal()">上传 PDF</button>'
)
PDF_UPLOAD_DIALOG = r"""
<dialog id="graph-pdf-dialog" aria-labelledby="graph-pdf-title">
  <h2 id="graph-pdf-title">上传文献 PDF</h2>
  <p class="kb-import-note">支持 %(limit)d MiB 以内且有文本层的 PDF。助手会整理题录、关键词和证据出处，确认后再写入图谱和 Wiki。</p>
  <form id="kb-pdf-form" data-workspace="%(workspace)s" data-agent="%(agent)s"
        data-chat="%(chat_path)s" data-max-mib="%(limit)d">
    <div class="row"><label for="kb-pdf-file">选择 PDF</label>
      <input id="kb-pdf-file" type="file" accept=".pdf,application/pdf" required></div>
    <p id="kb-pdf-status" role="status"></p>
    <div class="actions">
      <a class="kb-primary-link" id="kb-pdf-resume" href="%(chat_url)s" target="_top" hidden>打开助手对话</a>
      <button type="button" class="ghost" id="kb-pdf-close">关闭</button>
      <button type="submit" id="kb-pdf-send">上传并解析</button>
    </div>
  </form>
</dialog>
<script>
(function(){
  const dialog = document.getElementById('graph-pdf-dialog');
  const form = document.getElementById('kb-pdf-form');
  const input = document.getElementById('kb-pdf-file');
  const status = document.getElementById('kb-pdf-status');
  const close = document.getElementById('kb-pdf-close');
  const send = document.getElementById('kb-pdf-send');
  const resume = document.getElementById('kb-pdf-resume');
  const context = form.dataset;
  const maxMiB = Number(context.maxMib);
  const uuidPattern = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
  let pending = null;
  let busy = false;

  function readCookie(name) {
    const prefix = name + '=';
    const cookie = document.cookie.split(';').map(value => value.trim()).find(value => value.startsWith(prefix));
    return cookie ? cookie.slice(prefix.length) : '';
  }

  async function post(path, body, isJson, action) {
    const headers = {'X-Workspace-ID': context.workspace};
    if (isJson) headers['Content-Type'] = 'application/json';
    const send = token => fetch(path, {method:'POST', body:body, redirect:'manual',
      headers:token ? {...headers, 'X-CSRF-Token':token} : headers});
    const csrfError = 'CSRF validation failed';
    const token = readCookie('multica_csrf_session') || readCookie('multica_csrf');
    let response = await send(token);
    let result = await response.json().catch(() => ({}));
    if (response.status === 403 && result.error === csrfError) {
      const fallback = readCookie('multica_csrf');
      if (fallback && fallback !== token) {
        response = await send(fallback);
        result = await response.json().catch(() => ({}));
      }
    }
    if (response.status === 401 || response.type === 'opaqueredirect') {
      throw new Error('登录已失效，请刷新页面重新登录。');
    }
    if (response.status === 413) throw new Error('上传服务拒绝了文件大小，单份 PDF 上限为 ' + maxMiB + ' MiB。');
    if (response.status === 403) {
      if (result.error === csrfError) throw new Error('登录会话校验未通过，请重新登录 Multica 后重试。');
      if (result.error === 'you do not have access to this agent') {
        throw new Error('当前账号没有调用知识图谱助手的权限。');
      }
      if (result.error === 'not a member of this workspace') throw new Error('当前账号不是此工作区成员。');
    }
    if (!response.ok) throw new Error(action + '失败' + (result.error ? '：' + result.error : '，请重试。'));
    return result;
  }

  function parseId(value) {
    if (typeof value !== 'string' || !uuidPattern.test(value)) {
      throw new Error('Multica 没有返回有效的附件或会话编号，请重试。');
    }
    return value;
  }

  close.addEventListener('click', () => dialog.close());
  dialog.addEventListener('cancel', (event) => { if (busy) event.preventDefault(); });
  input.addEventListener('change', () => {
    pending = null;
    status.textContent = '';
    resume.hidden = true;
    send.disabled = false;
  });
  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    if (busy) return;
    const file = input.files[0];
    if (!file) return;
    busy = input.disabled = send.disabled = close.disabled = true;
    try {
      if (file.size > maxMiB * 1024 * 1024) throw new Error('单份 PDF 不能超过 ' + maxMiB + ' MiB。');
      if (!/\.pdf$/i.test(file.name) || await file.slice(0, 5).text() !== '%%PDF-') {
        throw new Error('请选择有效的 PDF 文件。');
      }
      if (!pending) pending = {submission:crypto.randomUUID()};
      if (!pending.session) {
        status.textContent = '正在打开知识图谱助手…';
        const session = await post('/api/chat/sessions',
          JSON.stringify({agent_id:context.agent, title:'文献 PDF 导入'}), true, '打开知识图谱助手');
        pending.session = parseId(session.id);
      }
      if (!pending.attachment) {
        status.textContent = '正在上传 PDF…';
        const upload = new FormData();
        upload.append('file', file);
        upload.append('chat_session_id', pending.session);
        const result = await post('/api/upload-file', upload, false, '上传 PDF');
        pending.attachment = parseId(result.id);
      }
      status.textContent = '正在提交解析请求…';
      const result = await post('/api/chat/sessions/' + pending.session + '/messages', JSON.stringify({
        content:'请根据我附上的 PDF 生成知识库导入预览。核对题录，提取关键词、实体关系和页码出处，把 PDF 原件作为本篇论文的附件。请给出草稿与待核实项，等待我确认导入。',
        attachment_ids:[pending.attachment], submission_id:pending.submission
      }), true, '提交解析请求');
      const destination = context.chat + '?session=' + encodeURIComponent(pending.session);
      resume.href = destination;
      resume.hidden = false;
      if (!Array.isArray(result.attachment_ids) || !result.attachment_ids.includes(pending.attachment)) {
        pending.needsNewAttachment = true;
        throw new Error('消息已发出，但 PDF 未绑定。请打开助手对话重新附上 PDF。');
      }
      status.textContent = 'PDF 已发送，请在助手对话中核对预览。';
      window.top.location.assign(destination);
    } catch (error) {
      status.textContent = error.message || '无法提交 PDF，请重试。';
    } finally {
      busy = input.disabled = close.disabled = false;
      send.disabled = Boolean(pending && pending.needsNewAttachment);
    }
  });
})();
</script>
"""


def _knowledge_pie(items, note=""):
    total = sum(count for _, count in items)
    if not total:
        return '<p class="empty">暂无数据</p>'

    slices, legend = [], []
    running = 0
    for index, (label, count) in enumerate(items):
        color = PALETTE[index % len(PALETTE)]
        start = running / total * 100
        running += count
        end = running / total * 100
        slices.append("%s %.6f%% %.6f%%" % (color, start, end))
        legend.append(
            '<li><span class="kb-pie-swatch" style="background-color:%s" aria-hidden="true"></span>'
            '<span class="kb-pie-label">%s</span><span class="kb-pie-value">%d 篇 · %.1f%%</span></li>'
            % (color, _esc(label), count, count / total * 100))
    caption = '<figcaption class="kb-pie-note">%s</figcaption>' % _esc(note) if note else ""
    return ('<figure class="kb-pie-chart"><div class="kb-pie" aria-hidden="true" '
            'style="background:conic-gradient(%s)"></div><ul class="kb-pie-legend" role="list">%s</ul>'
            '%s</figure>' % (", ".join(slices), "".join(legend), caption))


def _knowledge_overview(papers, entries, nodes, keyword_ids, available):
    paper_ids = {paper["id"] for paper in papers}
    paper_files = [{file.get("sha256") for file in paper.get("files") or []} for paper in papers]
    covered = sum(not hashes.isdisjoint(available) for hashes in paper_files)
    stubs = sum(bool(entry.get("stub")) for entry in entries)
    cards = "".join((
        card("收录文献", len(papers), prominent=True),
        card("关键词", len(keyword_ids), "按标签去重"),
        card("主题", len(entries) - stubs, "%d 个待补充" % stubs if stubs else ""),
        card("归档 PDF", len(available), "%d / %d 篇文献有原文" % (covered, len(papers))),
    ))

    by_id = {node["id"]: node for node in nodes}
    ranking = [(by_id[ident]["label"], len(paper_ids.intersection(by_id[ident].get("tagged", []))))
               for ident in dict.fromkeys(keyword_ids.values())]
    popular = sorted((row for row in ranking if row[1]), key=lambda row: (-row[1], _key_of(row[0])))[:8]
    years = collections.Counter(str(paper.get("year") or "").strip() for paper in papers)
    unspecified = years.pop("", 0)
    papers_by_year = sorted(years.items(), reverse=True)
    if unspecified:
        papers_by_year.append(("未登记年份", unspecified))
    distributions = (
        ("高频关键词", popular, "占比按图中关键词的关联次数计算。同一篇文献可关联多个关键词。"),
        ("文献发表年份", papers_by_year, ""),
    )
    grid = '<div class="kb-chart-grid">%s</div>'
    chart = '<section class="kb-chart"><h3>%s</h3>%s</section>'
    tabs, panels = _stat_tabs("kb-stat", (
        ("pie", "饼状图", grid % "".join(
            chart % (title, _knowledge_pie(items, note)) for title, items, note in distributions)),
        ("columns", "柱状图", grid % "".join(
            chart % (title, hbars(items, " 篇")) for title, items, _ in distributions)),
    ))
    return (
        '<section class="kb-overview" aria-labelledby="kb-overview-title">'
        '<h2 id="kb-overview-title">知识库概览</h2><div class="kb-metrics">%s</div>'
        '<details class="kb-breakdown"><summary>查看收录分布</summary><div class="panel">'
        '<div class="stat-tabs" role="tablist" aria-label="图表类型" data-stat-tabs="pi-knowledge-stat-tab">%s</div>%s'
        '</div></details></section>'
    ) % (cards, tabs, panels)


def graph_page(data, chat_url="", pdf_upload=None, archive_root="", zotero=None, knowledge_root=None):
    """data 为 knowledge_store.merged() 的结果。"""
    papers = data["papers"]
    interpretations = data["interpretations"]
    entries = data.get("entries", [])
    interp_count = collections.Counter(i.get("paper_id") for i in interpretations)
    pdf_names = paper_pdf_names(papers)
    available = available_paper_pdfs(pdf_names, archive_root, papers, zotero)
    web_hashes = {f["sha256"] for e in entries for source in entry_web_sources(e) for f in source["pdfs"]}
    web_files = available_paper_pdfs(web_hashes, os.path.join(knowledge_root, WEB_ARCHIVE_DIR)) if knowledge_root else None

    nodes, links = [], []
    author_seen = {}
    for p in papers:
        doi = _doi_key(p.get("doi"))
        source_url = (paper_http_url(p.get("url")) or paper_http_url(p.get("doi"))
                      or ("https://doi.org/" + quote(doi, safe="/") if doi else ""))
        files = [{"name": f.get("name", "文献.pdf"),
                  "archive_name": pdf_names[f["sha256"]],
                  "zotero_url": attachment_url(f.get("zotero")),
                  "url": ("/docs/api/papers/%s/files/%s.pdf" % (quote(p["id"], safe=""), f["sha256"])
                          if not (archive_root or zotero) or f["sha256"] in available else "")}
                 for f in p.get("files") or [] if f.get("sha256") in pdf_names]
        nodes.append({"id": p["id"], "type": "paper", "label": p.get("title", ""),
                      "authors": p.get("authors", []), "year": p.get("year", ""),
                      "venue": p.get("venue", ""), "doi": p.get("doi", ""),
                      "url": p.get("url", ""), "source_url": source_url, "files": files,
                      "tags": p.get("tags", []), "notes": p.get("notes", ""),
                      "n_interp": interp_count.get(p["id"], 0)})
        for author in p.get("authors", []):
            aid = author_seen.get(author)
            if not aid:
                aid = "a-" + str(len(author_seen))
                author_seen[author] = aid
                nodes.append({"id": aid, "type": "author", "label": author})
            links.append({"source": p["id"], "target": aid, "kind": "author"})
    for c in data.get("citations", []):
        links.append({"source": c["from"], "target": c["to"], "kind": "cite",
                      "evidence": c.get("source", "")})
    for e in entries:
        nodes.append({"id": e["id"], "type": "entry", "label": e.get("title", ""),
                      "tags": e.get("tags", []), "content": e.get("content", ""),
                      "web_sources": entry_web_sources(e, web_files),
                      "stub": bool(e.get("stub")),
                      "added_at": e.get("added_at", ""), "updated_at": e.get("updated_at", "")})
    for w in data.get("wiki_links", []):
        links.append({"source": w["from"], "target": w["to"], "kind": "wiki"})
    keyword_ids = _keyword_nodes(nodes, links)
    pdf_entry = ('<a class="kb-primary-link" href="%s" target="_top">通过助手上传 PDF</a>' % _esc(chat_url)
                 if chat_url and not pdf_upload else PDF_IMPORT_BUTTON if pdf_upload else "")
    pdf_dialog = ""
    if pdf_upload:
        workspace, agent, chat_path = pdf_upload
        pdf_dialog = PDF_UPLOAD_DIALOG % {
            "limit": PAPER_FILE_LIMIT_MIB, "workspace": _esc(workspace), "agent": _esc(agent),
            "chat_path": _esc(chat_path), "chat_url": _esc(chat_url),
        }

    return (GRAPH_HTML
            .replace("{{CSS}}", DASHBOARD_THEME_CSS + FORM_CSS)
            .replace("{{GRAPH_CSS}}", GRAPH_CSS + STAT_TABS_CSS + H_BAR_CSS)
            .replace("{{STAT_TABS_SCRIPT}}", STAT_TABS_SCRIPT)
            .replace("{{OVERVIEW}}", _knowledge_overview(papers, entries, nodes, keyword_ids, available))
            .replace("{{PDF_ENTRY}}", pdf_entry)
            .replace("{{PDF_BUTTON}}", PDF_UPLOAD_BUTTON if pdf_upload else "")
            .replace("{{PDF_DIALOG}}", pdf_dialog)
            .replace("{{DATA}}", _json_for_script(
                {"nodes": nodes, "links": links, "interpretations": interpretations, "keywords": keyword_ids})))


# ================================================================ 成果看板

def _apply_filters(items, filters):
    kind = (filters.get("kind") or "").strip()
    project = (filters.get("project") or "").strip()
    member = (filters.get("member") or "").strip()
    q = (filters.get("q") or "").strip().lower()
    out = []
    for r in items:
        if kind and r.get("kind") != kind:
            continue
        if project and r.get("project", "") != project:
            continue
        if member and member not in (r.get("members") or []):
            continue
        if q and q not in " ".join(
                (r.get("title", ""), r.get("project", ""), r.get("status", ""),
                 r.get("notes", ""), " ".join(r.get("members") or []))).lower():
            continue
        out.append(r)
    return out


ACH_CSS = """
.muted, .chint { color: var(--board-muted); font-size: 12px }
.filters {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr)) minmax(0, 1.5fr) auto;
  gap: 12px;
  padding: 14px 16px;
  align-items: end;
  margin-bottom: 16px;
}
.filters label { display: grid; min-width: 0; gap: 5px; color: var(--board-muted); font-size: 12px }
.filters select, .filters input { width: 100%; min-height: 38px; font-size: 13px }
.filter-actions { display: flex; align-items: center; gap: 8px }
.filters .clear { padding: 7px 10px; color: var(--board-muted); text-decoration: none; white-space: nowrap }
.filters .clear:hover { background: var(--board-soft); color: var(--board-accent); border-radius: 8px }
.cards { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 14px; margin-bottom: 14px }
.panel { padding: 16px }
.panel h3 { margin: 0 0 12px; font-size: 15px }
.ach-stats { margin-bottom: 14px }
.ach-stats-head {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 8px 16px;
  margin-bottom: 12px;
}
.ach-stats-head h2 { margin: 0; font-size: 15px }
table.detail { min-width: 750px }
.detail td.num { font-variant-numeric: tabular-nums; white-space: nowrap }
.detail td { overflow-wrap: anywhere }
.badge { display: inline-block; background: var(--board-soft); color: var(--board-accent);
  border-radius: 999px; padding: 2px 8px; font-size: 12px }
.frow { display: flex; flex-wrap: wrap; gap: 8px; align-items: center;
  padding: 7px 8px; border-bottom: 1px solid var(--board-line); font-size: 13px }
.frow a { color: var(--board-accent); overflow-wrap: anywhere }
.frow .muted { margin-left: auto }
footer { padding-block: 18px 32px; color: var(--board-muted); font-size: 12px; overflow-wrap: anywhere }
@media (max-width: 850px) {
  .filters { grid-template-columns: repeat(2, minmax(0, 1fr)) }
  .filter-actions { grid-column: 1/-1 }
}
@media (max-width: 650px) {
  .cards { grid-template-columns: repeat(2, minmax(0, 1fr)) }
}
@media (max-width: 340px) {
  .filters { grid-template-columns: minmax(0, 1fr) }
}
"""

ACH_HTML = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>成果展示</title><style>{{CSS}}</style></head>
<body>
<header class="board-head board-shell">
  <div class="top">
    <div>
      <h1>成果展示</h1>
      <div class="meta">成果共 {{TOTAL}} 项{{FILTERED}} ｜ 生成时间：{{TIME}}</div>
    </div>
    <div class="ctl"><button type="button" aria-haspopup="dialog" onclick="openAch()">登记成果</button></div>
  </div>
</header>
<main class="board-shell">
  {{FILTERS}}
  <div class="cards">{{CARDS}}</div>
  <section class="panel ach-stats" aria-labelledby="ach-stats-title">
    <div class="ach-stats-head">
      <h2 id="ach-stats-title">成果统计</h2>
      <div class="stat-tabs" role="tablist" aria-label="统计维度" data-stat-tabs="pi-achievements-stat-tab">{{STAT_TABS}}</div>
    </div>
    {{STAT_PANELS}}
  </section>
  <div class="panel wide">
    <h3>逐条明细（按日期倒序）</h3>
    {{TABLE}}
  </div>
</main>
<footer class="board-shell">数据存在本机 /data/knowledge；附件归档在 /data/knowledge/files/&lt;成果id&gt;/，改动即时保存（改前自动备份）。</footer>

<dialog id="files-dialog" aria-labelledby="files-heading">
  <h2 id="files-heading">附件归档</h2>
  <p class="muted" id="files-for" style="font-size:12px;margin:0 0 10px"></p>
  <div id="files-list"></div>
  <div class="row"><label>上传文件（单个 ≤ 30 MiB，同名拒绝，自动归档到该成果目录）</label>
    <input type="file" id="ff-file"></div>
  <div class="actions">
    <button type="button" class="ghost" onclick="document.getElementById('files-dialog').close()">关闭</button>
    <button type="button" id="file-upload">上传</button>
  </div>
</dialog>

<dialog id="ach-dialog" aria-labelledby="ach-dialog-title">
  <h2 id="ach-dialog-title">登记成果</h2>
  <form method="dialog" onsubmit="return false">
    <div class="row2">
      <div class="row"><label>类型 *</label>
        <select id="af-kind">{{KINDS}}</select></div>
      <div class="row"><label>状态</label><input id="af-status" list="status-list" maxlength="30">
        <datalist id="status-list">{{STATUSES}}</datalist></div>
    </div>
    <div class="row"><label>名称 *</label><input id="af-title" maxlength="300"></div>
    <div class="row2">
      <div class="row"><label>日期</label><input id="af-date" placeholder="YYYY-MM-DD" maxlength="10"></div>
      <div class="row"><label>所属项目</label><input id="af-project" maxlength="120" list="project-list">
        <datalist id="project-list">{{PROJECTS}}</datalist></div>
    </div>
    <div class="row"><label>参与成员（逗号分隔）</label><input id="af-members" maxlength="300"></div>
    <div class="row"><label>链接 / 编号</label><input id="af-link" maxlength="400"></div>
    <div class="row"><label>备注</label><textarea id="af-notes" maxlength="2000"></textarea></div>
    <div class="actions">
      <button type="button" class="ghost" onclick="document.getElementById('ach-dialog').close()">取消</button>
      <button type="button" id="ach-save">保存</button>
    </div>
  </form>
</dialog>

<script>
{{STAT_TABS_SCRIPT}}

var api = function(path, method, body){
  fetch('/docs/api/' + path, {method: method || 'POST',
    headers: {'Content-Type': 'application/json', 'X-Requested-With': 'pi-knowledge'},
    body: body ? JSON.stringify(body) : undefined
  }).then(function(r){ return r.json().then(function(j){ return {ok: r.ok, j: j}; }); })
    .then(function(r){
      if (!r.ok) { alert(r.j.error || '操作失败'); return; }
      location.reload();
    });
};
var editing = null;
function openAch(id){
  editing = id || null;
  var item = (id ? ITEMSById[id] : null) || {};
  document.getElementById('ach-dialog-title').textContent = id ? '编辑成果' : '登记成果';
  document.getElementById('af-kind').value = item.kind || '论文';
  document.getElementById('af-status').value = item.status || '';
  document.getElementById('af-title').value = item.title || '';
  document.getElementById('af-date').value = item.date || '';
  document.getElementById('af-project').value = item.project || '';
  document.getElementById('af-members').value = (item.members || []).join(', ');
  document.getElementById('af-link').value = item.link || '';
  document.getElementById('af-notes').value = item.notes || '';
  document.getElementById('ach-dialog').showModal();
}
document.getElementById('ach-save').addEventListener('click', function(){
  var body = {kind: document.getElementById('af-kind').value,
              title: document.getElementById('af-title').value,
              date: document.getElementById('af-date').value,
              project: document.getElementById('af-project').value,
              members: document.getElementById('af-members').value,
              status: document.getElementById('af-status').value,
              link: document.getElementById('af-link').value,
              notes: document.getElementById('af-notes').value};
  if (!body.title.trim()) { alert('名称必填'); return; }
  if (editing) api('achievements/' + editing, 'PUT', body);
  else api('achievements', 'POST', body);
});
function delAch(id){
  if (!confirm('删除这条成果？它的附件归档目录会一并删除（删除前有自动备份）。')) return;
  api('achievements/' + id, 'DELETE');
}
// ---- 附件归档 ----
var filesFor = null;
function fmtSize(n){
  if (n >= 1048576) return (n / 1048576).toFixed(1) + ' MB';
  if (n >= 1024) return (n / 1024).toFixed(0) + ' KB';
  return n + ' B';
}
function fileUrl(id, name){ return '/docs/api/achievements/' + id + '/files/' + encodeURIComponent(name); }
function openFiles(id){
  filesFor = id;
  var item = ITEMSById[id] || {};
  document.getElementById('files-for').textContent = '成果：' + (item.title || id);
  renderFiles();
  document.getElementById('files-dialog').showModal();
}
function renderFiles(){
  var item = ITEMSById[filesFor] || {};
  var list = item.files || [];
  document.getElementById('files-list').innerHTML = list.length ? list.map(function(f){
    return '<div class="frow"><a href="' + fileUrl(filesFor, f.name) + '" target="_blank">' +
      esc(f.name) + '</a><span class="muted">' + fmtSize(f.size) + ' · ' + esc(f.added_at || '') + '</span>' +
      '<button class="mini danger" onclick="delFile(\\'' +
      encodeURIComponent(f.name).replace(/'/g, '%27') + '\\')">删除</button></div>';
  }).join('') : '<p class="muted" style="margin:4px 0">还没有附件。选择文件点「上传」，文件会归档到该成果目录。</p>';
}
document.getElementById('file-upload').addEventListener('click', function(){
  var inp = document.getElementById('ff-file');
  var f = inp.files && inp.files[0];
  if (!f) { alert('先选择要上传的文件'); return; }
  if (f.size > 30 * 1024 * 1024) { alert('文件超过 30 MiB，请压缩后再传'); return; }
  var reader = new FileReader();
  reader.onload = function(){
    var b64 = String(reader.result).split(',')[1] || '';
    api('achievements/' + filesFor + '/files', 'POST', {name: f.name, data: b64});
  };
  reader.readAsDataURL(f);
});
function delFile(encName){
  if (!confirm('删除这个附件文件？（登记与磁盘文件一并删除）')) return;
  api('achievements/' + filesFor + '/files/' + encName, 'DELETE');
}
function esc(s){ var d = document.createElement('div'); d.textContent = s == null ? '' : String(s); return d.innerHTML; }
</script>
<script>var ITEMSById = {{DATA}};</script>
</body></html>
"""


def achievements_page(data, filters=None, today=None):
    items = data["achievements"]
    filters = filters or {}
    shown = _apply_filters(items, filters)
    active = any((filters.get(k) or "").strip() for k in FILTER_KEYS)

    def year_of(r):
        return (r.get("date") or "")[:4]

    this_year = (today or dt.date.today()).strftime("%Y")
    kinds = collections.Counter(r.get("kind", "其他") for r in shown)
    years = collections.Counter(year_of(r) for r in shown if year_of(r))
    projects = collections.Counter(r.get("project", "未填项目") for r in shown)
    members = collections.Counter()
    for r in shown:
        for m in (r.get("members") or []):
            members[m] += 1

    cards = "".join([
        card("成果总数", len(shown), "全库 %d 项" % len(items) if len(items) != len(shown) else "",
             prominent=True),
        card("论文", kinds.get("论文", 0)),
        card("专利", kinds.get("专利", 0), "含软著 %d 项" % kinds.get("软著", 0)),
        card("报告与获奖", kinds.get("报告", 0) + kinds.get("获奖", 0)),
        card(this_year + " 年", sum(1 for r in shown if year_of(r) == this_year)),
    ])

    statistics = (
        ("kind", "类型", kinds.most_common()),
        ("year", "年份", sorted(years.items(), reverse=True)),
        ("project", "项目", projects.most_common(8)),
        ("member", "成员", members.most_common(8)),
    )
    stat_tabs, stat_panels = _stat_tabs("ach-stat", (
        (key, label, hbars(counts)) for key, label, counts in statistics))

    head = "".join('<th scope="col">%s</th>' % h for h in
                   ("日期", "类型", "成果名称", "所属项目", "成员", "状态", "附件", "操作"))
    ordered = sorted(shown, key=lambda r: (r.get("date") or ""), reverse=True)
    rows = []
    for r in ordered:
        status = r.get("status", "")
        badge = ('<span class="badge">%s</span>' % _esc(status)) if status else '<span class="muted">—</span>'
        n_files = len(r.get("files") or [])
        files_cell = ('<button class="mini" onclick="openFiles(\'%s\')">附件 %d</button>' % (_esc(r["id"]), n_files)
                      if n_files else
                      '<button class="mini ghost" onclick="openFiles(\'%s\')">附件</button>' % _esc(r["id"]))
        rows.append(
            "<tr><td class='num'>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td>"
            "<td style='white-space:nowrap'>"
            "<button class='mini ghost' onclick=\"openAch('%s')\">编辑</button> "
            "<button class='mini danger' onclick=\"delAch('%s')\">删除</button></td></tr>"
            % (_esc(r.get("date", "")), _esc(r.get("kind", "")),
               _esc(_cut(r.get("title", ""), 46)), _esc(r.get("project", "")),
               _esc("、".join(r.get("members") or [])), badge, files_cell,
               _esc(r["id"]), _esc(r["id"])))
    if not ordered:
        table = '<p class="empty">还没有符合条件的成果。点右上角「登记成果」录入第一条。</p>'
    else:
        table = ('<div class="table-scroll" tabindex="0" role="region" aria-label="成果明细">'
                 '<table class="detail"><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>'
                 % (head, "".join(rows)))

    options = {
        "kind": list(ACHIEVE_KINDS),
        "project": sorted({r.get("project", "") for r in items if r.get("project")}),
        "member": sorted({m for r in items for m in (r.get("members") or [])}),
    }
    filter_html = (
        '<form class="filters" method="get" action="/docs/results">'
        '<label>类型 ' + _select("kind", options["kind"], filters.get("kind", "")) + '</label>'
        '<label>项目 ' + _select("project", options["project"], filters.get("project", "")) + '</label>'
        '<label>成员 ' + _select("member", options["member"], filters.get("member", "")) + '</label>'
        '<label>关键词 <input name="q" value="%s" placeholder="名称/状态/备注"></label>'
        '<div class="filter-actions"><button class="ghost" type="submit">筛选</button>'
        % _esc(filters.get("q", "")) +
        ('<a class="clear" href="/docs/results">清除</a>' if active else "") +
        "</div></form>")

    page = (ACH_HTML
            .replace("{{CSS}}", DASHBOARD_THEME_CSS + FORM_CSS + ACH_CSS + STAT_TABS_CSS + H_BAR_CSS)
            .replace("{{STAT_TABS_SCRIPT}}", STAT_TABS_SCRIPT)
            .replace("{{TOTAL}}", str(len(items)))
            .replace("{{FILTERED}}", "，筛选后 %d 项" % len(shown) if active else "")
            .replace("{{TIME}}", str(data.get("generated_at") or ""))
            .replace("{{FILTERS}}", filter_html)
            .replace("{{CARDS}}", cards)
            .replace("{{STAT_TABS}}", stat_tabs)
            .replace("{{STAT_PANELS}}", stat_panels)
            .replace("{{TABLE}}", table)
            .replace("{{KINDS}}", "".join('<option>%s</option>' % _esc(k) for k in ACHIEVE_KINDS))
            .replace("{{STATUSES}}", "".join('<option value="%s">' % _esc(s) for s in STATUS_HINTS))
            .replace("{{PROJECTS}}", "".join('<option value="%s">' % _esc(p) for p in options["project"]))
            .replace("{{DATA}}", _json_for_script({r["id"]: r for r in items})))
    return page
