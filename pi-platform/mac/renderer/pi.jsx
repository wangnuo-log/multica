import React, { useState, useEffect } from "react";
import { createPortal } from "react-dom";
import { useNavigation } from "@multica/views/navigation";
import styles from "pi:styles";
import { action, rows, slug, team } from "./store.js";

const edit = (kind, id = "") => action("edit", { kind, id });
const active = (kind) => rows.filter((r) => !r.archived && r.kind === kind);
const money = (n) =>
  Number(n / 100).toLocaleString("zh-CN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
const total = (records) => records.reduce((n, r) => n + r.cents, 0);
const dayKey = (date) =>
  [
    date.getFullYear(),
    String(date.getMonth() + 1).padStart(2, "0"),
    String(date.getDate()).padStart(2, "0"),
  ].join("-");
const dateOf = (r) => (r.day ? dayKey(new Date(r.day)) : "");
const projectName = (r) =>
  rows.find((p) => p.id === r.project)?.title || "公共";

function Isolated({ theme, children }) {
  const [root, set] = useState(null);
  return (
    <div
      style={{ height: "100%", overflow: "auto", textAlign: "left" }}
      ref={(node) => {
        if (node && !node.shadowRoot) set(node.attachShadow({ mode: "open" }));
      }}
    >
      {root &&
        createPortal(
          <>
            <style>
              {styles[theme]
                .replaceAll(":root", ":host")
                .replaceAll("body{", ".screen{")
                .replaceAll("body {", ".screen {") +
                " .screen{min-height:100%;scrollbar-width:thin;letter-spacing:normal;text-align:left} a,button,[data-edit]{cursor:pointer} [data-edit]:hover{color:var(--board-accent)}"}
            </style>
            <div className="screen">{children}</div>
          </>,
          root,
        )}
    </div>
  );
}

function Cards({ items }) {
  return items.map(([label, value, hint], i) => (
    <div key={label} className={"card" + (i ? "" : " primary")}>
      <div className="clabel">{label}</div>
      <div className="cvalue">{value}</div>
      {hint && <div className="chint">{hint}</div>}
    </div>
  ));
}

function Select({ label, options, value, onChange, all = "全部" }) {
  return (
    <label>
      {label}
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">{all}</option>
        {[...new Set(options.filter(Boolean))].map((v) => (
          <option key={v}>{v}</option>
        ))}
      </select>
    </label>
  );
}

function Finance() {
  const all = active("报销");
  const [project, P] = useState(""),
    [kind, K] = useState(""),
    [state, S] = useState(""),
    [text, T] = useState(""),
    [period, D] = useState(0),
    [auto, A] = useState(false);
  useEffect(() => {
    if (auto) {
      const timer = setInterval(() => location.reload(), 60000);
      return () => clearInterval(timer);
    }
  }, [auto]);
  const today = dayKey(new Date());
  const picked = all.filter(
    (r) =>
      (!project || projectName(r) === project) &&
      (!kind || kind === r.category) &&
      (!state || state === r.state) &&
      [r.title, r.note, r.category, projectName(r)].join(" ").includes(text),
  );
  const prev = dayKey(
    new Date(new Date().getFullYear(), new Date().getMonth() - 1, 1),
  ).slice(0, 7);
  const lists = [
    picked.filter((r) => dateOf(r).slice(0, 7) === today.slice(0, 7)),
    picked.filter((r) => dateOf(r).slice(0, 7) === prev),
    picked.filter((r) => dateOf(r).slice(0, 4) === today.slice(0, 4)),
    picked,
  ];
  const data = lists[period],
    sum = total(data),
    excluded = total(data.filter((r) => r.state === "无法开票"));
  const groups = [...new Set(data.map((r) => r.category || "未分类"))].map(
    (name) => [name, data.filter((r) => (r.category || "未分类") === name)],
  );
  const max = Math.max(1, ...groups.map((g) => total(g[1])));
  let offset = 0;
  return (
    <Isolated theme="board">
      <header className="board-head board-shell">
        <div className="top">
          <div>
            <h1>报销台账</h1>
            <div className="meta">
              数据源：本机资料库 ｜ 台账共 {all.length} 条
            </div>
          </div>
          <div className="ctl">
            <button className="action" onClick={() => edit("报销")}>
              登记支出
            </button>
            <button
              className="secondary ghost"
              onClick={() => location.reload()}
            >
              刷新
            </button>
            <label>
              <input
                type="checkbox"
                checked={auto}
                onChange={(e) => A(e.target.checked)}
              />{" "}
              每 60 秒刷新
            </label>
          </div>
        </div>
      </header>
      <main className="board-shell">
        <form
          className="filters"
          onSubmit={(e) => {
            e.preventDefault();
            D(3);
          }}
        >
          <Select
            label="所属项目"
            options={all.map(projectName)}
            value={project}
            onChange={P}
          />
          <Select
            label="类目"
            options={all.map((r) => r.category)}
            value={kind}
            onChange={K}
          />
          <Select
            label="开票状态"
            options={all.map((r) => r.state)}
            value={state}
            onChange={S}
          />
          <label>
            关键词
            <input
              placeholder="内容/销售方/发票号"
              value={text}
              onChange={(e) => T(e.target.value)}
            />
          </label>
          <button className="ghost">筛选</button>
        </form>
        <div className="tabs">
          {[
            "本月 (" + today.slice(0, 7).replace("-", ".") + ")",
            "上月 (" + prev.replace("-", ".") + ")",
            "今年 (" + today.slice(0, 4) + ")",
            "全部",
          ].map((label, i) => (
            <button
              key={label}
              className={"tab" + (i === period ? " active" : "")}
              onClick={() => D(i)}
            >
              {label} <span>{lists[i].length} 张</span>
            </button>
          ))}
        </div>
        <section className="period active">
          <div className="cards">
            <Cards
              items={[
                ["票面合计", "¥" + money(sum)],
                ["报销金额", "¥" + money(sum - excluded)],
                ["不可报销", "¥" + money(excluded)],
                ["记录数", data.length + " 张"],
              ]}
            />
          </div>
          <div className="grid">
            <div className="panel">
              <h2>
                类目分布 <small>按张数</small>
              </h2>
              {data.length ? (
                <div className="chartrow">
                  <svg viewBox="0 0 150 150" width="150" height="150">
                    {groups.map(([name, items], i) => {
                      const length = (items.length / data.length) * 100,
                        start = offset;
                      offset += length;
                      return (
                        <circle
                          key={name}
                          cx="75"
                          cy="75"
                          r="64.5"
                          fill="none"
                          strokeWidth="17"
                          stroke={styles.palette[i % styles.palette.length]}
                          pathLength="100"
                          strokeDasharray={length + " " + (100 - length)}
                          strokeDashoffset={-start}
                          transform="rotate(-90 75 75)"
                        />
                      );
                    })}
                    <text
                      x="75"
                      y="77"
                      textAnchor="middle"
                      fontSize="22"
                      fontWeight="600"
                    >
                      {data.length}
                    </text>
                    <text
                      x="75"
                      y="95"
                      textAnchor="middle"
                      fontSize="11"
                      fill="#64748b"
                    >
                      合计
                    </text>
                  </svg>
                  <ul className="legend">
                    {groups.map(([name, items], i) => (
                      <li key={name}>
                        <span
                          className="dot"
                          style={{
                            background:
                              styles.palette[i % styles.palette.length],
                          }}
                        />
                        <span>{name}</span>
                        <b>{items.length}</b>
                        <em>
                          {((items.length / data.length) * 100).toFixed(1)}%
                        </em>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : (
                <p className="empty">暂无数据</p>
              )}
            </div>
            <div className="panel">
              <h2>
                类目金额 <small>按票面金额</small>
              </h2>
              {groups.map(([name, items]) => (
                <div key={name} className="hbar">
                  <span className="hlabel">{name}</span>
                  <span className="htrack">
                    <span
                      className="hfill"
                      style={{
                        width: (100 * total(items)) / max + "%",
                        background: styles.palette[0],
                      }}
                    />
                  </span>
                  <span className="hvalue">{money(total(items))} 元</span>
                </div>
              ))}
            </div>
            <div className="panel wide">
              <h2>逐条明细</h2>
              <table>
                <thead>
                  <tr>
                    {[
                      "日期",
                      "所属项目",
                      "类目",
                      "内容",
                      "金额",
                      "开票状态",
                    ].map((v) => (
                      <th key={v}>{v}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {data.map((r) => (
                    <tr key={r.id} data-edit onClick={() => edit(r.kind, r.id)}>
                      <td>{dateOf(r)}</td>
                      <td>{projectName(r)}</td>
                      <td>{r.category}</td>
                      <td>{r.title}</td>
                      <td>{money(r.cents)}</td>
                      <td>{r.state}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </section>
      </main>
    </Isolated>
  );
}

function CalendarView({ progress }) {
  const nav = useNavigation();
  const [day, D] = useState(new Date()),
    [range, R] = useState(0),
    [kind, K] = useState(""),
    [status, S] = useState(""),
    [project, P] = useState("");
  const today = dayKey(new Date()),
    end = new Date();
  end.setDate(end.getDate() + 7);
  const year = day.getFullYear(),
    month = day.getMonth();
  const shift = (new Date(year, month, 1).getDay() + 6) % 7,
    last = new Date(year, month + 1, 0).getDate();
  const selected = [...active("日历"), ...active("任务")].filter(
    (r) =>
      (!kind || kind === r.kind) &&
      (!status || status === r.state) &&
      (!project || projectName(r) === project),
  );
  const dates = [
    selected.filter((r) => dateOf(r) >= today && dateOf(r) < dayKey(end)),
    selected.filter((r) => r.day && dateOf(r) < today && r.state !== "已完成"),
    selected.filter((r) => !r.day),
    selected.filter((r) => dateOf(r) === dayKey(day)),
  ];
  const names = ["未来 7 天", "已逾期", "未设截止日", dayKey(day)];
  const change = (newDay) => {
    D(newDay);
    R(3);
  };
  return (
    <Isolated theme="calendar">
      <main className="wb">
        <header className="wb-header">
          <div className="wb-top">
            <h1>工作台</h1>
            <div className="wb-actions">
              <a
                className="new-meeting"
                onClick={() => edit(progress ? "项目" : "日历")}
              >
                {progress ? "新建项目" : "登记会议"}
              </a>
            </div>
          </div>
          <nav className="wb-tabs">
            {["我的待办", "项目进度"].map((name, i) => (
              <a
                key={name}
                aria-current={!!i === progress ? "page" : undefined}
                onClick={() =>
                  nav.push("/" + slug + (i ? "/achievements" : "/calendar"))
                }
              >
                {name}
              </a>
            ))}
          </nav>
        </header>
        {progress ? (
          <section className="panel" style={{ padding: 20 }}>
            <h2>项目进度</h2>
            {active("项目").map((p) => {
              const items = active("任务").filter((r) => r.project === p.id),
                done = items.filter((r) => r.state === "已完成").length;
              return (
                <p
                  key={p.id}
                  data-edit
                  onClick={() => nav.push("/" + slug + "/projects/" + p.id)}
                >
                  {p.title}　<progress max={items.length || 1} value={done} />　
                  {done} / {items.length}
                </p>
              );
            })}
          </section>
        ) : (
          <>
            <nav className="view-tabs">
              {names.slice(0, 3).map((name, i) => (
                <a
                  key={i}
                  className="nav-button"
                  aria-current={i === range ? "page" : "false"}
                  onClick={() => R(i)}
                >
                  {name}
                  {i ? " " + dates[i].length : ""}
                </a>
              ))}
              <span
                style={{
                  marginLeft: "auto",
                  fontSize: 12,
                  alignSelf: "center",
                  color: "var(--board-muted)",
                }}
              >
                北京时间
              </span>
            </nav>
            <form
              className="todo-filters"
              onSubmit={(e) => {
                e.preventDefault();
                R(0);
              }}
            >
              <Select
                label="事项类型"
                options={["任务", "日历"]}
                value={kind}
                onChange={K}
                all="全部事件"
              />
              <Select
                label="所属课题"
                options={active("项目").map((p) => p.title)}
                value={project}
                onChange={P}
                all="全部课题"
              />
              <Select
                label="任务状态"
                options={active("任务").map((r) => r.state)}
                value={status}
                onChange={S}
                all="全部状态"
              />
              <button>筛选</button>
            </form>
            <div className="layout">
              <section className="panel agenda">
                <h2>{names[range]}</h2>
                {dates[range].length ? (
                  dates[range].map((r) => (
                    <p key={r.id} data-edit onClick={() => edit(r.kind, r.id)}>
                      {dateOf(r)}　{r.title} · {r.state}
                    </p>
                  ))
                ) : (
                  <p className="no-events">
                    {names[range]}没有符合条件的事项。
                  </p>
                )}
              </section>
              <aside className="column">
                <section className="panel month">
                  <div className="month-head">
                    <h2>
                      {year} 年 {month + 1} 月
                    </h2>
                    <nav>
                      <a
                        className="nav-button"
                        style={{ paddingInline: 10 }}
                        onClick={() => change(new Date(year, month - 1, 1))}
                      >
                        ‹
                      </a>
                      <a
                        className="nav-button"
                        style={{ paddingInline: 10 }}
                        onClick={() => change(new Date())}
                      >
                        今天
                      </a>
                      <a
                        className="nav-button"
                        style={{ paddingInline: 10 }}
                        onClick={() => change(new Date(year, month + 1, 1))}
                      >
                        ›
                      </a>
                    </nav>
                  </div>
                  <div className="legend">
                    <span className="deadline">任务截止</span>
                    <span className="meeting">会议</span>
                  </div>
                  <table>
                    <thead>
                      <tr>
                        {[..."一二三四五六日"].map((d) => (
                          <th key={d}>{d}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {Array.from(
                        { length: Math.ceil((last + shift) / 7) },
                        (_, w) => (
                          <tr key={w}>
                            {Array.from({ length: 7 }, (_, i) => {
                              const n = w * 7 + i + 1 - shift,
                                date = new Date(year, month, n),
                                key = dayKey(date);
                              return n < 1 || n > last ? (
                                <td key={i} className="empty" />
                              ) : (
                                <td
                                  key={i}
                                  className={
                                    "day" +
                                    (key === today ? " today" : "") +
                                    (range === 3 && key === dayKey(day)
                                      ? " selected"
                                      : "")
                                  }
                                >
                                  <a onClick={() => change(date)}>
                                    <b>{n}</b>
                                    <span className="dots">
                                      {["任务", "日历"].map((k, j) =>
                                        selected.some(
                                          (r) =>
                                            r.kind === k && dateOf(r) === key,
                                        ) ? (
                                          <i
                                            key={k}
                                            className={
                                              j ? "meeting" : "deadline"
                                            }
                                          />
                                        ) : null,
                                      )}
                                    </span>
                                  </a>
                                </td>
                              );
                            })}
                          </tr>
                        ),
                      )}
                    </tbody>
                  </table>
                </section>
              </aside>
            </div>
          </>
        )}
      </main>
    </Isolated>
  );
}

function Knowledge() {
  const [graph, G] = useState(false),
    [filter, F] = useState(0),
    [text, T] = useState(""),
    [id, I] = useState(""),
    [zoom, Z] = useState(1);
  const all = active("知识图谱");
  const data = all.filter(
    (r) =>
      (!graph || !filter || r.state === (filter === 1 ? "文献" : "词条")) &&
      (r.title + r.note).includes(text),
  );
  const current = data.find((r) => r.id === id) || data[0];
  const papers = all.filter((r) => r.state === "文献");
  const nodes = data.map((r, i) => ({
    ...r,
    x:
      600 +
      Math.cos((i * 2 * Math.PI) / data.length) * (data.length > 1 ? 425 : 0),
    y: 380 + Math.sin((i * 2 * Math.PI) / data.length) * 300,
  }));
  return (
    <Isolated theme="knowledge">
      <header className="kb-header board-head board-shell">
        <div className="top">
          <div>
            <h1>知识库</h1>
            <p className="meta">默认知识库</p>
          </div>
          <div className="ctl">
            <button className="ghost" onClick={() => edit("知识图谱")}>
              新建主题
            </button>
            <button className="ghost" onClick={() => edit("成果")}>
              登记成果
            </button>
          </div>
        </div>
        <h2>知识库概览</h2>
        <div
          className="cards"
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(4,1fr)",
            gap: 12,
            marginBottom: 16,
          }}
        >
          <Cards
            items={[
              ["收录文献", papers.length],
              [
                "关键词",
                new Set(all.map((r) => r.category).filter(Boolean)).size,
                "按标签去重",
              ],
              ["主题", all.length - papers.length],
              [
                "归档 PDF",
                papers
                  .flatMap((r) => r.files || [])
                  .filter((f) => /\.pdf$/i.test(f)).length,
              ],
            ]}
          />
        </div>
        <div className="kb-toolbar">
          <div className="kg-views">
            {["阅读", "知识图谱"].map((s, i) => (
              <button
                key={s}
                className={graph === !!i ? "on" : ""}
                onClick={() => G(!!i)}
              >
                {s}
              </button>
            ))}
          </div>
          <div className="kb-search">
            <span>⌕</span>
            <input
              type="search"
              value={text}
              onChange={(e) => T(e.target.value)}
              placeholder="搜索标题、关键词或正文"
            />
          </div>
        </div>
      </header>
      <main
        className="kg-layout board-shell"
        data-view={graph ? "graph" : "list"}
      >
        <aside className="kb-index">
          <div className="kb-index-head">
            <h2>目录</h2>
            {data.length}
          </div>
          <nav className="kg-list" id="kg-list">
            {data.map((r) => (
              <button key={r.id} onClick={() => I(r.id)}>
                {r.title}
              </button>
            ))}
          </nav>
        </aside>
        <section className="kg-stage">
          <div className="kb-graph-filters" id="kb-graph-filters">
            {["全部", "文献", "主题"].map((name, i) => (
              <button
                key={name}
                data-graph-type={["all", "paper", "entry"][i]}
                aria-pressed={filter === i}
                onClick={() => F(i)}
              >
                {name}
              </button>
            ))}
          </div>
          <div className="kb-graph-canvas">
            <div className="kb-graph-controls">
              {["−", "100%", "+"].map((v, i) => (
                <button
                  className="ghost mini"
                  key={v}
                  onClick={() =>
                    Z(
                      i === 1
                        ? 1
                        : Math.min(3, Math.max(0.5, zoom + (i - 1) * 0.25)),
                    )
                  }
                >
                  {v}
                </button>
              ))}
            </div>
            <svg id="kg-svg" viewBox="0 0 1200 760">
              <g
                transform={
                  "translate(600,380) scale(" + zoom + ") translate(-600,-380)"
                }
              >
                {nodes.map((n) => (
                  <g key={n.id}>
                    {nodes
                      .filter((t) => n.links?.includes(t.id))
                      .map((t) => (
                        <line
                          key={t.id}
                          stroke="#aabbb4"
                          strokeWidth="3"
                          x1={n.x}
                          y1={n.y}
                          x2={t.x}
                          y2={t.y}
                        />
                      ))}
                  </g>
                ))}
                {nodes.map((n) => (
                  <g
                    key={n.id}
                    onClick={() => I(n.id)}
                    style={{ cursor: "pointer" }}
                  >
                    <circle
                      cx={n.x}
                      cy={n.y}
                      r="16"
                      fill={n.state === "文献" ? "#187358" : "#6363a8"}
                    />
                    <text
                      x={n.x}
                      y={n.y + 44}
                      textAnchor="middle"
                      fontSize="22"
                    >
                      {n.title}
                    </text>
                  </g>
                ))}
              </g>
            </svg>
          </div>
        </section>
        <article className="kg-side" id="kg-detail">
          {current ? (
            <>
              {current.state}
              <h1>{current.title}</h1>
              <p style={{ whiteSpace: "pre-wrap" }}>{current.note}</p>
              {["链接到", "反向链接"].map((s, i) => (
                <p key={s}>
                  {s}　
                  {data
                    .filter((r) =>
                      i
                        ? r.links?.includes(current.id)
                        : current.links?.includes(r.id),
                    )
                    .map((r) => (
                      <button key={r.id} onClick={() => I(r.id)}>
                        {r.title}
                      </button>
                    ))}
                </p>
              ))}
              <button
                className="ghost"
                onClick={() => edit("知识图谱", current.id)}
              >
                编辑
              </button>
            </>
          ) : (
            <h2>开始整理资料</h2>
          )}
        </article>
      </main>
    </Isolated>
  );
}

export default function PI({ page }) {
  if (team)
    return (
      <div className="m-auto">
        团队快照仅含项目和任务，请返回团队同步使用完整工作台。
      </div>
    );
  if (page === "board") return <Finance />;
  if (page === "calendar" || page === "achievements")
    return <CalendarView progress={page === "achievements"} />;
  if (page === "knowledge-graph") return <Knowledge />;
  return (
    <div className="m-auto space-y-4 p-8">
      <h2>团队服务</h2>
      <p>此功能需连接工作台。本机资料不会自动上传。</p>
      <button onClick={() => action("team")}>团队同步</button>　
      <button onClick={() => action("legacy")}>打开完整工作台 ↗</button>
    </div>
  );
}
