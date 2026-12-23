import { WorkspaceSlugProvider } from "@multica/core/paths";
import { describe, expect, it, vi } from "vitest";
import { renderWithI18n } from "../../test/i18n";
import { InvoiceBoardPage, KnowledgeGraphPage, PersonalCalendarPage, AchievementsPage } from "./invoice-board-page";

vi.mock("../../navigation", () => ({ AppLink: "a" }));
describe("InvoiceBoardPage", () => {
  it("frames the dashboard the platform serves on /docs", () => {
    const { container } = renderWithI18n(<InvoiceBoardPage />);
    const frame = container.querySelector("iframe");

    expect(frame).not.toBeNull();
    expect(frame?.getAttribute("src")).toBe("/docs");
    expect(frame).toHaveAttribute("title", "Reimbursements");
  });
});

describe("PersonalCalendarPage", () => {
  it("frames the personal calendar separately from the invoice board", () => {
    const { getByTitle } = renderWithI18n(<PersonalCalendarPage />);
    expect(getByTitle("Calendar")).toHaveAttribute("src", "/docs/calendar");
  });
});

describe("PI workspace pages", () => {
  it.each([
    [AchievementsPage, "Achievements", "/docs/results"],
    [KnowledgeGraphPage, "Knowledge Graph", "/docs/graph"],
  ] as const)("loads the matching workspace-scoped dashboard", (Page, title, source) => {
    const { getByTitle } = renderWithI18n(
      <WorkspaceSlugProvider slug="workspace"><Page /></WorkspaceSlugProvider>,
    );
    expect(getByTitle(title)).toHaveAttribute("src", source + "?workspace=workspace");
  });
});

it("keeps all research destinations inside the same workspace", () => {
  const { container } = renderWithI18n(
    <WorkspaceSlugProvider slug="workspace"><PersonalCalendarPage /></WorkspaceSlugProvider>,
  );
  expect(Array.from(container.querySelectorAll("nav a"), (a) => a.getAttribute("href"))).toEqual([
    "/workspace/calendar", "/workspace/calendar/overview", "/workspace/board",
    "/workspace/knowledge-graph", "/workspace/achievements", "/workspace/settings?tab=training",
  ]);
});

it("does not mount PI records in a different workspace", () => {
  const { container } = renderWithI18n(
    <WorkspaceSlugProvider slug="other"><AchievementsPage /></WorkspaceSlugProvider>,
  );
  expect(container.querySelector("iframe")).toBeNull();
});
