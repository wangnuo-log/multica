"use client";

import { useWorkspacePaths } from "@multica/core/paths";
import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Input } from "@multica/ui/components/ui/input";
import { Button } from "@multica/ui/components/ui/button";
import { useT } from "../../i18n";

import { sessionMarker } from "./use-private-review";
import { useMeetingAccess } from "./use-meeting-access";
import { nativeList } from "./native-meetings";
import { MeetingDetail } from "./meeting-detail";
import { MeetingEditor, type Meeting } from "./meeting-editor";

type Props = { ws: string; user: string; day: string; native?: boolean };

export function UpcomingMeetings(props: Props) {
  return props.native ? <LiveMeetings key={JSON.stringify([props.ws, props.user])} {...props} /> : <MeetingList {...props} />;
}

function LiveMeetings(props: Props) {
  const { connected, accessKey } = useMeetingAccess();
  // A login in another tab can replace the cookies before the auth store
  // updates. Reset the entire native subtree, including open dialogs, and
  // never reuse a query from the previous session. Keep cookies out of keys.
  const [session, setSession] = useState(0);
  useEffect(() => {
    let marker = sessionMarker();
    const check = () => {
      const current = sessionMarker();
      if (current === marker) return;
      marker = current;
      setSession((value) => value + 1);
    };
    const timer = window.setInterval(check, 500);
    window.addEventListener("focus", check);
    window.addEventListener("pageshow", check);
    document.addEventListener("visibilitychange", check);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("focus", check);
      window.removeEventListener("pageshow", check);
      document.removeEventListener("visibilitychange", check);
    };
  }, []);
  return <MeetingList key={session} {...props} connected={connected} accessKey={`${accessKey}:${session}`} />;
}

function MeetingList({ ws, user, day, native = false, connected = true, accessKey }: Props & {
  connected?: boolean; accessKey?: string;
}) {
  const { t } = useT("layout");
  const [date, setDate] = useState("");
  const [selected, setSelected] = useState<Pick<Meeting, "id" | "day">>();
  const [editing, setEditing] = useState<{ item: Meeting | null; key?: string; personalOnly?: boolean }>();
  const paths = useWorkspacePaths();
  const meetings = useQuery({
    queryKey: ["calendar-meetings", ws, user, day, date, native, accessKey, connected],
    gcTime: native ? 0 : undefined,
    enabled: connected && !!ws && !!user,
    refetchInterval: 60_000,
    retry: false,
    queryFn: async ({ signal }): Promise<Meeting[]> => {
      if (native) return nativeList(ws, user, date || day, date ? 1 : 7, signal);
      const search = date ? "?" + new URLSearchParams({ day: date }) : "";
      const response = await fetch("/docs/api/calendar/meetings" + search, {
        signal,
        headers: { "X-Workspace-ID": ws, "X-Calendar-Member": user },
        redirect: "error",
        cache: "no-store",
      });
      if (!response.ok) throw new Error("Meeting list unavailable");
      const data = await response.json();
      if (!Array.isArray(data.meetings)) throw new Error("Invalid meeting list");
      return data.meetings;
    },
  });

  // Do not replace a form's original revision with a newer one during refetch.
  // Retire the whole snapshot when its authorization is no longer current.
  const rows = meetings.isSuccess && connected ? meetings.data : undefined;
  // A new personal form has no project snapshot. Keep its DOM through
  // revalidation, but do not allow it to submit or change audience meanwhile.
  const personal = editing?.personalOnly && connected && !meetings.isError;
  const editor = editing && (!native || personal || (editing.key === accessKey && rows &&
    (!editing.item || rows.some((row) => row.id === editing.item?.id && row.edit))))
    ? editing.item : undefined;
  const removed = native && selected && rows && !rows.some((row) => row.id === selected.id);
  useEffect(() => {
    if (removed) setSelected(undefined);
    if (editing && editor === undefined) setEditing(undefined);
  }, [removed, editing, editor]);

  return (
    <section className="mb-6">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-medium">{date ? t(($) => $.agenda.by_date) : t(($) => $.agenda.week)}</h2>
        {meetings.isSuccess && (
          <Button size="sm" variant="outline" onClick={() => setEditing({ item: null, key: accessKey, personalOnly: native })}>{t(($) => $.meeting.create)}</Button>
        )}
      </div>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <Input type="date" aria-label={t(($) => $.agenda.by_date)} className="w-auto"
          value={date} min="0001-01-01" max="9999-12-31"
          onChange={(event) => setDate(event.currentTarget.value)} />
        {date && <Button size="sm" variant="ghost" onClick={() => setDate("")}>
          {t(($) => $.agenda.reset_week)}
        </Button>}
      </div>
      {selected && !removed && <MeetingDetail native={native} ws={ws} user={user} item={selected} onClose={() => setSelected(undefined)} />}
      {editor !== undefined && (
        <MeetingEditor native={native} ws={ws} user={user} day={date || day} item={editor}
          checkingAccess={native && !rows}
          onAudienceChange={() => {
            // Switching back to personal cannot make a shared draft private again.
            if (native && editing?.personalOnly) setEditing({ item: null, key: accessKey });
          }}
          onClose={() => setEditing(undefined)} />
      )}
      {meetings.isError ? (
        <div role="alert" className="flex flex-wrap items-center gap-2 text-body">
          {t(($) => $.agenda.meetings_error)}
          <Button variant="outline" onClick={() => meetings.refetch()}>{t(($) => $.agenda.retry)}</Button>
        </div>
      ) : meetings.isPending ? t(($) => $.agenda.loading) :
        !meetings.data.length ? t(($) => $.agenda.no_meetings) :
        meetings.data.map((item) => {
          const query = new URLSearchParams({ day: item.day, view: "meetings", meeting: item.id });
          return (
            <div key={item.id} className="flex items-center gap-2">
              <a href={`${paths.calendar()}?${query}`}
                className="block min-w-0 flex-1 rounded-md px-3 py-2 text-body hover:bg-muted focus-visible:ring-2">
                <span className="block text-caption tabular-nums text-muted-foreground">
                  {item.day} · {item.start}{item.end && ` – ${item.end}`}
                </span>
                <span className="break-words">{item.title}</span>
              </a>
              <Button size="sm" variant="outline" onClick={() => setSelected(native ? { id: item.id, day: item.day } : item)}>{t(($) => $.notes.details)}</Button>
              {item.edit && (
                <Button size="sm" variant="ghost" onClick={() => setEditing({ item, key: accessKey })}>{t(($) => $.meeting.edit)}</Button>
              )}
            </div>
          );
        })}
    </section>
  );
}
