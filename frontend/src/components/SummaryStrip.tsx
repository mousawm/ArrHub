import { Link } from "react-router-dom";
import { ArrowDown, HardDrive, Inbox, MonitorPlay, Server, type LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import type { HomeStrip, StripItem } from "@/lib/home";
import { needAttention } from "./Status";
import { Card } from "./ui/card";
import { Skeleton } from "./ui/skeleton";
import { cn, formatBytes, formatSpeed } from "@/lib/utils";

function Tile({ icon: Icon, label, value, sub, tone, to }: { icon: LucideIcon; label: string; value: ReactNode; sub: ReactNode; tone?: "ok" | "warn" | "err"; to?: string }) {
  const inner = (
    <Card className={cn("@container h-full p-4 transition-all", to && "hover:-translate-y-0.5 hover:border-border-strong", tone === "err" && "border-err/30", tone === "warn" && "border-warn/30")}>
      <div className="flex items-start gap-3">
      <span className={cn("hidden size-9 shrink-0 place-items-center @[11rem]:grid rounded-xl border border-border bg-bg-subtle text-muted", tone === "ok" && "text-ok", tone === "warn" && "text-warn", tone === "err" && "text-err")}>
        <Icon className="size-[18px]" />
      </span>
      <div className="min-w-0">
        <p className="truncate text-xs font-medium text-faint">{label}</p>
        <p className="mt-0.5 truncate text-xl font-semibold tracking-tight tabular">{value}</p>
        <p className="mt-0.5 line-clamp-2 text-xs text-muted">{sub}</p>
      </div>
      </div>
    </Card>
  );
  return to ? <Link to={to} className="block rounded-2xl">{inner}</Link> : inner;
}

/** Columns by number of tiles, so no row ends in a gap: with an odd number the first tile (health) is wider. */
const COLS: Record<number, string> = {
  1: "grid-cols-1",
  2: "grid-cols-2",
  3: "grid-cols-2 [&>:first-child]:col-span-2 lg:grid-cols-3 lg:[&>:first-child]:col-span-1",
  4: "grid-cols-2 xl:grid-cols-4",
  5: "grid-cols-2 [&>:first-child]:col-span-2 lg:grid-cols-6 lg:[&>*]:col-span-2 lg:[&>:nth-child(-n+2)]:col-span-3 xl:grid-cols-5 xl:[&>*]:col-span-1 xl:[&>:nth-child(-n+2)]:col-span-1",
};

/** Wraps between parts, not inside one. */
const together = (s: string) => s.replaceAll(" ", "\u00a0");

function healthText(h: HomeStrip["health"], down: number): string {
  const what = h.warnings ? needAttention(h.warnings) : down ? `${down} app${down === 1 ? "" : "s"} down` : h.checking ? `Checking ${h.checking} app${h.checking === 1 ? "" : "s"}…` : "Nothing needs attention";
  return h.rules_off ? `${what} · ${together(`${h.rules_off} alert rule${h.rules_off === 1 ? "" : "s"} off`)}` : what;
}

export function SummaryStrip({ strip, hidden, loading }: { strip?: HomeStrip; hidden: StripItem[]; loading?: boolean }) {
  if (loading || !strip) {
    return <div className={cn("grid gap-3", COLS[5])}>{[0, 1, 2, 3, 4].map((i) => <Skeleton key={i} className="h-[88px] rounded-2xl" />)}</div>;
  }
  const show = (k: StripItem) => !hidden.includes(k) && strip[k] !== undefined;
  const h = strip.health;
  const down = h.total - h.online - (h.checking ?? 0);
  const tiles: ReactNode[] = [];
  if (show("health")) tiles.push(
    <Tile key="health" icon={Server} label="Stack health" to="/notifications" tone={down ? "err" : h.warnings ? "warn" : "ok"}
      value={<>{h.online}<span className="text-muted"> / {h.total}</span> <span className="text-sm font-medium text-muted">online</span></>}
      sub={healthText(h, down)} />,
  );
  if (show("downloads") && strip.downloads) tiles.push(
    <Tile key="dl" icon={ArrowDown} label="Download speed" value={formatSpeed(strip.downloads.dl_speed)}
      sub={strip.downloads.active != null ? `${strip.downloads.active} downloading${strip.downloads.waiting ? ` · ${together(`${strip.downloads.waiting} waiting`)}` : ""}` : "Download client offline"}
      tone={strip.downloads.clients_online < strip.downloads.clients ? "warn" : undefined} />,
  );
  if (show("playing") && strip.playing) tiles.push(
    <Tile key="play" icon={MonitorPlay} label="Now playing" value={strip.playing.streams ?? "–"}
      sub={strip.playing.streams == null ? "Media server offline" : strip.playing.streams ? `${strip.playing.transcode ?? 0} transcoding` : "Nobody is watching"} />,
  );
  if (show("requests") && strip.requests) tiles.push(
    <Tile key="req" icon={Inbox} label="Pending requests" value={strip.requests.pending ?? "–"} tone={strip.requests.pending ? "warn" : undefined}
      sub={strip.requests.pending == null ? "Seerr offline" : strip.requests.pending ? "Awaiting approval" : "All caught up"} />,
  );
  if (show("storage") && strip.storage) tiles.push(
    <Tile key="disk" icon={HardDrive} label="Lowest free storage" tone={strip.storage.low ? "err" : undefined} to={`/app/${strip.storage.integration_id}`}
      value={<>{formatBytes(strip.storage.free)} <span className="text-sm font-medium text-muted">({strip.storage.pct_free}%)</span></>}
      sub={`${strip.storage.label} · ${strip.storage.app}`} />,
  );
  if (!tiles.length) return null;
  return (
    <section aria-label="Stack summary" className={cn("grid gap-3", COLS[tiles.length])}>
      {tiles}
    </section>
  );
}
