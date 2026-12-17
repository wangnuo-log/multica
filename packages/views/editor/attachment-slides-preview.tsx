"use client";

/**
 * PPTX slide preview — pages rendered server-side as PNGs.
 *
 * The viewer fetches slide metadata (page count + source hash), then loads
 * one page's image at a time through the authenticated slides proxy, so no
 * renderer URL or derivative URL ever reaches the client. A 409 on a page
 * fetch means the source file changed since the metadata call: reload the
 * metadata and restart the pager. The viewer frame owns the top bar and
 * Download CTA; this component only owns the stage.
 */

import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight, Loader2 } from "@multica/ui/icons";
import { ApiError } from "@multica/core/api";
import { slideImageOptions, slidePreviewOptions } from "@multica/core/results";
import { useT } from "../i18n";

function SlidesFailure({ retry }: { retry: () => void }) {
  const { t } = useT("editor");
  return (
    <div
      role="alert"
      className="flex flex-1 flex-col items-center justify-center gap-3 p-6 text-center"
    >
      <p className="text-body text-muted-foreground">
        {t(($) => $.attachment.preview_failed)}
      </p>
      <button
        type="button"
        onClick={retry}
        className="rounded-md border border-border px-3 py-1.5 text-label hover:bg-secondary"
      >
        {t(($) => $.attachment.preview_retry)}
      </button>
    </div>
  );
}

function SlidePages({
  attachmentId,
  hash,
  count,
  reload,
}: {
  attachmentId: string;
  hash: string;
  count: number;
  reload: () => void;
}) {
  const { t } = useT("editor");
  const [page, setPage] = useState(1);
  const image = useQuery(slideImageOptions(attachmentId, hash, page));
  const [objectUrl, setObjectUrl] = useState<string | null>(null);
  useEffect(() => {
    if (!image.data) {
      setObjectUrl(null);
      return;
    }
    const url = URL.createObjectURL(image.data);
    setObjectUrl(url);
    return () => URL.revokeObjectURL(url);
  }, [image.data]);

  return (
    <div className="flex h-full flex-col items-center justify-center gap-3 p-4">
      <nav
        aria-label={t(($) => $.attachment.slides_page, { page, count })}
        className="flex items-center gap-3"
      >
        <button
          type="button"
          aria-label={t(($) => $.attachment.previous)}
          disabled={page === 1}
          onClick={() => setPage((p) => Math.max(1, p - 1))}
          className="flex size-8 items-center justify-center rounded-md border border-border text-muted-foreground transition-colors enabled:hover:bg-secondary enabled:hover:text-foreground disabled:opacity-40"
        >
          <ChevronLeft className="size-4" />
        </button>
        <span
          role="status"
          className="min-w-20 select-none text-center text-label tabular-nums text-muted-foreground"
        >
          {t(($) => $.attachment.slides_page, { page, count })}
        </span>
        <button
          type="button"
          aria-label={t(($) => $.attachment.next)}
          disabled={page === count}
          onClick={() => setPage((p) => Math.min(count, p + 1))}
          className="flex size-8 items-center justify-center rounded-md border border-border text-muted-foreground transition-colors enabled:hover:bg-secondary enabled:hover:text-foreground disabled:opacity-40"
        >
          <ChevronRight className="size-4" />
        </button>
      </nav>
      {image.isError ? (
        <SlidesFailure
          retry={
            image.error instanceof ApiError && image.error.status === 409
              ? reload
              : () => void image.refetch()
          }
        />
      ) : image.isPending || !objectUrl ? (
        <div
          role="status"
          className="flex flex-1 items-center justify-center"
        >
          <Loader2 className="size-5 animate-spin text-muted-foreground" />
        </div>
      ) : (
        <div className="flex min-h-0 flex-1 items-center justify-center overflow-auto rounded-lg border border-border bg-muted/30 p-1">
          <img
            src={objectUrl}
            alt={t(($) => $.attachment.slides_alt, { page })}
            className="max-h-full max-w-full object-contain"
          />
        </div>
      )}
    </div>
  );
}

export function SlidesPreview({
  attachmentId,
}: {
  attachmentId: string;
}) {
  const { t } = useT("editor");
  const query = useQuery(slidePreviewOptions(attachmentId));
  if (query.isError) {
    return <SlidesFailure retry={() => void query.refetch()} />;
  }
  if (query.isPending) {
    return (
      <div role="status" className="flex flex-1 items-center justify-center">
        <Loader2 className="size-5 animate-spin text-muted-foreground" />
      </div>
    );
  }
  return (
    <div className="flex h-full flex-col">
      <p className="mx-auto w-full max-w-3xl shrink-0 px-4 pt-2 text-center text-caption text-muted-foreground">
        {t(($) => $.attachment.slides_note)}
      </p>
      <div className="min-h-0 flex-1">
        <SlidePages
          key={query.data.sourceSha256}
          attachmentId={attachmentId}
          hash={query.data.sourceSha256}
          count={query.data.pageCount}
          reload={() => void query.refetch()}
        />
      </div>
    </div>
  );
}
