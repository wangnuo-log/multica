"use client";

import { useEffect, useState } from "react";
import { useAuthStore } from "@multica/core/auth";
import { useT } from "../../i18n";
import { sessionMarker } from "../../board/components/use-private-review";
import { TrainingFeedbackForm } from "./training-feedback-form";

type RecordData = {
  revision: number;
  plan: {
    stage?: string; role?: string; description?: string; objectives?: string;
    proposal?: string; review?: string; graduation?: string;
    steps?: { title: string; due: string; status: string }[];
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
  async function read(signal?: AbortSignal) {
    const response = await fetch(path, { headers, cache: "no-store", redirect: "error", signal });
    if (!response.ok) {
      if (response.status === 403 || response.status === 401) setRecord(undefined);
      throw new Error();
    }
    const data: RecordData = await response.json();
    if (!current() || signal?.aborted || !data.plan || !Array.isArray(data.feedback)) throw new Error();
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
      controller.abort();
      window.clearInterval(timer);
      window.removeEventListener("pageshow", check);
      window.removeEventListener("focus", check);
    };
  }, [generation, user, ws]);

  async function submit(input: { id: string; text: string }) {
    if (!current()) throw new Error();
    const res = await fetch(path, {
      headers: { ...headers, "Content-Type": "application/json", "X-Requested-With": "pi-members" },
      method: "PUT", body: JSON.stringify(input), cache: "no-store", redirect: "error",
    });
    if (res.status === 403 || res.status === 401) {
      setRecord(undefined);
      setError(true);
    }
    if (!res.ok || (await res.json()).id !== input.id || !current()) throw new Error();
    await read().catch((e) => { setError(true); throw e; });
  }
  const plan = record?.plan;
  return <section className="grid gap-5 break-words">
    <details>
      <summary className="cursor-pointer underline">{t(($) => $.training.legacy)}</summary>
      <iframe loading="lazy" title={t(($) => $.training.legacy)} className="h-[65dvh] w-full border-0"
        src={"/docs/members/training?embedded=1&workspace_id=" + encodeURIComponent(ws)} />
    </details>
    {error && <p role="alert">{t(($) => $.training.error)} <button onClick={() => reload(generation + 1)}>{t(($) => $.training.retry)}</button></p>}
    {record && plan && <>
      <h2 className="font-semibold">{t(($) => $.training.plan)} · {record.revision}</h2>
      {!record.revision && <p>{t(($) => $.training.empty)}</p>}
      <p className="whitespace-pre-wrap">{[plan.role, plan.description, plan.stage, plan.objectives].filter(Boolean).join("\n")}</p>
      <ul>{plan.steps?.map((step, i) => <li key={i}>{step.title} · {step.due} · {step.status}</li>)}</ul>
      <TrainingFeedbackForm submit={submit} copy={{
        label: t(($) => $.training.label), send: t(($) => $.training.send), pending: t(($) => $.training.pending),
        success: t(($) => $.training.success), error: t(($) => $.training.error),
      }} />
      <h2 className="font-semibold">{t(($) => $.training.history)} · {record.feedback.length}</h2>
      {record.feedback.map((row, i) => <article key={i} className="whitespace-pre-wrap">
        <time className="block text-muted-foreground">{row.created_at.slice(0, 16).replace("T", " ")}</time>{row.text}
      </article>)}
    </>}
  </section>;
}
