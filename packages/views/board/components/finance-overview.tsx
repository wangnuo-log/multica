"use client";

import { useEffect, useState } from "react";
import { Button } from "@multica/ui/components/ui/button";
import { useT } from "../../i18n";

const rules = ["by_number", "by_file", "by_manual"] as const;
const stages = ["pending", "issued", "submitted", "reimbursed", "unavailable", "unmapped"] as const;
type Counts = Record<"records" | typeof rules[number], number> & {
  workflow: Record<typeof stages[number], number>;
};

function valid(data: Counts) {
  const count = (value: number) => Number.isSafeInteger(value) && value >= 0;
  return data && count(data.records) && data.workflow &&
    rules.every((k) => count(data[k])) && stages.every((k) => count(data.workflow[k])) &&
    rules.reduce((sum, k) => sum + data[k], 0) <= data.records &&
    stages.reduce((sum, k) => sum + data.workflow[k], 0) === data.records;
}

// Keep confidential counts out of shared and persisted query caches.
export function FinanceOverview({ ws, user }: { ws: string; user: string }) {
  const { t } = useT("layout");
  const [request, setRequest] = useState(0);
  const [result, setResult] = useState<Counts | "denied" | "error" | "mapping" | "changed">();
  useEffect(() => {
    if (!request) return;
    const controller = new AbortController();
    const clear = () => {
      controller.abort();
      setResult(undefined);
      setRequest(0);
    };
    const visibility = () => { if (document.hidden) clear(); };
    window.addEventListener("pagehide", clear);
    document.addEventListener("visibilitychange", visibility);
    const timeout = window.setTimeout(clear, 60000);
    async function load() {
      try {
        const response = await fetch("/docs/api/finance/overview", {
          cache: "no-store", redirect: "error", signal: controller.signal,
          headers: { "X-Workspace-ID": ws, "X-Finance-Viewer": user },
        });
        const data = response.ok ? await response.json() : undefined;
        if (!controller.signal.aborted) {
          if (response.status === 403) setResult("denied");
          else if (response.status === 422) setResult("mapping");
          else if (response.status === 409) setResult("changed");
          else setResult(valid(data) ? data : "error");
        }
      } catch {
        if (!controller.signal.aborted) setResult("error");
      }
    }
    void load();
    return () => {
      controller.abort();
      window.clearTimeout(timeout);
      window.removeEventListener("pagehide", clear);
      document.removeEventListener("visibilitychange", visibility);
    };
  }, [request, ws, user]);

  return (
    <section className="min-w-0 border-t pt-4 lg:col-span-2">
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="font-medium">{t(($) => $.finance.title)}</h2>
        <Button size="sm" variant="outline" disabled={!!request && !result}
          onClick={() => { setResult(undefined); setRequest((n) => n + 1); }}>
          {request ? t(($) => $.finance.refresh) : t(($) => $.finance.show)}
        </Button>
        {!!request && <Button size="sm" variant="ghost"
          onClick={() => { setResult(undefined); setRequest(0); }}>{t(($) => $.finance.hide)}</Button>}
      </div>
      <div aria-live="polite">
        {!!request && !result && <p>{t(($) => $.agenda.loading)}</p>}
        {result === "denied" && <p>{t(($) => $.finance.denied)}</p>}
        {result === "mapping" && <p>{t(($) => $.finance.mapping)}</p>}
        {result === "changed" && <p>{t(($) => $.finance.changed)}</p>}
        {result === "error" && <p>{t(($) => $.finance.error)}</p>}
        {typeof result === "object" && (
          <div className="mt-4 grid gap-5 text-body sm:grid-cols-2">
            <div>
              <h3 className="font-medium">{t(($) => $.finance.total)} · {result.records}</h3>
              <p className="my-2 text-caption text-muted-foreground">{t(($) => $.finance.basis)}</p>
              <dl>{rules.map((k) => (
                <div key={k} className="flex justify-between gap-4 border-b py-2">
                  <dt>{t(($) => $.finance[k])}</dt><dd className="tabular-nums">{result[k]}</dd>
                </div>
              ))}</dl>
            </div>
            <div>
              <h3 className="font-medium">{t(($) => $.finance.stages)}</h3>
              {result.workflow.unmapped > 0 && (
                <p className="my-2 text-caption">{t(($) => $.finance.unknown)}</p>
              )}
              <dl>{stages.map((k) => (
                <div key={k} className="flex justify-between gap-4 border-b py-2">
                  <dt>{t(($) => $.finance[k])}</dt><dd className="tabular-nums">{result.workflow[k]}</dd>
                </div>
              ))}</dl>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
