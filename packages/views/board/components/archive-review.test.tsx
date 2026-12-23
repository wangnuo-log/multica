import { act, fireEvent } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { renderWithI18n } from "../../test/i18n";
import { ArchiveReview } from "./archive-review";

const events = vi.hoisted(() => new Map<string, () => void>());
vi.mock("@multica/core/realtime", () => ({
  useWSEvent: (name: string, handler: () => void) => events.set(name, handler),
}));
const counts = { expected: 11, indexed: 10, missing: 1, unexpected: 0, name_mismatch: 2 };
afterEach(() => { vi.unstubAllGlobals(); });

it("limits requests to the chosen scope and clears on session events", async () => {
  const fetcher = vi.fn(async () => Response.json(counts));
  vi.stubGlobal("fetch", fetcher);
  const view = renderWithI18n(<ArchiveReview ws="w" user="u" />);
  expect(fetcher).not.toHaveBeenCalled();
  fireEvent.click(view.getByText("Show counts"));
  expect(await view.findByText("11")).toBeVisible();
  fireEvent.change(view.getByRole("combobox"), { target: { value: "chat" } });
  expect(view.queryByText("11")).toBeNull();
  expect(fetcher).toHaveBeenCalledTimes(1);
  fireEvent.click(view.getByText("Show counts"));
  expect(await view.findByText("11")).toBeVisible();
  expect(fetcher).toHaveBeenLastCalledWith("/docs/api/archive-review?scope=chat",
    expect.objectContaining({ cache: "no-store", headers: { "X-Workspace-ID": "w", "X-Member-Viewer": "u" } }));
  act(() => events.get("chat:session_deleted")!());
  expect(view.queryByText("11")).toBeNull();
  expect(fetcher).toHaveBeenCalledTimes(2);
});

it.each([{ ...counts, unexpected: 2 }, { ...counts, name: "secret" }])("rejects invalid data", async (data) => {
  vi.stubGlobal("fetch", vi.fn(async () => Response.json(data)));
  const view = renderWithI18n(<ArchiveReview ws="w" user="u" />);
  fireEvent.click(view.getByText("Show counts"));
  expect(await view.findByText(/Review unavailable/)).toBeVisible();
  expect(view.queryByText("secret")).toBeNull();
});

it("aborts a pending task request on workspace change", async () => {
  let finish!: (response: Response) => void;
  const fetcher = vi.fn(() => new Promise<Response>((resolve) => { finish = resolve; }));
  vi.stubGlobal("fetch", fetcher);
  const view = renderWithI18n(<ArchiveReview ws="w" user="u" />);
  fireEvent.click(view.getByText("Show counts"));
  view.rerender(<ArchiveReview ws="new" user="u" />);
  await act(async () => finish(Response.json(counts)));
  expect(view.queryByText("11")).toBeNull();
  expect(view.getByText("Show counts")).toBeVisible();
});
