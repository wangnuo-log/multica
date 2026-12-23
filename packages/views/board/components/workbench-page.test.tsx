import { act, fireEvent, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { WorkspaceSlugProvider } from "@multica/core/paths";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { renderWithI18n } from "../../test/i18n";
import { WorkbenchPage } from "./workbench-page";

const api = vi.hoisted(() => ({ listIssues: vi.fn(), listProjects: vi.fn(), listMembers: vi.fn() }));
vi.mock("@multica/core/api", () => ({ api, ApiError: Error }));
vi.mock("@multica/core/hooks", () => ({ useWorkspaceId: () => "ws" }));
vi.mock("@multica/core/auth", () => ({
  useAuthStore: Object.assign(() => "me", { getState: () => ({ user: { id: "me" } }) }),
}));
vi.mock("../../navigation", () => ({ AppLink: "a" }));
vi.mock("../../layout/page-header", () => ({ PageHeader: "header" }));

const events = vi.hoisted(() => new Map<string, () => void>());
vi.mock("@multica/core/realtime", () => ({
  useWSStatus: () => "connected",
  useWSEvent: (type: string, handler: () => void) => events.set(type, handler),
  useWSReconnect: (handler: () => void) => events.set("reconnect", handler),
}));

function mount(reviews = false) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return renderWithI18n(
    <QueryClientProvider client={client}>
      <WorkspaceSlugProvider slug="team"><WorkbenchPage finance={reviews} knowledge={reviews} /></WorkspaceSlugProvider>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({ meetings: [] })));
});
afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); });

it("shows only open member assignments across pages and links to visible projects", async () => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-12-21T16:10:00Z"));
  const issue = { workspace_id: "ws", assignee_id: "me", assignee_type: "member",
    id: "a", title: "Review", status: "todo", due_date: "2026-12-22" };
  const hidden = [{ workspace_id: "other" }, { assignee_id: "other" },
    { assignee_type: "agent" }, { archived_at: "yesterday" },
    { status: "approved", status_category: "done" }, { status_category: "closed" }];
  api.listIssues.mockResolvedValueOnce({ total: 11, issues: [issue,
    ...hidden.map((patch, i) => ({ ...issue, id: String(i), title: "Hidden", ...patch }))] })
    .mockResolvedValueOnce({ total: 11, issues: [issue,
      { ...issue, id: "b", title: "Draft", due_date: null },
      { ...issue, id: "c", title: "Past", due_date: "2026-12-21" },
      { ...issue, id: "d", title: "Future", due_date: "2026-12-23" }] });
  const project = { workspace_id: "ws", id: "p", title: "Study", done_count: 2, issue_count: 3 };
  api.listProjects.mockResolvedValue({ projects: [project,
    { ...project, id: "q", title: "Hidden", archived_at: "yesterday" },
    { ...project, id: "r", title: "Hidden", workspace_id: "other" }] });
  const view = mount();
  expect((await view.findByText("Review")).closest("a")).toHaveAttribute("href", "/team/issues/a");
  expect(api.listIssues).toHaveBeenLastCalledWith(expect.objectContaining({
    workspace_id: "ws", assignee_id: "me", assignee_types: ["member"], offset: 7,
  }));
  for (const group of ["Today", "Overdue", "Upcoming", "No due date"]) {
    expect(view.getByText(group + " · 1")).toBeVisible();
  }
  expect(view.getByText("2/3").closest("a")).toHaveAttribute("href", "/team/projects/p");
  expect(view.queryByText("Hidden")).toBeNull();
  expect(view.getByText("Meetings and calendar")).toHaveAttribute("href", "/team/calendar");
  expect(view.container.querySelector("iframe")).toBeNull();
});

it("does not present a failed query as an empty agenda", async () => {
  api.listIssues.mockRejectedValue(new Error("Forbidden"));
  api.listProjects.mockResolvedValue({ projects: [] });
  const view = mount();
  expect(await view.findByText("Retry")).toBeVisible();
  expect(view.queryByText("No open issues")).toBeNull();
  expect(view.getByText("No projects")).toBeVisible();
});

it("regroups unchanged deadlines at Beijing midnight without a network refresh", async () => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-12-21T15:59:59Z"));
  const issue = { workspace_id: "ws", assignee_id: "me", assignee_type: "member",
    id: "a", title: "Review", status: "todo", due_date: "2026-12-21" };
  api.listIssues.mockClear().mockResolvedValue({ total: 1, issues: [issue] });
  api.listProjects.mockResolvedValue({ projects: [] });
  const view = mount();
  await act(async () => { await vi.advanceTimersByTimeAsync(100); });
  expect(view.getByText("Today · 1")).toBeVisible();
  await act(async () => { await vi.advanceTimersByTimeAsync(900); });
  expect(view.getByText("Overdue · 1")).toBeVisible();
  expect(view.queryByText("Today · 1")).toBeNull();
  expect(api.listIssues).toHaveBeenCalledTimes(1);
  view.unmount();
});

