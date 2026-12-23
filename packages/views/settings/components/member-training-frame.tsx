"use client";

import { NativeTraining } from "./native-training";
import { Button } from "@multica/ui/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@multica/ui/components/ui/dialog";
import { GraduationCap } from "@multica/ui/icons";
import { useT } from "../../i18n";

function TrainingFrame({ workspaceId, memberId, title }: {
  workspaceId: string;
  memberId?: string;
  title: string;
}) {
  const params = new URLSearchParams({ workspace_id: workspaceId, embedded: "1" });
  if (memberId) params.set("member", memberId);
  return (
    <iframe
      className="h-[70dvh] min-h-64 w-full rounded-lg border border-surface-border"
      src={"/docs/members/training?" + params.toString()}
      title={title}
    />
  );
}

export function MyTrainingTab({ workspaceId, native }: { workspaceId: string; native?: boolean }) {
  const { t } = useT("settings");
  if (native) return <NativeTraining workspaceId={workspaceId} />;
  return <TrainingFrame workspaceId={workspaceId} title={t(($) => $.training.mine)} />;
}

export function MemberTrainingButton({ workspaceId, memberId, name }: {
  workspaceId: string;
  memberId: string;
  name: string;
}) {
  const { t } = useT("settings");
  const title = t(($) => $.training.member_plan, { name });
  return (
    <Dialog>
      <DialogTrigger render={<Button type="button" variant="outline" size="sm" aria-label={title} />}>
        <GraduationCap className="size-4" aria-hidden="true" />
        {t(($) => $.training.plan)}
      </DialogTrigger>
      <DialogContent className="sm:max-w-5xl" aria-describedby={undefined}>
        <DialogHeader className="pr-8">
          <DialogTitle>{title}</DialogTitle>
        </DialogHeader>
        <TrainingFrame workspaceId={workspaceId} memberId={memberId} title={title} />
      </DialogContent>
    </Dialog>
  );
}
