import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { ChevronRight, ChevronUp, CornerLeftUp, Download, Folder, FolderOpen, ScanSearch } from "lucide-react";
import { api } from "@/lib/api";
import { appErr, useApp } from "@/lib/apps";
import type { Integration } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Reasons } from "@/components/Reasons";
import { Pill } from "@/components/widgets/primitives";
import { cn } from "@/lib/utils";
import type { QueueItem } from "./QueueTab";
import { statusOf } from "./QueueTab";
import { ScanResults, type Source } from "./ScanResults";

interface FsData { path: string; parent: string | null; directories: { name: string; path: string }[]; shortcuts: { label: string; path: string }[] }

export function ArrManualImportTab({ app }: { app: Integration }) {
  const [params, setParams] = useSearchParams();
  const initial: Source | null = params.get("downloadId") ? { kind: "download", id: params.get("downloadId")! }
    : params.get("folder") ? { kind: "folder", path: params.get("folder")! } : null;
  const [source, setSource] = useState<Source | null>(initial);
  const [mode, setMode] = useState<"download" | "folder">(initial?.kind ?? "download");

  const choose = (s: Source | null) => {
    setSource(s);
    setParams((p) => { p.delete("downloadId"); p.delete("folder"); if (s?.kind === "download") p.set("downloadId", s.id); else if (s) p.set("folder", s.path); return p; }, { replace: true });
  };

  return (
    <Card className="p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold">Choose what to import</h2>
          <p className="text-xs text-muted">Files are read by {app.name} on its own LXC, so paths are as {app.name} sees them.</p>
        </div>
        <div role="tablist" aria-label="Import source" className="flex rounded-xl border border-border p-0.5">
          {([["download", "From a download", Download], ["folder", "Browse a folder", FolderOpen]] as const).map(([k, l, Icon]) => (
            <button key={k} role="tab" aria-selected={mode === k} onClick={() => setMode(k)}
              className={cn("flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm", mode === k ? "bg-fg/[0.08] font-medium" : "text-muted hover:text-fg")}>
              <Icon className="size-4" />{l}
            </button>
          ))}
        </div>
      </div>
      <div className="mt-4">
        {mode === "download" ? <DownloadPicker app={app} open={source?.kind === "download" ? source.id : null} onOpen={(id) => choose(id ? { kind: "download", id } : null)} />
          : <FolderBrowser app={app} open={source?.kind === "folder" ? source.path : null} onOpen={(path) => choose(path ? { kind: "folder", path } : null)} />}
      </div>
    </Card>
  );
}

