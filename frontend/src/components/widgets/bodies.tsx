import { Area, AreaChart, ResponsiveContainer, Tooltip as RTooltip, YAxis } from "recharts";
import { AlertTriangle, ArrowDown, ArrowUp, CheckCircle2, CircleDashed, Cpu, Info, Gauge, Loader2, MemoryStick, MonitorPlay, Pause, RefreshCw, Wifi, XCircle } from "lucide-react";
import { Link } from "react-router-dom";
import { isReadOnly } from "@/lib/apps";
import type { Integration } from "@/lib/types";
import type { LayoutItem, WidgetData } from "@/lib/home";
import type { Reason } from "@/lib/reasons";
import { Reasons } from "@/components/Reasons";
import { formatBytes, formatEta, formatNumber, formatSpeed, shortDate } from "@/lib/utils";
import { Bar, Empty, Pill, Poster, Row, Section, Stat, StatGrid } from "./primitives";
import { METHOD } from "@/lib/media";
import { useTrashEngine } from "@/lib/trashBuiltin";

export interface BodyProps { app: Integration; data: WidgetData; size: LayoutItem["size"] }

const big = (size: string) => size !== "s";

function HealthLine({ items }: { items?: { type: string; message: string; source?: string }[] }) {
  if (!items?.length) return null;
  return (
    <div className="mt-3 flex items-start gap-2 rounded-lg border border-warn/20 bg-warn/[0.06] px-2.5 py-2 text-xs">
      <AlertTriangle className="mt-px size-3.5 shrink-0 text-warn" />
      <span className="min-w-0"><strong className="font-semibold">{items.length} health {items.length === 1 ? "warning" : "warnings"}</strong>{items.slice(0, 3).map((h, k) => <span key={k} className="mt-0.5 block break-words text-muted">{h.message}</span>)}{items.length > 3 && <span className="mt-0.5 block text-faint">and {items.length - 3} more</span>}</span>
    </div>
  );
}

/** Downloads that are stuck, each with its reason. */
function Problems({ title, items, max, tone }: { title: string; items?: { title?: string; name?: string; reasons?: Reason[] }[]; max: number; tone?: "err" | "warn" }) {
  if (!items?.length) return null;
  return (
    <Section title={title}>
      <ul className="divide-y divide-border">
        {items.slice(0, max).map((p, k) => <Row key={k} title={p.title ?? p.name ?? "Unknown title"}><Reasons reasons={p.reasons} brief tone={tone} /></Row>)}
      </ul>
    </Section>
  );
}

export function ArrBody({ app, data, size }: BodyProps) {
  const s = data.summary ?? {};
  const isSonarr = app.type === "sonarr";
  const q = s.queue ?? {};
  return (
    <>
      <StatGrid>
        <Stat label={isSonarr ? "Series" : "Movies"} value={formatNumber(isSonarr ? s.series : s.movies)} />
        <Stat label="Missing" value={formatNumber(s.missing)} tone={s.missing ? "warn" : undefined} />
        <Stat label="Queue" value={formatNumber(q.total)} hint={q.attention ? `${q.attention} need attention` : undefined} tone={q.attention ? "warn" : undefined} />
        <Stat label={isSonarr ? "Next 7 days" : "Next 30 days"} value={formatNumber(s.upcoming_count)} />
      </StatGrid>
      <Problems title="Needs attention" items={q.attention_items} max={big(size) ? 3 : 1} tone="warn" />
      <HealthLine items={s.health} />
      {big(size) && (
        <Section title="Upcoming">
          {s.upcoming?.length ? (
            <ul className="divide-y divide-border">
              {s.upcoming.map((u: { title: string; subtitle: string; date: string; has_file: boolean }, i: number) => (
                <Row key={i} title={u.title} subtitle={u.subtitle} right={u.has_file ? <Pill tone="ok">Downloaded</Pill> : shortDate(u.date)} />
              ))}
            </ul>
          ) : <Empty>Nothing scheduled.</Empty>}
        </Section>
      )}
    </>
  );
}

