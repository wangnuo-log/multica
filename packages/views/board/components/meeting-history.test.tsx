import { WorkspaceSlugProvider } from "@multica/core/paths";
import { act, fireEvent, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, expect, it, vi } from "vitest";
import { renderWithI18n } from "../../test/i18n";
import { UpcomingMeetings } from "./upcoming-meetings";

afterEach(() => { vi.unstubAllGlobals(); });

it("loads a calendar day without converting time zones and restores the rolling week", async () => {
  const fetcher = vi.fn(async (path: string, _options: RequestInit) => {
    const past = path.endsWith("?day=2024-02-29");
    return Response.json({ meetings: [{
      id: past ? "older" : "now", title: past ? "Archive" : "Current",
      day: past ? "2024-02-29" : "2026-12-22", start: "10:30", end: "",
    }] });
  });
  vi.stubGlobal("fetch", fetcher);
  const view = renderWithI18n(
    <QueryClientProvider client={new QueryClient()}>
      <WorkspaceSlugProvider slug="team"><UpcomingMeetings ws="team" user="member" day="2026-12-22" /></WorkspaceSlugProvider>
    </QueryClientProvider>,
  );
  expect(await view.findByText("Current")).toBeVisible();
  const day = view.getByLabelText("Meetings by date (UTC+8)");
  fireEvent.change(day, { target: { value: "2024-02-29" } });
  expect((await view.findByText("Archive")).closest("a")).toHaveAttribute(
    "href", "/team/calendar?day=2024-02-29&view=meetings&meeting=older",
  );
  expect(fetcher).toHaveBeenCalledWith("/docs/api/calendar/meetings?day=2024-02-29",
    expect.objectContaining({ headers: { "X-Workspace-ID": "team", "X-Calendar-Member": "member" } }));
  expect(view.queryByText("Current")).toBeNull();
  fireEvent.click(view.getByRole("button", { name: "Next 7 days" }));
  expect(await view.findByText("Current")).toBeVisible();
  expect(day).toHaveValue("");
  expect(view.queryByText("Archive")).toBeNull();
});

const events = vi.hoisted(() => new Map<string, () => void>());
vi.mock("@multica/core/realtime", () => ({
  useWSStatus: () => "connected",
  useWSEvent: (name: string, cb: () => void) => events.set(name, cb),
  useWSReconnect: (cb: () => void) => events.set("reconnect", cb),
}));

it("retires project rows and the schedule editor even if a stale list arrives", async () => {
  const day = "2026-10-12";
  const entry = { id: "p", day, title: "Private meeting", start: "10:00", end: "",
    kind: "project", project_id: "project", revision: 2, location: "Lab" };
  let release!: (response: Response) => void;
  const pending = new Promise<Response>((resolve) => { release = resolve; });
  let phase = 0;
  vi.stubGlobal("fetch", vi.fn(async (path: string) => {
    if (!path.endsWith(day) || phase === 2) return Response.json([]);
    return phase === 1 ? pending : Response.json([entry]);
  }));
  const view = renderWithI18n(
    <QueryClientProvider client={new QueryClient()}>
      <WorkspaceSlugProvider slug="team"><UpcomingMeetings native ws="team" user="member" day={day} /></WorkspaceSlugProvider>
    </QueryClientProvider>,
  );
  fireEvent.click(await view.findByText("Edit meeting"));
  expect(await view.findByDisplayValue("Private meeting")).toBeVisible();
  phase = 1;
  act(() => events.get("project:members_changed")!());
  expect(view.queryByText("Private meeting")).toBeNull();
  expect(view.queryByDisplayValue("Private meeting")).toBeNull();
  phase = 2;
  act(() => events.get("reconnect")!());
  await act(async () => { release(Response.json([entry])); await pending; });
  expect(view.queryByText("Private meeting")).toBeNull();
  expect(view.queryByText("Edit meeting")).toBeNull();
});

