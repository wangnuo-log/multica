import { fireEvent } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { renderWithI18n } from "../../test/i18n";
import { KnowledgeReview } from "./knowledge-review";

const counts = {
  source: "SYN-abcdef123456", project: "00000000-0000-0000-0000-000000000002",
  achievements: 1, papers: 2, entries: 1, citations: 1, wiki_links: 0, missing_records: 1,
  attachments: { matched: 0, missing: 1, changed: 0, unsafe: 0 },
};
afterEach(() => { vi.unstubAllGlobals(); });

it("fetches scoped counts on demand and clears evidence on denial", async () => {
  const fetcher = vi.fn().mockResolvedValueOnce(Response.json(counts))
    .mockResolvedValueOnce(Response.json({}, { status: 403 }));
  vi.stubGlobal("fetch", fetcher);
  const view = renderWithI18n(<KnowledgeReview ws="ws" user="u" />);
  expect(fetcher).not.toHaveBeenCalled();
  fireEvent.click(view.getByText("Show counts"));
  expect(await view.findByText(counts.source)).toBeVisible();
  expect(fetcher).toHaveBeenCalledWith("/docs/api/knowledge/review", expect.objectContaining({
    cache: "no-store", redirect: "error", headers: { "X-Workspace-ID": "ws", "X-Knowledge-Viewer": "u" },
  }));
  fireEvent.click(view.getByText("Refresh"));
  expect(view.queryByText(counts.source)).toBeNull();
  expect(await view.findByText(/Access denied/)).toBeVisible();
});

it("rejects incomplete evidence and clears the panel on page hide", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(Response.json({ ...counts, attachments: {} }))
    .mockResolvedValueOnce(Response.json(counts)));
  const view = renderWithI18n(<KnowledgeReview ws="ws" user="u" />);
  fireEvent.click(view.getByText("Show counts"));
  expect(await view.findByText(/Check the source/)).toBeVisible();
  expect(view.queryByText(counts.project)).toBeNull();
  fireEvent.click(view.getByText("Refresh"));
  expect(await view.findByText(counts.source)).toBeVisible();
  fireEvent(window, new Event("pagehide"));
  expect(view.queryByText(counts.source)).toBeNull();
});

it("distinguishes absent, complete and partial duplicate evidence", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(Response.json(counts))
    .mockResolvedValueOnce(Response.json({ ...counts, doi_pairs: 1, title_year_pairs: 0 }))
    .mockResolvedValueOnce(Response.json({ ...counts, doi_pairs: 1 })));
  const view = renderWithI18n(<KnowledgeReview ws="ws" user="u" />);
  fireEvent.click(view.getByText("Show counts"));
  await view.findByText(counts.source);
  expect(view.queryByText(/Same DOI/)).toBeNull();
  fireEvent.click(view.getByText("Refresh"));
  expect((await view.findByText(/Same DOI/)).nextElementSibling).toHaveTextContent("1");
  expect(view.getByText(/Same title and year/).nextElementSibling).toHaveTextContent("0");
  fireEvent.click(view.getByText("Refresh"));
  expect(await view.findByText(/Check the source/)).toBeVisible();
  expect(view.queryByText(/Same DOI/)).toBeNull();
});
