import { Link } from "react-router-dom";
import { ArrowDown, HardDrive, Inbox, MonitorPlay, Server, type LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import type { HomeStrip, StripItem } from "@/lib/home";
import { Card } from "./ui/card";
import { Skeleton } from "./ui/skeleton";
import { cn, formatBytes, formatSpeed } from "@/lib/utils";

function Tile({ icon: Icon, label, value, sub, tone, to }: { icon: LucideIcon; label: string; value: ReactNode; sub: ReactNode; tone?: "ok" | "warn" | "err"; to?: string }) {
  const inner = (
    <Card className={cn("flex h-full items-start gap-3 p-4 transition-all", to && "hover:-translate-y-0.5 hover:border-border-strong", tone === "err" && "border-err/30", tone === "warn" && "border-warn/30")}>
      <span className={cn("grid size-9 shrink-0 place-items-center rounded-xl border border-border bg-bg-subtle text-muted", tone === "ok" && "text-ok", tone === "warn" && "text-warn", tone === "err" && "text-err")}>
        <Icon className="size-[18px]" />
      </span>
      <div className="min-w-0">
        <p className="text-xs font-medium text-faint">{label}</p>
        <p className="mt-0.5 truncate text-xl font-semibold tracking-tight tabular">{value}</p>
        <p className="mt-0.5 truncate text-xs text-muted">{sub}</p>
      </div>
    </Card>
  );
  return to ? <Link to={to} className="block rounded-2xl">{inner}</Link> : inner;
}

export function SummaryStrip({ strip, hidden, loading }: { strip?: HomeStrip; hidden: StripItem[]; loading?: boolean }) {
  if (loading || !strip) {
    return <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">{[0, 1, 2, 3, 4].map((i) => <Skeleton key={i} className="h-[88px] rounded-2xl" />)}</div>;
  }
  const show = (k: StripItem) => !hidden.includes(k) && strip[k] !== undefined;
  const h = strip.health;
  const down = h.total - h.online;
  const tiles: ReactNode[] = [];
  if (show("health")) tiles.push(
    <Tile key="health" icon={Server} label="Stack health" to="/notifications" tone={down ? "err" : h.warnings ? "warn" : "ok"}
      value={<>{h.online}<span className="text-muted"> / {h.total}</span> <span className="text-sm font-medium text-muted">online</span></>}
      sub={h.warnings ? `${h.warnings} active warning${h.warnings === 1 ? "" : "s"}` : down ? `${down} app${down === 1 ? "" : "s"} down` : "No active warnings"} />,
  );
  if (show("downloads") && strip.downloads) tiles.push(
    <Tile key="dl" icon={ArrowDown} label="Download speed" value={formatSpeed(strip.downloads.dl_speed)}
      sub={strip.downloads.active != null ? `${strip.downloads.active} active download${strip.downloads.active === 1 ? "" : "s"}` : "Download client offline"}
      tone={strip.downloads.clients_online < strip.downloads.clients ? "warn" : undefined} />,
  );
  if (show("playing") && strip.playing) tiles.push(
    <Tile key="play" icon={MonitorPlay} label="Now playing" value={strip.playing.streams ?? "–"}
      sub={strip.playing.streams ? `${strip.playing.transcode ?? 0} transcoding` : "Nobody is watching"} />,
  );
  if (show("requests") && strip.requests) tiles.push(
    <Tile key="req" icon={Inbox} label="Pending requests" value={strip.requests.pending ?? "–"} tone={strip.requests.pending ? "warn" : undefined}
      sub={strip.requests.pending ? "Awaiting approval" : "All caught up"} />,
  );
  if (show("storage") && strip.storage) tiles.push(
    <Tile key="disk" icon={HardDrive} label="Lowest free storage" tone={strip.storage.low ? "err" : undefined} to={`/app/${strip.storage.integration_id}`}
      value={<>{formatBytes(strip.storage.free)} <span className="text-sm font-medium text-muted">({strip.storage.pct_free}%)</span></>}
      sub={`${strip.storage.label} · ${strip.storage.app}`} />,
  );
  if (!tiles.length) return null;
  return (
    <section aria-label="Stack summary" className={cn("grid grid-cols-1 gap-3 sm:grid-cols-2", tiles.length >= 3 && "lg:grid-cols-3", tiles.length >= 4 && "xl:grid-cols-4", tiles.length >= 5 && "2xl:grid-cols-5")}>
      {tiles}
    </section>
  );
}
