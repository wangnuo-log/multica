"use client";

import { useState } from "react";
import { usePrivateReview } from "./use-private-review";
import { Button } from "@multica/ui/components/ui/button";
import { useT } from "../../i18n";

type Personal = { profile_present: boolean; plan_revision: number | null; feedback_count: number };
type Team = { members: number; tagged_members: number };
type Result = Personal | Team | "error";

function count(n: unknown): n is number {
  return typeof n === "number" && Number.isSafeInteger(n) && n >= 0;
}

function parse(data: Record<string, unknown>, project: string): Result {
  if (project) {
    const { members, tagged_members } = data;
    return count(members) && members > 0 && count(tagged_members) && tagged_members <= members
      ? { members, tagged_members } : "error";
  }
  const { profile_present, plan_revision, feedback_count } = data;
  return typeof profile_present === "boolean" && (plan_revision === null || count(plan_revision))
    && count(feedback_count) ? { profile_present, plan_revision, feedback_count } : "error";
}

type Props = { ws: string; user: string; projects: { id: string; title: string }[] };

export function MemberReview({ ws, user, projects }: Props) {
  const { t } = useT("layout");
  const [selection, select] = useState("");
  const project = projects.some((p) => p.id === selection) ? selection : "";
  return (
    <section className="min-w-0 border-t pt-4 lg:col-span-2">
      <h2 className="mb-3 font-medium">{t(($) => $.memberReview.title)}</h2>
      <select className="mb-3 max-w-full rounded border bg-background p-2"
        aria-label={t(($) => $.memberReview.scope)} value={project}
        onChange={(e) => select(e.target.value)}>
        <option value="">{t(($) => $.memberReview.mine)}</option>
        {projects.map((p) => <option key={p.id} value={p.id}>{p.title}</option>)}
      </select>
      <Summary key={JSON.stringify([ws, user, project])} ws={ws} user={user} project={project} />
    </section>
  );
}

function Summary({ ws, user, project }: Omit<Props, "projects"> & { project: string }) {
  const { t } = useT("layout");
  const query = project ? "?project_id=" + encodeURIComponent(project) : "";
  const { request, result, clear, refresh } = usePrivateReview<Personal | Team>(
    ws, user, "/docs/api/member-review" + query, project, parse,
  );

  return (
    <div aria-live="polite">
      <Button size="sm" variant="outline" disabled={!!request && !result}
        onClick={refresh}>
        {request ? t(($) => $.finance.refresh) : t(($) => $.finance.show)}
      </Button>
      {!!request && <Button size="sm" variant="ghost" onClick={clear}>{t(($) => $.finance.hide)}</Button>}
      {!!request && !result && <p>{t(($) => $.agenda.loading)}</p>}
      {result === "error" && <p>{t(($) => $.memberReview.error)}</p>}
      {result === "denied" && <p>{t(($) => $.memberReview.denied)}</p>}
      {typeof result === "object" && (
        <dl className="mt-3 grid grid-cols-[1fr_auto] gap-2 text-body tabular-nums">
          {"members" in result ? <>
            <dt>{t(($) => $.memberReview.members)}</dt><dd>{result.members}</dd>
            <dt>{t(($) => $.memberReview.tagged)}</dt><dd>{result.tagged_members}</dd>
          </> : <>
            <dt>{t(($) => $.memberReview.profile)}</dt>
            <dd>{result.profile_present ? t(($) => $.memberReview.present) : t(($) => $.memberReview.absent)}</dd>
            <dt>{t(($) => $.memberReview.plan)}</dt><dd>{result.plan_revision ?? "—"}</dd>
            <dt>{t(($) => $.memberReview.feedback)}</dt><dd>{result.feedback_count}</dd>
          </>}
        </dl>
      )}
    </div>
  );
}
