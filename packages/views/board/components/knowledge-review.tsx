"use client";

import { useEffect, useState } from "react";
import { Button } from "@multica/ui/components/ui/button";
import { PaperSearch } from "./paper-search";
import { useT } from "../../i18n";

const records = ["achievements", "papers", "entries", "citations", "wiki_links", "missing_records"] as const;
const pairs = ["doi_pairs", "title_year_pairs"] as const;
const files = ["matched", "missing", "changed", "unsafe"] as const;

type Review = Record<typeof records[number], number> & {
  doi_pairs?: number;
  title_year_pairs?: number;
  source: string;
  project: string;
  attachments: Record<typeof files[number], number>;
};

function valid(data: Review) {
  const count = (n: number) => Number.isSafeInteger(n) && n >= 0;
  return typeof data?.source === "string" && /^SYN-[0-9a-f]{12}$/.test(data.source)
    && typeof data.project === "string" && /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(data.project)
    && (pairs.every((k) => data[k] === undefined)
      || pairs.every((k) => count(data[k] ?? -1)))
    && records.every((k) => count(data[k])) && files.every((k) => count(data.attachments?.[k]));
}

export function KnowledgeReview({ ws, user }: { ws: string; user: string }) {
  const { t } = useT("layout");
  const [searching, setSearching] = useState(false);
  const [request, setRequest] = useState(0);
  const [result, setResult] = useState<Review | "denied" | "error">();
  function clear() {
    setRequest(0);
    setResult(undefined);
  }
  useEffect(() => {
    if (!request) return;
    const controller = new AbortController();
    const close = () => {
      controller.abort();
      clear();
    };
    const hide = () => { if (document.hidden) close(); };
    const timer = window.setTimeout(close, 60000);
    document.addEventListener("visibilitychange", hide);
    window.addEventListener("pagehide", close);
    async function load() {
      try {
        const response = await fetch("/docs/api/knowledge/review", {
          headers: { "X-Workspace-ID": ws, "X-Knowledge-Viewer": user },
          cache: "no-store", redirect: "error", signal: controller.signal,
        });
        const data = response.ok ? await response.json() : undefined;
        if (!controller.signal.aborted) {
          setResult(response.status === 403 ? "denied" : valid(data) ? data : "error");
        }
      } catch {
        if (!controller.signal.aborted) setResult("error");
      }
    }
    void load();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", hide);
      window.removeEventListener("pagehide", close);
    };
  }, [request, ws, user]);

  return (
    <section className="min-w-0 border-t pt-4 lg:col-span-2">
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="font-medium">{t(($) => $.knowledgeReview.title)}</h2>
        <Button size="sm" variant="outline" onClick={() => { clear(); setSearching(!searching); }}>
          {searching ? t(($) => $.finance.hide) : t(($) => $.paperSearch.open)}
        </Button>
        {!searching && <Button size="sm" variant="outline" disabled={!!request && !result}
          onClick={() => { setResult(undefined); setRequest((n) => n + 1); }}>
          {request ? t(($) => $.finance.refresh) : t(($) => $.finance.show)}
        </Button>}
        {!!request && <Button size="sm" variant="ghost" onClick={clear}>{t(($) => $.finance.hide)}</Button>}
      </div>
      <p className="my-2 text-caption text-muted-foreground">{t(($) => $.knowledgeReview.note)}</p>
      {searching && <PaperSearch ws={ws} user={user} />}
      <div aria-live="polite">
        {!!request && !result && <p>{t(($) => $.agenda.loading)}</p>}
        {result === "denied" && <p>{t(($) => $.knowledgeReview.denied)}</p>}
        {result === "error" && <p>{t(($) => $.knowledgeReview.error)}</p>}
        {typeof result === "object" && (
          <dl className="grid gap-x-6 text-body sm:grid-cols-2">
            {(["source", "project", ...records, ...files] as const).map((key) => (
              <div key={key} className="flex justify-between gap-4 border-b py-2">
                <dt className="shrink-0">{t(($) => $.knowledgeReview[key])}</dt>
                <dd className="break-all text-right tabular-nums">
                  {({ ...result, ...result.attachments })[key]}
                </dd>
              </div>
            ))}
            {result.doi_pairs !== undefined && pairs.map((key) => (
              <div key={key} className="flex justify-between gap-4 border-b py-2">
                <dt>{t(($) => $.knowledgeReview[key])}</dt>
                <dd className="tabular-nums">{result[key]}</dd>
              </div>
            ))}
          </dl>
        )}
      </div>
    </section>
  );
}