function DownloadPicker({ app, open, onOpen }: { app: Integration; open: string | null; onOpen: (id: string | null) => void }) {
  const q = useApp<{ items: QueueItem[] }>(app.id, "queue", { refetchMs: 15_000 });
  const [row, setRow] = useState<number | null>(null); // a season pack is several lines with one download: open the one that was clicked
  const linked = useRef(open);
  const line = useRef<HTMLLIElement>(null);
  const ready = !q.isLoading;
  useEffect(() => { if (ready && linked.current) line.current?.scrollIntoView?.({ block: "nearest" }); }, [ready]); // arrived by a link to one download
  if (q.isLoading) return <Skeleton className="h-24" />;
  const items = (q.data?.items ?? []).filter((i) => i.download_id).sort((a, b) => Number(b.attention) - Number(a.attention));
  const same = open ? items.filter((i) => i.download_id === open) : [];
  const at = (same.find((i) => i.id === row) ?? same[0])?.id;
  return (
    <div className="space-y-3">
      {q.isError && !q.data ? <p role="alert" className="text-sm text-err">{appErr(q.error)}</p>
        : !items.length && <p className="text-sm text-muted">No downloads in the queue. Use <strong>Browse a folder</strong> to import files already on disk.</p>}
      {open && at === undefined && ( // linked to, or it left the queue in the meantime
        <div className="overflow-hidden rounded-xl border border-border">
          <div className="flex items-center gap-3 border-b border-border bg-fg/[0.04] px-3 py-2.5">
            <p className="min-w-0 flex-1 truncate text-xs text-muted">Not in the queue: <span className="font-mono">{open}</span></p>
            <ScanToggle open onClick={() => onOpen(null)} />
          </div>
          <ScanResults key={open} app={app} source={{ kind: "download", id: open }} />
        </div>
      )}
      {items.length > 0 && (
        <ul className="divide-y divide-border overflow-hidden rounded-xl border border-border">
          {items.map((i) => {
            const st = statusOf(i);
            const active = i.id === at;
            return (
              <li key={i.id} ref={active ? line : undefined}>
                <div className={cn("flex items-center gap-3 px-3 py-2.5", active && "bg-fg/[0.04]")}>
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-medium">{i.media_title}{i.label && <span className="font-normal text-muted"> · {i.label}</span>}</p>
                    <p className="truncate text-xs text-faint" title={i.release}>{i.release}</p>
                  </div>
                  <Pill tone={st.tone}>{st.label}</Pill>
                  <ScanToggle open={active} primary={i.attention} onClick={() => { setRow(i.id); onOpen(active ? null : i.download_id!); }} />
                </div>
                <Reasons reasons={i.reasons} app={app.name} brief={!active} tone={i.attention ? "warn" : "muted"} className={cn("-mt-1 px-3 pb-2.5", active && "bg-fg/[0.04]")} />
                {active && <div className="border-t border-border"><ScanResults key={open} app={app} source={{ kind: "download", id: i.download_id! }} /></div>}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

function ScanToggle({ open, primary, onClick }: { open: boolean; primary?: boolean; onClick: () => void }) {
  return (
    <Button size="sm" variant={primary && !open ? "primary" : "secondary"} aria-expanded={open} onClick={onClick}>
      {open ? <><ChevronUp /> Hide</> : <><ScanSearch /> Scan</>}
    </Button>
  );
}

function FolderBrowser({ app, open, onOpen }: { app: Integration; open: string | null; onOpen: (path: string | null) => void }) {
  const [path, setPath] = useState(open ?? "");
  const [typed, setTyped] = useState(open ?? "");
  const q = useQuery({ queryKey: ["app", app.id, "fs", path], queryFn: () => api<FsData>(`/api/apps/${app.id}/filesystem?path=${encodeURIComponent(path)}`) });
  const go = (p: string) => { setPath(p); setTyped(p); };
  return (
    <div className="space-y-3">
      <form className="flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); go(typed); }}>
        <Input value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="/downloads/complete" aria-label="Folder path" className="min-w-0 flex-1 basis-56 font-mono text-[13px]" />
        <Button type="submit" variant="secondary">Go</Button>
        <Button type="button" variant="primary" disabled={!path} aria-expanded={!!open && open === path} onClick={() => onOpen(open === path ? null : path)}>
          {open && open === path ? <><ChevronUp /> Hide results</> : <><ScanSearch /> Scan this folder</>}
        </Button>
      </form>
      {open && <div className="overflow-hidden rounded-xl border border-border"><ScanResults key={open} app={app} source={{ kind: "folder", path: open }} /></div>}
      {q.data?.shortcuts.length ? (
        <div className="flex flex-wrap gap-1.5">
          {q.data.shortcuts.map((s) => (
            <button key={s.path} onClick={() => go(s.path)} className="rounded-full border border-border px-2.5 py-1 text-xs text-muted hover:border-border-strong hover:text-fg" title={s.path}>
              {s.label}: <span className="font-mono">{s.path}</span>
            </button>
          ))}
        </div>
      ) : null}
      <div className="max-h-72 overflow-y-auto rounded-xl border border-border scrollbar-thin">
        {q.isLoading ? <Skeleton className="m-2 h-24" /> : q.isError ? <p className="p-3 text-sm text-err">{appErr(q.error)}</p> : (
          <ul className="divide-y divide-border text-sm">
            {q.data?.parent != null && path && (
              <li><button onClick={() => go(q.data!.parent ?? "")} className="flex w-full items-center gap-2 px-3 py-2 text-muted hover:bg-fg/[0.03]"><CornerLeftUp className="size-4" /> ..</button></li>
            )}
            {q.data?.directories.map((d) => (
              <li key={d.path}>
                <button onClick={() => go(d.path)} className="flex w-full items-center gap-2 px-3 py-2 text-start hover:bg-fg/[0.03]">
                  <Folder className="size-4 text-faint" /><span className="min-w-0 flex-1 truncate">{d.name}</span><ChevronRight className="size-4 text-faint rtl:rotate-180" />
                </button>
              </li>
            ))}
            {q.data && !q.data.directories.length && <li className="px-3 py-3 text-xs text-faint">No sub-folders.</li>}
          </ul>
        )}
      </div>
    </div>
  );
}
