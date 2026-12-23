import { fireEvent } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { renderWithI18n } from "../../test/i18n";
import { FinanceOverview } from "./finance-overview";

const counts = {
  records: 7, by_number: 1, by_file: 1, by_manual: 0,
  workflow: { pending: 1, issued: 1, submitted: 1, reimbursed: 2, unavailable: 1, unmapped: 1 },
};
afterEach(() => { vi.unstubAllGlobals(); });

it("requests only on demand and drops counts on revoked access", async () => {
  const fetcher = vi.fn().mockResolvedValueOnce(Response.json(counts))
    .mockResolvedValueOnce(Response.json({ error: "private" }, { status: 403 }));
  vi.stubGlobal("fetch", fetcher);
  const view = renderWithI18n(<FinanceOverview ws="ws" user="u" />);
  expect(fetcher).not.toHaveBeenCalled();
  fireEvent.click(view.getByText("Show counts"));
  expect(await view.findByText("Records · 7")).toBeVisible();
  expect(fetcher).toHaveBeenCalledWith("/docs/api/finance/overview", expect.objectContaining({
    cache: "no-store", redirect: "error", headers: { "X-Workspace-ID": "ws", "X-Finance-Viewer": "u" },
  }));
  fireEvent.click(view.getByText("Refresh"));
  expect(await view.findByText(/Access denied/)).toBeVisible();
  expect(view.queryByText("Records · 7")).toBeNull();
  expect(view.queryByText("private")).toBeNull();
});

it("withholds inconsistent totals and clears on page exit", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(Response.json({ ...counts, records: 5 }))
    .mockResolvedValueOnce(Response.json(counts)));
  const view = renderWithI18n(<FinanceOverview ws="ws" user="u" />);
  fireEvent.click(view.getByText("Show counts"));
  expect(await view.findByText(/Counts unavailable/)).toBeVisible();
  fireEvent.click(view.getByText("Refresh"));
  expect(await view.findByText("Records · 7")).toBeVisible();
  fireEvent(window, new Event("pagehide"));
  expect(view.queryByText("Records · 7")).toBeNull();
});

it("drops stale counts when the mapping changes and shows unknown stages after retry", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(Response.json(counts))
    .mockResolvedValueOnce(new Response(null, { status: 409 }))
    .mockResolvedValueOnce(new Response(null, { status: 422 }))
    .mockResolvedValueOnce(Response.json(counts)));
  const view = renderWithI18n(<FinanceOverview ws="ws" user="u" />);
  fireEvent.click(view.getByText("Show counts"));
  expect(await view.findByText(/Some tasks have no matching stage/)).toBeVisible();
  for (const message of [/workflow changed/, /stage is missing or ambiguous/]) {
    fireEvent.click(view.getByText("Refresh"));
    expect(await view.findByText(message)).toBeVisible();
    expect(view.queryByText("Records · 7")).toBeNull();
    expect(view.queryByText(/Some tasks have no matching stage/)).toBeNull();
  }
  fireEvent.click(view.getByText("Refresh"));
  expect(await view.findByText("Records · 7")).toBeVisible();
});
