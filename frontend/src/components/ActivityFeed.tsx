import { Link } from "react-router-dom";
import { ArrowDownToLine, Captions, Check, CircleArrowUp, Languages, CircleCheck, Clapperboard, Download, Eye, FileX2, GitCommitHorizontal, HardDriveDownload,
  Inbox, Play, Power, Archive, Sparkles, Square, TriangleAlert, X, type LucideIcon } from "lucide-react";
import { useActivity, timelineHref, type ActivityEvent } from "@/lib/crossapp";
import { useConnectorMap, useIntegrations } from "@/lib/queries";
import { AppErrors } from "./Reasons";
import { AppIcon } from "./AppIcon";
import { Card } from "./ui/card";
import { Skeleton } from "./ui/skeleton";
import { cn, timeAgo } from "@/lib/utils";

/** Icon + human label per event kind. Tone is secondary: the label always carries the meaning. */
export const EVENT_KINDS: Record<string, { icon: LucideIcon; label: string; tone?: "ok" | "warn" | "err" }> = {
  requested: { icon: Inbox, label: "Requested" },
  approved: { icon: Check, label: "Approved", tone: "ok" },
  declined: { icon: X, label: "Declined", tone: "err" },
  grabbed: { icon: ArrowDownToLine, label: "Grabbed" },
  imported: { icon: HardDriveDownload, label: "Imported", tone: "ok" },
  upgraded: { icon: CircleArrowUp, label: "Upgraded", tone: "ok" },
  replacing: { icon: FileX2, label: "Old file removed" },
  failed: { icon: TriangleAlert, label: "Failed", tone: "err" },
  deleted: { icon: FileX2, label: "File deleted", tone: "warn" },
  finished: { icon: CircleCheck, label: "Download finished", tone: "ok" },
  playing: { icon: Play, label: "Playing" },
  stopped: { icon: Square, label: "Stopped" },
  watched: { icon: Eye, label: "Watched" },
  subtitle: { icon: Captions, label: "Subtitle" },
  translated: { icon: Languages, label: "Translated", tone: "ok" },
  sync: { icon: Sparkles, label: "TRaSH sync", tone: "ok" },
  power: { icon: Power, label: "Power" },
  backup: { icon: Archive, label: "Backup", tone: "ok" },
  download: { icon: Download, label: "Download" },
};
const TONE = { ok: "text-ok", warn: "text-warn", err: "text-err" };

export function EventIcon({ kind, className }: { kind: string; className?: string }) {
  const k = EVENT_KINDS[kind] ?? { icon: Clapperboard, label: kind };
  const Icon = k.icon;
  return <Icon aria-hidden className={cn("size-4 shrink-0", k.tone ? TONE[k.tone] : "text-muted", className)} />;
}

export function ActivityFeed({ limit = 12 }: { limit?: number }) {
  const q = useActivity(40);
  const meta = useConnectorMap();
  const accents = Object.fromEntries((useIntegrations().data ?? []).map((i) => [i.id, i.accent]));
  const events = (q.data?.events ?? []).slice(0, limit);
  if (!q.isLoading && !q.data?.events.length && !q.data?.errors.length) return null;
  return (
    <Card className="p-5">
      <div className="mb-3 flex items-center justify-between gap-2">
        <h2 className="text-sm font-semibold">Recent activity</h2>
      </div>
      <AppErrors errors={q.data?.errors} what="some activity may be missing." className="mb-3" />
      {q.isLoading ? <div className="space-y-2">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-9" />)}</div> : (
        <ul className="divide-y divide-border">{events.map((e, i) => <EventRow key={`${e.app.id}-${e.ts}-${i}`} e={e} icon={meta[e.app.type]?.icon ?? ""} accent={accents[e.app.id] ?? ""} />)}</ul>
      )}
    </Card>
  );
}

function EventRow({ e, icon, accent }: { e: ActivityEvent; icon: string; accent: string }) {
  const tl = timelineHref(e.timeline);
  const label = EVENT_KINDS[e.kind]?.label ?? e.kind;
  const bad = e.kind === "failed" || e.kind === "declined"; // the detail says why: show all of it
  return (
    <li className="flex items-center gap-3 py-2">
      <EventIcon kind={e.kind} />
      <div className="min-w-0 flex-1">
        <p className="truncate text-[13px]">
          <span className="font-medium">{label}</span> · {e.href ? <Link to={e.href} className="hover:underline">{e.title}</Link> : e.title}
        </p>
        <p className={cn("flex gap-1.5 text-xs text-faint", !bad && "truncate")}><AppIcon icon={icon} accent={accent} size="xs" /><span className={cn("min-w-0", bad ? "break-words" : "truncate")}>{e.app.name}{e.detail ? ` · ${e.detail}` : ""}</span></p>
      </div>
      {tl && <Link to={tl} className="shrink-0 rounded-md p-1 text-faint hover:bg-fg/5 hover:text-fg" aria-label={`Media timeline for ${e.title}`} title="Media timeline"><GitCommitHorizontal className="size-4" /></Link>}
      <time dateTime={e.ts} title={new Date(e.ts).toLocaleString()} className="w-16 shrink-0 text-end text-xs text-faint tabular">{timeAgo(e.ts)}</time>
    </li>
  );
}
