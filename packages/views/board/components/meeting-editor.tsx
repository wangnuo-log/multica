"use client";

import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { saveMeeting } from "./native-meetings";
import { generateUUID } from "@multica/core/utils";
import { memberListOptions } from "@multica/core/workspace/queries";
import { projectListOptions } from "@multica/core/projects/queries";
import { Button } from "@multica/ui/components/ui/button";
import { Input } from "@multica/ui/components/ui/input";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@multica/ui/components/ui/dialog";
import { useT } from "../../i18n";

export type Meeting = {
  id: string;
  title: string;
  day: string;
  start: string;
  end: string;
  edit?: { revision: number; kind: string; project_id: string; location: string };
};

type Props = {
  native?: boolean;
  checkingAccess?: boolean;
  onAudienceChange?: () => void;
  ws: string;
  user: string;
  day: string;
  item: Meeting | null;
  onClose: () => void;
};

export function MeetingEditor({ native, checkingAccess, onAudienceChange, ws, user, day, item, onClose }: Props) {
  const { t } = useT("layout");
  const client = useQueryClient();
  const [id] = useState(() => item?.id ?? generateUUID());
  const [kind, setKind] = useState(item?.edit?.kind ?? "personal");
  const members = useQuery({ ...memberListOptions(ws), enabled: !item && kind === "team" });
  const projects = useQuery({ ...projectListOptions(ws), enabled: !item && kind === "project" });
  const [invalid, setInvalid] = useState(false);
  const save = useMutation({
    retry: false,
    mutationFn: async (fields: FormData) => {
      const response = await saveMeeting(native ? "/api/meetings/schedule" : undefined, "/docs/api/calendar/schedule", {
        method: "POST",
        redirect: "error",
        headers: {
          "Content-Type": "application/json",
          "X-Requested-With": "pi-calendar",
          "X-Workspace-ID": ws,
          "X-Calendar-Member": user,
        },
        body: JSON.stringify({
          id, kind,
          title: fields.get("title"), day: fields.get("day"),
          start: fields.get("start"), end: fields.get("end"),
          location: fields.get("location"),
          project_id: item?.edit?.project_id ?? fields.get("project_id") ?? "",
          revision: String(item?.edit?.revision ?? ""),
          participants: fields.getAll("participants"),
        }),
      });
      if (!response || typeof response !== "object" || !("id" in response) || response.id !== id) throw new Error("Meeting save failed");
    },
    onSuccess: onClose,
    onSettled: () => {
      void client.invalidateQueries({ queryKey: ["calendar-meetings", ws, user] });
    },
  });

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (checkingAccess || save.isPending) return;
    const fields = new FormData(event.currentTarget);
    const end = String(fields.get("end"));
    if (!String(fields.get("title")).trim() || (end && end <= String(fields.get("start"))) ||
        (!item && kind === "team" && !fields.getAll("participants").length)) {
      setInvalid(true);
      return;
    }
    setInvalid(false);
    save.mutate(fields);
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !save.isPending) onClose(); }}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{item ? t(($) => $.meeting.edit) : t(($) => $.meeting.create)}</DialogTitle>
          <DialogDescription>{t(($) => $.meeting.zone)}</DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="space-y-4">
          <fieldset disabled={checkingAccess || save.isPending} className="grid max-h-[55vh] min-w-0 gap-3 overflow-y-auto p-1 text-body">
            <label>{t(($) => $.meeting.title)}
              <Input name="title" required maxLength={160} defaultValue={item?.title} />
            </label>
            {!item && (
              <label>{t(($) => $.meeting.kind)}
                <select className="block w-full rounded-md border bg-background p-2"
                  value={kind} onChange={(event) => {
                    onAudienceChange?.();
                    setKind(event.target.value);
                  }}>
                  <option value="personal">{t(($) => $.meeting.personal)}</option>
                  <option value="team">{t(($) => $.meeting.team)}</option>
                  <option value="project">{t(($) => $.meeting.project)}</option>
                </select>
              </label>
            )}
            {!item && kind === "team" && (
              <fieldset className="grid max-h-32 gap-1 overflow-auto">
                <legend>{t(($) => $.meeting.people)}</legend>
                {members.isPending && t(($) => $.agenda.loading)}
                {members.isError && <Button type="button" onClick={() => members.refetch()}>{t(($) => $.agenda.retry)}</Button>}
                {members.data?.filter((m) => m.workspace_id === ws && m.user_id !== user &&
                  ["owner", "admin", "member"].includes(m.role)).map((m) => (
                  <label key={m.user_id} className="flex items-center gap-2">
                    <input type="checkbox" name="participants" value={m.user_id} />{m.name || m.email}
                  </label>
                ))}
              </fieldset>
            )}
            {!item && kind === "project" && (
              <label>{t(($) => $.meeting.project)}
                <select name="project_id" required className="block w-full rounded-md border bg-background p-2">
                  <option value="">—</option>
                  {projects.data?.filter((p) => p.workspace_id === ws && !p.archived_at).map((p) => (
                    <option key={p.id} value={p.id}>{p.title}</option>
                  ))}
                </select>
              </label>
            )}
            <label>{t(($) => $.meeting.date)}
              <Input name="day" type="date" required defaultValue={item?.day ?? day} />
            </label>
            <div className="grid grid-cols-2 gap-3">
              <label>{t(($) => $.meeting.start)}
                <Input name="start" type="time" required defaultValue={item?.start} />
              </label>
              <label>{t(($) => $.meeting.end)}
                <Input name="end" type="time" defaultValue={item?.end} />
              </label>
            </div>
            <label>{t(($) => $.meeting.location)}
              <Input name="location" maxLength={160} defaultValue={item?.edit?.location} />
            </label>
          </fieldset>
          {(invalid || save.isError) && (
            <p role="alert" className="text-body text-destructive">
              {invalid ? t(($) => $.meeting.invalid) : t(($) => $.meeting.error)}
            </p>
          )}
          <DialogFooter>
            <Button type="button" variant="outline" disabled={save.isPending} onClick={onClose}>
              {t(($) => $.meeting.cancel)}
            </Button>
            <Button type="submit" disabled={checkingAccess || save.isPending}>{t(($) => $.meeting.save)}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
