import { afterEach, expect, it, vi } from "vitest";
import { fireEvent, screen } from "@testing-library/react";
import { renderWithI18n } from "../../test/i18n";
import { WorkspaceFiles } from "./workspace-files";

vi.mock("@multica/core/auth", () => ({ useAuthStore: () => "member" }));
vi.mock("@multica/core/hooks", () => ({ useWorkspaceId: () => "space" }));
vi.mock("@multica/core/realtime", () => ({
  useWSStatus: () => "connected", useWSEvent: vi.fn(), useWSReconnect: vi.fn(),
}));
afterEach(() => vi.unstubAllGlobals());

it("does not display a late preview after switching projects", async () => {
  let finish!: (r: Response) => void;
  const pending = new Promise<Response>(resolve => { finish = resolve; });
  vi.stubGlobal("fetch", vi.fn((url: string) => {
    if (url.includes("preview=1")) return pending;
    if (url.includes("issue=")) return Response.json({ entries: [{ name: "sample.txt", dir: false, preview: true }] });
    return Response.json({ projects: ["Alpha", "Beta"].map(id => ({ id, title: id, tasks: [{ id, title: id + " task" }] })) });
  }));
  renderWithI18n(<WorkspaceFiles />);
  fireEvent.click(await screen.findByText("Alpha task"));
  fireEvent.click(await screen.findByText("sample.txt"));
  fireEvent.click(screen.getByText("Beta"));
  finish(Response.json({ text: "hidden value" }));
  fireEvent.click(await screen.findByText("Beta task"));
  await screen.findByText("sample.txt");
  expect(screen.queryByText("hidden value")).toBeNull();
  expect(screen.queryByText("Alpha task")).toBeNull();
});

it("drops the tree when access is revoked during a preview", async () => {
  vi.stubGlobal("fetch", vi.fn()
    .mockResolvedValueOnce(Response.json({ projects: [{ id: "p", title: "Study", tasks: [{ id: "a", title: "Experiment" }] }] }))
    .mockResolvedValueOnce(Response.json({ entries: [{ name: "note.md", dir: false, preview: true }] }))
    .mockResolvedValueOnce(new Response(null, { status: 403 })));
  renderWithI18n(<WorkspaceFiles />);
  fireEvent.click(await screen.findByText("Experiment"));
  fireEvent.click(await screen.findByText("note.md"));
  await screen.findByRole("alert");
  expect(screen.queryByText("Study")).toBeNull();
  expect(screen.queryByText("note.md")).toBeNull();
});
