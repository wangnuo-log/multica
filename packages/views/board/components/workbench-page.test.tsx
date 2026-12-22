import { act } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { WorkspaceSlugProvider } from "@multica/core/paths";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { renderWithI18n } from "../../test/i18n";
import { WorkbenchPage } from "./workbench-page";

const api = vi.hoisted(() => ({ listIssues: vi.fn(), listProjects: vi.fn() }));
vi.mock("@multica/core/api", () => ({ api, ApiError: Error }));
vi.mock("@multica/core/hooks", () => ({ useWorkspaceId: () => "ws" }));
vi.mock("@multica/core/auth", () => ({
  useAuthStore: Object.assign(() => "me", { getState: () => ({ user: { id: "me" } }) }),
}));
vi.mock("../../navigation", () => ({ AppLink: "a" }));
vi.mock("../../layout/page-header", () => ({ PageHeader: "header" }));

function mount() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return renderWithI18n(
    <QueryClientProvider client={client}>
      <WorkspaceSlugProvider slug="team"><WorkbenchPage /></WorkspaceSlugProvider>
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
  expect(view.getByText("Meetings and calendar")).toHaveAttribute("href", "/docs/calendar");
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
  expect(meeting.closest("a")).toHaveAttribute("href", "/docs/calendar?day=2026-12-22&view=meetings&meeting=meeting");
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
