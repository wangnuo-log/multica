import { WorkspaceSlugProvider } from "@multica/core/paths";
import { describe, expect, it } from "vitest";
import { renderWithI18n } from "../../test/i18n";
import { InvoiceBoardPage, KnowledgeGraphPage, PersonalCalendarPage, AchievementsPage } from "./invoice-board-page";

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
    [AchievementsPage, "Achievements", "/docs/achievements"],
    [KnowledgeGraphPage, "Knowledge Graph", "/docs/graph"],
  ] as const)("loads the matching workspace-scoped dashboard", (Page, title, source) => {
    const { getByTitle } = renderWithI18n(
      <WorkspaceSlugProvider slug="workspace"><Page /></WorkspaceSlugProvider>,
    );
    expect(getByTitle(title)).toHaveAttribute("src", source + "?workspace=workspace");
  });
});
