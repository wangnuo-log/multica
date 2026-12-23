import { WorkbenchPage } from "@multica/views/board";

export default function CalendarPage() {
  return (
    <WorkbenchPage
      registerExpense={process.env.PI_FINANCE_REGISTRATION === "1"}
      registerAchievement={process.env.PI_KNOWLEDGE_REGISTER === "1"}
      nativeMeetings={process.env.PI_NATIVE_MEETINGS === "1"}
      archiveReview={process.env.PI_ARCHIVE_REVIEW === "1"}
      memberReview={process.env.PI_MEMBER_REVIEW === "1"}
      knowledge={process.env.PI_KNOWLEDGE_REVIEW === "1"}
      finance={process.env.PI_FINANCE_OVERVIEW === "1"}
    />
  );
}
