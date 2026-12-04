import { useEffect, useState } from "react";
import { Link, Navigate, Route, Routes, useNavigate, useSearchParams } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import {
  AlertTriangle, Ban, CalendarClock, CheckCircle2, CloudDownload, ExternalLink, GitCommitHorizontal, Loader2, Plus, PowerOff,
  Settings2, Sparkles, XCircle,
} from "lucide-react";
import { api } from "@/lib/api";
import { appErr } from "@/lib/apps";
import { builtinSource } from "@/lib/trash";
import { shortSha, trashKey, useTrashOverview, type Engine, type TrashOverview } from "@/lib/trashBuiltin";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { Segmented } from "@/components/ui/segmented";
import { RouteTabs } from "@/components/ui/tabs";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Pill } from "@/components/widgets/primitives";
import { EmptyState } from "@/components/States";
import { RecyclarrSetup } from "@/pages/Placeholders";
import { SyncCard, SyncHistory, SyncStatusPill } from "@/pages/apps/recyclarr/RecyclarrTabs";
import { ProfilesTab, SelectionEditor } from "./SelectionEditor";
import { timeAgo } from "@/lib/utils";

const ENGINE_LABEL: Record<Engine, string> = { builtin: "Built-in", recyclarr: "Recyclarr", off: "Off" };
const ENGINE_TEXT: Record<Engine, string> = {
  builtin: "ArrHub downloads the TRaSH Guides from GitHub and applies them to Sonarr/Radarr itself, daily and on demand.",
  recyclarr: "Recyclarr (in its own LXC) applies the TRaSH Guides from its own config; ArrHub previews, syncs and shows its history.",
  off: "Nothing syncs TRaSH Guides from ArrHub.",
};

/** Tools → TRaSH Profiles. One global engine (D33): built-in, Recyclarr, or off. */
export function TrashPage() {
  const ov = useTrashOverview();
  const qc = useQueryClient();
  const [want, setWant] = useState<Engine | null>(null);
  const setEngine = useMutation({
    mutationFn: (engine: Engine) => api("/api/trash/engine", { method: "PUT", json: { engine } }),
    onSuccess: (_, e) => { toast.success(`TRaSH engine: ${ENGINE_LABEL[e]}`); setWant(null); qc.invalidateQueries({ queryKey: trashKey }); },
    onError: (e) => toast.error("Couldn't change the engine", { description: appErr(e) }),
  });
  if (ov.isLoading) return <div className="space-y-4"><Skeleton className="h-16 w-full rounded-2xl" /><Skeleton className="h-72 w-full rounded-2xl" /></div>;
  if (ov.isError || !ov.data) return <EmptyState icon={XCircle} title="Couldn't load TRaSH settings" action={<Button onClick={() => ov.refetch()}>Retry</Button>}>{appErr(ov.error)}</EmptyState>;
  const d = ov.data;
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-semibold tracking-tight"><Sparkles className="size-5 text-emerald-500" /> TRaSH Profiles</h1>
          <p className="mt-1 max-w-2xl text-sm text-muted">{ENGINE_TEXT[d.engine]}</p>
        </div>
        <div className="flex flex-col items-end gap-1">
          <Segmented label="TRaSH engine" value={d.engine} onChange={(v) => v !== d.engine && setWant(v)}
            options={(["builtin", "recyclarr", "off"] as Engine[]).map((e) => ({ value: e, label: ENGINE_LABEL[e] }))} />
          <span className="text-xs text-faint">Only the selected engine can sync</span>
        </div>
      </div>
      {d.engine === "builtin" ? <Builtin d={d} /> : d.engine === "recyclarr" ? <RecyclarrEngine d={d} /> : (
        <EmptyState icon={PowerOff} title="TRaSH sync is off">Pick <strong>Built-in</strong> to let ArrHub apply the TRaSH Guides itself, or <strong>Recyclarr</strong> to use your Recyclarr LXC.</EmptyState>
      )}
      <ConfirmDialog open={!!want} onOpenChange={(o) => { if (!o) setWant(null); }} busy={setEngine.isPending}
        title={`Switch the TRaSH engine to ${want ? ENGINE_LABEL[want] : ""}?`} confirmLabel="Switch engine" onConfirm={() => want && setEngine.mutate(want)}
        diff={[{ field: "TRaSH engine", from: ENGINE_LABEL[d.engine], to: want ? ENGINE_LABEL[want] : "" }]}
        description={<>
          {want ? ENGINE_TEXT[want] : ""} Nothing in Sonarr/Radarr changes by switching.
          {want === "builtin" && d.recyclarr?.schedule_enabled && <span className="mt-2 block text-warn">Recyclarr's own schedule is still on. Turn it off in Recyclarr's settings.yml, or both will keep overwriting each other.</span>}
          {want !== "builtin" && d.engine === "builtin" && <span className="mt-2 block">ArrHub's daily TRaSH sync stops. Your profile choices are kept.</span>}
        </>} />
    </div>
  );
}

