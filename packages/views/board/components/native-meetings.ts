import { api } from "@multica/core/api";
import { sessionMarker } from "./use-private-review";
import type { Detail } from "./meeting-detail";
import type { Meeting } from "./meeting-editor";

type Row = Detail & Omit<Meeting, "edit"> & {
  revision?: number;
  kind: string;
  project_id?: string;
  location: string;
};

export async function meetingDay(ws: string, user: string, day: string, signal: AbortSignal) {
  const marker = sessionMarker();
  const response = await fetch("/api/meetings?" + new URLSearchParams({ day }), {
    signal, cache: "no-store", redirect: "error",
    headers: { "X-Workspace-ID": ws, "X-Calendar-Member": user },
  });
  if (!response.ok) throw new Error("Meeting list unavailable");
  const rows: Row[] = await response.json();
  if (signal.aborted || marker !== sessionMarker()) throw new Error("Meeting session changed");
  if (!Array.isArray(rows)) throw new Error("Invalid meeting list");
  return rows;
}

export async function nativeList(ws: string, user: string, start: string, days: number, signal: AbortSignal) {
  const first = Date.parse(start + "T00:00:00Z");
  const lists = await Promise.all(Array.from({ length: days }, (_, offset) =>
    meetingDay(ws, user, new Date(first + offset * 86400000).toISOString().slice(0, 10), signal)));
  return lists.flat().map(({ id, title, day, start, end, revision, kind, project_id, location }): Meeting => ({
    id, title, day, start, end,
    edit: revision ? { revision, kind, project_id: project_id ?? "", location } : undefined,
  }));
}

// Native writes need the platform client's session-bound CSRF header.
// The legacy dashboard retains its own request and response contract.
export async function saveMeeting(nativePath: string | undefined, legacyPath: string, init: RequestInit) {
  if (nativePath) return api.request(nativePath, init);
  const response = await fetch(legacyPath, init);
  if (!response.ok) throw new Error("Meeting write failed");
  return response.json() as Promise<unknown>;
}
