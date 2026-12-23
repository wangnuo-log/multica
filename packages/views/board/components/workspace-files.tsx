"use client";

import { useEffect, useReducer, useState } from "react";
import { Folder, FolderOpen, FileText, ChevronRight, Search, FolderKanban } from "@multica/ui/icons";
import { useWorkspaceId } from "@multica/core/hooks";
import { useAuthStore } from "@multica/core/auth";
import { useWSEvent, useWSReconnect, useWSStatus } from "@multica/core/realtime";
import { useT } from "../../i18n";
import { sessionMarker } from "./use-private-review";

type Task = { id: string; title: string };
type Project = Task & { tasks: Task[] };
type Entry = { name: string; dir: boolean; preview: boolean };
type Selection = { task: Task; path: string; preview: boolean };
type Initial = { project?: string; issue?: string };
type Failure = "denied" | "missing" | "unsupported" | "large" | "error";
const row = "flex w-full items-center gap-2 rounded-md px-2 py-2 text-left hover:bg-muted aria-pressed:bg-accent aria-pressed:text-accent-foreground";
const matches = (name: string, term: string) => name.toLowerCase().includes(term.trim().toLowerCase());

function useRead<T>(url: string, revoke: () => void, interval = 0) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState<Failure>();
  useEffect(() => {
    const ctrl = new AbortController();
    let timer: number | undefined;
    async function load() {
      try {
        const res = await fetch(url, { signal: ctrl.signal, cache: "no-store", redirect: "error" });
        if (ctrl.signal.aborted) return;
        if (!res.ok) {
          if (res.status === 403 || res.status === 401) return revoke();
          setData(undefined);
          setError(res.status === 404 ? "missing" : res.status === 413 ? "large" : res.status === 415 ? "unsupported" : "error");
          return;
        }
        const result = await res.json();
        if (!ctrl.signal.aborted) {
          setData(result);
          if (interval) timer = window.setTimeout(load, interval);
        }
      } catch {
        if (!ctrl.signal.aborted) { setData(undefined); setError("error"); }
      }
    }
    void load();
    return () => { ctrl.abort(); window.clearTimeout(timer); };
  }, [url, revoke, interval]);
  return { data, error };
}

function Filter({ label, change }: { label: string; change: (value: string) => void }) {
  return <label className="my-3 flex items-center gap-2 rounded-lg border px-2 py-2 text-muted-foreground">
    <Search className="size-4 shrink-0" />
    <input type="search" maxLength={128} aria-label={label} placeholder={label} className="min-w-0 flex-1 bg-transparent text-sm" onChange={e => change(e.target.value)} />
  </label>;
}

