import { Link, Navigate, Route, Routes, useParams } from "react-router-dom";
import { Construction, ExternalLink, RefreshCw, Settings2 } from "lucide-react";
import { useConnectorMap, useLiveIntegrations, useRecheck } from "@/lib/queries";
import type { Capabilities, Integration } from "@/lib/types";
import { AppIcon } from "@/components/AppIcon";
import { StatusPill } from "@/components/Status";
import { ConnectionError, EmptyState } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { RouteTabs } from "@/components/ui/tabs";
import { Skeleton } from "@/components/ui/skeleton";
import { cn, timeAgo } from "@/lib/utils";

/** Sub-tabs are derived from connector capabilities, never hardcoded per app. */
const TAB_DEFS: { cap: keyof Capabilities; path: string; label: string }[] = [
  { cap: "has_status", path: "status", label: "Status" },
  { cap: "has_sessions", path: "now-playing", label: "Now Playing" },
  { cap: "has_requests", path: "requests", label: "Requests" },
  { cap: "has_queue", path: "queue", label: "Queue" },
  { cap: "has_manual_import", path: "manual-import", label: "Manual Import" },
  { cap: "has_library", path: "library", label: "Library" },
  { cap: "has_indexers", path: "indexers", label: "Indexers" },
  { cap: "has_subtitles", path: "wanted", label: "Wanted" },
  { cap: "has_translations", path: "jobs", label: "Jobs" },
  { cap: "has_power_actions", path: "guests", label: "Containers & VMs" },
  { cap: "has_settings", path: "settings", label: "Settings" },
  { cap: "has_logs", path: "logs", label: "Logs" },
];

const STAGE: Record<string, number> = {
  sonarr: 3, radarr: 3, qbittorrent: 5, sabnzbd: 5, prowlarr: 6, seerr: 7, jellyfin: 7, plex: 7, proxmox: 9, bazarr: 10, lingarr: 10,
};

export function tabsFor(caps: Capabilities | undefined) {
  return caps ? TAB_DEFS.filter((t) => caps[t.cap]) : TAB_DEFS.slice(0, 1);
}

export function AppTabPage() {
  const { id } = useParams();
  const { data, isLoading } = useLiveIntegrations();
  const metaMap = useConnectorMap();
  if (isLoading) return <div className="space-y-4"><Skeleton className="h-16 w-full rounded-2xl" /><Skeleton className="h-64 w-full rounded-2xl" /></div>;
  const app = data?.find((i) => String(i.id) === id);
  if (!app) {
    return <EmptyState icon={Settings2} title="This app isn't configured" action={<Button asChild variant="primary"><Link to="/settings/integrations">Go to Integrations</Link></Button>}>It may have been removed. Apps appear here once they're added in Settings.</EmptyState>;
  }
  const meta = metaMap[app.type];
  const tabs = tabsFor(meta?.capabilities);
  return (
    <div className="space-y-6">
      <Header app={app} icon={meta?.icon ?? ""} typeName={meta?.name ?? app.type} />
      <RouteTabs layoutId={`tabs-${app.id}`} tabs={tabs.map((t) => ({ to: `/app/${app.id}/${t.path}`, label: t.label }))} />
      <Routes>
        <Route index element={<Navigate to="status" replace />} />
        <Route path="status" element={<StatusTab app={app} />} />
        {tabs.filter((t) => t.path !== "status").map((t) => (
          <Route key={t.path} path={t.path} element={
            <EmptyState icon={Construction} title={`${t.label} is on the way`} action={<Button variant="secondary" asChild><a href={app.native_url} target="_blank" rel="noreferrer"><ExternalLink /> Open {meta?.name}</a></Button>}>
              This view is planned for Stage {STAGE[app.type] ?? "later"} of the build. Until then, use {meta?.name}'s own interface.
            </EmptyState>
          } />
        ))}
        <Route path="*" element={<Navigate to="status" replace />} />
      </Routes>
    </div>
  );
}

function Header({ app, icon, typeName }: { app: Integration; icon: string; typeName: string }) {
  const recheck = useRecheck();
  return (
    <div className="flex flex-wrap items-center gap-4">
      <AppIcon icon={icon} accent={app.accent} size="lg" />
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <h1 className="truncate text-2xl font-semibold tracking-tight">{app.name}</h1>
          <StatusPill status={app.status} />
        </div>
        <p className="mt-0.5 text-sm text-muted">
          {typeName}{app.status.version ? ` · v${app.status.version}` : ""} · {app.host}:{app.port}{app.url_base}
        </p>
      </div>
      <div className="flex gap-2">
        <Button variant="ghost" size="sm" onClick={() => recheck.mutate(app.id)} disabled={recheck.isPending} aria-label="Re-check now">
          <RefreshCw className={cn(recheck.isPending && "animate-spin")} /> Re-check
        </Button>
        <Button variant="ghost" size="sm" asChild><Link to={`/settings/integrations?edit=${app.id}`}><Settings2 /> Edit</Link></Button>
        <Button variant="secondary" size="sm" asChild><a href={app.native_url} target="_blank" rel="noreferrer"><ExternalLink /> Open native UI</a></Button>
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
