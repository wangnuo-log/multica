import { act, fireEvent, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { WorkspaceSlugProvider } from "@multica/core/paths";
import { afterEach, expect, it, vi } from "vitest";
import { renderWithI18n } from "../../test/i18n";
import { MeetingDetail } from "./meeting-detail";

vi.mock("../../navigation", () => ({ AppLink: "a" }));

const item = { id: "m", title: "Review", day: "2026-12-22", start: "11:00", end: "" };
const detail = {
  ...item, organizer: "Member", participants: ["Student"], agenda: "Discussion",
  minutes: "Original", tasks: [{ id: "abc", title: "Visible task" }],
  url: "javascript:invalid", materials_url: "https://example.invalid/materials",
};

const events = vi.hoisted(() => new Map<string, () => void>());
vi.mock("@multica/core/realtime", () => ({
  useWSStatus: () => "connected",
  useWSEvent: (name: string, cb: () => void) => events.set(name, cb),
  useWSReconnect: (cb: () => void) => events.set("reconnect", cb),
}));

function mount(native = false) {
  return renderWithI18n(
    <QueryClientProvider client={new QueryClient()}>
      <WorkspaceSlugProvider slug="team">
        <MeetingDetail native={native} item={item} user="me" ws="ws" onClose={() => {}} />
      </WorkspaceSlugProvider>
    </QueryClientProvider>,
  );
}

afterEach(() => { vi.unstubAllGlobals(); });

it("renders participant details and native task links without editing controls", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => Response.json(detail)));
  const view = mount();
  expect(await view.findByText("Original")).toBeVisible();
  expect(view.getByText("Visible task")).toHaveAttribute("href", "/team/issues/abc");
  expect(view.getByText("Materials")).toHaveAttribute("href", detail.materials_url);
  expect(view.queryByText("Join meeting")).toBeNull();
  expect(view.queryByText("Edit minutes and tasks")).toBeNull();
  expect(view.getByText("Meetings and calendar")).toHaveAttribute("href", "/team/calendar?day=2026-12-22&view=meetings&meeting=m");
});

it("omits hidden associations from the write and retains the draft on conflict", async () => {
  const request = vi.fn(async (_path: string, init: RequestInit) => init.method === "POST"
    ? new Response(null, { status: 409 }) : Response.json({ ...detail, revision: 2, can_change_tasks: false }));
  vi.stubGlobal("fetch", request);
  const view = mount();
  fireEvent.click(await view.findByText("Edit minutes and tasks"));
  expect(view.queryByLabelText(/Task links/)).toBeNull();
  const field = view.getByLabelText("Minutes");
  fireEvent.change(field, { target: { value: "Draft" } });
  fireEvent.click(view.getByText("Save"));
  expect(await view.findByRole("alert")).toBeVisible();
  expect(field).toHaveValue("Draft");
  const [, options] = request.mock.calls.find(([, init]) => init.method === "POST")!;
  expect(JSON.parse(String(options.body))).toEqual({ revision: 2, minutes: "Draft" });
  expect(options.headers).toMatchObject({
    "X-Calendar-Member": "me", "X-Workspace-ID": "ws", "X-Requested-With": "pi-calendar",
  });
});

it("reloads saved notes and the visible task list", async () => {
  let saved = false;
  vi.stubGlobal("fetch", vi.fn(async (_path: string, init: RequestInit) => {
    if (init.method === "POST") {
      const body = JSON.parse(String(init.body));
      saved = body.minutes === "Approved" && body.tasks === "xyz";
      return Response.json({ revision: 3 });
    }
    return Response.json({ ...detail, revision: saved ? 3 : 2, can_change_tasks: true,
      ...(saved ? { minutes: "Approved", tasks: [{ id: "xyz", title: "Replacement" }] } : {}) });
  }));
  const view = mount();
  fireEvent.click(await view.findByText("Edit minutes and tasks"));
  fireEvent.change(view.getByLabelText("Minutes"), { target: { value: "Approved" } });
  fireEvent.change(view.getByLabelText(/Task links/), { target: { value: "xyz" } });
  fireEvent.click(view.getByText("Save"));
  await waitFor(() => expect(view.getByText("Replacement")).toHaveAttribute("href", "/team/issues/xyz"));
  expect(await view.findByText("Approved")).toBeVisible();
});

it("discards a late authorized detail and rechecks after reconnect", async () => {
  let finish!: (res: Response) => void;
  const pending = new Promise<Response>((resolve) => { finish = resolve; });
  const read = vi.fn().mockResolvedValueOnce(Response.json([detail]))
    .mockReturnValueOnce(pending)
    .mockImplementation(async () => Response.json([{ ...detail, tasks: [] }]));
  vi.stubGlobal("fetch", read);
  const view = mount(true);
  expect(await view.findByText("Visible task")).toBeVisible();
  act(() => events.get("reconnect")!());
  expect(view.queryByText("Visible task")).toBeNull();
  expect(read).toHaveBeenCalledTimes(2);
  act(() => events.get("project:members_changed")!());
  expect(await view.findByText("Original")).toBeVisible();
  await act(async () => { finish(Response.json([detail])); await pending; });
  expect(view.queryByText("Visible task")).toBeNull();
  expect(view.queryByText("Edit minutes and tasks")).toBeNull();
});

it("preserves the minutes draft but drops link edits on loss of project access", async () => {
  const row = { ...detail, revision: 2, can_change_tasks: true };
  const read = vi.fn().mockResolvedValueOnce(Response.json([row]))
    .mockImplementation(async () => Response.json([{ ...row, tasks: [], can_change_tasks: false }]));
  vi.stubGlobal("fetch", read);
  const view = mount(true);
  fireEvent.click(await view.findByText("Edit minutes and tasks"));
  fireEvent.change(view.getByLabelText("Minutes"), { target: { value: "Draft" } });
  fireEvent.change(view.getByLabelText(/Task links/), { target: { value: "" } });
  act(() => events.get("project:members_changed")!());
  expect(await view.findByLabelText("Minutes")).toHaveValue("Draft");
  expect(view.queryByLabelText(/Task links/)).toBeNull();
  expect(view.queryByText("Visible task")).toBeNull();
});

it("does not fall back to the old native title, time or link after project revocation", async () => {
  const read = vi.fn().mockResolvedValueOnce(Response.json([detail]))
    .mockImplementation(async () => Response.json([]));
  vi.stubGlobal("fetch", read);
  const view = mount(true);
  expect(await view.findByText("Review")).toBeVisible();
  act(() => events.get("project:members_changed")!());
  await waitFor(() => expect(read).toHaveBeenCalledTimes(2));
  expect(view.queryByText("Review")).toBeNull();
  expect(view.queryByText(/11:00/)).toBeNull();
  expect(document.querySelector('a[href*="meeting=m"]')).toBeNull();
});