export function WorkspaceFiles(props: Initial) {
  const ws = useWorkspaceId();
  const user = useAuthStore(s => s.user?.id);
  const status = useWSStatus();
  const { t } = useT("layout");
  const [rev, refresh] = useReducer((n: number) => n + 1, 0);
  useWSEvent("project:members_changed", refresh);
  useWSEvent("member:updated", refresh);
  useWSEvent("member:removed", refresh);
  useWSEvent("project:updated", refresh);
  useWSEvent("project:deleted", refresh);
  useWSEvent("issue:updated", refresh);
  useWSEvent("issue:deleted", refresh);
  useWSReconnect(refresh);
  useEffect(() => {
    let marker = sessionMarker();
    const check = () => {
      if (marker !== sessionMarker()) { marker = sessionMarker(); refresh(); }
    };
    const id = window.setInterval(check, 500);
    window.addEventListener("pageshow", refresh);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      window.clearInterval(id);
      window.removeEventListener("pageshow", refresh);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, []);
  if (!ws || !user || status !== "connected") return <p className="p-5">{t($ => $.browser.loading)}</p>;
  const url = "/docs/projects/browse?" + new URLSearchParams({ workspace: ws, user });
  return <Browser key={JSON.stringify([url, rev, props.project, props.issue])} {...props} url={url} refresh={refresh} />;
}

function Browser({ url, project, issue, refresh }: Initial & { url: string; refresh: () => void }) {
  const { t } = useT("layout");
  const [denied, revoke] = useReducer(() => true, false);
  const [term, filter] = useState("");
  const [current, choose] = useState(project);
  const { data, error } = useRead<{ projects: Project[] }>(url, revoke, 30000);
  const visible = data?.projects.filter(p => matches(p.title, term)) ?? [];
  const active = current ? visible.find(p => p.id === current) : visible[0];
  const failure = denied ? "denied" : error;
  if (failure) return <div role="alert" className="p-5">{t($ => $.browser[failure])} <button className="underline" onClick={refresh}>{t($ => $.browser.retry)}</button></div>;
  return <div className="grid min-h-0 min-w-0 flex-1 overflow-auto text-sm md:grid-cols-[minmax(12rem,21%)_minmax(15rem,28%)_minmax(0,1fr)]">
    <aside className="overflow-auto border-r bg-muted/30 p-3">
      <div className="flex items-center justify-between"><h1 className="text-lg font-semibold">{t($ => $.browser.projects)}</h1>
        <button className="text-xs text-muted-foreground hover:underline" onClick={refresh}>{t($ => $.browser.retry)}</button></div>
      <Filter label={t($ => $.browser.search)} change={filter} />
      {!visible.length && <p>{data ? t($ => $.browser.empty) : t($ => $.browser.loading)}</p>}
      {visible.map(p => <button key={p.id} className={row} aria-pressed={p === active} onClick={() => choose(p.id)}>
        <FolderKanban className="size-5 shrink-0 text-blue-600" /><span className="min-w-0 flex-1 break-words">{p.title}</span><span className="text-xs text-muted-foreground">{p.tasks.length}</span>
      </button>)}
    </aside>
    {active && <Files key={active.id} project={active} base={url + "&project=" + encodeURIComponent(active.id)} revoke={revoke} issue={issue} />}
  </div>;
}

type Tree = { base: string; revoke: () => void; term: string; selected?: Selection; select: (file: Selection) => void };
function Files({ project, base, revoke, issue }: Pick<Tree, "base" | "revoke"> & { project: Project; issue?: string }) {
  const { t } = useT("layout");
  const [term, filter] = useState("");
  const [selected, select] = useState<Selection>();
  const file = project.tasks.some(task => task.id === selected?.task.id) ? selected : undefined;
  return <>
    <section className="min-w-0 overflow-auto border-r p-3">
      <h2 className="font-semibold">{t($ => $.browser.tree)}</h2>
      <Filter label={t($ => $.browser.filter)} change={filter} />
      {project.tasks.map(task => <Branch key={task.id} initial={task.id === issue} name={task.title} task={task} path=""
        tree={{ base: base + "&issue=" + encodeURIComponent(task.id), term, selected: file, select, revoke }} />)}
    </section>
    <section className="flex min-h-64 min-w-0 flex-col overflow-hidden">
      <header className="flex items-center gap-3 border-b p-4">
        <span className="min-w-0 flex-1 break-all">{[project.title, file?.task.title, file?.path].filter(Boolean).join(" / ")}</span>
        <span className="rounded bg-muted px-2 py-1 text-xs">{t($ => $.browser.readonly)}</span>
      </header>
      {!file ? <p className="m-auto p-6 text-muted-foreground">{t($ => $.browser.hint)}</p> :
        !file.preview ? <p className="p-5">{t($ => $.browser.unsupported)}</p> :
          <Preview key={JSON.stringify([file.task.id,file.path])} revoke={revoke}
            url={base + "&" + new URLSearchParams({ issue: file.task.id, path: file.path, preview: "1" })} />}
    </section>
  </>;
}

type NodeProps = { tree: Tree; task: Task; path: string };
function Branch({ tree, task, path, name, initial }: NodeProps & { name: string; initial?: boolean }) {
  const [open, toggle] = useReducer((v: boolean) => !v, !!initial);
  const Icon = open ? FolderOpen : Folder;
  return <div>
    <button className={row} aria-expanded={open} onClick={toggle}>
      <ChevronRight className={"size-3 shrink-0 " + (open ? "rotate-90" : "")} />
      <Icon className="size-4 shrink-0 text-amber-600" /><span className="break-all">{name}</span>
    </button>
    {open && <div className="ml-3 border-l pl-1"><Directory tree={tree} task={task} path={path} /></div>}
  </div>;
}

function Directory({ tree, task, path }: NodeProps) {
  const { t } = useT("layout");
  const { data, error } = useRead<{ entries: Entry[] }>(tree.base + "&path=" + encodeURIComponent(path), tree.revoke, 10000);
  const entries = data?.entries.filter(e => e.dir || matches(e.name, tree.term));
  if (!entries?.length) return <p className="p-2 text-muted-foreground">{error ? t($ => $.browser[error]) : !data ? t($ => $.browser.loading) : tree.term ? t($ => $.browser.none) : t($ => $.browser.folder)}</p>;
  return entries.map(entry => {
    const full = path ? path + "/" + entry.name : entry.name;
    return entry.dir ? <Branch key={full} task={task} tree={tree} path={full} name={entry.name} /> :
      <button key={full} className={row} aria-pressed={tree.selected?.task.id === task.id && tree.selected.path === full}
        onClick={() => tree.select({ task, path: full, preview: entry.preview })}>
        <FileText className="size-4 shrink-0 text-muted-foreground" /><span className="break-all">{entry.name}</span>
      </button>;
  });
}

function Preview({ url, revoke }: { url: string; revoke: () => void }) {
  const { t } = useT("layout");
  const { data, error } = useRead<{ text: string }>(url, revoke, 10000);
  if (!data) return <p className="p-5">{error ? t($ => $.browser[error]) : t($ => $.browser.loading)}</p>;
  return <pre className="overflow-auto whitespace-pre-wrap break-all p-5 font-mono text-sm leading-6">{data.text || t($ => $.browser.blank)}</pre>;
}
