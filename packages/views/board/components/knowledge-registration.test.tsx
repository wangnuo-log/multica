import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { renderWithI18n } from "../../test/i18n";
import { KnowledgeRegistration } from "./knowledge-registration";

const data = { project: "abcdabcd-0000-4000-8000-000000000001", can_register: true, items: [] };
const item = { id: "a-00000001", date: "2024-02-29", title: "Synthetic study", kind: "论文" };
function mount() {
  const client = new QueryClient();
  const panel = (user: string) => (
    <QueryClientProvider client={client}>
      <KnowledgeRegistration ws="w" user={user} />
    </QueryClientProvider>
  );
  const view = renderWithI18n(panel("u"));
  return { view, panel };
}
afterEach(() => { vi.unstubAllGlobals(); });

it("registers on demand, displays committed data, and clears on user change", async () => {
  const fetcher = vi.fn().mockResolvedValueOnce(Response.json(data))
    .mockResolvedValueOnce(Response.json({ ...data, items: [item] }, { status: 201 }));
  vi.stubGlobal("fetch", fetcher);
  const { view, panel } = mount();
  expect(fetcher).not.toHaveBeenCalled();
  fireEvent.click(view.getByText("View entries"));
  fireEvent.change(await view.findByLabelText("Title"), { target: { value: item.title } });
  fireEvent.change(view.getByLabelText("Date"), { target: { value: item.date } });
  fireEvent.click(view.getByText("Register"));
  expect(await view.findByText(item.title)).toBeVisible();
  expect(view.getByText("Registered and verified")).toBeVisible();
  expect(fetcher.mock.calls[1][1]).toMatchObject({
    method: "POST", cache: "no-store", headers: { "X-Requested-With": "pi-knowledge" },
  });
  expect(JSON.parse(fetcher.mock.calls[1][1].body)).toEqual({
    title: item.title, kind: item.kind, date: item.date,
  });
  view.rerender(panel("another"));
  expect(view.queryByText(item.title)).toBeNull();
  expect(fetcher).toHaveBeenCalledTimes(2);
});

it("omits writes for readers and clears their list on pagehide", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(
    Response.json({ ...data, items: [item], can_register: false }),
  ));
  const { view } = mount();
  fireEvent.click(view.getByText("View entries"));
  expect(await view.findByText(item.title)).toBeVisible();
  expect(view.queryByText("Register")).toBeNull();
  fireEvent(window, new Event("pagehide"));
  expect(view.queryByText(item.title)).toBeNull();
});

it("fails closed for malformed authorization", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(
    Response.json({ ...data, can_register: "yes", items: [item] }),
  ));
  const { view } = mount();
  fireEvent.click(view.getByText("View entries"));
  expect(await view.findByRole("alert")).toBeVisible();
  expect(view.queryByText("Register")).toBeNull();
  expect(view.queryByText(item.title)).toBeNull();
});
