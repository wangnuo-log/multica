// @vitest-environment node
import { describe, it, expect, vi, afterEach } from "vitest";
import { ApiClient } from "./client";
import { PasswordStatusSchema, PasswordAccountsSchema } from "./password-schemas";
import { AppConfigSchema } from "./schemas";

afterEach(() => vi.unstubAllGlobals());
describe("password API boundaries", () => {
  it("normalizes the password account status at the API boundary", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ enabled: true, is_admin: true }), { status: 200 })));
    await expect(new ApiClient("https://example.test").passwordStatus()).resolves.toEqual({ enabled: true, isAdmin: true });
  });
  it("rejects malformed successful login responses", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ token: 15, user: null }), { status: 200 })));
    await expect(new ApiClient("https://example.test").passwordLogin("test@example.test", "temporary-test-only")).rejects.toThrow("Invalid login response");
  });
  it("never turns malformed or missing config into a password/admin flag", () => {
    expect(AppConfigSchema.parse({ password_login: "true" }).password_login).toBe(false);
    expect(AppConfigSchema.parse({}).password_login).toBeUndefined();
    expect(PasswordStatusSchema.parse({ enabled: "true", is_admin: 1 })).toEqual({ enabled: false, is_admin: false });
    expect(PasswordAccountsSchema.safeParse([{ id: "bad", email: "a", name: "a", is_admin: true }]).success).toBe(false);
  });
});
