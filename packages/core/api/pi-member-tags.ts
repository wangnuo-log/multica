import { z } from "zod";
import { parseWithFallback } from "./schema";

const tagList = z.array(z.string());
const directory = z.object({ tags: z.record(z.string(), tagList) });
const saved = z.object({ tags: tagList });
const errorBody = z.object({ error: z.string() });

export class MemberTagsError extends Error {
  constructor(public readonly status: number, message: string) {
    super(message);
  }
}

async function requestMemberTags(
  workspaceId: string,
  body?: { user_id: string; tags: string[] },
): Promise<unknown> {
  const path = "/docs/api/member-tags?" + new URLSearchParams({ workspace_id: workspaceId });
  const response = await fetch(path, {
    method: body ? "PUT" : "GET",
    credentials: "same-origin",
    redirect: "error",
    ...(body ? {
      headers: { "Content-Type": "application/json", "X-Requested-With": "pi-members" },
      body: JSON.stringify(body),
    } : {}),
  });
  const value: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = errorBody.safeParse(value);
    throw new MemberTagsError(response.status, detail.success ? detail.data.error : "");
  }
  return value;
}

export async function getPiMemberTags(workspaceId: string) {
  const value = await requestMemberTags(workspaceId);
  const result = parseWithFallback<z.infer<typeof directory> | null>(
    value, directory, null, { endpoint: "PI member tags" },
  );
  if (!result) throw new MemberTagsError(502, "");
  return result.tags;
}

export async function savePiMemberTags(workspaceId: string, userId: string, tags: string[]) {
  const value = await requestMemberTags(workspaceId, { user_id: userId, tags });
  const result = parseWithFallback<z.infer<typeof saved> | null>(
    value, saved, null, { endpoint: "PI member tags save" },
  );
  if (!result) throw new MemberTagsError(502, "");
  return result.tags;
}
