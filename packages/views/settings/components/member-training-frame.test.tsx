import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { renderWithI18n } from "../../test/i18n";
import { MemberTrainingButton, MyTrainingTab } from "./member-training-frame";

describe("PI training in native settings", () => {
  it("embeds the signed-in member's plan in personal settings", () => {
    renderWithI18n(<MyTrainingTab workspaceId="pi-workspace" />, { locale: "zh-Hans" });

    expect(screen.getByTitle("我的培养")).toHaveAttribute(
      "src", "/docs/members/training?workspace_id=pi-workspace&embedded=1",
    );
  });

  it("opens and closes the selected member's plan within a dialog", async () => {
    const user = userEvent.setup();
    renderWithI18n(
      <MemberTrainingButton workspaceId="pi-workspace" memberId="student-id" name="学生甲" />,
      { locale: "zh-Hans" },
    );

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "学生甲的培养规划" }));
    expect(screen.getByRole("dialog", { name: "学生甲的培养规划" })).toBeInTheDocument();
    expect(screen.getByTitle("学生甲的培养规划")).toHaveAttribute(
      "src", "/docs/members/training?workspace_id=pi-workspace&embedded=1&member=student-id",
    );
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(screen.getByRole("button", { name: "学生甲的培养规划" })).toHaveFocus();
  });
});
