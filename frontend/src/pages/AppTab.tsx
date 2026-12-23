import { Link, Navigate, Route, Routes, useParams } from "react-router-dom";
import { Construction, ExternalLink, RefreshCw, Settings2 } from "lucide-react";
import { useCatalog, useConnectorMap, useLiveIntegrations, useRecheck } from "@/lib/queries";
import type { Capabilities, Integration } from "@/lib/types";
import { AppIcon } from "@/components/AppIcon";
import { StatusPill } from "@/components/Status";
import { ConnectionError, EmptyState } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { RouteTabs } from "@/components/ui/tabs";
import { Skeleton } from "@/components/ui/skeleton";
import { cn, formatBytes, timeAgo } from "@/lib/utils";
import { isReadOnly } from "@/lib/apps";
import { useHome } from "@/lib/home";
import { Cpu, Lock, MemoryStick } from "lucide-react";
import { ArrStatusTab, ArrLogsTab } from "./apps/arr/StatusTab";
import { ArrQueueTab } from "./apps/arr/QueueTab";
import { ArrLibraryTab } from "./apps/arr/LibraryTab";
import { ArrActionsMenu } from "./apps/arr/ActionsMenu";
import { ArrManualImportTab } from "./apps/arr/ManualImportTab";
import { ArrSettingsTab } from "./apps/arr/SettingsTab";
import { DownloadsTab } from "./apps/downloads/DownloadsTab";
import { HistoryTab } from "./apps/downloads/HistoryTab";
import { IndexersTab } from "./apps/prowlarr/IndexersTab";
import { StatsTab } from "./apps/prowlarr/StatsTab";
import { LinkedAppsTab } from "./apps/prowlarr/LinkedAppsTab";
import { InfoStatusTab } from "./apps/InfoStatusTab";
import { NowPlayingTab } from "./apps/media/NowPlayingTab";
import { LibrariesTab } from "./apps/media/LibrariesTab";
import { TasksTab } from "./apps/media/TasksTab";
import { ServerLogsTab } from "./apps/media/ServerLogsTab";
import { RequestsTab } from "./apps/seerr/RequestsTab";
import { UsersTab } from "./apps/seerr/UsersTab";
import { SeerrRecentTab } from "./apps/seerr/RecentTab";
import { NodeTab } from "./apps/proxmox/NodeTab";
import { GuestsTab } from "./apps/proxmox/GuestsTab";
import { PveTasksTab } from "./apps/proxmox/TasksTab";
import { RestartLxcButton } from "./apps/proxmox/RestartLxcButton";
import { BazarrStatusTab, SubtitleHistoryTab, WantedTab } from "./apps/bazarr/BazarrTabs";
import { LingarrMediaTab, LingarrStatsTab, LiveLogsTab, TranslationJobsTab } from "./apps/lingarr/LingarrTabs";
import { CustomFormatsTab, SyncHistoryTab, TemplatesTab, TrashOverviewTab } from "./apps/recyclarr/RecyclarrTabs";

/** Sub-tabs are derived from connector capabilities, never hardcoded per app. */
const TAB_DEFS: { cap: keyof Capabilities; path: string; label: string }[] = [
  { cap: "has_status", path: "status", label: "Status" },
  { cap: "has_sessions", path: "now-playing", label: "Now Playing" },
  { cap: "has_requests", path: "requests", label: "Requests" },
  { cap: "has_subtitles", path: "wanted", label: "Wanted" },
  { cap: "has_translations", path: "jobs", label: "Translations" },
  { cap: "has_queue", path: "queue", label: "Queue" },
  { cap: "has_history", path: "history", label: "History" },
  { cap: "has_manual_import", path: "manual-import", label: "Manual Import" },
  { cap: "has_library", path: "library", label: "Library" },
  { cap: "has_indexers", path: "indexers", label: "Indexers" },
  { cap: "has_stats", path: "stats", label: "Stats" },
  { cap: "has_linked_apps", path: "apps", label: "Apps" },
  { cap: "has_users", path: "users", label: "Users" },
  { cap: "has_power_actions", path: "guests", label: "Containers & VMs" },
  { cap: "has_templates", path: "templates", label: "Templates" },
  { cap: "has_custom_formats", path: "custom-formats", label: "Custom formats" },
  { cap: "has_tasks", path: "tasks", label: "Tasks" },
  { cap: "has_settings", path: "settings", label: "Settings" },
  { cap: "has_logs", path: "logs", label: "Logs" },
];

const STAGE: Record<string, number> = {
  sonarr: 3, radarr: 3, qbittorrent: 5, sabnzbd: 5, prowlarr: 6, seerr: 7, jellyfin: 7, plex: 7, proxmox: 9, bazarr: 10, lingarr: 10, recyclarr: 11,
};
/** Tabs that arrive in a later stage than the app's main stage. */
const TAB_STAGE: Record<string, number> = { settings: 12 };

