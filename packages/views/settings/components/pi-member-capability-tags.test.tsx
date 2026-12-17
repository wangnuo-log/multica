import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { getPiMemberTags } from "@multica/core/api";
import { renderWithI18n } from "../../test/i18n";
import { MemberCapabilityTags, memberCapabilityTagsKey } from "./member-capability-tags";

const workspaceId = "lab-uuid";
const userId = "student-uuid";
const url = "/docs/api/member-tags?workspace_id=lab-uuid";

function renderTags(tags: string[]) {
  const client = new QueryClient();
  renderWithI18n(
    <QueryClientProvider client={client}>
      <MemberCapabilityTags workspaceId={workspaceId} userId={userId} name="测试成员" tags={tags} />
    </QueryClientProvider>,
    { locale: "zh-Hans" },
  );
  return client;
}

afterEach(() => vi.unstubAllGlobals());

describe("PI member capability tags", () => {
  it("loads tags by workspace and rejects malformed responses", async () => {
    const fetcher = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ tags: { [userId]: ["R"] } })))
      .mockResolvedValueOnce(new Response(JSON.stringify({ tags: { [userId]: "R" } })));
    vi.stubGlobal("fetch", fetcher);
    await expect(getPiMemberTags(workspaceId)).resolves.toEqual({ [userId]: ["R"] });
    expect(fetcher.mock.calls[0]?.[0]).toBe(url);
    await expect(getPiMemberTags(workspaceId)).rejects.toMatchObject({ status: 502 });
  });

  it("shows row tags and saves edited tags for that member", async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response(JSON.stringify({ tags: ["R", "统计分析"] })));
    vi.stubGlobal("fetch", fetcher);
    const client = renderTags(["生信"]);
    expect(screen.getByText("生信")).toBeVisible();
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "编辑标签 · 测试成员" }));
    const editor = screen.getByRole("textbox", { name: "能力标签" });
    expect(editor).toHaveValue("生信");
    await user.clear(editor);
    await user.type(editor, "R，统计分析");
    await user.click(screen.getByRole("button", { name: "保存" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(fetcher).toHaveBeenCalledWith(url, expect.objectContaining({
      method: "PUT",
      credentials: "same-origin",
      headers: expect.objectContaining({ "X-Requested-With": "pi-members" }),
      body: JSON.stringify({ user_id: userId, tags: ["R", "统计分析"] }),
    }));
    expect(client.getQueryData(memberCapabilityTagsKey(workspaceId))).toEqual({
      [userId]: ["R", "统计分析"],
    });
  });

  it("keeps the editor open on permission errors", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ error: "只有管理员可管理标签。" }), { status: 403 }),
    ));
    renderTags([]);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "添加标签 · 测试成员" }));
    await user.type(screen.getByRole("textbox", { name: "能力标签" }), "统计");
    await user.click(screen.getByRole("button", { name: "保存" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("只有管理员可管理标签。");
    expect(screen.getByRole("textbox", { name: "能力标签" })).toHaveValue("统计");
  });
});
