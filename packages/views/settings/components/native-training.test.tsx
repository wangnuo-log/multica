import { screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { renderWithI18n } from "../../test/i18n";
import { NativeTraining } from "./native-training";
vi.mock("@multica/core/auth", () => ({ useAuthStore: (select: (s: unknown) => unknown) => select({ user: { id: "synthetic-user" } }) }));
vi.mock("../../board/components/use-private-review", () => ({ sessionMarker: () => "synthetic-session" }));
afterEach(() => vi.unstubAllGlobals());
it("hides the feedback editor when the authenticated read is denied", async () => {
  const fetcher = vi.fn().mockResolvedValue({ ok: false, status: 403 });
  vi.stubGlobal("fetch", fetcher);
  renderWithI18n(<NativeTraining workspaceId="synthetic-workspace" />, { locale: "zh-Hans" });
  expect(await screen.findByRole("alert")).toBeInTheDocument();
  expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  expect(fetcher.mock.calls[0][1].headers).toEqual({ "X-Workspace-ID": "synthetic-workspace", "X-Member-Viewer": "synthetic-user" });
});
