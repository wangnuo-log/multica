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
