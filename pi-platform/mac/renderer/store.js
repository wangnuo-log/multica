export const slug = "workspace";
const userId = "00000000-0000-4000-8000-000000000001";
const stamp = new Date().toISOString();
const me = {
  id: userId,
  name: "PI",
  email: "local@example.invalid",
  avatar_url: null,
  language: "zh-Hans",
  timezone: null,
  onboarded_at: stamp,
  created_at: stamp,
  updated_at: stamp,
};
export const workspace = {
  id: "00000000-0000-4000-8000-000000000002",
  name: "Multica PI",
  slug,
  settings: {},
  repos: [],
  issue_prefix: "MPI",
  created_at: stamp,
  updated_at: stamp,
};
const member = {
  ...me,
  id: "00000000-0000-4000-8000-000000000003",
  user_id: userId,
  workspace_id: workspace.id,
  role: "owner",
};
export const action = (type, body = {}) =>
  window.webkit.messageHandlers.library.postMessage({ type, ...body });
export let rows = [];
export let team = false;
export async function load() {
  const result = JSON.parse(await action("read"));
  team = !Array.isArray(result);
  if (!team) {
    rows = result;
    return;
  }
  workspace.name = result.space.name;
  const project = (r, kind) => ({
    id: r.id,
    kind,
    title: r.title,
    note: r.description,
    project: r.project_id,
    code: r.identifier,
    state: states[r.status],
    phase: r.status,
    archived: false,
  });
  rows = [
    ...result.projects.map((r) => project(r, "项目")),
    ...result.issues.map((r) => project(r, "任务")),
  ];
}
export const states = {
  backlog: "待规划",
  todo: "待办",
  in_progress: "进行中",
  in_review: "审核中",
  blocked: "已阻塞",
  done: "已完成",
  cancelled: "已取消",
};
const categories = Object.keys(states);
const prefs = new Map();
const list = (kind) => rows.filter((r) => r.kind === kind && !r.archived);
const common = (r) => ({
  workspace_id: workspace.id,
  id: r.id,
  title: r.title,
  description: r.note || "",
  creator_type: "member",
  creator_id: userId,
  created_at: r.created || stamp,
  updated_at: r.modified || stamp,
  last_activity_at: r.modified || stamp,
  priority: r.priority || "none",
  start_date: r.start || null,
  due_date: r.day || null,
});
function dataset() {
  const tasks = rows.filter((r) => r.kind === "任务");
  const issues = tasks
    .map((r, i) => {
      const status = categories.find((k) => states[k] === r.state) || "todo";
      const number = r.number || tasks.length - i;
      return {
        ...common(r),
        number,
        identifier: r.code || "MPI-" + number,
        status,
        status_category: status,
        status_name: "",
        labels: [],
        metadata: {},
        properties: {},
        position: r.position ?? i,
        revision: 1,
        assignee_type: r.mine ? "member" : null,
        assignee_id: r.mine ? userId : null,
        parent_issue_id: r.parent || null,
        project_id: r.project || null,
        archived: r.archived,
      };
    })
    .filter((i) => !i.archived);
  const projects = list("项目").map((r) => {
    const group = issues.filter((i) => i.project_id === r.id);
    return {
      ...common(r),
      icon: r.icon || null,
      status:
        r.phase ||
        { 进行中: "in_progress", 已完成: "completed" }[r.state] ||
        "planned",
      lead_type: null,
      lead_id: null,
      visibility: "workspace",
      issue_count: group.length,
      done_count: group.filter((v) => v.status === "done").length,
      resource_count: 0,
      archived_at: null,
    };
  });
  return { issues, projects };
}
function value(issue, kind) {
  if (kind === "project") return issue.project_id || "none";
  if (kind === "assignee")
    return issue.assignee_id ? "member:" + userId : "none";
  return issue[kind] || "none";
}
function table(endpoint, body, issues) {
  const { scope = {}, filters: f = {}, sort = {} } = body.query || {};
  const match = (keys, key, v) =>
    !keys?.length || keys.includes(v) !== !!f.negate?.includes(key);
  const data = issues.filter(
    (i) =>
      (!scope.project_id || scope.project_id === i.project_id) &&
      match(f.statuses, "statuses", i.status) &&
      match(f.priorities, "priorities", i.priority) &&
      ((!f.project_ids?.length && !f.include_no_project) ||
        f.project_ids?.includes(i.project_id) ||
        (f.include_no_project && !i.project_id)) &&
      (!f.relations?.length ||
        f.relations.some(
          (r) =>
            ["created", "subscribed"].includes(r) ||
            (r === "assigned" && i.assignee_id),
        )) &&
      ((!f.assignees?.length && !f.include_no_assignee) ||
        f.assignees?.some((a) => a.id === i.assignee_id) ||
        (f.include_no_assignee && !i.assignee_id)) &&
      !f.working_only &&
      (!f.working_issue_ids || f.working_issue_ids.includes(i.id)) &&
      (!f.unread_issue_ids || f.unread_issue_ids.includes(i.id)) &&
      (f.include_sub_issues !== false || !i.parent_issue_id),
  );
  if (sort.field)
    data.sort(
      (a, b) =>
        String(a[sort.field] ?? "").localeCompare(
          String(b[sort.field] ?? ""),
          undefined,
          { numeric: true },
        ) * (sort.direction === "asc" ? 1 : -1),
    );
  const result = {
    query_fingerprint: "local",
    total: data.length,
    next_cursor: null,
  };
  const counts = (kind) => {
    const grouped = new Map();
    if (kind !== "working_agents")
      for (const item of data) {
        const key = value(item, kind);
        grouped.set(key, (grouped.get(key) || 0) + 1);
      }
    return [...grouped].map(([key, count]) => ({ key, count }));
  };
  if (endpoint === "facets")
    return {
      ...result,
      facets: body.facets.map((f) => ({ ...f, values: counts(f.kind) })),
    };
  const kind = body.group?.kind;
  if (endpoint === "groups")
    return {
      ...result,
      groups: counts(kind).map(({ key, count }) => ({
        key: kind + ":" + key,
        count,
        value: {
          kind,
          [kind === "project" ? "project_id" : kind]:
            key === "none" ? null : key,
        },
      })),
    };
  const selected = data.filter(
    (i) =>
      (!body.group_key || body.group_key === kind + ":" + value(i, kind)) &&
      (!body.hierarchy?.enabled ||
        (body.parent_id || null) === i.parent_issue_id),
  );
  return {
    ...result,
    group_key: body.group_key ?? null,
    parent_id: body.parent_id ?? null,
    total: selected.length,
    branch_total: selected.length,
    rows: selected.map((issue) => ({
      issue,
      direct_child_count: data.filter((i) => i.parent_issue_id === issue.id)
        .length,
    })),
  };
}
function comments(item) {
  return (item.comments || []).map((content, i) => ({
    id: item.id + "-" + i,
    issue_id: item.id,
    author_type: "member",
    author_id: userId,
    content,
    type: "comment",
    parent_id: null,
    attachments: [],
    reactions: [],
    created_at: item.modified || stamp,
    updated_at: item.modified || stamp,
  }));
}
async function answer(path, method, body) {
  const parts = path.split("?")[0].replace("/api/", "");
  const q = new URLSearchParams(path.split("?")[1]);
  const [entity, id, sub, extra] = parts.split("/");
  const { issues, projects } = dataset();
  const issue = issues.find((i) => i.id === id || i.identifier === id);
  const item = rows.find((r) => r.id === (issue?.id || id));
  if (parts.startsWith("issues/table/")) return table(sub, body, issues);
  if (parts === "issue-view-preferences") {
    const scope_type = q.get("scope_type") || body.scope_type;
    const scope_id = q.get("scope_id") || body.scope_id || userId;
    const key = scope_type + scope_id;
    if (method !== "GET") prefs.set(key, body.prefs || {});
    return {
      scope_type,
      scope_id,
      prefs: prefs.get(key) || {},
      updated_at: "",
    };
  }
  if (sub === "comments" && extra === "trigger-preview")
    return { agents: [], blocked: [] };
  if (method !== "GET") {
    if (team) throw Error("团队快照只读");
    if (
      ["issues", "projects"].includes(entity) &&
      ["POST", "PUT", "PATCH"].includes(method) &&
      (!id ||
        (item && item.kind === (entity === "issues" ? "任务" : "项目"))) &&
      !extra &&
      (!sub || ["comments", "move"].includes(sub))
    ) {
      if (
        body.attachment_ids?.length ||
        body.label_ids?.length ||
        body.assignee_type === "agent"
      )
        throw Error("请通过团队工作台处理智能体、标签和团队附件。");
      const result = JSON.parse(
        await action("write", {
          kind: entity === "issues" ? "任务" : "项目",
          id: item?.id || "",
          sub: sub || "",
          data: body,
        }),
      );
      await load();
      if (sub === "comments") return comments(result).at(-1);
      return dataset()[entity].find((i) => i.id === result.id);
    }
    if (parts === "client-usage" || parts === "me/activity") return {};
    throw Error("这项操作需要完整工作台。本机资料未被修改。");
  }
  if (parts === "config")
    return {
      password_login: true,
      allow_signup: false,
      feature_flags: {},
      posthog_key: "",
    };
  if (parts === "me") return me;
  if (parts === "workspaces") return [workspace];
  if (parts === "workspaces/" + workspace.id) return workspace;
  if (parts.endsWith("/members") || parts === "members") return [member];
  if (parts === "projects")
    return { projects, total: projects.length, has_more: false };
  if (parts === "issues") {
    const selected = issues.filter(
      (i) =>
        (!q.has("project_id") || q.get("project_id") === i.project_id) &&
        (!q.has("parent_issue_id") ||
          i.parent_issue_id === q.get("parent_issue_id")) &&
        (!q.has("status_categories") ||
          q.get("status_categories").split(",").includes(i.status)) &&
        (!q.has("assignee_types") ||
          q.get("assignee_types").split(",").includes(i.assignee_type)),
    );
    return { issues: selected, total: selected.length, has_more: false };
  }
  if (parts === "issues/search")
    return { issues: issues.filter((i) => i.title.includes(q.get("q") || "")) };
  if (entity === "projects" && !sub && item)
    return projects.find((p) => p.id === id);
  if (entity === "issues" && issue) {
    if (sub === "comments") return comments(item);
    if (sub === "timeline") {
      const entries = comments(item).map((c) => ({
        ...c,
        actor_type: "member",
        actor_id: userId,
        actor_name: me.name,
        comment_type: "comment",
      }));
      if (item.created)
        entries.unshift({
          type: "activity",
          id: "created-" + item.id,
          actor_type: "member",
          actor_id: userId,
          actor_name: me.name,
          created_at: item.created,
          action: "created",
        });
      return entries;
    }
    if (sub === "children")
      return { issues: issues.filter((i) => i.parent_issue_id === issue.id) };
    if (sub === "labels") return { labels: [] };
    if (sub === "pull-requests") return { pull_requests: [] };
    if (sub === "environments") return { environments: [] };
    if (sub === "duplicates") return { duplicates: [] };
    if (!sub) return issue;
  }
  if (parts === "issue-statuses")
    return {
      categories,
      statuses: categories.map((key, position) => ({
        id: "00000000-0000-4000-8000-00000000001" + position,
        workspace_id: workspace.id,
        key,
        name: [
          "Backlog",
          "Todo",
          "In Progress",
          "In Review",
          "Blocked",
          "Done",
          "Cancelled",
        ][position],
        description: "",
        category: key,
        color: [
          "#6b7280",
          "#6b7280",
          "#eab308",
          "#f97316",
          "#ef4444",
          "#10b981",
          "#6b7280",
        ][position],
        icon: "",
        is_system: true,
        position,
        archived_at: null,
        created_at: stamp,
        updated_at: stamp,
      })),
    };
  if (parts === "issue-workflows") return { total: 0, workflows: [] };
  if (parts === "labels") return { labels: [], total: 0 };
  if (parts === "properties") return { properties: [], total: 0 };
  if (parts === "issues/child-progress") return { progress: [] };
  if (parts === "chat/pending-tasks") return { tasks: [] };
  if (parts === "autopilots") return { autopilots: [], total: 0 };
  return [];
}
export async function localFetch(input, options = {}) {
  const url = new URL(
    typeof input === "string" ? input : input.url,
    "https://desktop.invalid",
  );
  const method = options.method || "GET";
  const path = url.pathname + url.search;
  const respond = (data, status = 200) =>
    new Response(JSON.stringify(data ?? {}), {
      status,
      headers: { "Content-Type": "application/json" },
    });
  if (url.origin !== "https://desktop.invalid")
    return respond({ error: "离线模式不访问其他站点" }, 403);
  try {
    return respond(
      await answer(path, method, options.body ? JSON.parse(options.body) : {}),
    );
  } catch (e) {
    return respond({ error: e.message }, 400);
  }
}
