"use client";

import { useId, useReducer, useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useAuthStore } from "@multica/core/auth";
import { useWorkspaceId } from "@multica/core/hooks";
import { personalAgendaOptions } from "@multica/core/issues/queries";
import { workbenchProjectOptions } from "@multica/core/projects/queries";
import { useWorkspacePaths } from "@multica/core/paths";
import { Button } from "@multica/ui/components/ui/button";
import { AppLink } from "../../navigation";
import { useT } from "../../i18n";
import { FinanceRegistration } from "./finance-registration";
import { KnowledgeRegistration } from "./knowledge-registration";
import { ArchiveReview } from "./archive-review";
import { MemberReview } from "./member-review";
import { KnowledgeReview } from "./knowledge-review";
import { useWSEvent, useWSReconnect, useWSStatus } from "@multica/core/realtime";
import { FinanceOverview } from "./finance-overview";
import { useWorkspaceSlug, usesPiWorkspacePages } from "@multica/core/paths";
import { UpcomingMeetings } from "./upcoming-meetings";
import { PageHeader } from "../../layout/page-header";

const beijingDay = new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Shanghai" });
const row = "flex items-center gap-3 rounded-md px-3 py-2 text-body hover:bg-muted focus-visible:ring-2";

function useBeijingDay() {
  const [day, setDay] = useState(() => beijingDay.format(Date.now()));
  useEffect(() => {
    let timer: number;
    function sync() {
      window.clearTimeout(timer);
      const now = Date.now();
      const current = beijingDay.format(now);
      setDay(current);
      const midnight = Date.parse(current + "T00:00:00+08:00");
      timer = window.setTimeout(sync, midnight + 86_400_000 - now);
    }
    sync();
    document.addEventListener("visibilitychange", sync);
    window.addEventListener("pageshow", sync);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", sync);
      window.removeEventListener("pageshow", sync);
    };
  }, []);
  return day;
}

// A removed member cannot receive the normal private project payload.
// Discard private views on any access signal, including metadata-free events.
function PrivateReviews({ registerExpense, registerAchievement, revision, ws, user, finance, knowledge, archiveReview, memberProjects }: {
  registerExpense: boolean; registerAchievement: boolean;
  revision: number; archiveReview: boolean;
  memberProjects?: { id: string; title: string }[];
  ws: string; user: string; finance: boolean; knowledge: boolean;
}) {
  return (
    <>
      {registerExpense && <FinanceRegistration key={`expense-${revision}`} ws={ws} user={user} />}
      {registerAchievement && <KnowledgeRegistration key={`achievement-${revision}`} ws={ws} user={user} />}
      {archiveReview && <ArchiveReview key={`archive-${revision}`} ws={ws} user={user} />}
      {memberProjects && <MemberReview key={revision} ws={ws} user={user} projects={memberProjects} />}
      {knowledge && <KnowledgeReview key={`knowledge-${revision}`} ws={ws} user={user} />}
      {finance && <FinanceOverview key={`finance-${revision}`} ws={ws} user={user} />}
    </>
  );
}

