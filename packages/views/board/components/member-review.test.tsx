import { act, fireEvent } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { renderWithI18n } from "../../test/i18n";
import { MemberReview } from "./member-review";

const props = { ws: "ws", user: "me", projects: [{ id: "p", title: "Study" }] };
const personal = { profile_present: true, plan_revision: 11, feedback_count: 3 };
afterEach(() => { vi.unstubAllGlobals(); });

it("requests a single scope on demand, discards stale counts and hides error bodies", async () => {
  const fetcher = vi.fn().mockResolvedValueOnce(Response.json(personal))
    .mockResolvedValueOnce(Response.json({ members: 4, tagged_members: 2 }))
    .mockResolvedValueOnce(Response.json({ error: "secret" }, { status: 403 }));
  vi.stubGlobal("fetch", fetcher);
  const view = renderWithI18n(<MemberReview {...props} />);
  expect(fetcher).not.toHaveBeenCalled();
  fireEvent.click(view.getByText("Show counts"));
  expect(await view.findByText("11")).toBeVisible();
  fireEvent.change(view.getByRole("combobox"), { target: { value: "p" } });
  expect(view.queryByText("11")).toBeNull();
  expect(fetcher).toHaveBeenCalledTimes(1);
  fireEvent.click(view.getByText("Show counts"));
  expect(await view.findByText("4")).toBeVisible();
  expect(fetcher).toHaveBeenLastCalledWith("/docs/api/member-review?project_id=p", expect.objectContaining({
    cache: "no-store", headers: { "X-Workspace-ID": "ws", "X-Member-Viewer": "me" },
  }));
  fireEvent.click(view.getByText("Refresh"));
  expect(view.queryByText("4")).toBeNull();
  expect(await view.findByText(/Access denied/)).toBeVisible();
  expect(view.queryByText("secret")).toBeNull();
});

it.each(["user", "ws"])("clears on %s change and ignores the previous request", async (key) => {
  let resolve!: (value: Response) => void;
  const fetcher = vi.fn().mockResolvedValueOnce(Response.json(personal))
    .mockImplementationOnce(() => new Promise<Response>((done) => { resolve = done; }));
  vi.stubGlobal("fetch", fetcher);
  const view = renderWithI18n(<MemberReview {...props} />);
  fireEvent.click(view.getByText("Show counts"));
  expect(await view.findByText("11")).toBeVisible();
  view.rerender(<MemberReview {...props} {...{ [key]: "other" }} />);
  expect(view.queryByText("11")).toBeNull();
  fireEvent.click(view.getByText("Show counts"));
  view.rerender(<MemberReview {...props} />);
  expect(fetcher.mock.calls[1][1].signal.aborted).toBe(true);
  await act(async () => resolve(Response.json(personal)));
  expect(view.queryByText("11")).toBeNull();
});

it("rejects invalid responses and clears on page exit", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(Response.json({ ...personal, feedback_count: -1 }))
    .mockResolvedValueOnce(Response.json(personal)));
  const view = renderWithI18n(<MemberReview {...props} />);
  fireEvent.click(view.getByText("Show counts"));
  expect(await view.findByText(/Review unavailable/)).toBeVisible();
  fireEvent.click(view.getByText("Refresh"));
  expect(await view.findByText("11")).toBeVisible();
  fireEvent(window, new Event("pagehide"));
  expect(view.queryByText("11")).toBeNull();
});

it("rejects a late response after the login cookie changes without a React update", async () => {
  let finish!: (value: Response) => void;
  const pending = new Promise<Response>((resolve) => { finish = resolve; });
  vi.stubGlobal("fetch", vi.fn(() => pending));
  const cookie = vi.spyOn(document, "cookie", "get").mockReturnValue("multica_csrf_session=one");
  try {
    const view = renderWithI18n(<MemberReview {...props} />);
    fireEvent.click(view.getByText("Show counts"));
    cookie.mockReturnValue("multica_csrf_session=two");
    await act(async () => finish(Response.json(personal)));
    expect(view.queryByText("11")).toBeNull();
    expect(view.getByText("Show counts")).toBeVisible();
  } finally {
    cookie.mockRestore();
  }
});

it("clears displayed counts on a session change without requesting data again", async () => {
  const cookie = vi.spyOn(document, "cookie", "get").mockReturnValue("multica_csrf=one");
  const fetcher = vi.fn().mockResolvedValue(Response.json(personal));
  vi.stubGlobal("fetch", fetcher);
  try {
    const view = renderWithI18n(<MemberReview {...props} />);
    fireEvent.click(view.getByText("Show counts"));
    expect(await view.findByText("11")).toBeVisible();
    cookie.mockReturnValue("multica_csrf=two");
    expect(await view.findByText("Show counts", {}, { timeout: 2500 })).toBeVisible();
    expect(view.queryByText("11")).toBeNull();
    expect(fetcher).toHaveBeenCalledTimes(1);
  } finally {
    cookie.mockRestore();
  }
});
