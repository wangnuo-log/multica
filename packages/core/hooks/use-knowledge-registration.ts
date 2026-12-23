import { useMutation } from "@tanstack/react-query";
import { z } from "zod";
import { parseWithFallback } from "../api/schema";

const endpoint = "/docs/api/knowledge/register";
export const kinds = {
  paper: "论文", patent: "专利", software: "软著", report: "报告", award: "获奖", other: "其他",
};
const schema = z.object({
  project: z.string().uuid(),
  can_register: z.boolean(),
  items: z.array(z.object({
    id: z.string().regex(/^a-[0-9a-f]{8}$/),
    title: z.string().min(1).max(300),
    date: z.string().regex(/^\d{4}-\d{2}-\d{2}$/),
    kind: z.string().refine((value) => Object.values(kinds).includes(value)),
  })),
});
type Fields = { title: string; date: string; kind: string };

// Both operations are user-initiated. No query persistence, focus refetch or
// offline write replay. The POST response contains the committed readback.
export function useKnowledgeRegistration(ws: string, user: string) {
  return useMutation({
    mutationKey: ["knowledge-registration", ws, user],
    gcTime: 0, retry: false, networkMode: "always",
    mutationFn: async ({ fields, signal }: { fields?: Fields; signal: AbortSignal }) => {
      const response = await fetch(endpoint, {
        method: fields ? "POST" : "GET", cache: "no-store", redirect: "error", signal,
        headers: {
          "X-Workspace-ID": ws, "X-Knowledge-Viewer": user,
          ...(fields ? { "Content-Type": "application/json", "X-Requested-With": "pi-knowledge" } : {}),
        },
        body: fields && JSON.stringify(fields),
      });
      if (!response.ok) throw new Error(String(response.status));
      const data = parseWithFallback<z.infer<typeof schema> | null>(
        await response.json(), schema, null, { endpoint },
      );
      if (!data) throw new Error("invalid");
      return { ...data, saved: !!fields };
    },
  });
}
