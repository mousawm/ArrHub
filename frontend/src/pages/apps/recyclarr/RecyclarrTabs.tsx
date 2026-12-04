import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import {
  AlertOctagon, AlertTriangle, Ban, CalendarClock, CheckCircle2, ChevronDown, CircleDashed, Clipboard, Download, Eye, FileCode2, Info,
  Loader2, MinusCircle, Pencil, Plus, RefreshCw, Search, SkipForward, Sparkles, Trash2, XCircle,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { api } from "@/lib/api";
import { appErr, isReadOnly, useApp } from "@/lib/apps";
import {
  describeCron, recyclarrSource, scopeLabel, useSyncFlow, type Change, type SyncSource, type Diagnostic, type InstanceResult, type Instance, type JobList, type JobResults,
  type RecyclarrStatus, type Scope, type Service, type SyncJob, type SyncStatus, type Template,
} from "@/lib/trash";
import type { Integration } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Segmented } from "@/components/ui/segmented";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Pill } from "@/components/widgets/primitives";
import { EmptyState } from "@/components/States";
import { cn, timeAgo } from "@/lib/utils";

// ---- shared bits -----------------------------------------------------------------------
type Tone = "ok" | "warn" | "err" | "muted" | "info";
const STATUS: Record<SyncStatus, { label: string; icon: LucideIcon; tone: Tone }> = {
  pending: { label: "Queued", icon: CircleDashed, tone: "muted" },
  running: { label: "Running", icon: Loader2, tone: "info" },
  succeeded: { label: "Succeeded", icon: CheckCircle2, tone: "ok" },
  partial: { label: "Partly applied", icon: AlertTriangle, tone: "warn" },
  failed: { label: "Failed", icon: XCircle, tone: "err" },
  interrupted: { label: "Interrupted", icon: AlertOctagon, tone: "err" },
  skipped: { label: "Skipped", icon: SkipForward, tone: "muted" },
  notrun: { label: "Not run", icon: MinusCircle, tone: "muted" },
};
export function SyncStatusPill({ s }: { s: SyncStatus | string }) {
  const m = STATUS[s as SyncStatus] ?? { label: s, icon: CircleDashed, tone: "muted" as Tone };
  return <Pill tone={m.tone}><m.icon className={cn("size-3", s === "running" && "animate-spin")} />{m.label}</Pill>;
}

