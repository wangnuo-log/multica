"use client";

import { useRef, useState } from "react";
import { Button } from "@multica/ui/components/ui/button";

/** The parent supplies localized copy and the authenticated mutation. */
export function TrainingFeedbackForm({ submit, copy }: {
  submit: (feedback: { id: string; text: string }) => Promise<void>;
  copy: { label: string; send: string; pending: string; success: string; error: string };
}) {
  const [text, setText] = useState("");
  const [pending, setPending] = useState(false);
  const [status, setStatus] = useState("");
  const attempt = useRef<{ id: string; text: string } | null>(null);
  const busy = useRef(false);
  return <form aria-busy={pending} onSubmit={async (event) => {
    event.preventDefault();
    const value = text.trim();
    if (busy.current || !value || value.length > 2000) return;
    busy.current = true;
    setPending(true);
    setStatus("");
    if (attempt.current?.text !== value) attempt.current = { id: crypto.randomUUID(), text: value };
    try {
      await submit(attempt.current);
      attempt.current = null;
      setText("");
      setStatus(copy.success);
    } catch {
      setStatus(copy.error);
    } finally {
      busy.current = false;
      setPending(false);
    }
  }} className="grid gap-3">
    <label className="grid gap-2">{copy.label}
      <textarea value={text} onChange={(event) => { setText(event.target.value); setStatus(""); }}
        disabled={pending} required maxLength={2000} rows={4}
        className="w-full min-w-0 resize-y rounded-md border border-surface-border bg-transparent p-3" />
    </label>
    <Button type="submit" disabled={pending || !text.trim()}>{pending ? copy.pending : copy.send}</Button>
    <p role="status" aria-live="polite">{status}</p>
  </form>;
}
