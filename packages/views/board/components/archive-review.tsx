"use client";

import { Fragment, useReducer, useState } from "react";
import { useWSEvent } from "@multica/core/realtime";
import { Button } from "@multica/ui/components/ui/button";
import { useT } from "../../i18n";
import { usePrivateReview } from "./use-private-review";

const fields = ["expected", "indexed", "missing", "unexpected", "name_mismatch"] as const;
type Counts = Record<typeof fields[number], number>;

function parse(data: Record<string, unknown>): Counts | "error" {
  if (Object.keys(data).length !== fields.length ||
      !fields.every((key) => typeof data[key] === "number" && Number.isSafeInteger(data[key]) && data[key] >= 0)) {
    return "error";
  }
  const counts = data as Counts;
  const common = counts.expected - counts.missing;
  return common === counts.indexed - counts.unexpected && common >= counts.name_mismatch ? counts : "error";
}

type Props = { ws: string; user: string };

export function ArchiveReview({ ws, user }: Props) {
  const { t } = useT("layout");
  const [scope, select] = useState("task");
  const [revision, invalidate] = useReducer((n: number) => n + 1, 0);
  useWSEvent("issue:updated", invalidate);
  useWSEvent("issue:deleted", invalidate);
  useWSEvent("project:updated", invalidate);
  useWSEvent("project:deleted", invalidate);
  useWSEvent("chat:session_updated", invalidate);
  useWSEvent("chat:session_deleted", invalidate);
  useWSEvent("agent:archived", invalidate);
  return (
    <section className="min-w-0 border-t pt-4 lg:col-span-2">
      <h2 className="mb-3 font-medium">{t(($) => $.archiveReview.title)}</h2>
      <select className="mb-3 max-w-full rounded border bg-background p-2"
        aria-label={t(($) => $.archiveReview.scope)} value={scope}
        onChange={(e) => select(e.target.value)}>
        <option value="task">{t(($) => $.archiveReview.task)}</option>
        <option value="chat">{t(($) => $.archiveReview.chat)}</option>
      </select>
      <Summary key={JSON.stringify([ws, user, scope, revision])} ws={ws} user={user} scope={scope} />
    </section>
  );
}

function Summary({ ws, user, scope }: Props & { scope: string }) {
  const { t } = useT("layout");
  const { result, request, refresh, clear } = usePrivateReview<Counts>(
    ws, user, "/docs/api/archive-review?scope=" + scope, scope, parse,
  );
  return (
    <div aria-live="polite">
      <Button size="sm" variant="outline" onClick={refresh} disabled={!!request && !result}>
        {request ? t(($) => $.finance.refresh) : t(($) => $.finance.show)}
      </Button>
      {!!request && <Button size="sm" variant="ghost" onClick={clear}>{t(($) => $.finance.hide)}</Button>}
      {!!request && !result && <p>{t(($) => $.agenda.loading)}</p>}
      {result === "error" && <p>{t(($) => $.memberReview.error)}</p>}
      {result === "denied" && <p>{t(($) => $.archiveReview.denied)}</p>}
      {typeof result === "object" && (
        <dl className="mt-3 grid grid-cols-[1fr_auto] gap-2 text-body tabular-nums">
          {fields.map((key) => <Fragment key={key}>
            <dt>{t(($) => $.archiveReview[key])}</dt><dd>{result[key]}</dd>
          </Fragment>)}
        </dl>
      )}
    </div>
  );
}
