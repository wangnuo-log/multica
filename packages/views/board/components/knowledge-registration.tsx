"use client";

import { useEffect, useRef, useState } from "react";
import { kinds, useKnowledgeRegistration } from "@multica/core/hooks/use-knowledge-registration";
import { Button } from "@multica/ui/components/ui/button";
import { useT } from "../../i18n";

type Props = { ws: string; user: string };
const choices = Object.keys(kinds) as (keyof typeof kinds)[];

export function KnowledgeRegistration(props: Props) {
  return <Panel key={JSON.stringify([props.ws, props.user])} {...props} />;
}

function Panel({ ws, user }: Props) {
  const { t } = useT("layout");
  const [open, setOpen] = useState(false);
  const request = useRef<AbortController | null>(null);
  const { data, error, isPending, reset, mutate } = useKnowledgeRegistration(ws, user);

  useEffect(() => {
    if (!open) return;
    const clear = () => {
      request.current?.abort();
      reset();
      setOpen(false);
    };
    const hide = () => { if (document.hidden) clear(); };
    const timer = window.setTimeout(clear, 60000);
    window.addEventListener("pagehide", clear);
    document.addEventListener("visibilitychange", hide);
    return () => {
      request.current?.abort();
      window.clearTimeout(timer);
      window.removeEventListener("pagehide", clear);
      document.removeEventListener("visibilitychange", hide);
    };
  }, [open, reset]);

  return (
    <section className="min-w-0 border-t pt-4 lg:col-span-2">
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="font-medium">{t(($) => $.knowledgeRegistration.title)}</h2>
        <Button size="sm" variant="outline" onClick={() => {
          if (open) reset();
          else {
            request.current = new AbortController();
            mutate({ signal: request.current.signal });
          }
          setOpen(!open);
        }}>{open ? t(($) => $.finance.hide) : t(($) => $.knowledgeRegistration.open)}</Button>
      </div>
      {open && <div className="my-3 space-y-3" aria-live="polite">
        {isPending && <p>{t(($) => $.agenda.loading)}</p>}
        {error && <p role="alert">{error.message === "403" ? t(($) => $.knowledgeReview.denied)
          : error.message === "409" ? t(($) => $.knowledgeRegistration.duplicate)
            : t(($) => $.knowledgeRegistration.error)}</p>}
        {data && <>
          <p className="break-all text-caption">{t(($) => $.knowledgeReview.project)} · {data.project}</p>
          {data.can_register && <form className="flex flex-wrap items-end gap-3" onSubmit={(event) => {
            event.preventDefault();
            if (!request.current || request.current.signal.aborted || isPending) return;
            const values = new FormData(event.currentTarget);
            mutate({ signal: request.current.signal, fields: {
              title: String(values.get("title")).trim(), kind: String(values.get("kind")), date: String(values.get("date")),
            } });
          }}>
            <label className="grid gap-1">{t(($) => $.knowledgeRegistration.name)}
              <input className="rounded border p-2" name="title" maxLength={300} required />
            </label>
            <label className="grid gap-1">{t(($) => $.knowledgeRegistration.kind)}
              <select className="rounded border p-2" name="kind">
                {choices.map((key) => <option key={key} value={kinds[key]}>{t(($) => $.knowledgeRegistration.kinds[key])}</option>)}
              </select>
            </label>
            <label className="grid gap-1">{t(($) => $.knowledgeRegistration.date)}
              <input className="rounded border p-2" name="date" type="date" required />
            </label>
            <Button type="submit">{t(($) => $.knowledgeRegistration.save)}</Button>
          </form>}
          {data.saved && <p>{t(($) => $.knowledgeRegistration.saved)}</p>}
          {!data.items.length && <p>{t(($) => $.knowledgeRegistration.empty)}</p>}
          <ul>{data.items.map((item) => {
            const kind = choices.find((key) => kinds[key] === item.kind);
            return <li key={item.id} className="flex flex-wrap gap-3 border-b py-2">
              <span className="break-all">{item.title}</span>
              {kind && <span>{t(($) => $.knowledgeRegistration.kinds[kind])}</span>}
              <time>{item.date}</time>
            </li>;
          })}</ul>
        </>}
      </div>}
    </section>
  );
}
