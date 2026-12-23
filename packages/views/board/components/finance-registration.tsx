"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { Button } from "@multica/ui/components/ui/button";
import { Input } from "@multica/ui/components/ui/input";
import { useT } from "../../i18n";
import { sessionMarker } from "./use-private-review";

type Scope = { ws: string; user: string };
const path = "/docs/api/finance/manual";

export function FinanceRegistration({ ws, user }: Scope) {
  return <Registration key={JSON.stringify([ws, user])} ws={ws} user={user} />;
}

function Registration({ ws, user }: Scope) {
  const { t } = useT("layout");
  const current = useRef<AbortController | null>(null);
  const [target, setTarget] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<"denied" | "uncertain" | "error">();
  const [receipt, setReceipt] = useState<{ serial: number; duplicate: boolean }>();
  const [marker, setMarker] = useState<string>();
  const headers = { "X-Workspace-ID": ws, "X-Finance-Viewer": user };

  function close() {
    current.current?.abort();
    current.current = null;
    setBusy(false);
    setTarget("");
    setNotice(undefined);
    setReceipt(undefined);
    setMarker(undefined);
  }

  useEffect(() => {
    if (!marker) return;
    const verify = () => { if (marker !== sessionMarker()) close(); };
    const visibility = () => { if (document.hidden) close(); };
    const timer = window.setInterval(verify, 500);
    window.addEventListener("focus", verify);
    window.addEventListener("pagehide", close);
    document.addEventListener("visibilitychange", visibility);
    return () => {
      current.current?.abort();
      window.clearInterval(timer);
      window.removeEventListener("focus", verify);
      window.removeEventListener("pagehide", close);
      document.removeEventListener("visibilitychange", visibility);
    };
  }, [marker]);

  async function request(event?: FormEvent<HTMLFormElement>) {
    event?.preventDefault();
    if (current.current) return;
    const identity = sessionMarker();
    if (!identity || (event && marker !== identity)) {
      close();
      setNotice("denied");
      return;
    }
    setMarker(identity);
    setBusy(true);
    setReceipt(undefined);
    setNotice(undefined);
    const controller = new AbortController();
    current.current = controller;
    try {
      const response = await fetch(path, {
        cache: "no-store", redirect: "error", signal: controller.signal,
        method: event ? "POST" : "GET",
        headers: event ? {
          ...headers, "X-Finance-Project": target, "Content-Type": "application/json",
          "X-Requested-With": "pi-finance", "X-CSRF-Token": identity.slice(identity.indexOf("=") + 1),
        } : headers,
        body: event ? JSON.stringify(Object.fromEntries(new FormData(event.currentTarget))) : undefined,
      });
      const data = response.ok ? await response.json() : undefined;
      if (controller.signal.aborted) return;
      if (sessionMarker() !== identity) return close();
      if (response.status === 403) {
        setTarget("");
        setNotice("denied");
      } else if (!event && typeof data?.project_id === "string" && data.project_id) {
        setTarget(data.project_id);
      } else if (event && Number.isSafeInteger(data?.serial) && data.serial > 0 && typeof data.duplicate === "boolean") {
        setTarget("");
        setReceipt({ serial: data.serial, duplicate: data.duplicate });
      } else {
        setNotice(event ? "uncertain" : "error");
      }
    } catch {
      if (!controller.signal.aborted) setNotice(event ? "uncertain" : "error");
    } finally {
      if (current.current === controller) {
        current.current = null;
        setBusy(false);
      }
    }
  }

  return (
    <section className="min-w-0 space-y-3 border-t pt-4 lg:col-span-2">
      <div className="flex items-center gap-3">
        {!target && <Button variant="outline" size="sm" disabled={busy}
          onClick={() => void request()}>{t(($) => $.finance.register)}</Button>}
        {marker && <Button variant="ghost" size="sm" onClick={close}>{t(($) => $.finance.hide)}</Button>}
      </div>
      {target && (
        <form onSubmit={request} autoComplete="off" className="grid items-end gap-3 sm:grid-cols-2">
          <label>{t(($) => $.finance.content)}<Input name="content" maxLength={200} required /></label>
          <label>{t(($) => $.finance.amount)}<Input name="amount" inputMode="decimal" required
            pattern="[0-9]{1,8}([.][0-9]{1,2})?" /></label>
          <label>{t(($) => $.finance.project)}<Input name="project" maxLength={60} /></label>
          <Button type="submit" disabled={busy}>{t(($) => $.finance.submit)}</Button>
        </form>
      )}
      <div aria-live="polite">
        {busy && t(($) => $.agenda.loading)}
        {notice && t(($) => $.finance[notice])}
        {receipt && <p>{receipt.duplicate ? t(($) => $.finance.duplicate) : t(($) => $.finance.saved)} {receipt.serial}</p>}
      </div>
    </section>
  );
}