type TabComponent = (p: { app: Integration }) => React.ReactNode;
/** Implemented views per app type. Anything missing shows an honest "coming in Stage N" state. */
const TAB_COMPONENTS: Record<string, Partial<Record<string, TabComponent>> | undefined> = {
  sonarr: { status: ArrStatusTab, queue: ArrQueueTab, "manual-import": ArrManualImportTab, library: ArrLibraryTab, settings: ArrSettingsTab, logs: ArrLogsTab },
  radarr: { status: ArrStatusTab, queue: ArrQueueTab, "manual-import": ArrManualImportTab, library: ArrLibraryTab, settings: ArrSettingsTab, logs: ArrLogsTab },
  qbittorrent: { queue: DownloadsTab, settings: ArrSettingsTab },
  seerr: { status: InfoStatusTab, requests: RequestsTab, library: SeerrRecentTab, users: UsersTab, settings: ArrSettingsTab },
  jellyfin: { status: InfoStatusTab, "now-playing": NowPlayingTab, library: LibrariesTab, tasks: TasksTab, settings: ArrSettingsTab, logs: ServerLogsTab },
  plex: { status: InfoStatusTab, "now-playing": NowPlayingTab, library: LibrariesTab, tasks: TasksTab, settings: ArrSettingsTab },
  prowlarr: { status: ArrStatusTab, indexers: IndexersTab, stats: StatsTab, apps: LinkedAppsTab, settings: ArrSettingsTab, logs: ArrLogsTab },
  sabnzbd: { queue: DownloadsTab, history: HistoryTab, settings: ArrSettingsTab },
  proxmox: { status: NodeTab, guests: GuestsTab, tasks: PveTasksTab },
  bazarr: { status: BazarrStatusTab, wanted: WantedTab, history: SubtitleHistoryTab, tasks: TasksTab, settings: ArrSettingsTab, logs: ArrLogsTab },
  lingarr: { status: InfoStatusTab, jobs: TranslationJobsTab, library: LingarrMediaTab, stats: LingarrStatsTab, tasks: TasksTab, settings: ArrSettingsTab, logs: LiveLogsTab },
  recyclarr: { status: TrashOverviewTab, history: SyncHistoryTab, templates: TemplatesTab, "custom-formats": CustomFormatsTab },
};
const HEADER_ACTIONS: Partial<Record<string, TabComponent>> = { sonarr: ArrActionsMenu, radarr: ArrActionsMenu, prowlarr: ArrActionsMenu };

export function tabsFor(caps: Capabilities | undefined) {
  return caps ? TAB_DEFS.filter((t) => caps[t.cap]) : TAB_DEFS.slice(0, 1);
}

export function AppTabPage() {
  const { id } = useParams();
  const { data, isLoading } = useLiveIntegrations();
  const metaMap = useConnectorMap();
  const catalog = useCatalog();
  // Wait for the catalog too: sub-routes are generated from connector capabilities, and rendering
  // them early (status only) would send deep links like /queue to the catch-all redirect.
  if (isLoading || catalog.isLoading) return <div className="space-y-4"><Skeleton className="h-16 w-full rounded-2xl" /><Skeleton className="h-64 w-full rounded-2xl" /></div>;
  const app = data?.find((i) => String(i.id) === id);
  if (!app) {
    return <EmptyState icon={Settings2} title="This app isn't configured" action={<Button asChild variant="primary"><Link to="/settings/integrations">Go to Integrations</Link></Button>}>It may have been removed. Apps appear here once they're added in Settings.</EmptyState>;
  }
  const meta = metaMap[app.type];
  const tabs = tabsFor(meta?.capabilities);
  return (
    <div className="space-y-6">
      <Header app={app} icon={meta?.icon ?? ""} typeName={meta?.name ?? app.type} all={data ?? []} webUi={meta?.has_web_ui !== false} />
      <RouteTabs layoutId={`tabs-${app.id}`} tabs={tabs.map((t) => ({ to: `/app/${app.id}/${t.path}`, label: t.label }))} />
      <Routes>
        <Route index element={<Navigate to={`/app/${app.id}/status`} replace />} />
        {tabs.map((t) => {
          const Comp = TAB_COMPONENTS[app.type]?.[t.path] ?? (t.path === "status" ? StatusTab : null);
          const bad = app.status.state === "error" || app.status.state === "offline";
          return (
            <Route key={t.path} path={t.path} element={
              Comp && (t.path === "status" || !bad) ? <Comp app={app} /> : Comp ? <StatusTab app={app} /> : (
                <EmptyState icon={Construction} title={`${t.label} is on the way`} action={<Button variant="secondary" asChild><a href={app.native_url} target="_blank" rel="noreferrer"><ExternalLink /> Open {meta?.name}</a></Button>}>
                  This view is planned for Stage {TAB_STAGE[t.path] ?? STAGE[app.type] ?? "later"} of the build. Until then, use {meta?.name}'s own interface.
                </EmptyState>
              )
            } />
          );
        })}
        <Route path="*" element={<Navigate to={`/app/${app.id}/status`} replace />} />
      </Routes>
    </div>
  );
}

