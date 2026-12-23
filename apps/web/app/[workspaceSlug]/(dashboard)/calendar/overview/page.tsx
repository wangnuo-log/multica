import { redirect } from "next/navigation";
import { WorkbenchPage } from "@multica/views/board";

export default async function CalendarPage({ params }: { params: Promise<{ workspaceSlug: string }> }) {
  const { workspaceSlug } = await params;
  if (workspaceSlug === "workspace") redirect("/workspace/calendar");
  return (
    <WorkbenchPage
      registerAchievement={process.env.PI_KNOWLEDGE_REGISTER === "1"}
      nativeMeetings={process.env.PI_NATIVE_MEETINGS === "1"}
      archiveReview={process.env.PI_ARCHIVE_REVIEW === "1"}
      memberReview={process.env.PI_MEMBER_REVIEW === "1"}
      knowledge={process.env.PI_KNOWLEDGE_REVIEW === "1"}
    />
  );
}
