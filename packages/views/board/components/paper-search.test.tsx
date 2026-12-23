import { act, fireEvent } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { renderWithI18n } from "../../test/i18n";
import { PaperSearch } from "./paper-search";

const result = {
  items: [{ title: "Alpha", year: "2020", doi: "" }],
  total: 1, matched: ["title"], source: "SYN-abcdef123456",
};

afterEach(() => { vi.unstubAllGlobals(); });

it("keeps queries out of URLs and drops results on access loss", async () => {
  const fetcher = vi.fn().mockResolvedValueOnce(Response.json(result))
    .mockResolvedValueOnce(Response.json({}, { status: 403 }));
  vi.stubGlobal("fetch", fetcher);
  const view = renderWithI18n(<PaperSearch ws="ws" user="u" />);
  const submit = view.getByText("Search");
  fireEvent.click(submit);
  expect(fetcher).not.toHaveBeenCalled();
  fireEvent.change(view.getByLabelText("Title contains"), { target: { value: "alpha" } });
  fireEvent.click(submit);
  expect(await view.findByText(/Alpha/)).toBeVisible();
  expect(fetcher).toHaveBeenCalledWith("/docs/api/knowledge/search", expect.objectContaining({
    cache: "no-store", redirect: "error",
  }));
  fireEvent.click(submit);
  expect(await view.findByText(/Access denied/)).toBeVisible();
  expect(view.queryByText(/Alpha/)).toBeNull();
});

it("discards late responses after input changes", async () => {
  let resolve!: (response: Response) => void;
  vi.stubGlobal("fetch", () => new Promise<Response>((done) => { resolve = done; }));
  const view = renderWithI18n(<PaperSearch ws="ws" user="u" />);
  const input = view.getByLabelText("Title contains");
  fireEvent.change(input, { target: { value: "alpha" } });
  fireEvent.click(view.getByText("Search"));
  fireEvent.change(input, { target: { value: "other" } });
  await act(async () => { resolve(Response.json(result)); });
  expect(view.queryByText(/Alpha/)).toBeNull();
});