export function WorkbenchPage({ registerExpense = false, registerAchievement = false, archiveReview = false, memberReview = false, nativeMeetings = false, knowledge = false, finance = false }: { registerExpense?: boolean; registerAchievement?: boolean; archiveReview?: boolean; memberReview?: boolean; nativeMeetings?: boolean; knowledge?: boolean; finance?: boolean } = {}) {
  const { t } = useT("layout");
  const ws = useWorkspaceId();
  const user = useAuthStore((state) => state.user?.id);
  const paths = useWorkspacePaths();
  const { revision, status } = useAccessRevision();
  // A late response belongs only to the permission check that started it.
  // Keep the meeting subtree mounted so its authorized drafts survive.
  const accessKey = `${useId()}:${revision}:${status}`;
  const enabled = !!ws && !!user && status === "connected";
  const agenda = useQuery({ ...personalAgendaOptions(ws, user ?? "", accessKey), enabled });
  const projects = useQuery({ ...workbenchProjectOptions(ws, user ?? "", accessKey), enabled });
  const today = useBeijingDay();
  const active = projects.data?.filter((p) => p.workspace_id === ws && !p.archived_at);
  const groups = [
    [t(($) => $.agenda.late), (date: string) => !!date && date < today],
    [t(($) => $.agenda.today), (date: string) => date === today],
    [t(($) => $.agenda.upcoming), (date: string) => date > today],
    [t(($) => $.agenda.undated), (date: string) => !date],
  ] as const;

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <PageHeader>
        <h1 className="flex-1 font-medium">{t(($) => $.nav.calendar)}</h1>
        <a className="text-body hover:underline" href={paths.calendar()}>
          {t(($) => $.agenda.meetings)}
        </a>
      </PageHeader>
      <div className="min-h-0 flex-1 overflow-auto">
        <div className="mx-auto grid max-w-6xl gap-8 p-5 lg:grid-cols-[3fr_2fr]">
          <section className="min-w-0">
            <h2 className="mb-4 font-medium">{t(($) => $.nav.my_issues)} · {today} (UTC+8)</h2>
            {agenda.isError ? (
              <Button variant="outline" onClick={() => agenda.refetch()}>{t(($) => $.agenda.retry)}</Button>
            ) : agenda.isPending ? t(($) => $.agenda.loading) : !agenda.data.length ? t(($) => $.agenda.empty) :
              groups.map(([label, matches]) => {
                const tasks = agenda.data.filter((issue) => matches(issue.due_date ?? ""));
                return tasks.length > 0 && (
                  <div className="mb-5" key={label}>
                    <h3 className="px-3 py-1 text-caption text-muted-foreground">{label} · {tasks.length}</h3>
                    {tasks.map((issue) => (
                      <AppLink className={row} key={issue.id} href={paths.issueDetail(issue.id)}>
                        <span className="text-caption text-muted-foreground">{issue.identifier}</span>
                        <span className="min-w-0 flex-1 break-words">{issue.title}</span>
                        {issue.due_date && <time className="text-caption tabular-nums">{issue.due_date}</time>}
                      </AppLink>
                    ))}
                  </div>
                );
              })}
          </section>
          <section className="min-w-0">
            <UpcomingMeetings native={nativeMeetings} key={JSON.stringify([ws, user])} ws={ws} user={user ?? ""} day={today} />
            <h2 className="mb-4 font-medium">{t(($) => $.agenda.progress)}</h2>
            {projects.isError ? (
              <Button variant="outline" onClick={() => projects.refetch()}>{t(($) => $.agenda.retry)}</Button>
            ) : projects.isPending ? t(($) => $.agenda.loading) : !active?.length ? t(($) => $.agenda.projects_empty) :
              active.map((project) => (
                <AppLink className={row} key={project.id} href={paths.projectDetail(project.id)}>
                  <span className="min-w-0 flex-1 break-words">
                    {project.title}
                    <span className="block text-caption text-muted-foreground">
                      {[project.start_date, project.due_date].filter(Boolean).join(" – ")}
                    </span>
                  </span>
                  <span className="tabular-nums">{project.done_count}/{project.issue_count}</span>
                </AppLink>
              ))}
          </section>
          {(registerExpense || registerAchievement || archiveReview || memberReview || knowledge || finance) && enabled && ws && user && (
            <PrivateReviews registerExpense={registerExpense} registerAchievement={registerAchievement} revision={revision} key={JSON.stringify([ws, user])} ws={ws} user={user}
              archiveReview={archiveReview}
              memberProjects={memberReview ? active ?? [] : undefined}
              finance={finance} knowledge={knowledge} />
          )}
        </div>
      </div>
    </div>
  );
}

function useAccessRevision() {
  const [revision, invalidate] = useReducer((value: number) => value + 1, 0);
  const status = useWSStatus();
  useWSEvent("project:members_changed", invalidate);
  useWSEvent("member:updated", invalidate);
  useWSEvent("member:removed", invalidate);
  useWSReconnect(invalidate);
  useWSEvent("project:updated", invalidate);
  useWSEvent("project:deleted", invalidate);
  return { revision, status };
}

export function BoardFinance({ registration, overview }: { registration: boolean; overview: boolean }) {
  const slug = useWorkspaceSlug();
  const ws = useWorkspaceId();
  const user = useAuthStore((state) => state.user?.id);
  const { revision, status } = useAccessRevision();
  if (!slug || !usesPiWorkspacePages(slug) || !ws || !user || status !== "connected") return null;
  return (
    <div key={JSON.stringify([ws, user, revision])} className="max-h-[45vh] space-y-2 overflow-auto px-5 pb-2">
      {registration && <FinanceRegistration ws={ws} user={user} />}
      {overview && <FinanceOverview ws={ws} user={user} />}
    </div>
  );
}