export function ProwlarrBody({ data, size }: BodyProps) {
  const s = data.summary ?? {};
  const failing = s.failing ?? [];
  return (
    <>
      <StatGrid>
        <Stat label="Indexers" value={s.indexers_enabled != null ? `${s.indexers_enabled}/${s.indexers_total}` : "–"} />
        <Stat label="Failing" value={failing.length} tone={failing.length ? "err" : "ok"} />
        <Stat label="Queries today" value={formatNumber(s.queries_today)} />
        <Stat label="Grabs today" value={formatNumber(s.grabs_today)} />
      </StatGrid>
      <p className="mt-3 flex items-center gap-1.5 text-xs text-muted"><Gauge className="size-3.5" /> Avg response {s.avg_response_ms != null ? `${s.avg_response_ms} ms` : "–"}{s.failed_today ? ` · ${s.failed_today} failures today` : ""}</p>
      <HealthLine items={s.health} />
      {big(size) && failing.length > 0 && (
        <Section title="Failing indexers">
          <ul className="divide-y divide-border">{failing.map((f: { name: string; disabled_till: string; reasons?: Reason[] }) => <Row key={f.name} title={f.name} right={<Pill tone="err">until {shortDate(f.disabled_till)}</Pill>}><Reasons reasons={f.reasons} brief /></Row>)}</ul>
        </Section>
      )}
    </>
  );
}

export function BazarrBody({ data, size }: BodyProps) {
  const s = data.summary ?? {};
  return (
    <>
      <StatGrid cols={3}>
        <Stat label="Missing (movies)" value={formatNumber(s.missing_movies)} tone={s.missing_movies ? "warn" : undefined} />
        <Stat label="Missing (episodes)" value={formatNumber(s.missing_episodes)} tone={s.missing_episodes ? "warn" : undefined} />
        <Stat label="Providers throttled" value={formatNumber(s.providers_throttled)} tone={s.providers_throttled ? "err" : "ok"} />
      </StatGrid>
      {big(size) && s.throttled?.length > 0 && (
        <Section title="Provider status">
          <ul className="divide-y divide-border">{s.throttled.map((p: { name: string; status: string; retry: string; reasons?: Reason[] }) => <Row key={p.name} title={p.name} subtitle={p.reasons?.length ? undefined : p.status} right={p.retry ? `retry ${p.retry}` : undefined}><Reasons reasons={p.reasons} brief tone="warn" /></Row>)}</ul>
        </Section>
      )}
    </>
  );
}

const SYNC_LABEL: Record<string, [string, "ok" | "warn" | "err" | "muted"]> = {
  succeeded: ["Succeeded", "ok"], partial: ["Partly applied", "warn"], failed: ["Failed", "err"], interrupted: ["Interrupted", "err"],
};

export function RecyclarrBody({ app, data }: BodyProps) {
  const s = data.summary ?? {};
  const engine = useTrashEngine();
  const last = s.last_sync as { status: string; trigger: string; finished: string | null; created: string | null; instances: string[] } | null;
  const [label, tone] = last ? SYNC_LABEL[last.status] ?? [last.status, "muted"] : ["None yet", "muted"];
  const Icon = tone === "ok" ? CheckCircle2 : tone === "warn" ? AlertTriangle : tone === "err" ? XCircle : CircleDashed;
  return (
    <>
      <StatGrid cols={3}>
        <Stat label="Last sync" value={<span className="inline-flex items-center gap-1.5"><Icon className={`size-4 ${tone === "ok" ? "text-ok" : tone === "warn" ? "text-warn" : tone === "err" ? "text-err" : "text-faint"}`} aria-hidden />{label}</span>}
          sub={last ? shortDate(last.finished ?? last.created) : undefined} />
        <Stat label="Next run" value={s.schedule_enabled ? (s.next_run ? shortDate(s.next_run) : "–") : "Off"} sub={s.schedule_enabled ? undefined : "Schedule off in Recyclarr"} />
        <Stat label="Config problems" value={formatNumber(s.problems ?? 0)} tone={s.problems ? "warn" : undefined} />
      </StatGrid>
      {s.active && <p className="mt-3 flex items-center gap-2 text-xs text-muted"><Loader2 className="size-3.5 animate-spin" aria-hidden /> {s.active.preview ? "A preview" : "A sync"} is running</p>}
      {engine && engine !== "recyclarr" ? (
        <Link to="/tools/trash" className="mt-3 inline-flex items-center gap-1.5 text-xs text-muted hover:underline">
          <Info className="size-3.5" aria-hidden /> TRaSH engine is {engine === "builtin" ? "ArrHub built-in" : "off"}: Recyclarr syncs from ArrHub are paused
        </Link>
      ) : !isReadOnly(app) && (
        <Link to={`/app/${app.id}/status?sync=1`} className="mt-3 inline-flex items-center gap-1.5 rounded-lg border border-border px-2.5 py-1 text-xs font-medium hover:bg-fg/[0.05]">
          <RefreshCw className="size-3.5" aria-hidden /> Sync now (preview first)
        </Link>
      )}
    </>
  );
}