function RecyclarrEngine({ d }: { d: TrashOverview }) {
  const [params] = useSearchParams();
  if (!d.recyclarr) return <RecyclarrSetup />;
  if (params.get("sync") === "1") return <Navigate to={`/app/${d.recyclarr.id}/status?sync=1`} replace />;
  return (
    <Card className="flex flex-wrap items-center gap-4 p-5">
      <span className="grid size-10 place-items-center rounded-xl bg-emerald-500/10 text-emerald-500"><Sparkles className="size-5" /></span>
      <div className="min-w-0 flex-1">
        <h2 className="font-semibold">{d.recyclarr.name} syncs TRaSH Guides</h2>
        <p className="text-sm text-muted">Preview, sync, run history, templates and custom formats are on Recyclarr's page.</p>
      </div>
      <Button asChild variant="primary"><Link to={`/app/${d.recyclarr.id}`}>Open {d.recyclarr.name}</Link></Button>
    </Card>
  );
}

// ---- built-in engine ------------------------------------------------------------------------
function Builtin({ d }: { d: TrashOverview }) {
  return (
    <div className="space-y-6">
      <RouteTabs layoutId="tabs-trash" tabs={[{ to: "/tools/trash/sync", label: "Sync" }, { to: "/tools/trash/profiles", label: "Profiles" }, { to: "/tools/trash/history", label: "History" }]} />
      <Routes>
        <Route index element={<Navigate to={`sync${location.search}`} replace />} />
        <Route path="sync" element={<SyncTab d={d} />} />
        <Route path="profiles" element={<ProfilesTab d={d} />} />
        <Route path="profiles/:iid" element={<SelectionEditor d={d} />} />
        <Route path="history" element={<SyncHistory src={builtinSource} keepText="ArrHub keeps the last 100 runs." errorTitle="Couldn't load the TRaSH run history"
          emptyText="Runs appear here after a preview, a sync, or the daily automatic sync." />} />
        <Route path="*" element={<Navigate to="sync" replace />} />
      </Routes>
    </div>
  );
}

