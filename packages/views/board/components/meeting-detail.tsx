"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useWSEvent } from "@multica/core/realtime";
import { useWorkspacePaths } from "@multica/core/paths";
import { Button } from "@multica/ui/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription } from "@multica/ui/components/ui/dialog";
import { Textarea } from "@multica/ui/components/ui/textarea";
import { AppLink } from "../../navigation";
import { useT } from "../../i18n";
import { meetingDay, saveMeeting } from "./native-meetings";
import { useMeetingAccess } from "./use-meeting-access";
import type { Meeting } from "./meeting-editor";

export type Detail = {
  title: string; day: string; start: string; end: string; location: string;
  organizer: string; participants: string[]; project: string; agenda: string;
  preparation: string; minutes: string; url: string; materials_url: string; minutes_url: string;
  tasks: { id: string; title: string }[];
  revision?: number; can_change_tasks?: boolean;
};

type Props = { native?: boolean; ws: string; user: string; item: Pick<Meeting, "id" | "day"> & Partial<Meeting>; onClose: () => void };

export function MeetingDetail(props: Props) {
  return props.native ? <LiveDetail {...props} /> : <DetailDialog {...props} />;
}

function LiveDetail(props: Props) {
  const { connected, accessKey, invalidate } = useMeetingAccess();
  useWSEvent("issue:updated", invalidate);
  useWSEvent("issue:deleted", invalidate);
  return <DetailDialog {...props} connected={connected} accessKey={accessKey} />;
}

