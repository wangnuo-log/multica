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

it("does not repeat the app rail in the workbench", () => {
  const { container } = renderWithI18n(
    <WorkspaceSlugProvider slug="workspace"><PersonalCalendarPage /></WorkspaceSlugProvider>,
  );
  expect(container.querySelector("nav")).toBeNull();
});

it("does not mount PI records in a different workspace", () => {
  const { container } = renderWithI18n(
    <WorkspaceSlugProvider slug="other"><AchievementsPage /></WorkspaceSlugProvider>,
  );
  expect(container.querySelector("iframe")).toBeNull();
});