function SyncTab({ d }: { d: TrashOverview }) {
  const [params, setParams] = useSearchParams();
  const configured = d.instances.filter((i) => i.selection?.enabled && (i.selection.profiles.length || i.selection.quality_size || i.selection.naming));
  const allRo = configured.length > 0 && configured.every((i) => i.read_only);
  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <div className="space-y-4 lg:col-span-2">
        {d.recyclarr?.schedule_enabled && (
          <p className="flex items-start gap-2 rounded-xl border border-warn/30 bg-warn/[0.06] p-3 text-sm" role="alert">
            <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warn" />
            <span><strong>Recyclarr's own schedule is still on.</strong> It will keep applying its config and undo ArrHub's changes. Turn off <code className="font-mono text-xs">server.schedule</code> in Recyclarr's settings.yml.</span>
          </p>
        )}
        {!d.guide.available ? <GuideMissing d={d} /> : !configured.length ? (
          <EmptyState icon={Settings2} title={d.instances.length ? "Choose TRaSH profiles first" : "Add Sonarr or Radarr first"}
            action={d.instances.length ? <Button asChild variant="primary"><Link to="/tools/trash/profiles">Choose profiles</Link></Button>
              : <Button asChild variant="primary"><Link to="/settings/integrations"><Plus /> Add an app</Link></Button>}>
            Pick which TRaSH quality profiles, quality sizes and naming each Sonarr/Radarr should get. Nothing changes until you preview and confirm.
          </EmptyState>
        ) : (
          <SyncCard src={builtinSource} ro={allRo} roNote="All configured instances are read-only in ArrHub: you can preview, but not sync."
            instances={configured.map((i) => ({ name: i.name, service: i.service }))} active={d.active}
            intro="ArrHub applies the TRaSH Guides custom formats, scores, quality profiles, sizes and naming you chose to Sonarr and Radarr. Sync now shows a preview first; nothing changes until you confirm."
            autoStart={params.get("sync") === "1"} onAutoStarted={() => setParams((p) => { p.delete("sync"); return p; }, { replace: true })} />
        )}
      </div>
      <div className="space-y-4">
        <ScheduleCard d={d} />
        <GuideCard d={d} />
      </div>
    </div>
  );
}

function useRefreshGuides() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api<{ commit: string | null }>("/api/trash/guides/refresh", { method: "POST" }),
    onSuccess: (r) => { toast.success("TRaSH Guides are up to date", { description: `Version ${shortSha(r.commit)}` }); qc.invalidateQueries({ queryKey: trashKey }); },
    onError: (e) => toast.error("Couldn't update the TRaSH Guides", { description: appErr(e) }),
  });
}

function GuideMissing({ d }: { d: TrashOverview }) {
  const refresh = useRefreshGuides();
  return (
    <EmptyState icon={CloudDownload} title="Download the TRaSH Guides"
      action={<Button variant="primary" onClick={() => refresh.mutate()} disabled={refresh.isPending}>{refresh.isPending ? <Loader2 className="animate-spin" /> : <CloudDownload />} Download now</Button>}>
      ArrHub needs a copy of the guides from {d.guide.source} (about 1,000 small JSON files). This needs internet access from the ArrHub LXC; afterwards ArrHub keeps working from its saved copy if GitHub can't be reached.
      {d.guide.last_error && <span className="mt-2 block text-err">Last attempt: {d.guide.last_error}</span>}
    </EmptyState>
  );
}

function GuideCard({ d }: { d: TrashOverview }) {
  const refresh = useRefreshGuides();
  const g = d.guide;
  return (
    <Card className="p-5">
      <h2 className="flex items-center gap-2 text-sm font-semibold"><GitCommitHorizontal className="size-4" /> TRaSH Guides data</h2>
      <dl className="mt-3 space-y-2.5 text-sm">
        <div className="flex justify-between gap-3"><dt className="text-muted">Version</dt><dd className="text-end font-mono text-xs">{g.available ? shortSha(g.commit) : "Not downloaded"}
          {g.commit_date && <span className="block font-sans text-faint">{new Date(g.commit_date).toLocaleDateString()}</span>}</dd></div>
        <div className="flex justify-between gap-3"><dt className="text-muted">Last checked</dt><dd className="text-end">{g.checked_at ? timeAgo(g.checked_at) : "Never"}</dd></div>
        {g.counts && <div className="flex justify-between gap-3"><dt className="text-muted">Profiles</dt><dd className="text-end">{g.counts.radarr.profiles} Radarr · {g.counts.sonarr.profiles} Sonarr</dd></div>}
        {g.counts && <div className="flex justify-between gap-3"><dt className="text-muted">Custom formats</dt><dd className="text-end">{g.counts.radarr.custom_formats} Radarr · {g.counts.sonarr.custom_formats} Sonarr</dd></div>}
      </dl>
      {g.last_error && (
        <p className="mt-3 flex items-start gap-2 text-xs text-err"><XCircle className="mt-px size-3.5 shrink-0" />
          <span>Last check failed{g.last_error_at ? ` ${timeAgo(g.last_error_at)}` : ""}: {g.last_error}{g.available ? " Using the saved copy." : ""}</span></p>
      )}
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Button size="sm" variant="secondary" onClick={() => refresh.mutate()} disabled={refresh.isPending}>{refresh.isPending ? <Loader2 className="animate-spin" /> : <CloudDownload />} Check for updates</Button>
        <a href={`https://${g.source}`} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs text-info hover:underline">{g.source} <ExternalLink className="size-3" /></a>
      </div>
    </Card>
  );
}

