"use client";

import { useId, useReducer } from "react";
import { useWSEvent, useWSReconnect, useWSStatus } from "@multica/core/realtime";

export function useMeetingAccess() {
  const instance = useId();
  const [revision, invalidate] = useReducer((n: number) => n + 1, 0);
  const connected = useWSStatus() === "connected";
  // Revoked viewers may receive only an empty membership event. Isolate
  // every permission check so late responses cannot populate a newer view.
  useWSEvent("project:members_changed", invalidate);
  useWSEvent("project:updated", invalidate);
  useWSEvent("project:deleted", invalidate);
  useWSEvent("member:updated", invalidate);
  useWSEvent("member:removed", invalidate);
  useWSReconnect(invalidate);
  return { connected, accessKey: `${instance}-${revision}`, invalidate };
}
