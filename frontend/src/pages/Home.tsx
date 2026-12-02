import { Link, useNavigate } from "react-router-dom";
import { Activity, Gauge, LayoutGrid, Plus, Server } from "lucide-react";
import { motion } from "motion/react";
import { useConnectorMap, useLiveIntegrations, useRecheck } from "@/lib/queries";
import type { Integration } from "@/lib/types";
import { AppIcon } from "@/components/AppIcon";
import { StatusDot, StatusPill } from "@/components/Status";
import { ConnectionError, EmptyState } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { cn, timeAgo } from "@/lib/utils";

export function HomePage() {
  const { data, isLoading } = useLiveIntegrations();
  const apps = (data ?? []).filter((i) => i.enabled).sort((a, b) => a.sort_order - b.sort_order);

  if (isLoading) return <HomeSkeleton />;
  if (apps.length === 0) {
    return (
      <div className="space-y-6">
        <PageTitle />
        <EmptyState
          icon={LayoutGrid}
          title="Your control center is empty, for now"
          action={<Button variant="primary" asChild><Link to="/settings/integrations?add=1"><Plus /> Add your first app</Link></Button>}
        >
          Add Sonarr, Radarr, your download client, Plex or Jellyfin, and Proxmox. Each app you add shows up here and in the sidebar with live status.
        </EmptyState>
      </div>
    );
  }

  const online = apps.filter((a) => a.status.state === "online").length;
  const problems = apps.filter((a) => a.status.state === "error" || a.status.state === "offline");
  const latencies = apps.map((a) => a.status.latency_ms).filter((x): x is number => typeof x === "number" && apps.length > 0);
  const avgLatency = latencies.length ? Math.round(latencies.reduce((s, x) => s + x, 0) / latencies.length) : null;

  return (
    <div className="space-y-6">
      <PageTitle />
      <section aria-label="Stack summary" className="grid grid-cols-1 gap-3 sm:grid-cols-3 [&_p.text-xl]:tabular">
        <Stat icon={Server} label="Stack health" tone={problems.length ? "err" : "ok"} to={problems.length ? "/notifications" : undefined}
          value={<><span className="tabular">{online}</span><span className="text-muted"> / {apps.length}</span></>} sub={problems.length ? problems.length === 1 ? "1 app needs attention" : `${problems.length} apps need attention` : "All apps online"} />
        <Stat icon={Gauge} label="Avg. response" value={avgLatency !== null ? <span className="tabular">{avgLatency} ms</span> : "–"} sub="Across reachable apps" />
        <Stat icon={Activity} label="Active warnings" tone={problems.length ? "warn" : undefined} value={<span className="tabular">{problems.length}</span>} sub="Full Notifications Center in Stage 2" />
      </section>
      <section aria-label="App widgets" className="grid grid-cols-1 items-start gap-4 md:grid-cols-2 xl:grid-cols-3">
        {apps.map((a, i) => <Widget key={a.id} app={a} index={i} />)}
      </section>
    </div>
  );
}

function PageTitle() {
  const hour = new Date().getHours();
  const greet = hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
  return (
    <div>
      <h1 className="text-2xl font-semibold tracking-tight">{greet}</h1>
      <p className="mt-1 text-sm text-muted">Here's the state of your stack.</p>
    </div>
  );
}

function Stat({ icon: Icon, label, value, sub, tone, to }: { icon: typeof Server; label: string; value: React.ReactNode; sub: string; tone?: "ok" | "warn" | "err"; to?: string }) {
  const inner = (
    <Card className={cn("flex items-start gap-3 p-4 transition-all", to && "hover:-translate-y-0.5 hover:border-border-strong")}>
      <span className={cn("grid size-9 place-items-center rounded-xl border border-border bg-bg-subtle text-muted",
        tone === "ok" && "text-ok", tone === "warn" && "text-warn", tone === "err" && "text-err")}><Icon className="size-[18px]" /></span>
      <div className="min-w-0">
        <p className="text-xs font-medium text-faint">{label}</p>
        <p className="mt-0.5 text-xl font-semibold tracking-tight">{value}</p>
        <p className="mt-0.5 truncate text-xs text-muted">{sub}</p>
      </div>
    </Card>
  );
  return to ? <Link to={to} className="block rounded-2xl">{inner}</Link> : inner;
}

function Widget({ app, index }: { app: Integration; index: number }) {
  const meta = useConnectorMap()[app.type];
  const navigate = useNavigate();
  const recheck = useRecheck();
  const s = app.status;
  const bad = s.state === "error" || s.state === "offline";
  return (
    <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: Math.min(index * 0.03, 0.3) }}>
      <Card
        role="link"
        tabIndex={0}
        aria-label={`${app.name}: ${s.state}`}
        onClick={() => navigate(`/app/${app.id}`)}
        onKeyDown={(e) => { if (e.key === "Enter") navigate(`/app/${app.id}`); }}
        className="group relative cursor-pointer overflow-hidden p-5 transition-all duration-200 hover:-translate-y-0.5 hover:border-border-strong"
      >
        <span aria-hidden className="absolute inset-x-0 top-0 h-px opacity-70" style={{ background: `linear-gradient(90deg, transparent, ${app.accent}, transparent)` }} />
        <div className="flex items-start gap-3">
          <AppIcon icon={meta?.icon ?? ""} accent={app.accent} />
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2">
              <h2 className="truncate text-[15px] font-semibold tracking-tight">{app.name}</h2>
              <StatusDot state={s.state} />
            </div>
            <p className="truncate text-xs text-faint">{meta?.name}{s.version ? ` · v${s.version}` : ""}</p>
          </div>
          <StatusPill status={s} />
        </div>
        <div className="mt-4">
          {bad ? (
            <ConnectionError compact kind={s.error_kind} message={s.message} hint={s.hint} integrationId={app.id} onRetry={() => recheck.mutate(app.id)} retrying={recheck.isPending} />
          ) : s.state === "pending" ? (
            <div className="space-y-2"><Skeleton className="h-4 w-2/3" /><Skeleton className="h-4 w-1/2" /></div>
          ) : (
            <dl className="grid grid-cols-2 gap-3 text-sm">
              <div><dt className="text-xs text-faint">Response</dt><dd className="tabular font-medium">{s.latency_ms ?? "–"} ms</dd></div>
              <div><dt className="text-xs text-faint">Address</dt><dd className="truncate font-medium">{app.host}:{app.port}</dd></div>
            </dl>
          )}
        </div>
        <p className="mt-4 text-[11px] text-faint">Updated {timeAgo(s.checked_at)} · App stats arrive with Stage 2+</p>
      </Card>
    </motion.div>
  );
}

function HomeSkeleton() {
  return (
    <div className="space-y-6" aria-busy>
      <Skeleton className="h-8 w-48" />
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-24 rounded-2xl" />)}</div>
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-44 rounded-2xl" />)}</div>
    </div>
  );
}