function DetailDialog({ native, ws, user, item, onClose, connected = true, accessKey }: Props & {
  connected?: boolean; accessKey?: string;
}) {
  const { t } = useT("layout");
  const paths = useWorkspacePaths();
  const client = useQueryClient();
  const scope = ["calendar-detail", ws, user, item.id, item.day, native, accessKey, connected];
  const headers = { "X-Workspace-ID": ws, "X-Calendar-Member": user };
  const url = "/docs/api/calendar/detail?" + new URLSearchParams({ id: item.id, day: item.day });
  const [draft, setDraft] = useState<{ revision: number; minutes: string }>();
  const detail = useQuery({
    queryKey: scope, enabled: connected, gcTime: 0, retry: false, refetchOnWindowFocus: "always",
    queryFn: async ({ signal }): Promise<Detail> => {
      if (native) {
        const rows = await meetingDay(ws, user, item.day, signal);
        const row = rows.find((entry) => entry.id === item.id);
        if (!row) throw new Error("Meeting unavailable");
        return row;
      }
      const response = await fetch(url, { headers, signal, cache: "no-store", redirect: "error" });
      if (!response.ok) throw new Error("Meeting unavailable");
      return response.json();
    },
  });
  const save = useMutation({
    retry: false,
    mutationFn: async (body: { revision: number; minutes: string; tasks?: string }) => {
      const response = await saveMeeting(native ? `/api/meetings/${item.id}/minutes` : undefined, url, {
        method: native ? "PATCH" : "POST", redirect: "error",
        headers: { ...headers, "Content-Type": "application/json", "X-Requested-With": "pi-calendar" },
        body: JSON.stringify(body),
      });
      if (!response || typeof response !== "object" || !("revision" in response) || response.revision !== body.revision + 1) {
        throw new Error("Meeting update failed");
      }
    },
    onSuccess: async () => {
      void client.invalidateQueries({ queryKey: ["calendar-meetings", ws, user] });
      await detail.refetch();
      setDraft(undefined);
    },
  });
  const data = !connected || detail.isError ? undefined : detail.data;
  const summary = native ? data : item;
  const taskText = data?.tasks.map((task) => task.id).join("\n") ?? "";
  const legacy = new URLSearchParams({ day: item.day, view: "meetings", meeting: item.id });
  return (
    <Dialog open onOpenChange={(open) => { if (!open && !save.isPending) onClose(); }}>
      <DialogContent className="sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>{data?.title ?? summary?.title ?? t(($) => $.agenda.meetings)}</DialogTitle>
          <DialogDescription>{summary && <>{summary.day} · {summary.start}{summary.end && ` – ${summary.end}`} (UTC+8)</>}</DialogDescription>
        </DialogHeader>
        {summary && <a className="text-body underline" href={`${paths.calendar()}?${legacy}`}>
          {t(($) => $.agenda.meetings)}
        </a>}
        {detail.isPending && t(($) => $.agenda.loading)}
        {detail.isError && <Button variant="outline" onClick={() => detail.refetch()}>{t(($) => $.agenda.retry)}</Button>}
        {data && (
          <div className="grid min-w-0 gap-3 text-body">
            {[
              [t(($) => $.notes.host), data.organizer],
              [t(($) => $.meeting.people), data.participants.join(", ")],
              [t(($) => $.meeting.project), data.project],
              [t(($) => $.meeting.location), data.location],
              [t(($) => $.notes.agenda), data.agenda],
              [t(($) => $.notes.preparation), data.preparation],
            ].map(([label, value]) => value && (
              <div key={label}><h3 className="font-medium">{label}</h3>
                <p className="whitespace-pre-wrap break-words">{value}</p>
              </div>
            ))}
            {[
              [t(($) => $.notes.join), data.url],
              [t(($) => $.notes.materials), data.materials_url],
              [t(($) => $.notes.document), data.minutes_url],
            ].map(([label, href]) => href && /^https?:\/\//i.test(href) && (
              <a key={label} href={href} target="_blank" rel="noopener noreferrer" className="underline">{label}</a>
            ))}
            <h3 className="font-medium">{t(($) => $.notes.tasks)}</h3>
            {data.tasks.map((task) => (
              <AppLink key={task.id} href={paths.issueDetail(task.id)} className="break-words underline">{task.title}</AppLink>
            ))}
            {!data.tasks.length && <p>{t(($) => $.notes.none)}</p>}
            {draft && data.revision ? (
              <form className="grid gap-3" onSubmit={(event) => {
                event.preventDefault();
                if (save.isPending) return;
                // Link edits live only in the authorized form. A permission
                // refresh unmounts that field but keeps the minutes draft.
                const tasks = new FormData(event.currentTarget).get("tasks");
                save.mutate(data.can_change_tasks && typeof tasks === "string" && tasks !== taskText
                  ? { ...draft, tasks } : draft);
              }}>
                <label>{t(($) => $.notes.minutes)}
                  <Textarea maxLength={2400} value={draft.minutes} disabled={save.isPending}
                    onChange={(event) => setDraft({ ...draft, minutes: event.target.value })} />
                </label>
                {data.can_change_tasks ? (
                  <label>{t(($) => $.notes.links)}
                    <Textarea key={accessKey} name="tasks" maxLength={3000} defaultValue={taskText} disabled={save.isPending} />
                  </label>
                ) : <p>{t(($) => $.notes.locked)}</p>}
                {save.isError && <p role="alert">{t(($) => $.meeting.error)}</p>}
                <div className="flex justify-end gap-2">
                  <Button type="button" variant="outline" disabled={save.isPending}
                    onClick={() => { setDraft(undefined); save.reset(); void detail.refetch(); }}>{t(($) => $.meeting.cancel)}</Button>
                  <Button type="submit" disabled={save.isPending}>{t(($) => $.meeting.save)}</Button>
                </div>
              </form>
            ) : (
              <>
                <h3 className="font-medium">{t(($) => $.notes.minutes)}</h3>
                <p className="whitespace-pre-wrap break-words">{data.minutes || "—"}</p>
                {data.revision && <Button variant="outline" onClick={() => setDraft({
                  revision: data.revision!, minutes: data.minutes,
                })}>{t(($) => $.notes.edit)}</Button>}
              </>
            )}
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
