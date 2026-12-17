import { paths } from "@multica/core/paths";
import { redirect } from "next/navigation";

export default async function LegacyTeamHome({
  params,
}: {
  params: Promise<{ workspaceSlug: string }>;
}) {
  const { workspaceSlug } = await params;
  redirect(paths.workspace(workspaceSlug).achievements());
}
