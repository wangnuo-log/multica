import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { TrainingFeedbackForm } from "./training-feedback-form";

it("retains a failed draft and retries with the same idempotency key", async () => {
  const submit = vi.fn().mockRejectedValueOnce(new Error()).mockResolvedValueOnce(undefined);
  const user = userEvent.setup();
  render(<TrainingFeedbackForm submit={submit} copy={{ label: "进展", send: "提交", pending: "提交中", success: "已保存", error: "失败，请重试" }} />);
  await user.type(screen.getByRole("textbox"), "合成进展");
  await user.click(screen.getByRole("button", { name: "提交" }));
  expect(await screen.findByText("失败，请重试")).toBeInTheDocument();
  expect(screen.getByRole("textbox")).toHaveValue("合成进展");
  await user.click(screen.getByRole("button", { name: "提交" }));
  expect(await screen.findByText("已保存")).toBeInTheDocument();
  expect(submit.mock.calls[0][0]).toEqual(submit.mock.calls[1][0]);
  expect(screen.getByRole("textbox")).toHaveValue("");
});