function ScheduleCard({ d }: { d: TrashOverview }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [time, setTime] = useState(d.schedule.time);
  useEffect(() => setTime(d.schedule.time), [d.schedule.time]);
  const save = useMutation({
    mutationFn: (v: { enabled: boolean; time: string }) => api("/api/trash/schedule", { method: "PUT", json: v }),
    onSuccess: (_, v) => { toast.success(v.enabled ? `Daily TRaSH sync at ${v.time}` : "Daily TRaSH sync turned off"); qc.invalidateQueries({ queryKey: trashKey }); },
    onError: (e) => toast.error("Couldn't save the schedule", { description: appErr(e) }),
  });
  const s = d.schedule;
  const last = d.last_sync;
  return (
    <Card className="p-5">
      <h2 className="flex items-center gap-2 text-sm font-semibold"><CalendarClock className="size-4" /> Daily automatic sync</h2>
      <div className="mt-3 flex items-center justify-between gap-3 text-sm">
        <label htmlFor="trash-sched" className="text-muted">Apply guide updates daily</label>
        <span className="flex items-center gap-2">{s.enabled ? <Pill tone="ok"><CheckCircle2 className="size-3" />On</Pill> : <Pill><Ban className="size-3" />Off</Pill>}
          <Switch id="trash-sched" checked={s.enabled} disabled={save.isPending} onCheckedChange={(v) => save.mutate({ enabled: v, time })} /></span>
      </div>
      <form className="mt-3 flex items-end gap-2" onSubmit={(e) => { e.preventDefault(); save.mutate({ enabled: s.enabled, time }); }}>
        <label className="flex-1 text-sm"><span className="text-muted">Time ({s.time_zone})</span>
          <Input type="time" value={time} onChange={(e) => setTime(e.target.value)} required className="mt-1" aria-label="Sync time" /></label>
        <Button size="sm" variant="secondary" type="submit" disabled={time === s.time || save.isPending}>Save</Button>
      </form>
      <dl className="mt-3 space-y-2.5 text-sm">
        {s.enabled && <div className="flex justify-between gap-3"><dt className="text-muted">Next run</dt><dd className="text-end">{s.next ? new Date(s.next).toLocaleString() : "–"}</dd></div>}
        <div className="flex justify-between gap-3"><dt className="text-muted">Last sync</dt>
          <dd className="text-end">{last ? <><SyncStatusPill s={last.status} /><span className="mt-0.5 block text-xs text-faint">{timeAgo(last.finished ?? last.created)} · {last.trigger}</span></> : "None yet"}</dd></div>
      </dl>
      <p className="mt-3 text-xs text-faint">Scheduled runs apply your saved choices without asking and raise an alert if anything fails.</p>
      {last && <button type="button" onClick={() => navigate(`/tools/trash/history?id=${last.id}`)} className="mt-2 text-xs text-info hover:underline">View last sync</button>}
    </Card>
  );
}