const ACTION: Record<Change["action"], { label: string; icon: LucideIcon; cls: string }> = {
  create: { label: "New", icon: Plus, cls: "text-ok" },
  update: { label: "Changed", icon: Pencil, cls: "text-info" },
  delete: { label: "Removed", icon: Trash2, cls: "text-err" },
};
const SEV: Record<string, { icon: LucideIcon; cls: string; label: string }> = {
  error: { icon: XCircle, cls: "text-err", label: "Error" },
  warning: { icon: AlertTriangle, cls: "text-warn", label: "Warning" },
  info: { icon: Info, cls: "text-info", label: "Note" },
};
const svcName = (s: Service | null | undefined) => (s === "sonarr" ? "Sonarr" : s === "radarr" ? "Radarr" : "");
const val = (v: unknown) => (v === null || v === undefined || v === "" ? "–" : String(v));
const fmtDate = (s: string | null | undefined) => (s ? new Date(s).toLocaleString() : "–");
const until = (s: string | null | undefined) => {
  if (!s) return "";
  const ms = new Date(s).getTime() - Date.now();
  if (ms <= 0) return "due now";
  const h = Math.floor(ms / 3_600_000), m = Math.round((ms % 3_600_000) / 60_000);
  return h >= 24 ? `in ${Math.round(h / 24)} d` : h ? `in ${h} h ${m} min` : `in ${m} min`;
};
function duration(j: SyncJob) {
  if (!j.started || !j.finished) return null;
  const s = Math.max(0, Math.round((new Date(j.finished).getTime() - new Date(j.started).getTime()) / 1000));
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`;
}
const countText = (c: InstanceResult["counts"]) => [c.create && `${c.create} new`, c.update && `${c.update} changed`, c.delete && `${c.delete} removed`].filter(Boolean).join(" · ") || "No changes";

function OutcomeList({ items }: { items: InstanceResult["outcomes"] }) {
  if (!items.length) return null;
  return (
    <ul className="space-y-1">
      {items.map((o, i) => {
        const m = SEV[o.severity] ?? SEV.info;
        return (
          <li key={i} className="flex items-start gap-2 text-xs">
            <m.icon className={cn("mt-px size-3.5 shrink-0", m.cls)} aria-hidden />
            <span><span className="sr-only">{m.label}: </span>{o.subject && <strong className="font-medium">{o.subject}: </strong>}{o.message}{o.blocking && <span className="text-faint"> (blocked the sync)</span>}</span>
          </li>
        );
      })}
    </ul>
  );
}

function ChangeRow({ c }: { c: Change }) {
  const a = ACTION[c.action];
  return (
    <li className="py-1.5">
      <div className="flex items-center gap-2 text-sm">
        <a.icon className={cn("size-3.5 shrink-0", a.cls)} aria-hidden />
        <span className={cn("w-16 shrink-0 text-xs font-medium", a.cls)}>{a.label}</span>
        <span className="min-w-0 truncate">{c.name}</span>
      </div>
      {c.details.length > 0 && (
        <dl className="ms-[5.5rem] mt-1 grid grid-cols-[minmax(0,auto)_1fr] gap-x-3 gap-y-0.5 text-xs">
          {c.details.map((d, i) => (
            <div key={i} className="contents">
              <dt className="text-faint">{d.field}</dt>
              <dd className="min-w-0 break-words">
                {"from" in d && d.from !== undefined ? <><span className="text-muted line-through decoration-err/50">{val(d.from)}</span><span className="text-faint"> → </span></> : null}
                <span className="font-medium">{val(d.to)}</span>{d.note === "reset" && <span className="text-faint"> (reset)</span>}
              </dd>
            </div>
          ))}
        </dl>
      )}
    </li>
  );
}

/** Per-instance change list for a preview or sync result. */
export function ChangesView({ results, preview, defaultOpen = true }: { results: JobResults; preview: boolean; defaultOpen?: boolean }) {
  if (!results.available) return <p className="text-sm text-muted">{results.reason}</p>;
  if (!results.instances.length) return <p className="text-sm text-muted">No instance finished in this run.</p>;
  return (
    <div className="space-y-3">
      {results.fault && <p className="text-xs text-err">Recyclarr reported an internal error (reference {results.fault}). Its server log has details.</p>}
      {results.instances.map((inst) => <InstanceChanges key={inst.name} inst={inst} preview={preview} defaultOpen={defaultOpen} />)}
    </div>
  );
}

function InstanceChanges({ inst, preview, defaultOpen }: { inst: InstanceResult; preview: boolean; defaultOpen: boolean }) {
  // Open by default when there's something to read: a manageable change list, or a problem.
  const problem = inst.status !== "succeeded" || inst.outcomes.length > 0 || inst.sections.some((x) => x.outcomes.length > 0);
  const [open, setOpen] = useState(defaultOpen && ((inst.total > 0 && inst.total < 60) || problem));
  return (
    <section className="rounded-xl border border-border" aria-label={`${inst.name} changes`}>
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} className="flex w-full items-center gap-3 px-3 py-2.5 text-start">
        <ChevronDown className={cn("size-4 shrink-0 text-faint transition-transform", !open && "-rotate-90 rtl:rotate-90")} />
        <span className="min-w-0 flex-1">
          <span className="font-medium">{inst.name}</span>{inst.service && <span className="text-xs text-faint"> · {svcName(inst.service)}</span>}
          <span className="block text-xs text-muted">{inst.failure_text ?? (preview && inst.total ? `Would apply: ${countText(inst.counts)}` : countText(inst.counts))}</span>
        </span>
        <SyncStatusPill s={inst.status} />
      </button>
      {open && (
        <div className="space-y-3 border-t border-border px-3 py-3">
          <OutcomeList items={inst.outcomes} />
          {inst.sections.map((s) => (
            <div key={s.key}>
              <h4 className="flex flex-wrap items-center gap-2 text-xs font-semibold uppercase tracking-wide text-faint">
                {s.label}
                {s.status === "blocked" && <span className="normal-case tracking-normal text-warn">Skipped: {s.blocked_by} had errors</span>}
                {s.status === "failed" && <span className="normal-case tracking-normal text-err">Failed</span>}
                {s.unchanged > 0 && <span className="font-normal normal-case tracking-normal">{s.unchanged} unchanged</span>}
              </h4>
              <OutcomeList items={s.outcomes} />
              {s.changes.length ? <ul className="divide-y divide-border/60">{s.changes.map((c, i) => <ChangeRow key={i} c={c} />)}</ul>
                : s.status !== "blocked" && <p className="py-1 text-xs text-faint">Nothing to change.</p>}
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

function JobProgress({ job }: { job: SyncJob }) {
  return (
    <ul className="space-y-1.5" aria-label="Progress per instance">
      {job.progress.map((p) => {
        const m = STATUS[p.status] ?? STATUS.pending;
        return (
          <li key={p.name} className="flex items-center gap-2 text-sm">
            <m.icon className={cn("size-4 shrink-0", p.status === "running" && "animate-spin", m.tone === "ok" ? "text-ok" : m.tone === "err" ? "text-err" : m.tone === "warn" ? "text-warn" : m.tone === "info" ? "text-info" : "text-faint")} aria-hidden />
            <span className="min-w-0 flex-1 truncate">{p.name}</span>
            <span className="text-xs text-muted">{m.label}</span>
          </li>
        );
      })}
    </ul>
  );
}

// ---- Sync card (shared by Recyclarr and the built-in engine) --------------------------------
export function SyncCard({ src, ro, instances, active, intro, roNote, autoStart, onAutoStarted, extra }: {
  src: SyncSource; ro: boolean; instances: Instance[]; active?: SyncJob | null; intro: React.ReactNode; roNote?: string;
  autoStart?: boolean; onAutoStarted?: () => void; extra?: React.ReactNode;
}) {
  const flow = useSyncFlow(src);
  const st = flow.state;
  const [svc, setSvc] = useState<"all" | Service>("all");
  const [inst, setInst] = useState<string>("");
  const scope: Scope = inst ? { instances: [inst] } : svc === "all" ? {} : { service: svc };
  const choices = instances.filter((i) => svc === "all" || !i.service || i.service === svc);
  useEffect(() => { if (inst && !choices.some((c) => c.name === inst)) setInst(""); }, [svc, inst, choices]);

  // Home widget / command palette: ?sync=1 starts "Sync now".
  useEffect(() => {
    if (autoStart && !ro && st.phase === "idle") {
      onAutoStarted?.();
      flow.syncNow({});
    }
  }, [autoStart, ro, st.phase, flow, onAutoStarted]);

  const res = st.results;
  const changes = res?.total ?? 0;
  return (
    <Card className="p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="flex items-center gap-2 text-sm font-semibold"><Sparkles className="size-4 text-emerald-500" /> Sync TRaSH Guides</h2>
          <p className="mt-1 text-xs text-muted">{intro}</p>
        </div>
      </div>
      <div className="mt-4 flex flex-wrap items-center gap-2">
        <Segmented label="Which apps" value={svc} onChange={(v) => { setSvc(v); setInst(""); }} options={[
          { value: "all", label: "All" }, { value: "sonarr", label: "Sonarr" }, { value: "radarr", label: "Radarr" }]} />
        {choices.length > 0 && (
          <select aria-label="Instance" value={inst} onChange={(e) => setInst(e.target.value)}
            className="h-9 rounded-xl border border-border bg-bg px-3 text-sm">
            <option value="">Every {svc === "all" ? "" : svcName(svc) + " "}instance</option>
            {choices.map((c) => <option key={c.name} value={c.name}>{c.name}{c.service ? ` (${svcName(c.service)})` : ""}</option>)}
          </select>
        )}
        <div className="ms-auto flex gap-2">
          <Button variant="secondary" size="sm" disabled={flow.busy} onClick={() => flow.preview(scope)}><Eye /> Preview changes</Button>
          {!ro && <Button size="sm" disabled={flow.busy} onClick={() => flow.syncNow(scope)}><RefreshCw className={cn(st.phase === "syncing" && "animate-spin")} /> Sync now…</Button>}
        </div>
      </div>
      {ro && <p className="mt-2 text-xs text-faint">{roNote ?? "Read-only: you can preview, but syncing is turned off for this integration."}</p>}
      {extra}
      {active && !flow.busy && (
        <div className="mt-4 rounded-xl border border-border bg-bg-subtle p-3" role="status">
          <p className="mb-2 text-xs font-medium">{active.trigger === "scheduled" ? "A scheduled sync is running" : active.preview ? "A preview is running" : "A sync is running"} · new runs wait for it</p>
          <JobProgress job={active} />
        </div>
      )}
      {(st.phase === "previewing" || st.phase === "syncing") && (
        <div className="mt-4 rounded-xl border border-border bg-bg-subtle p-3" role="status" aria-live="polite">
          <p className="mb-2 flex items-center gap-2 text-sm font-medium"><Loader2 className="size-4 animate-spin" />
            {st.phase === "previewing" ? `Previewing ${scopeLabel(st.scope)}…` : `Syncing ${scopeLabel(st.scope)}…`}
            {st.job?.status === "pending" && <span className="text-xs font-normal text-muted">Waiting for another run to finish</span>}
          </p>
          {st.job && <JobProgress job={st.job} />}
        </div>
      )}
      {st.error && st.phase !== "previewing" && <p className="mt-3 text-sm text-err">{st.error}</p>}
      {res && (st.phase === "review" || st.phase === "done") && (
        <div className="mt-4 space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-sm font-semibold">{st.phase === "review" ? "Preview" : "Sync result"}</h3>
            {st.job && <SyncStatusPill s={st.job.status} />}
            <span className="text-xs text-muted">{st.phase === "review" ? (changes ? `${changes} change${changes === 1 ? "" : "s"} would be made` : "Everything is already in sync") : `${changes} change${changes === 1 ? "" : "s"}`}</span>
            <div className="ms-auto flex gap-2">
              {st.phase === "review" && changes > 0 && !ro && <Button size="sm" onClick={flow.openConfirm}>Apply {changes} change{changes === 1 ? "" : "s"}…</Button>}
              <Button size="sm" variant="ghost" onClick={flow.reset}>Dismiss</Button>
            </div>
          </div>
          <ChangesView results={res} preview={st.phase === "review"} />
        </div>
      )}
      <ConfirmDialog open={st.confirm} onOpenChange={(o) => { if (!o) flow.closeConfirm(); }} wide busy={st.phase === "syncing"}
        title={`Apply ${changes} TRaSH change${changes === 1 ? "" : "s"}?`} confirmLabel="Sync now" onConfirm={flow.confirm}
        description={<>{src.engine} will change {scopeLabel(st.scope)} exactly as previewed below. Removed custom formats are deleted from Sonarr/Radarr along with their scores.</>}>
        {res && <div className="max-h-[50vh] overflow-y-auto pe-1"><ChangesView results={res} preview defaultOpen={false} /></div>}
      </ConfirmDialog>
    </Card>
  );
}

// ---- Status / Sync tab (Recyclarr) ---------------------------------------------------------
export function TrashOverviewTab({ app }: { app: Integration }) {
  const ro = isReadOnly(app);
  const [params, setParams] = useSearchParams();
  const status = useApp<RecyclarrStatus>(app.id, "status", { refetchMs: 30_000 });
  const insts = useApp<Instance[]>(app.id, "instances");
  const src = useMemo(() => recyclarrSource(app.id), [app.id]);
  const active = status.data?.active;
  useApp<RecyclarrStatus>(app.id, "status", { refetchMs: 2000, enabled: !!active });
  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <div className="space-y-4 lg:col-span-2">
        <SyncCard src={src} ro={ro} instances={insts.data ?? []} active={active}
          intro="Recyclarr applies the TRaSH Guides custom formats, scores, quality profiles and sizes in its config to Sonarr and Radarr. Sync now shows a preview first; nothing changes until you confirm."
          autoStart={params.get("sync") === "1"} onAutoStarted={() => setParams((p) => { p.delete("sync"); return p; }, { replace: true })} />
      </div>
      <div className="space-y-4">
        <ScheduleCard status={status.data} loading={status.isLoading} app={app} />
        <ProblemsCard items={status.data?.diagnostics} loading={status.isLoading} />
      </div>
    </div>
  );
}

function ScheduleCard({ status, loading, app }: { status?: RecyclarrStatus; loading: boolean; app: Integration }) {
  if (loading) return <Skeleton className="h-48 rounded-2xl" />;
  const s = status?.schedule;
  const last = status?.last_sync;
  return (
    <Card className="p-5">
      <h2 className="flex items-center gap-2 text-sm font-semibold"><CalendarClock className="size-4" /> Schedule</h2>
      <dl className="mt-3 space-y-2.5 text-sm">
        <div className="flex justify-between gap-3"><dt className="text-muted">Automatic sync</dt><dd>{s?.enabled ? <Pill tone="ok"><CheckCircle2 className="size-3" />On</Pill> : <Pill><Ban className="size-3" />Off</Pill>}</dd></div>
        {s?.enabled && <div className="flex justify-between gap-3"><dt className="text-muted">Runs</dt><dd className="text-end">{describeCron(s.cron)}{s.time_zone && <span className="block text-xs text-faint">{s.time_zone}</span>}</dd></div>}
        {s?.enabled && <div className="flex justify-between gap-3"><dt className="text-muted">Next run</dt><dd className="text-end">{fmtDate(s.next)}<span className="block text-xs text-faint">{until(s.next)}</span></dd></div>}
        <div className="flex justify-between gap-3"><dt className="text-muted">Last sync</dt>
          <dd className="text-end">{last ? <><SyncStatusPill s={last.status} /><span className="mt-0.5 block text-xs text-faint">{timeAgo(last.finished ?? last.created)} · {last.trigger}</span></> : "None yet"}</dd></div>
      </dl>
      <p className="mt-3 text-xs text-faint">The schedule is set in Recyclarr's settings.yml (server.schedule).</p>
      {last && <Link to={`/app/${app.id}/history?id=${last.id}`} className="mt-2 inline-block text-xs text-info hover:underline">View last sync</Link>}
    </Card>
  );
}

function ProblemsCard({ items, loading }: { items?: Diagnostic[]; loading: boolean }) {
  if (loading) return <Skeleton className="h-32 rounded-2xl" />;
  return (
    <Card className="p-5">
      <h2 className="text-sm font-semibold">Config problems</h2>
      {!items?.length ? <p className="mt-2 flex items-center gap-2 text-sm text-muted"><CheckCircle2 className="size-4 text-ok" /> None reported</p> : (
        <ul className="mt-3 space-y-2">
          {items.map((d) => {
            const m = SEV[d.severity] ?? SEV.info;
            return <li key={d.id} className="flex items-start gap-2 text-sm"><m.icon className={cn("mt-0.5 size-4 shrink-0", m.cls)} aria-hidden /><span><span className="sr-only">{m.label}: </span>{d.message}</span></li>;
          })}
        </ul>
      )}
    </Card>
  );
}

// ---- History (shared) ----------------------------------------------------------------------
type HFilter = "all" | "syncs" | "previews" | "problems";
export function SyncHistory({ src, keepText, errorTitle, emptyText }: { src: SyncSource; keepText: string; errorTitle: string; emptyText: string }) {
  const [params] = useSearchParams();
  const [filter, setFilter] = useState<HFilter>("all");
  const [open, setOpen] = useState<string | null>(params.get("id"));
  const key = [...src.key, "jobs-list"];
  const q = useQuery({ queryKey: key, queryFn: () => api<JobList>(src.jobs), refetchInterval: (qq) => (qq.state.data?.active ? 2000 : 15_000) });
  const all = q.data?.items ?? [];
  const items = all.filter((j) => filter === "all" || (filter === "syncs" ? !j.preview : filter === "previews" ? j.preview : ["failed", "partial", "interrupted"].includes(j.status)));
  if (q.isLoading) return <Skeleton className="h-80 rounded-2xl" />;
  if (q.isError) return <EmptyState icon={AlertOctagon} title={errorTitle} action={<Button onClick={() => q.refetch()}>Retry</Button>}>{appErr(q.error)}</EmptyState>;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <Segmented label="Show" value={filter} onChange={setFilter} options={[
          { value: "all", label: <>All <span className="text-faint">{all.length}</span></> },
          { value: "syncs", label: "Syncs" }, { value: "previews", label: "Previews" },
          { value: "problems", label: <>Problems <span className="text-faint">{all.filter((j) => ["failed", "partial", "interrupted"].includes(j.status)).length}</span></> }]} />
        <p className="ms-auto text-xs text-faint">{keepText}</p>
      </div>
      {!items.length ? <EmptyState icon={CalendarClock} title={all.length ? "Nothing matches this filter" : "No runs yet"}>{emptyText}</EmptyState> : (
        <Card className="overflow-hidden">
          <ul className="divide-y divide-border" aria-label="Sync runs">
            {items.map((j) => <HistoryRow key={j.id} src={src} j={j} open={open === j.id} onToggle={() => setOpen(open === j.id ? null : j.id)} />)}
          </ul>
        </Card>
      )}
    </div>
  );
}

export function SyncHistoryTab({ app }: { app: Integration }) {
  const src = useMemo(() => recyclarrSource(app.id), [app.id]);
  return <SyncHistory src={src} keepText="Recyclarr keeps the last 50 runs." errorTitle="Couldn't load Recyclarr's sync history"
    emptyText="Runs appear here after a preview, a sync, or Recyclarr's scheduled sync." />;
}

function HistoryRow({ src, j, open, onToggle }: { src: SyncSource; j: SyncJob; open: boolean; onToggle: () => void }) {
  const done = ["succeeded", "partial", "failed", "interrupted"].includes(j.status);
  const res = useQuery({ queryKey: [...src.key, "results", j.id], queryFn: () => api<JobResults>(src.results(j.id)), enabled: open && done, staleTime: Infinity });
  const d = duration(j);
  return (
    <li data-job={j.id}>
      <button type="button" onClick={onToggle} aria-expanded={open} className="flex w-full flex-wrap items-center gap-3 px-4 py-3 text-start hover:bg-fg/[0.02]">
        <ChevronDown className={cn("size-4 shrink-0 text-faint transition-transform", !open && "-rotate-90 rtl:rotate-90")} />
        <span className="min-w-0 flex-1">
          <span className="font-medium">{j.preview ? "Preview" : "Sync"}</span>
          <span className="text-muted"> · {j.instances.join(", ") || "all instances"}</span>
          <span className="block text-xs text-faint">{j.trigger === "scheduled" ? "Scheduled" : "Manual"} · {fmtDate(j.finished ?? j.created)}{d ? ` · took ${d}` : ""}</span>
        </span>
        <SyncStatusPill s={j.status} />
      </button>
      {open && (
        <div className="border-t border-border bg-bg-subtle/50 px-4 py-3">
          {j.status === "skipped" ? <p className="text-sm text-muted">{j.skipped_because ?? "Skipped because another run was active when this scheduled sync came due."}</p>
            : !done ? <JobProgress job={j} />
            : res.isLoading ? <Skeleton className="h-24 rounded-xl" />
            : res.isError ? <p className="text-sm text-err">{appErr(res.error)}</p>
            : res.data ? <ChangesView results={res.data} preview={j.preview} /> : null}
        </div>
      )}
    </li>
  );
}

// ---- Templates tab -------------------------------------------------------------------------
export function TemplatesTab({ app }: { app: Integration }) {
  const [svc, setSvc] = useState<Service>("radarr");
  const [open, setOpen] = useState<string | null>(null);
  const q = useApp<Template[]>(app.id, "templates");
  const items = (q.data ?? []).filter((t) => t.service === svc);
  return (
    <div className="space-y-4">
      <Card className="p-4 text-sm text-muted">
        <p><strong className="font-medium text-fg">Starter configs, generated by Recyclarr from the TRaSH Guides.</strong> To use one, copy it into a <code className="rounded bg-fg/10 px-1 font-mono text-xs">.yml</code> file in Recyclarr's <code className="rounded bg-fg/10 px-1 font-mono text-xs">configs</code> folder, fill in your instance's <code className="rounded bg-fg/10 px-1 font-mono text-xs">base_url</code> and <code className="rounded bg-fg/10 px-1 font-mono text-xs">api_key</code>, then restart Recyclarr. ArrHub can't edit Recyclarr's config (its API is read-only for config).</p>
      </Card>
      <Segmented label="Service" value={svc} onChange={(v) => { setSvc(v); setOpen(null); }} options={[
        { value: "radarr", label: <>Radarr <span className="text-faint">{(q.data ?? []).filter((t) => t.service === "radarr").length}</span></> },
        { value: "sonarr", label: <>Sonarr <span className="text-faint">{(q.data ?? []).filter((t) => t.service === "sonarr").length}</span></> }]} />
      {q.isLoading ? <Skeleton className="h-64 rounded-2xl" />
        : q.isError ? <EmptyState icon={AlertOctagon} title="Couldn't load templates" action={<Button onClick={() => q.refetch()}>Retry</Button>}>{appErr(q.error)}</EmptyState>
        : !items.length ? <EmptyState icon={FileCode2} title={`No ${svcName(svc)} templates`}>Recyclarr builds templates from the TRaSH Guides it has downloaded.</EmptyState>
        : (
          <Card className="overflow-hidden">
            <ul className="divide-y divide-border" aria-label={`${svcName(svc)} templates`}>
              {items.map((t) => <TemplateRow key={t.id} app={app} t={t} open={open === t.id} onToggle={() => setOpen(open === t.id ? null : t.id)} />)}
            </ul>
          </Card>
        )}
    </div>
  );
}

function TemplateRow({ app, t, open, onToggle }: { app: Integration; t: Template; open: boolean; onToggle: () => void }) {
  const y = useApp<{ id: string; yaml: string }>(app.id, `templates/${encodeURIComponent(t.id)}`, { enabled: open });
  const copy = async () => {
    try { await navigator.clipboard.writeText(y.data?.yaml ?? ""); toast.success("Template copied", { description: t.profile }); }
    catch { toast.error("Couldn't copy", { description: "Your browser blocked clipboard access. Select the text instead." }); }
  };
  const download = () => {
    const url = URL.createObjectURL(new Blob([y.data?.yaml ?? ""], { type: "application/yaml" }));
    const a = document.createElement("a"); a.href = url; a.download = `${t.id}.yml`; a.click(); URL.revokeObjectURL(url);
  };
  return (
    <li>
      <div className="flex flex-wrap items-center gap-3 px-4 py-3">
        <button type="button" onClick={onToggle} aria-expanded={open} className="flex min-w-0 flex-1 items-center gap-3 text-start">
          <ChevronDown className={cn("size-4 shrink-0 text-faint transition-transform", !open && "-rotate-90 rtl:rotate-90")} />
          <span className="min-w-0"><span className="font-medium">{t.profile}</span><span className="block truncate font-mono text-xs text-faint">{t.id}</span></span>
        </button>
        {t.trash_url && <a href={t.trash_url} target="_blank" rel="noreferrer" className="text-xs text-info hover:underline">TRaSH guide</a>}
      </div>
      {open && (
        <div className="border-t border-border bg-bg-subtle/50 px-4 py-3">
          {y.isLoading ? <Skeleton className="h-40 rounded-xl" /> : y.isError ? <p className="text-sm text-err">{appErr(y.error)}</p> : (
            <>
              <div className="mb-2 flex gap-2">
                <Button size="sm" variant="secondary" onClick={copy}><Clipboard /> Copy</Button>
                <Button size="sm" variant="ghost" onClick={download}><Download /> Download</Button>
              </div>
              <pre className="max-h-96 overflow-auto rounded-xl border border-border bg-bg p-3 font-mono text-xs leading-relaxed" dir="ltr" aria-label={`${t.profile} YAML`}>{y.data?.yaml}</pre>
            </>
          )}
        </div>
      )}
    </li>
  );
}

// ---- Custom formats tab --------------------------------------------------------------------
export function CustomFormatsTab({ app }: { app: Integration }) {
  const ro = isReadOnly(app);
  const qc = useQueryClient();
  const insts = useApp<Instance[]>(app.id, "instances");
  const [inst, setInst] = useState("");
  const [search, setSearch] = useState("");
  const [del, setDel] = useState<{ id: number; name: string } | null>(null);
  useEffect(() => { if (!inst && insts.data?.length) setInst(insts.data[0].name); }, [inst, insts.data]);
  const q = useApp<{ items: { id: number; name: string }[] }>(app.id, `custom-formats?instance=${encodeURIComponent(inst)}`, { enabled: !!inst });
  const items = useMemo(() => (q.data?.items ?? []).filter((c) => c.name.toLowerCase().includes(search.toLowerCase())), [q.data, search]);
  const m = useMutation({
    mutationFn: (c: { id: number; name: string }) => api(`/api/apps/${app.id}/custom-formats/delete`, { method: "POST", json: { instance: inst, id: c.id, name: c.name } }),
    onSuccess: (_r, c) => { toast.success("Custom format deleted", { description: `${c.name} · ${inst}` }); setDel(null); qc.invalidateQueries({ queryKey: ["app", app.id] }); },
    onError: (e) => toast.error("Couldn't delete the custom format", { description: appErr(e) }),
  });
  if (insts.isLoading) return <Skeleton className="h-64 rounded-2xl" />;
  if (!insts.data?.length) return <EmptyState icon={Sparkles} title="No instances known yet">Recyclarr's API doesn't list its instances. Run a preview on the Status tab once, and ArrHub will learn them from the result.</EmptyState>;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <select aria-label="Instance" value={inst} onChange={(e) => setInst(e.target.value)} className="h-9 rounded-xl border border-border bg-bg px-3 text-sm">
          {insts.data.map((i) => <option key={i.name} value={i.name}>{i.name}{i.service ? ` (${svcName(i.service)})` : ""}</option>)}
        </select>
        <div className="relative ms-auto min-w-56">
          <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-faint" />
          <Input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Filter custom formats" aria-label="Filter custom formats" className="ps-9" />
        </div>
      </div>
      <p className="text-xs text-faint">Every custom format in {inst}, including ones Recyclarr doesn't manage. Deleting one also removes its scores from every quality profile; if it's in your Recyclarr config, the next sync creates it again.</p>
      {q.isLoading ? <Skeleton className="h-64 rounded-2xl" />
        : q.isError ? <EmptyState icon={AlertOctagon} title={`Couldn't load ${inst}'s custom formats`} action={<Button onClick={() => q.refetch()}>Retry</Button>}>{appErr(q.error)}</EmptyState>
        : !items.length ? <EmptyState icon={FileCode2} title={search ? "Nothing matches" : "No custom formats"} />
        : (
          <Card className="overflow-hidden">
            <ul className="divide-y divide-border" aria-label={`${inst} custom formats`}>
              {items.map((c) => (
                <li key={c.id} className="flex items-center gap-3 px-4 py-2.5 text-sm">
                  <span className="min-w-0 flex-1 truncate">{c.name}</span>
                  <span className="font-mono text-xs text-faint">#{c.id}</span>
                  {!ro && <Button size="icon-sm" variant="ghost" aria-label={`Delete ${c.name}`} onClick={() => setDel(c)}><Trash2 /></Button>}
                </li>
              ))}
            </ul>
          </Card>
        )}
      <ConfirmDialog open={!!del} onOpenChange={(o) => { if (!o) setDel(null); }} destructive confirmText={del?.name} busy={m.isPending}
        title={`Delete ${del?.name}?`} confirmLabel="Delete custom format" onConfirm={() => del && m.mutate(del)}
        diff={del ? [{ field: inst, from: del.name, to: "Deleted, with its scores in every profile" }] : undefined}
        description="This deletes the custom format in Sonarr/Radarr. It can't be undone from ArrHub." />
    </div>
  );
}
