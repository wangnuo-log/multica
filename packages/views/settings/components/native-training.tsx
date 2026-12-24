"use client";

import { useEffect, useRef, useState } from "react";
import { useAuthStore } from "@multica/core/auth";
import { useT } from "../../i18n";
import { sessionMarker } from "../../board/components/use-private-review";
import { TrainingFeedbackForm } from "./training-feedback-form";

type RecordData = {
  revision: number;
  plan: {
    stage?: string; role?: string; description?: string; objectives?: string;
    proposal?: string; review?: string; graduation?: string;
    steps?: { kind: "milestone" | "task"; title: string; due: string; status: "todo" | "doing" | "done" }[];
  };
  feedback: { text: string; created_at: string }[];
};

export function NativeTraining({ workspaceId }: { workspaceId: string }) {
  const user = useAuthStore((state) => state.user?.id);
  return user && <Personal key={JSON.stringify([workspaceId, user])} ws={workspaceId} user={user} />;
}

function Personal({ ws, user }: { ws: string; user: string }) {
  const { t } = useT("settings");
  const [record, setRecord] = useState<RecordData>();
  const [generation, reload] = useState(0);
  const [error, setError] = useState(false);
  const [marker] = useState(sessionMarker);
  const path = "/docs/api/member-training/self";
  const headers = { "X-Workspace-ID": ws, "X-Member-Viewer": user };
  function current() {
    if (marker === sessionMarker()) return true;
    setRecord(undefined);
    setError(true);
    return false;
  }
  const accessEpoch = useRef(0);
  function invalidatePendingRequests() {
    accessEpoch.current++;
  }
  function clearAccess() {
    invalidatePendingRequests();
    setRecord(undefined);
    setError(true);
  }
  async function read(signal?: AbortSignal) {
    const epoch = accessEpoch.current;
    const response = await fetch(path, { headers, cache: "no-store", redirect: "error", signal });
    if (!response.ok) {
      if (response.status === 403 || response.status === 401) clearAccess();
      throw new Error();
    }
    const data: RecordData = await response.json();
    if (epoch !== accessEpoch.current || !current() || signal?.aborted || !data.plan || !Array.isArray(data.feedback)) throw new Error();
    setError(false);
    setRecord(data);
    return data;
  }
  useEffect(() => {
    const controller = new AbortController();
    const check = () => { if (!current()) controller.abort(); };
    const timer = window.setInterval(check, 500);
    window.addEventListener("pageshow", check);
    window.addEventListener("focus", check);
    setError(false);
    if (current()) void read(controller.signal).catch(() => {
      if (!controller.signal.aborted) setError(true);
    });
    return () => {
      invalidatePendingRequests();
      controller.abort();
      window.clearInterval(timer);
      window.removeEventListener("pageshow", check);
      window.removeEventListener("focus", check);
    };
  }, [generation, user, ws]);

  async function submit(input: { id: string; text: string }) {
    if (!current()) throw new Error();
    const epoch = accessEpoch.current;
    const res = await fetch(path, {
      headers: { ...headers, "Content-Type": "application/json", "X-Requested-With": "pi-members" },
      method: "PUT", body: JSON.stringify(input), cache: "no-store", redirect: "error",
    });
    if (epoch !== accessEpoch.current) throw new Error();
    if (res.status === 403 || res.status === 401) {
      clearAccess();
    }
    if (!res.ok || (await res.json()).id !== input.id || epoch !== accessEpoch.current || !current()) throw new Error();
    await read().catch((e) => { setError(true); throw e; });
  }
  const plan = record?.plan;
  const fields = [
    [t(($) => $.training.role), plan?.role],
    [t(($) => $.training.description), plan?.description],
    [t(($) => $.training.stage), plan?.stage],
    [t(($) => $.training.objectives), plan?.objectives],
  ];
  const dates = [
    [t(($) => $.training.proposal), plan?.proposal],
    [t(($) => $.training.review), plan?.review],
    [t(($) => $.training.graduation), plan?.graduation],
  ];
  const statuses = {
    todo: t(($) => $.training.todo),
    doing: t(($) => $.training.doing),
    done: t(($) => $.training.done),
  };
  return <section className="grid min-w-0 gap-5 [overflow-wrap:anywhere]">
    {!record && !error && <p role="status">{t(($) => $.training.loading)}</p>}
    {error && <p role="alert">{t(($) => $.training.error)} <button onClick={() => reload(generation + 1)}>{t(($) => $.training.retry)}</button></p>}
    {record && plan && <>
      <h2 className="font-semibold">{t(($) => $.training.plan)}{record.revision > 0 && ` · v${record.revision}`}</h2>
      {!record.revision && <p className="text-muted-foreground">{t(($) => $.training.empty)}</p>}
      <dl className="grid gap-3">
        {fields.map(([label, value]) => value && <div key={label}>
          <dt className="text-sm text-muted-foreground">{label}</dt>
          <dd className="whitespace-pre-wrap">{value}</dd>
        </div>)}
      </dl>
      <dl className="grid gap-2 sm:grid-cols-3">
        {dates.map(([label, value]) => <div key={label} className="rounded-md border border-surface-border p-3">
          <dt className="text-sm text-muted-foreground">{label}</dt>
          <dd>{value ? <time dateTime={value}>{value}</time> : t(($) => $.training.unscheduled)}</dd>
        </div>)}
      </dl>
      {!!plan.steps?.length && <ul className="divide-y divide-surface-border">
        {plan.steps.map((step, i) => <li key={i} className="flex flex-wrap items-center gap-2 py-2">
          <span className="text-sm text-muted-foreground">
            {step.kind === "milestone" ? t(($) => $.training.milestone) : t(($) => $.training.task)}
          </span>
          <span className="min-w-0 flex-1 basis-40">{step.title}</span>
          {step.due ? <time dateTime={step.due}>{step.due}</time> : t(($) => $.training.unscheduled)}
          <span className="rounded-md bg-muted px-2 py-1 text-sm">{statuses[step.status]}</span>
        </li>)}
      </ul>}
      <details className="space-y-3 border-t pt-4">
        <summary className="cursor-pointer font-medium">{t(($) => $.training.label)}</summary>
        <TrainingFeedbackForm submit={submit} copy={{
          label: t(($) => $.training.label), send: t(($) => $.training.send), pending: t(($) => $.training.pending),
          success: t(($) => $.training.success), error: t(($) => $.training.error),
        }} />
      </details>
      <details className="space-y-3">
        <summary className="cursor-pointer font-medium">{t(($) => $.training.history)} · {record.feedback.length}</summary>
        {!record.feedback.length && <p className="text-muted-foreground">{t(($) => $.training.noFeedback)}</p>}
        {record.feedback.map((row, i) => <article key={i} className="whitespace-pre-wrap">
          <time className="block text-muted-foreground">{row.created_at.slice(0, 16).replace("T", " ")}</time>{row.text}
        </article>)}
      </details>
    </>}
  </section>;
}
