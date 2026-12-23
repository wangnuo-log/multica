import { fireEvent } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { renderWithI18n } from "../../test/i18n";
import { FinanceRegistration } from "./finance-registration";

beforeEach(() => {
  vi.spyOn(document, "cookie", "get").mockReturnValue("multica_csrf_session=test");
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it.each([true, false])("submits only on confirmation and shows the verified serial (duplicate %s)", async (duplicate) => {
  const fetcher = vi.fn().mockResolvedValueOnce(Response.json({ project_id: "p" }))
    .mockResolvedValueOnce(Response.json({ serial: 7, duplicate }));
  vi.stubGlobal("fetch", fetcher);
  const view = renderWithI18n(<FinanceRegistration ws="w" user="u" />);
  expect(fetcher).not.toHaveBeenCalled();
  fireEvent.click(view.getByRole("button"));
  const inputs = await view.findAllByRole("textbox");
  fireEvent.change(inputs[0], { target: { value: "synthetic" } });
  fireEvent.change(inputs[1], { target: { value: "10.50" } });
  expect(fetcher).toHaveBeenCalledTimes(1);
  fireEvent.submit(inputs[0].closest("form")!);
  expect(await view.findByText(duplicate ? /Duplicate.*7/i : /Registered.*7/i)).toBeVisible();
  expect(fetcher).toHaveBeenLastCalledWith("/docs/api/finance/manual", expect.objectContaining({
    method: "POST", cache: "no-store", redirect: "error",
    headers: expect.objectContaining({ "X-Finance-Project": "p", "X-CSRF-Token": "test",
      "X-Finance-Viewer": "u", "X-Workspace-ID": "w" }),
    body: JSON.stringify({ content: "synthetic", amount: "10.50", project: "" }),
  }));
  expect(view.queryByRole("textbox")).toBeNull();
});

it("clears on revocation and never retries", async () => {
  const fetcher = vi.fn().mockResolvedValueOnce(Response.json({ project_id: "p" }))
    .mockResolvedValueOnce(new Response(null, { status: 403 }));
  vi.stubGlobal("fetch", fetcher);
  const view = renderWithI18n(<FinanceRegistration ws="w" user="u" />);
  fireEvent.click(view.getByRole("button"));
  const inputs = await view.findAllByRole("textbox");
  fireEvent.submit(inputs[0].closest("form")!);
  expect(await view.findByText(/Access denied/)).toBeVisible();
  expect(view.queryByRole("textbox")).toBeNull();
  expect(fetcher).toHaveBeenCalledTimes(2);
});

it("drops the open draft on user change", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(Response.json({ project_id: "p" })));
  const view = renderWithI18n(<FinanceRegistration ws="w" user="u" />);
  fireEvent.click(view.getByRole("button"));
  await view.findAllByRole("textbox");
  view.rerender(<FinanceRegistration ws="w" user="v" />);
  expect(view.queryByRole("textbox")).toBeNull();
});
