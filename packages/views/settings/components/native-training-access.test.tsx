import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { renderWithI18n } from "../../test/i18n";
import { NativeTraining } from "./native-training";

vi.mock("@multica/core/auth", () => ({ useAuthStore: () => "synthetic-user" }));
vi.mock("../../board/components/use-private-review", () => ({ sessionMarker: () => "synthetic-session" }));
afterEach(() => { vi.unstubAllGlobals(); });

const plan = () => Response.json({ revision: 1, plan: { role: "Sample plan" }, feedback: [] });

async function submitDraft() {
  renderWithI18n(<NativeTraining workspaceId="A" />, { locale: "en" });
  fireEvent.change(await screen.findByRole("textbox"), { target: { value: "draft" } });
  fireEvent.click(screen.getByText("Submit feedback"));
}

for (const status of [401, 403]) {
  for (const stage of ["submit", "refresh"]) {
    it(`clears the displayed plan after ${status} at ${stage}`, async () => {
      let reads = 0;
      vi.stubGlobal("fetch", vi.fn(async (_url: string, options: RequestInit) => {
        if (options.method === "PUT" && stage === "refresh") {
          return Response.json(JSON.parse(String(options.body)));
        }
        if (++reads === 1) return plan();
        return new Response(null, { status });
      }));
      await submitDraft();
      await screen.findByRole("alert");
      expect(screen.queryByRole("textbox")).toBeNull();
      expect(screen.queryByText("Sample plan")).toBeNull();
    });
  }
}

it("ignores a pending reload after a later submission is denied", async () => {
  let resolve!: (response: Response) => void;
  const late = new Promise<Response>((done) => { resolve = done; });
  let reads = 0;
  let writes = 0;
  vi.stubGlobal("fetch", vi.fn(async (_url: string, options: RequestInit) => {
    if (options.method === "PUT") {
      if (++writes === 1) return Response.json(JSON.parse(String(options.body)));
      return new Response(null, { status: 403 });
    }
    if (++reads === 1) return plan();
    if (reads === 2) return new Response(null, { status: 500 });
    return late;
  }));

  await submitDraft();
  fireEvent.click(await screen.findByText("Reload"));
  await waitFor(() => expect(reads).toBe(3));
  fireEvent.click(screen.getByText("Submit feedback"));
  await waitFor(() => expect(screen.queryByRole("textbox")).toBeNull());
  await act(async () => { resolve(plan()); await late; });
  expect(screen.queryByText("Sample plan")).toBeNull();
  expect(screen.queryByRole("textbox")).toBeNull();
  expect(screen.getByRole("alert")).toBeInTheDocument();
});
