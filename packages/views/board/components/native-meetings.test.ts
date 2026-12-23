import { afterEach, expect, it, vi } from "vitest";
import { meetingDay, saveMeeting } from "./native-meetings";

vi.mock("@multica/core/api", async (importOriginal) => {
  const original = await importOriginal<typeof import("@multica/core/api")>();
  return { ...original, api: new original.ApiClient("") };
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it.each([
  ["POST", "/api/meetings/schedule"],
  ["PATCH", "/api/meetings/m/minutes"],
])("authenticates %s and never falls back on version conflict", async (method, path) => {
  vi.spyOn(document, "cookie", "get").mockReturnValue("multica_csrf_session=synthetic");
  const send = vi.fn().mockResolvedValue(Response.json({ error: "changed" }, { status: 409 }));
  vi.stubGlobal("fetch", send);
  const headers = { "X-Calendar-Member": "member", "X-Workspace-ID": "workspace" };
  await expect(saveMeeting(path, "/docs/legacy", { method, headers, redirect: "error" }))
    .rejects.toMatchObject({ status: 409 });
  expect(send).toHaveBeenCalledTimes(1);
  expect(send).toHaveBeenCalledWith(path, expect.objectContaining({
    method, redirect: "error",
    headers: expect.objectContaining({ ...headers, "X-CSRF-Token": "synthetic" }),
  }));
});

it("rejects a delayed day response when the login changes before the session watcher runs", async () => {
  const marker = vi.spyOn(document, "cookie", "get").mockReturnValue("multica_csrf=one");
  const response = Response.json([{ title: "Old" }]);
  vi.stubGlobal("fetch", async () => response);
  const request = meetingDay("workspace", "first", "2026-10-12", new AbortController().signal);
  marker.mockReturnValue("multica_csrf=two");
  await expect(request).rejects.toThrow("Meeting session changed");
});