function Header({ app, icon, typeName, all, webUi }: { app: Integration; icon: string; typeName: string; all: Integration[]; webUi: boolean }) {
  const recheck = useRecheck();
  const home = useHome(30);
  const lxc = home.data?.widgets[String(app.id)]?.lxc;
  const Actions = HEADER_ACTIONS[app.type];
  const healthy = app.status.state === "online";
  return (
    <div className="flex flex-wrap items-center gap-4">
      <AppIcon icon={icon} accent={app.accent} size="lg" />
      <div className="min-w-0 flex-1 sm:min-w-72">
        <div className="flex flex-wrap items-center gap-2">
          <h1 className="truncate text-2xl font-semibold tracking-tight">{app.name}</h1>
          <StatusPill status={app.status} />
        </div>
        <p className="mt-0.5 text-sm text-muted">
          {typeName}{app.status.version ? ` · v${app.status.version}` : ""} · {app.host}:{app.port}{app.url_base}
        </p>
        <div className="mt-1.5 flex flex-wrap gap-2 empty:hidden">
          {lxc && (
            <span className="inline-flex items-center gap-2 rounded-lg border border-border bg-card px-2 py-0.5 text-xs tabular text-muted" title={`Proxmox ${lxc.type} ${lxc.vmid} · ${lxc.status}`}>
              <span className="font-medium text-fg">{lxc.type.toUpperCase()} {lxc.vmid}</span>
              <span className="flex items-center gap-1"><Cpu className="size-3" />{lxc.cpu}%</span>
              <span className="flex items-center gap-1"><MemoryStick className="size-3" />{formatBytes(lxc.mem, 0)} / {formatBytes(lxc.maxmem, 0)}</span>
              <span className={lxc.status === "running" ? "text-ok" : "text-err"}>{lxc.status}</span>
            </span>
          )}
          {isReadOnly(app) && <span className="inline-flex items-center gap-1 rounded-lg border border-border px-2 py-0.5 text-xs text-muted"><Lock className="size-3" /> Read-only</span>}
        </div>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button variant="ghost" size="sm" onClick={() => recheck.mutate(app.id)} disabled={recheck.isPending} aria-label="Re-check now">
          <RefreshCw className={cn(recheck.isPending && "animate-spin")} /> Re-check
        </Button>
        <Button variant="ghost" size="sm" asChild><Link to={`/settings/integrations?edit=${app.id}`}><Settings2 /> Edit</Link></Button>
        {lxc?.proxmox_id != null && <RestartLxcButton app={app} lxc={lxc} proxmox={all.find((i) => i.id === lxc.proxmox_id)} />}
        {Actions && healthy && !isReadOnly(app) && <Actions app={app} />}
        {webUi && <Button variant="secondary" size="sm" asChild><a href={app.native_url} target="_blank" rel="noreferrer"><ExternalLink /> Open native UI</a></Button>}
      </div>
    </div>
  );
}

function StatusTab({ app }: { app: Integration }) {
  const recheck = useRecheck();
  const s = app.status;
  const bad = s.state === "error" || s.state === "offline";
  const details = Object.entries(s.details ?? {}).filter(([, v]) => v !== null && v !== undefined && v !== "");
  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <Card className="p-5 lg:col-span-2">
        <h2 className="text-sm font-semibold">Connection</h2>
        {bad && <div className="mt-4"><ConnectionError kind={s.error_kind} message={s.message} hint={s.hint} integrationId={app.id} onRetry={() => recheck.mutate(app.id)} retrying={recheck.isPending} /></div>}
        <dl className="mt-4 grid grid-cols-2 gap-x-6 gap-y-4 text-sm sm:grid-cols-3">
          <Field label="State"><StatusPill status={s} /></Field>
          <Field label="Version">{s.version ?? "–"}</Field>
          <Field label="Response time"><span className="tabular">{s.latency_ms != null ? `${s.latency_ms} ms` : "–"}</span></Field>
          <Field label="Last checked">{timeAgo(s.checked_at)}</Field>
          <Field label="Poll interval">{app.poll_interval}s</Field>
          <Field label="TLS">{app.use_https ? (app.verify_tls ? "HTTPS, verified" : "HTTPS, not verified") : "Plain HTTP"}</Field>
        </dl>
      </Card>
      <Card className="p-5">
        <h2 className="text-sm font-semibold">Reported by the app</h2>
        {details.length ? (
          <dl className="mt-4 space-y-3 text-sm">
            {details.map(([k, v]) => <Field key={k} label={k.replace(/_/g, " ")}>{Array.isArray(v) ? v.join(", ") : String(v)}</Field>)}
          </dl>
        ) : <p className="mt-4 text-sm text-muted">Nothing reported yet.</p>}
      </Card>
    </div>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return <div className="min-w-0"><dt className="text-xs capitalize text-faint">{label}</dt><dd className="mt-0.5 truncate font-medium">{children}</dd></div>;
}