export function LingarrBody({ data }: BodyProps) {
  const s = data.summary ?? {};
  return (
    <>
      <StatGrid cols={3}>
        <Stat label="Active" value={formatNumber(s.in_progress)} />
        <Stat label="Queued" value={formatNumber(s.queued)} />
        <Stat label="Files translated" value={formatNumber(s.total_files)} />
      </StatGrid>
      <Section title="Last completed">
        {s.last_completed ? <Row title={s.last_completed.title ?? "Translation"} subtitle={[s.last_completed.target, shortDate(s.last_completed.completed_at)].filter(Boolean).join(" · ")} /> : <Empty>No completed jobs reported.</Empty>}
      </Section>
    </>
  );
}

const REQ_TONE: Record<string, "ok" | "warn" | "err" | "muted" | "info"> = { pending: "warn", approved: "info", declined: "err", failed: "err", completed: "ok" };

export function SeerrBody({ app, data, size }: BodyProps) {
  const s = data.summary ?? {};
  const latest: { id: number; type: string; status: string; title?: string; year?: number; poster?: string; requested_by: string; created_at: string }[] = s.latest ?? [];
  return (
    <>
      <StatGrid cols={3}>
        <Stat label="Pending" value={formatNumber(s.pending)} tone={s.pending ? "warn" : undefined} />
        <Stat label="Approved" value={formatNumber(s.approved)} />
        <Stat label="Processing" value={formatNumber(s.processing)} />
      </StatGrid>
      <Section title="Latest requests">
        {latest.length === 0 ? <Empty>No requests yet.</Empty> : big(size) ? (
          <div className="grid grid-cols-3 gap-3">
            {latest.map((r) => <Poster key={r.id} src={r.poster ? `/api/integrations/${app.id}/image?path=${encodeURIComponent(r.poster)}` : null}
              title={r.title ?? `Request #${r.id}`} subtitle={`${r.requested_by ?? "Someone"} · ${r.status}`} />)}
          </div>
        ) : (
          <ul className="divide-y divide-border">
            {latest.map((r) => (
              <Row key={r.id} title={`${r.title ?? `${r.type === "tv" ? "Series" : "Movie"} request #${r.id}`}${r.year ? ` (${r.year})` : ""}`}
                subtitle={`${r.requested_by ?? "Someone"} · ${shortDate(r.created_at)}`} right={<Pill tone={REQ_TONE[r.status] ?? "muted"}>{r.status}</Pill>} />
            ))}
          </ul>
        )}
      </Section>
    </>
  );
}

type Stream = import("@/lib/media").Stream;

export function MediaServerBody({ app, data, size }: BodyProps) {
  const s = data.summary ?? {};
  const streams: Stream[] = s.streams ?? [];
  const isPlex = app.type === "plex";
  const counts = isPlex
    ? (s.sections ?? []).slice(0, 3).map((x: { title: string; count: number }) => ({ label: x.title, value: x.count }))
    : [{ label: "Movies", value: s.counts?.movies }, { label: "Series", value: s.counts?.series }, { label: "Episodes", value: s.counts?.episodes }];
  const img = (path: string | null) => (path ? `/api/integrations/${app.id}/image?path=${encodeURIComponent(path)}` : null);
  return (
    <>
      <StatGrid>
        <Stat label="Streams" value={s.stream_count ?? "–"} />
        <Stat label="Direct" value={s.direct ?? "–"} tone={s.direct ? "ok" : undefined} />
        <Stat label="Transcode" value={s.transcode ?? "–"} tone={s.transcode ? "warn" : undefined} />
        {isPlex ? <Stat label="Remote BW" value={s.bandwidth ? `${((s.bandwidth.remote_kbps ?? 0) / 1000).toFixed(1)} Mb/s` : "–"} hint={s.bandwidth ? `Local ${((s.bandwidth.local_kbps ?? 0) / 1000).toFixed(1)} Mb/s` : undefined} />
          : <Stat label="Library" value={formatNumber((s.counts?.movies ?? 0) + (s.counts?.series ?? 0))} hint="Movies + series" />}
      </StatGrid>
      {streams.length > 0 && (
        <Section title="Now playing">
          <ul className="space-y-2">
            {streams.slice(0, big(size) ? 5 : 2).map((st, i) => (
              <li key={i} className="min-w-0">
                <div className="flex items-baseline gap-2 text-[13px]">
                  <span className="min-w-0 flex-1 truncate font-medium">{st.title}{st.subtitle ? <span className="font-normal text-faint"> · {st.subtitle}</span> : null}</span>
                  <Pill tone={METHOD[st.method]?.tone ?? "muted"}>{METHOD[st.method]?.label ?? st.method}{st.hw ? " (HW)" : ""}</Pill>
                </div>
                <p className="mb-1 flex items-center gap-1.5 truncate text-xs text-faint">
                  {st.paused ? <Pause className="size-3" /> : <MonitorPlay className="size-3" />}{st.user} · {st.device}
                  {isPlex && st.local === false && <><Wifi className="size-3" /> remote</>}
                </p>
                <Bar value={st.progress} accent={app.accent} label={`${st.title} progress`} />
              </li>
            ))}
          </ul>
        </Section>
      )}
      {big(size) && (
        <>
          <Section title="Libraries">
            <dl className="grid grid-cols-2 gap-3 @xs:grid-cols-3">{counts.map((c: { label: string; value: number }) => <Stat key={c.label} label={c.label} value={formatNumber(c.value)} />)}</dl>
          </Section>
          {s.latest?.length > 0 && (
            <Section title="Recently added">
              <div className="grid grid-cols-[repeat(auto-fill,minmax(76px,1fr))] gap-2 @3xl:grid-cols-[repeat(auto-fill,minmax(96px,1fr))]">
                {s.latest.slice(0, 6).map((l: { title: string; subtitle: string; image: string | null }, i: number) => <Poster key={i} src={img(l.image)} title={l.title} subtitle={l.subtitle} />)}
              </div>
            </Section>
          )}
        </>
      )}
    </>
  );
}

function SpeedChart({ history, accent }: { history: WidgetData["history"]; accent: string }) {
  if (history.length < 2) return <div className="grid h-16 place-items-center text-xs text-faint">Collecting speed history…</div>;
  return (
    <div className="h-16" aria-label="Download speed history" role="img">
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={history} margin={{ top: 4, right: 0, bottom: 0, left: 0 }}>
          <defs>
            <linearGradient id={`g-${accent.slice(1)}`} x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor={accent} stopOpacity={0.35} /><stop offset="100%" stopColor={accent} stopOpacity={0} /></linearGradient>
          </defs>
          <YAxis hide domain={[0, "dataMax"]} />
          <RTooltip cursor={false} contentStyle={{ background: "var(--elevated)", border: "1px solid var(--border-strong)", borderRadius: 10, fontSize: 12 }}
            labelFormatter={(_, p) => (p?.[0] ? new Date(p[0].payload.t * 1000).toLocaleTimeString() : "")} formatter={(v) => [formatSpeed(Number(v)), "Down"]} />
          <Area type="monotone" dataKey="dl" stroke={accent} strokeWidth={1.75} fill={`url(#g-${accent.slice(1)})`} isAnimationActive={false} />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}

export function DownloadBody({ app, data, size }: BodyProps) {
  const s = data.summary ?? {};
  const isQb = app.type === "qbittorrent";
  return (
    <>
      <div className="flex items-end gap-5">
        <div><p className="text-[11px] font-medium text-faint">Download</p><p className="flex items-center gap-1 text-xl font-semibold tracking-tight tabular"><ArrowDown className="size-4 text-ok" />{formatSpeed(s.dl_speed)}</p></div>
        {isQb && <div><p className="text-[11px] font-medium text-faint">Upload</p><p className="flex items-center gap-1 text-base font-semibold text-muted tabular"><ArrowUp className="size-3.5" />{formatSpeed(s.ul_speed)}</p></div>}
        <div className="ms-auto flex gap-1.5">
          {isQb && s.alt_speed && <Pill tone="info">Alt speed</Pill>}
          {!isQb && s.paused && <Pill tone="warn">Paused</Pill>}
        </div>
      </div>
      <div className="mt-2"><SpeedChart history={data.history} accent={app.accent} /></div>
      <StatGrid>
        <Stat label="Downloading" value={s.downloading ?? "–"} />
        <Stat label="Waiting" value={formatNumber(s.waiting)} hint={s.stalled ? `${s.stalled} of them stalled: nobody to download from right now` : undefined} tone={s.stalled ? "warn" : undefined} />
        {isQb ? <Stat label="Paused" value={s.paused ?? "–"} /> : <Stat label="Time left" value={s.time_left ?? "–"} />}
        {isQb ? <Stat label="Errored" value={s.errored ?? "–"} tone={s.errored ? "err" : undefined} /> : <Stat label="Left" value={s.size_left ?? "–"} />}
      </StatGrid>
      <Problems title="Stopped with an error" items={s.problems} max={big(size) ? 3 : 1} />
      {(big(size) || (s.top?.length ?? 0) > 0) && (
        <Section title="Top downloads">
          {s.top?.length ? (
            <ul className="space-y-2.5">
              {s.top.slice(0, 3).map((t: { name: string; progress: number; speed?: number; eta?: number | string; category?: string; state?: string }, i: number) => (
                <li key={i} className="min-w-0">
                  <div className="mb-1 flex items-baseline gap-2 text-[13px]">
                    <span className="min-w-0 flex-1 truncate font-medium" title={t.name}>{t.name}</span>
                    <span className="shrink-0 text-xs text-muted tabular">{t.progress.toFixed(0)}%{typeof t.eta === "number" ? ` · ${formatEta(t.eta)}` : t.eta ? ` · ${t.eta}` : ""}</span>
                  </div>
                  <Bar value={t.progress} accent={app.accent} label={`${t.name} progress`} />
                  {t.category && <p className="mt-0.5 text-[11px] text-faint">{t.category}{t.speed ? ` · ${formatSpeed(t.speed)}` : ""}</p>}
                </li>
              ))}
            </ul>
          ) : <Empty>Nothing downloading.</Empty>}
        </Section>
      )}
    </>
  );
}

export function ProxmoxBody({ app, data, size }: BodyProps) {
  const s = data.summary ?? {};
  const load = Array.isArray(s.load) ? s.load.map((x: string) => Number(x).toFixed(2)).join(" · ") : "–";
  return (
    <>
      <div className="grid grid-cols-2 gap-4">
        <div><p className="mb-1 flex items-center justify-between text-[11px] font-medium text-faint"><span className="flex items-center gap-1"><Cpu className="size-3" /> CPU</span><span className="tabular text-fg">{s.cpu ?? "–"}%</span></p><Bar value={s.cpu} auto accent={app.accent} label="Node CPU" /></div>
        <div><p className="mb-1 flex items-center justify-between text-[11px] font-medium text-faint"><span className="flex items-center gap-1"><MemoryStick className="size-3" /> RAM</span><span className="tabular text-fg">{formatBytes(s.mem_used)} / {formatBytes(s.mem_total)}</span></p><Bar value={s.mem_pct} auto accent={app.accent} label="Node RAM" /></div>
      </div>
      <StatGrid cols={3}>
        <div className="col-span-3 mt-3 grid grid-cols-3 gap-3">
          <Stat label="Running" value={s.guests_running ?? "–"} tone="ok" />
          <Stat label="Stopped" value={s.guests_stopped ?? "–"} tone={s.guests_stopped ? "muted" : undefined} />
          <Stat label="Load" value={<span className="text-sm">{load}</span>} />
        </div>
      </StatGrid>
      <Section title="Storage">
        <ul className="space-y-2">
          {(s.storage ?? []).slice(0, big(size) ? 6 : 2).map((st: { id: string; used: number; total: number; used_pct: number }) => (
            <li key={st.id}>
              <div className="mb-1 flex justify-between text-xs"><span className="font-medium">{st.id}</span><span className="text-muted tabular">{formatBytes(st.used)} / {formatBytes(st.total)}</span></div>
              <Bar value={st.used_pct} auto accent={app.accent} label={`${st.id} usage`} />
            </li>
          ))}
        </ul>
      </Section>
      {big(size) && s.top?.length > 0 && (
        <Section title="Busiest guests">
          <ul className="divide-y divide-border">
            {s.top.map((g: { vmid: number; name: string; type: string; cpu: number; mem: number; maxmem: number }) => (
              <Row key={g.vmid} title={<>{g.name} <span className="font-normal text-faint">#{g.vmid} {g.type}</span></>} right={`${g.cpu}% CPU · ${formatBytes(g.mem)}`} />
            ))}
          </ul>
        </Section>
      )}
    </>
  );
}

export const BODIES: Record<string, (p: BodyProps) => React.ReactNode> = {
  sonarr: ArrBody, radarr: ArrBody, prowlarr: ProwlarrBody, bazarr: BazarrBody, lingarr: LingarrBody, recyclarr: RecyclarrBody, seerr: SeerrBody,
  jellyfin: MediaServerBody, plex: MediaServerBody, qbittorrent: DownloadBody, sabnzbd: DownloadBody, proxmox: ProxmoxBody,
};