it.each(["visibilitychange", "pageshow"])("catches up after suspended timers on %s", async (event) => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-12-21T10:00:00Z"));
  const issue = { workspace_id: "ws", assignee_id: "me", assignee_type: "member",
    id: "a", title: "Review", status: "todo", due_date: "2026-12-22" };
  api.listIssues.mockResolvedValue({ total: 1, issues: [issue] });
  api.listProjects.mockResolvedValue({ projects: [] });
  const view = mount();
  await act(async () => { await vi.advanceTimersByTimeAsync(100); });
  expect(view.getByText("Upcoming · 1")).toBeVisible();
  vi.setSystemTime(new Date("2026-12-22T15:59:59Z"));
  act(() => {
    const target = event === "pageshow" ? window : document;
    target.dispatchEvent(new Event(event));
  });
  expect(view.getByText("Today · 1")).toBeVisible();
  await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
  expect(view.getByText("Overdue · 1")).toBeVisible();
  view.unmount();
});

it("opens the selected meeting with the signed-in workspace and member scope", async () => {
  api.listIssues.mockResolvedValue({ total: 0, issues: [] });
  api.listProjects.mockResolvedValue({ projects: [] });
  vi.mocked(fetch).mockResolvedValue(Response.json({ meetings: [
    { id: "meeting", title: "Lab review", day: "2026-12-22", start: "09:30", end: "10:00" },
  ] }));
  const view = mount();
  const meeting = await view.findByText("Lab review");
  expect(fetch).toHaveBeenCalledWith("/docs/api/calendar/meetings", expect.objectContaining({
    headers: { "X-Workspace-ID": "ws", "X-Calendar-Member": "me" },
  }));
  expect(meeting.closest("a")).toHaveAttribute("href", "/team/calendar?day=2026-12-22&view=meetings&meeting=meeting");
});

it("keeps tasks available when meeting access fails", async () => {
  api.listIssues.mockResolvedValue({ total: 0, issues: [] });
  api.listProjects.mockResolvedValue({ projects: [] });
  vi.mocked(fetch).mockResolvedValue(new Response(null, { status: 403 }));
  const view = mount();
  expect(await view.findByText("Could not load meetings")).toBeVisible();
  expect(view.getByText("No open issues")).toBeVisible();
  expect(view.queryByText("No meetings scheduled")).toBeNull();
});

it("retains the edited schedule and revision after a failed save", async () => {
  api.listIssues.mockResolvedValue({ total: 0, issues: [] });
  api.listProjects.mockResolvedValue({ projects: [] });
  const item = { id: "a", title: "Review", day: "2026-12-22", start: "10:00", end: "",
    edit: { revision: 3, kind: "team", location: "Office", project_id: "" } };
  const request = vi.mocked(fetch).mockImplementation(async (_, options) =>
    options?.method === "POST" ? new Response(null, { status: 400 }) :
      Response.json({ meetings: [item, { ...item, id: "b", edit: undefined }] }));
  const view = mount();
  fireEvent.click(await view.findByRole("button", { name: "Edit meeting" }));
  const title = await view.findByLabelText("Title");
  fireEvent.change(title, { target: { value: "Updated" } });
  fireEvent.click(view.getByRole("button", { name: "Save" }));
  expect(await view.findByRole("alert")).toHaveTextContent("Save failed");
  expect(title).toHaveValue("Updated");
  const [path, options] = request.mock.calls.find(([, init]) => init?.method === "POST")!;
  expect(path).toBe("/docs/api/calendar/schedule");
  expect(JSON.parse(String(options?.body))).toMatchObject({
    id: "a", revision: "3", kind: "team", location: "Office", title: "Updated",
  });
});

it("creates a personal meeting once and reloads the list", async () => {
  api.listIssues.mockResolvedValue({ total: 0, issues: [] });
  api.listProjects.mockResolvedValue({ projects: [] });
  const posts: string[] = [];
  vi.mocked(fetch).mockImplementation(async (_, options) => {
    if (options?.method === "POST") {
      const body = JSON.parse(String(options.body));
      posts.push(body.id);
      return Response.json({ id: body.id, day: body.day });
    }
    return Response.json({ meetings: posts.map((id) => ({
      id, title: "New review", day: "2026-12-22", start: "11:00", end: "",
    })) });
  });
  const view = mount();
  fireEvent.click(await view.findByRole("button", { name: "New meeting" }));
  fireEvent.change(await view.findByLabelText("Title"), { target: { value: "New review" } });
  fireEvent.change(view.getByLabelText("Start"), { target: { value: "11:00" } });
  fireEvent.click(view.getByRole("button", { name: "Save" }));
  expect(await view.findByText("New review")).toBeVisible();
  await waitFor(() => expect(view.queryByRole("dialog")).toBeNull());
  expect(posts).toHaveLength(1);
});

