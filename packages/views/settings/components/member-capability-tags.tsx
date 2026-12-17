import { useId, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { MemberTagsError, savePiMemberTags } from "@multica/core/api";
import { Badge } from "@multica/ui/components/ui/badge";
import { Button } from "@multica/ui/components/ui/button";
import { Input } from "@multica/ui/components/ui/input";
import { Label } from "@multica/ui/components/ui/label";
import {
  Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter,
  DialogHeader, DialogTitle, DialogTrigger,
} from "@multica/ui/components/ui/dialog";
import { useLocale } from "../../i18n";

export const memberCapabilityTagsKey = (workspaceId: string) => ["pi-capability-tags", workspaceId];

export function MemberCapabilityTags({ workspaceId, userId, name, tags }: {
  workspaceId: string;
  userId: string;
  name: string;
  tags: string[];
}) {
  const locale = useLocale();
  const label = (simplified: string, traditional: string, english: string) =>
    locale === "zh-Hant" ? traditional : locale.startsWith("zh") ? simplified : english;
  const client = useQueryClient();
  const field = useId();
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState("");
  const save = useMutation({
    mutationFn: (values: string[]) => savePiMemberTags(workspaceId, userId, values),
    onSuccess: (values) => {
      const key = memberCapabilityTagsKey(workspaceId);
      client.setQueryData<Record<string, string[]>>(key, (all) => ({ ...all, [userId]: values }));
      void client.invalidateQueries({ queryKey: key });
      setOpen(false);
    },
  });
  const edit = tags.length
    ? label("编辑标签", "編輯標籤", "Edit tags")
    : label("添加标签", "新增標籤", "Add tags");

  return (
    <div className="mt-1 flex flex-wrap items-center gap-1">
      {tags.map((tag) => (
        <Badge key={tag} variant="secondary" className="max-w-full break-all whitespace-normal">
          {tag}
        </Badge>
      ))}
      <Dialog open={open} onOpenChange={(next) => {
        if (save.isPending) return;
        if (next) {
          setDraft(tags.join(", "));
          save.reset();
        }
        setOpen(next);
      }}>
        <DialogTrigger render={<Button type="button" variant="ghost" size="xs"
          aria-label={`${edit} · ${name}`} />}>{edit}</DialogTrigger>
        <DialogContent>
          <form className="space-y-4" onSubmit={(event) => {
            event.preventDefault();
            if (save.isPending) return;
            save.mutate(draft.split(/[,，、]/).map((part) => part.trim()).filter(Boolean));
          }}>
            <DialogHeader>
              <DialogTitle>{label("成员能力标签", "成員能力標籤", "Member capability tags")} · {name}</DialogTitle>
              <DialogDescription>{label("用逗号分隔，每人最多 16 个标签。", "用逗號分隔，每人最多 16 個標籤。", "Separate tags with commas. Up to 16 per member.")}</DialogDescription>
            </DialogHeader>
            <div className="space-y-2">
              <Label htmlFor={field}>{label("能力标签", "能力標籤", "Capability tags")}</Label>
              <Input id={field} value={draft} onChange={(event) => setDraft(event.target.value)}
                maxLength={560} disabled={save.isPending} placeholder={label("例如：R，统计分析", "例如：R，統計分析", "e.g. R, statistics")} />
            </div>
            {save.isError && (
              <p role="alert" className="text-caption text-destructive">
                {(save.error instanceof MemberTagsError && save.error.message) ||
                  label("保存失败，请重试。", "儲存失敗，請重試。", "Could not save the tags. Try again.")}
              </p>
            )}
            <DialogFooter>
              <DialogClose render={<Button type="button" variant="outline" disabled={save.isPending} />}>
                {label("取消", "取消", "Cancel")}
              </DialogClose>
              <Button type="submit" disabled={save.isPending} aria-busy={save.isPending}>
                {save.isPending ? label("正在保存…", "正在儲存…", "Saving…") : label("保存", "儲存", "Save")}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}
