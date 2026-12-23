"use client";

import { useEffect, useRef, useState } from "react";
import { Button } from "@multica/ui/components/ui/button";
import { useT } from "../../i18n";

const fields = ["title", "doi", "year"] as const;
type Paper = Record<typeof fields[number], string>;
type Result = { items: Paper[]; total: number; source: string; matched: typeof fields[number][] };

function valid(data: Result) {
  return typeof data?.source === "string" && /^SYN-[a-f0-9]{12}$/.test(data.source)
    && Array.isArray(data.matched) && data.matched.length > 0 && data.matched.every((k) => fields.includes(k))
    && Number.isSafeInteger(data.total) && Array.isArray(data.items)
    && data.items.length === Math.min(50, data.total)
    && data.items.every((row) => fields.every((k) => typeof row?.[k] === "string"));
}

export function PaperSearch({ ws, user }: { ws: string; user: string }) {
  const { t } = useT("layout");
  const [result, setResult] = useState<Result | "loading" | "invalid" | "denied" | "error">();
  const request = useRef<AbortController | null>(null);
  const timer = useRef<number | undefined>(undefined);

  function clear() {
    request.current?.abort();
    window.clearTimeout(timer.current);
    setResult(undefined);
  }
  useEffect(() => {
    const hide = () => { if (document.hidden) clear(); };
    window.addEventListener("pagehide", clear);
    document.addEventListener("visibilitychange", hide);
    return () => {
      request.current?.abort();
      window.clearTimeout(timer.current);
      window.removeEventListener("pagehide", clear);
      document.removeEventListener("visibilitychange", hide);
    };
  }, [ws, user]);

  async function search(form: HTMLFormElement) {
    clear();
    const data = new FormData(form);
    const values = fields.map((key) => String(data.get(key) ?? ""));
    if (!values.some((v) => v.trim()) || values.some((v, i) => v.length > (i === 2 ? 4 : 160))) {
      setResult("invalid");
      return;
    }
    const controller = new AbortController();
    request.current = controller;
    timer.current = window.setTimeout(clear, 60000);
    setResult("loading");
    try {
      const response = await fetch("/docs/api/knowledge/search", {
        cache: "no-store", redirect: "error", signal: controller.signal,
        headers: { "X-Workspace-ID": ws, "X-Knowledge-Viewer": user,
          "X-Paper-Query": encodeURIComponent(JSON.stringify(Object.fromEntries(data))) },
      });
      const body = response.ok ? await response.json() : undefined;
      if (!controller.signal.aborted) {
        if (response.status === 403) setResult("denied");
        else if (response.status === 400) setResult("invalid");
        else setResult(valid(body) ? body : "error");
      }
    } catch {
      if (!controller.signal.aborted) setResult("error");
    }
  }

  return (
    <form className="mt-3 space-y-3" autoComplete="off" onChange={clear}
      onSubmit={(event) => { event.preventDefault(); void search(event.currentTarget); }}>
      <div className="flex flex-wrap items-end gap-2">
        {fields.map((key) => (
          <label key={key} className="flex min-w-0 flex-1 flex-col gap-1 text-caption">
            {t(($) => $.paperSearch[key])}
            <input name={key} className="rounded-md border bg-background px-2 py-1 text-body" />
          </label>
        ))}
        <Button type="submit" size="sm">{t(($) => $.paperSearch.submit)}</Button>
      </div>
      <div aria-live="polite">
        {result === "loading" && t(($) => $.agenda.loading)}
        {result === "invalid" && t(($) => $.paperSearch.invalid)}
        {result === "denied" && t(($) => $.knowledgeReview.denied)}
        {result === "error" && t(($) => $.knowledgeReview.error)}
        {typeof result === "object" && (
          <>
            <p className="text-caption">{result.source} · {t(($) => $.paperSearch.matches)} {result.total} · {result.matched.map((key) => t(($) => $.paperSearch[key])).join(" + ")}</p>
            <ol className="max-h-80 overflow-auto">
              {result.items.map((row, index) => (
                <li key={index} className="border-b py-2 break-words">
                  {fields.map((key) => row[key] || "—").join(" · ")}
                </li>
              ))}
            </ol>
          </>
        )}
      </div>
    </form>
  );
}