function personalForm() {
  const client = new QueryClient();
  const form = (ws: string, user: string) => (
    <QueryClientProvider client={client}>
      <WorkspaceSlugProvider slug="team"><UpcomingMeetings native ws={ws} user={user} day="2026-10-12" /></WorkspaceSlugProvider>
    </QueryClientProvider>
  );
  const view = renderWithI18n(form("ws", "me"));
  return { view, form };
}

it("retains a new personal form during project revalidation without submitting", async () => {
  let resume!: () => void;
  const pending = new Promise<void>((resolve) => { resume = resolve; });
  let hold = false;
  const read = vi.fn(async (_url: string, _init: RequestInit) => {
    if (hold) await pending;
    return Response.json([]);
  });
  vi.stubGlobal("fetch", read);
  const { view } = personalForm();
  fireEvent.click(await view.findByText("New meeting"));
  const title = view.getByLabelText("Title");
  fireEvent.change(title, { target: { value: "PersonalDraft" } });
  hold = true;
  act(() => events.get("project:members_changed")!());
  expect(title).toBeDisabled();
  expect(view.getByDisplayValue("PersonalDraft")).toBe(title);
  await act(async () => { resume(); await pending; });
  await waitFor(() => expect(title).toBeEnabled());
  expect(view.getByDisplayValue("PersonalDraft")).toBe(title);
  expect(read.mock.calls.every(([, init]) => !init.method || init.method === "GET")).toBe(true);
});

it.each([["ws", "other"], ["elsewhere", "me"]])("drops a personal draft on scope change to %s/%s", async (ws, user) => {
  vi.stubGlobal("fetch", async () => Response.json([]));
  const { view, form } = personalForm();
  fireEvent.click(await view.findByText("New meeting"));
  fireEvent.change(view.getByLabelText("Title"), { target: { value: "Local" } });
  view.rerender(form(ws, user));
  expect(view.queryByDisplayValue("Local")).toBeNull();
  expect(view.queryByRole("dialog")).toBeNull();
});

it("closes a personal draft when workspace access revalidation is denied", async () => {
  let allowed = true;
  vi.stubGlobal("fetch", async () => allowed ? Response.json([]) : new Response(null, { status: 403 }));
  const { view } = personalForm();
  fireEvent.click(await view.findByText("New meeting"));
  fireEvent.change(view.getByLabelText("Title"), { target: { value: "Private" } });
  allowed = false;
  act(() => events.get("member:removed")!());
  await waitFor(() => expect(view.queryByDisplayValue("Private")).toBeNull());
  expect(view.queryByRole("dialog")).toBeNull();
});

it("clears existing personal edits and list rows when a different login resumes the page", async () => {
  const cookie = vi.spyOn(document, "cookie", "get").mockReturnValue("multica_csrf_session=first");
  try {
    const entry = { id: "personal", title: "Stored personal", kind: "personal",
      day: "2026-10-12", start: "10:00", end: "", location: "", revision: 2 };
    let switched = false;
    vi.stubGlobal("fetch", async (path: string) =>
      Response.json(!switched && path.endsWith(entry.day) ? [entry] : []));
    const { view } = personalForm();
    fireEvent.click(await view.findByText("Edit meeting"));
    fireEvent.change(view.getByLabelText("Title"), { target: { value: "Unsaved" } });
    expect(view.getByDisplayValue("Unsaved")).toBeVisible();
    switched = true;
    cookie.mockReturnValue("multica_csrf_session=second");
    act(() => { window.dispatchEvent(new Event("pageshow")); });
    expect(view.queryByText(entry.title)).toBeNull();
    expect(view.queryByDisplayValue("Unsaved")).toBeNull();
    expect(view.queryByRole("dialog")).toBeNull();
    expect(await view.findByText("New meeting")).toBeVisible();
  } finally {
    cookie.mockRestore();
  }
});
