import { PersonalCalendarPage } from "@multica/views/board";
import { redirect } from "next/navigation";

export default async function Calendar({ params, searchParams }: {
  params: Promise<{ workspaceSlug: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const { workspaceSlug } = await params;
  if (workspaceSlug !== "workspace") redirect("/" + encodeURIComponent(workspaceSlug) + "/calendar/overview");
  const search = await searchParams;
  const query = new URLSearchParams();
  for (const field of ["day", "view", "meeting", "period", "status", "project"]) {
    const value = search[field];
    if (typeof value === "string" && value.length <= 100) query.set(field, value);
  }
  return <PersonalCalendarPage query={query.toString()} />;
}
