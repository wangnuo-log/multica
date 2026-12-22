"use client";

import { useQuery } from "@tanstack/react-query";
import { Button } from "@multica/ui/components/ui/button";
import { useT } from "../../i18n";

type Meeting = { id: string; title: string; day: string; start: string; end: string };

export function UpcomingMeetings({ ws, user, day }: { ws: string; user: string; day: string }) {
  const { t } = useT("layout");
  const meetings = useQuery({
    queryKey: ["calendar-meetings", ws, user, day],
    enabled: !!ws && !!user,
    refetchInterval: 60_000,
    retry: false,
    queryFn: async ({ signal }): Promise<Meeting[]> => {
      const response = await fetch("/docs/api/calendar/meetings", {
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

  return (
    <section className="mb-6">
      <h2 className="mb-3 font-medium">{t(($) => $.agenda.week)}</h2>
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
            <a key={item.id} href={`/docs/calendar?${query}`} target="_blank" rel="noopener noreferrer"
              className="block rounded-md px-3 py-2 text-body hover:bg-muted focus-visible:ring-2">
              <span className="block text-caption tabular-nums text-muted-foreground">
                {item.day} · {item.start}{item.end && ` – ${item.end}`}
              </span>
              <span className="break-words">{item.title}</span>
            </a>
          );
        })}
    </section>
  );
}
