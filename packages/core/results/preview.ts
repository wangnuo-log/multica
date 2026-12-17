import { queryOptions } from "@tanstack/react-query";
import { api } from "../api";

export { SlidePreviewSchema, type SlidePreview } from "./schema";

// Files the slide viewer can open. Other kinds fall back to download.
export function resultPreviewKind(filename: string): "pptx" | null {
  if (/\.pptx$/i.test(filename)) return "pptx";
  return null;
}

export function slidePreviewOptions(id: string) {
  return queryOptions({
    queryKey: ["attachment-slides", id, "slides"] as const,
    queryFn: ({ signal }) => api.getAttachmentSlides(id, signal),
    enabled: !!id, retry: false, staleTime: 0, gcTime: 0,
  });
}
export function slideImageOptions(id: string, hash: string, page: number) {
  return queryOptions({
    queryKey: ["attachment-slides", id, "slide", hash, page] as const,
    queryFn: ({ signal }) => api.getAttachmentSlide(id, hash, page, signal),
    enabled: !!id && !!hash, retry: false, staleTime: 0, gcTime: 0,
  });
}
