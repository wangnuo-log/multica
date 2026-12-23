"use client";

import { AppLink } from "../../navigation";
import { paths, usesPiWorkspacePages, useWorkspaceSlug } from "@multica/core/paths";
import { useT } from "../../i18n";

export function ResearchNav({ active }: { active: string }) {
  const slug = useWorkspaceSlug();
  const { t } = useT("layout");
  if (!slug || !usesPiWorkspacePages(slug)) return null;
  const p = paths.workspace(slug);
  const links: [string, string][] = [
    [p.calendar(), t(($) => $.nav.calendar)],
    [p.calendar() + "/overview", t(($) => $.research.overview)],
    [p.board(), t(($) => $.nav.board)],
    [p.knowledgeGraph(), t(($) => $.nav.knowledge_graph)],
    [p.achievements(), t(($) => $.nav.achievements)],
    [p.settings() + "?tab=training", t(($) => $.research.training)],
  ];
  return <nav aria-label={t(($) => $.research.label)} className="flex shrink-0 gap-1 overflow-x-auto border-b px-4 py-2">
    {links.map(([href, label]) => <AppLink key={href} href={href}
      aria-current={href.endsWith("/" + active) ? "page" : undefined}
      className="whitespace-nowrap rounded-md px-3 py-1.5 text-body hover:bg-muted aria-[current=page]:bg-muted aria-[current=page]:font-semibold">{label}</AppLink>)}
  </nav>;
}

/**
 * The invoice board is a self-contained dashboard the platform serves on its
 * own `/docs` passthrough. This page is only a same-origin frame around it, so
 * the dashboard keeps its own refresh behaviour and the app shell — rail and
 * workspace switcher — stays mounted around it.
 */
function DashboardFrame({ src, title }: { src: string; title: string }) {
  const slug = useWorkspaceSlug();
  const { t } = useT("layout");
  if (slug && !usesPiWorkspacePages(slug)) return <p className="p-4">{t(($) => $.research.scope)}</p>;
  const active = src.startsWith("/docs/calendar") ? "calendar" : src.startsWith("/docs/results") ? "achievements"
    : src.startsWith("/docs/graph") ? "knowledge-graph" : "board";
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <ResearchNav active={active} />
      <iframe key={src}
        src={src}
        title={title}
        className="min-h-0 w-full flex-1 border-0"
      />
    </div>
  );
}

export function InvoiceBoardPage() {
  const { t } = useT("layout");
  return <DashboardFrame src="/docs" title={t(($) => $.nav.board)} />;
}

export function PersonalCalendarPage({ query }: { query?: string }) {
  const { t } = useT("layout");
  return <DashboardFrame src={query ? "/docs/calendar?" + query : "/docs/calendar"} title={t(($) => $.nav.calendar)} />;
}

function WorkspaceDashboardFrame({ src, title }: { src: string; title: string }) {
  const slug = useWorkspaceSlug();
  const url = slug ? src + "?workspace=" + encodeURIComponent(slug) : src;
  return <DashboardFrame src={url} title={title} />;
}

export function AchievementsPage() {
  const { t } = useT("layout");
  return <WorkspaceDashboardFrame src="/docs/results" title={t(($) => $.nav.achievements)} />;
}

export function KnowledgeGraphPage() {
  const { t } = useT("layout");
  return <WorkspaceDashboardFrame src="/docs/graph" title={t(($) => $.nav.knowledge_graph)} />;
}
