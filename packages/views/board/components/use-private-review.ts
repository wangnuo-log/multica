"use client";

import { useEffect, useState } from "react";

// Another tab may replace the login before the auth store sees the change.
// Use the readable session marker only to invalidate, never to grant access.
export function sessionMarker() {
  const cookies = document.cookie.split(/;\s*/);
  return cookies.find((item) => item.startsWith("multica_csrf_session="))
    ?? cookies.find((item) => item.startsWith("multica_csrf="));
}

export function usePrivateReview<T extends object>(
  ws: string, user: string, url: string, scope: string,
  parse: (data: Record<string, unknown>, scope: string) => T | "error",
) {
  const [request, setRequest] = useState(0);
  const [result, setResult] = useState<T | "denied" | "error">();
  function clear() {
    setRequest(0);
    setResult(undefined);
  }
  useEffect(() => {
    if (!request) return;
    const controller = new AbortController();
    const hide = () => { controller.abort(); clear(); };
    const marker = sessionMarker();
    const checkSession = () => {
      if (!controller.signal.aborted && sessionMarker() !== marker) hide();
    };
    // Cookie change events are not available in all supported browsers.
    const watch = window.setInterval(checkSession, 500);
    window.addEventListener("focus", checkSession);
    const visibility = () => { if (document.hidden) hide(); };
    window.addEventListener("pagehide", hide);
    document.addEventListener("visibilitychange", visibility);
    const timer = window.setTimeout(hide, 60000);
    async function load() {
      try {
        const response = await fetch(url, {
          headers: { "X-Workspace-ID": ws, "X-Member-Viewer": user },
          cache: "no-store", redirect: "error", signal: controller.signal,
        });
        const value = response.ok ? parse(await response.json(), scope)
          : response.status === 403 ? "denied" : "error";
        checkSession();
        if (!controller.signal.aborted) setResult(value);
      } catch {
        if (!controller.signal.aborted) setResult("error");
      }
    }
    void load();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
      window.clearInterval(watch);
      window.removeEventListener("focus", checkSession);
      window.removeEventListener("pagehide", hide);
      document.removeEventListener("visibilitychange", visibility);
    };
  }, [request, ws, user, url, scope, parse]);

  return { request, result, clear, refresh: () => { setResult(undefined); setRequest((n) => n + 1); } };
}
