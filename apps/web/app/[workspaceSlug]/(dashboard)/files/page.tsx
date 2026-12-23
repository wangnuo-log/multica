import { WorkspaceFiles } from "@multica/views/board";
import { notFound } from "next/navigation";

export default async function Files({ params, searchParams }: {
  params: Promise<{ workspaceSlug: string }>;
  searchParams: Promise<{ project?: string; issue?: string }>;
}) {
  if ((await params).workspaceSlug !== "workspace") notFound();
  const { project, issue } = await searchParams;
  return <WorkspaceFiles project={project} issue={issue} />;
}
