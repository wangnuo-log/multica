import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { renderWithI18n } from "../../test/i18n";
import { NativeTraining } from "./native-training";
vi.mock("@multica/core/auth", () => ({ useAuthStore: (select: (s: unknown) => unknown) => select({ user: { id: "synthetic-user" } }) }));
vi.mock("../../board/components/use-private-review", () => ({ sessionMarker: () => "synthetic-session" }));
afterEach(() => { vi.unstubAllGlobals(); });
it("hides the feedback editor when the authenticated read is denied", async () => {
  const fetcher = vi.fn().mockResolvedValue({ ok: false, status: 403 });
  vi.stubGlobal("fetch", fetcher);
  renderWithI18n(<NativeTraining workspaceId="synthetic-workspace" />, { locale: "zh-Hans" });
  expect(await screen.findByRole("alert")).toBeInTheDocument();
  expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  expect(fetcher.mock.calls[0][1].headers).toEqual({ "X-Workspace-ID": "synthetic-workspace", "X-Member-Viewer": "synthetic-user" });
});

it("clears the obsolete error after a successful feedback retry", async () => {
  const ids: string[] = [];
  let reads = 0;
  vi.stubGlobal("fetch", vi.fn(async (_url: string, options: RequestInit) => {
    if (options.method === "PUT") {
      const { id } = JSON.parse(String(options.body)) as { id: string };
      ids.push(id);
      return Response.json({ id });
    }
    if (++reads === 2) return new Response(null, { status: 500 });
    return Response.json({ revision: 1, plan: { role: "Student" }, feedback: [] });
  }));

  renderWithI18n(<NativeTraining workspaceId="synthetic-workspace" />, { locale: "en" });
  fireEvent.click(await screen.findByText("My feedback", { selector: "summary" }));
  const input = await screen.findByRole("textbox");
  fireEvent.change(input, { target: { value: "Feedback draft" } });
  fireEvent.click(screen.getByRole("button", { name: "Submit feedback" }));
  await screen.findByRole("alert");
  await waitFor(() => expect(input).toBeEnabled());
  expect(input).toHaveValue("Feedback draft");

  fireEvent.click(screen.getByRole("button", { name: "Submit feedback" }));
  await screen.findByText("Submitted and verified");
  expect(ids[0]).toBeTruthy();
  expect(ids).toEqual([ids[0], ids[0]]);
  expect(input).toHaveValue("");
  expect(screen.queryByRole("alert")).toBeNull();
});

it("shows the member's dates, milestones, status and history without loading a second training page", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({
    revision: 3,
    plan: {
      stage: "研究阶段", objectives: "设计实验", proposal: "2026-03-01", review: "2026-09-02",
      graduation: "2028-06-01", steps: [
        { kind: "milestone", title: "提交方案", due: "2026-03-04", status: "doing" },
        { kind: "task", title: "复核", due: "", status: "todo" },
      ],
    },
    feedback: [{ text: "数据已整理", created_at: "2026-03-02T09:00:00+08:00" }],
  })));
  const { container } = renderWithI18n(<NativeTraining workspaceId="synthetic" />, { locale: "zh-Hans" });
  await screen.findByText("研究阶段");
  for (const value of ["设计实验", "2026-03-01", "2026-09-02", "2028-06-01", "里程碑", "进行中", "待安排", "待开始", "数据已整理"]) {
    expect(screen.getByText(value)).toBeInTheDocument();
  }
  expect(screen.queryByText(/每周/)).toBeNull();
  expect(container.querySelector("details[open]")).toBeNull();
  expect(container.querySelector("iframe")).toBeNull();
});

it("drops the plan and unsent text when feedback is forbidden", async () => {
  vi.stubGlobal("fetch", vi.fn()
    .mockResolvedValueOnce(Response.json({ revision: 1, plan: { stage: "Synthetic" }, feedback: [] }))
    .mockResolvedValueOnce(new Response(null, { status: 403 })));
  renderWithI18n(<NativeTraining workspaceId="synthetic" />);
  fireEvent.click(await screen.findByText("My feedback", { selector: "summary" }));
  fireEvent.change(await screen.findByRole("textbox"), { target: { value: "Private draft" } });
  fireEvent.click(screen.getByRole("button", { name: "Submit feedback" }));
  await screen.findByRole("alert");
  expect(screen.queryByRole("textbox")).toBeNull();
  expect(screen.queryByText("Synthetic")).toBeNull();
});
