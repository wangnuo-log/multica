import { z } from "zod";

export const SlidePreviewSchema = z.object({
  page_count: z.number().int().min(1).max(50),
  source_sha256: z.string().regex(/^[a-f0-9]{64}$/),
}).transform((v) => ({ pageCount: v.page_count, sourceSha256: v.source_sha256 }));
export type SlidePreview = z.infer<typeof SlidePreviewSchema>;