it.each(["team", "project"])("registers a scoped %s meeting", async (kind) => {
  api.listIssues.mockResolvedValue({ total: 0, issues: [] });
  api.listProjects.mockResolvedValue({ projects: [
    { workspace_id: "ws", id: "p", title: "Study", issue_count: 0, done_count: 0 },
    { workspace_id: "ws", id: "q", title: "Hidden", archived_at: "yesterday" },
  ] });
  api.listMembers.mockResolvedValue([
    { workspace_id: "ws", user_id: "m", name: "Student", role: "member" },
    { workspace_id: "other", user_id: "n", name: "Hidden", role: "member" },
  ]);
  const request = vi.mocked(fetch).mockImplementation(async (_, options) =>
    options?.method === "POST" ? Response.json({ id: JSON.parse(String(options.body)).id }) :
      Response.json({ meetings: [] }));
  const view = mount();
  fireEvent.click(await view.findByRole("button", { name: "New meeting" }));
  fireEvent.change(await view.findByLabelText("Title"), { target: { value: "Review" } });
  fireEvent.change(view.getByLabelText("Start"), { target: { value: "11:00" } });
  fireEvent.change(view.getByRole("combobox"), { target: { value: kind } });
  if (kind === "team") {
    fireEvent.click(await view.findByLabelText("Student"));
  } else {
    fireEvent.change((await view.findByRole("option", { name: "Study" })).parentElement!,
      { target: { value: "p" } });
  }
  expect(view.queryByText("Hidden")).toBeNull();
  fireEvent.click(view.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(view.queryByRole("dialog")).toBeNull());
  const [, options] = request.mock.calls.find(([, init]) => init?.method === "POST")!;
  expect(JSON.parse(String(options?.body))).toMatchObject({
    kind, participants: kind === "team" ? ["m"] : [], project_id: kind === "project" ? "p" : "",
  });
});

it("discards open private panels on removal and reconnect without replaying requests", async () => {
  api.listIssues.mockResolvedValue({ issues: [], total: 0 });
  api.listProjects.mockResolvedValue({ projects: [] });
  const view = mount(true);
  for (const type of ["project:members_changed", "reconnect"]) {
    const buttons = await view.findAllByText("Show counts");
    expect(buttons).toHaveLength(2);
    buttons.forEach((button) => fireEvent.click(button));
    expect(view.getAllByText("Hide")).toHaveLength(2);
    const calls = vi.mocked(fetch).mock.calls.length;
    act(() => events.get(type)!());
    expect(view.queryByText("Hide")).toBeNull();
    expect(fetch).toHaveBeenCalledTimes(calls);
  }
});

it("drops revoked agenda rows and ignores older responses after reconnect", async () => {
  const legal = { id: "keep", title: "Mine", workspace_id: "ws", assignee_type: "member",
    assignee_id: "me", status: "todo" };
  const privateTask = { ...legal, id: "secret", project_id: "private", title: "Restricted" };
  const both = { issues: [legal, privateTask], total: 2 };
  const projects = { projects: [{ workspace_id: "ws", id: "private", title: "Private project" }] };
  let release!: () => void;
  const held = new Promise<void>((resolve) => { release = resolve; });
  api.listIssues.mockResolvedValueOnce(both).mockImplementationOnce(async () => { await held; return both; })
    .mockResolvedValue({ issues: [legal], total: 1 });
  api.listProjects.mockResolvedValueOnce(projects).mockImplementationOnce(async () => { await held; return projects; })
    .mockResolvedValue({ projects: [] });
  const view = mount();
  expect(await view.findByText("Restricted")).toBeVisible();
  expect(await view.findByText("Private project")).toBeVisible();
  function checkHidden() {
    expect(view.queryByText("Restricted")).toBeNull();
    expect(view.queryByText("Private project")).toBeNull();
    expect(view.container.querySelector('a[href="/team/issues/secret"],a[href="/team/projects/private"]')).toBeNull();
  }
  act(() => events.get("reconnect")!());
  checkHidden();
  act(() => events.get("project:members_changed")!());
  expect(await view.findByText("Mine")).toBeVisible();
  await act(async () => { release(); await held; });
  checkHidden();
  expect(view.getByText("Mine").closest("a")).toHaveAttribute("href", "/team/issues/keep");
});
