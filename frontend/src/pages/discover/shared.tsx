import { useState } from "react";
import { CheckCircle2, CircleDashed, Clapperboard, Clock, Download, EyeOff, Loader2, PieChart, Plus, Star, TriangleAlert, Tv, type LucideIcon } from "lucide-react";
import { titleKey, useRequested, useRequestTitle, type Have, type HaveState, type Title } from "@/lib/discover";
import type { AppError } from "@/lib/crossapp";
import { Pill } from "@/components/widgets/primitives";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export const HAVE: Record<HaveState, { label: string; tone: "ok" | "warn" | "muted" | "info"; icon: LucideIcon }> = {
  available: { label: "In library", tone: "ok", icon: CheckCircle2 },
  partial: { label: "Partly there", tone: "warn", icon: PieChart },
  downloading: { label: "Downloading", tone: "info", icon: Download },
  wanted: { label: "Requested", tone: "info", icon: Clock },
  pending: { label: "Needs approval", tone: "warn", icon: CircleDashed },
  unmonitored: { label: "Not monitored", tone: "muted", icon: EyeOff },
};

export function HavePill({ s }: { s: Have }) {
  const h = HAVE[s.state];
  return <Pill tone={h.tone}><h.icon className="size-3" />{h.label}{s.state === "downloading" && s.progress != null ? ` ${s.progress}%` : s.state === "partial" && s.want ? ` ${s.have ?? 0}/${s.want}` : ""}</Pill>;
}

/** A title's status, including a request made a moment ago. */
export function useHave(t: Title): Have | null {
  const requested = useRequested();
  return t.status ?? requested[titleKey(t)] ?? null;
}

export function KindIcon({ type, className }: { type: string; className?: string }) {
  return type === "series" ? <Tv className={className} /> : <Clapperboard className={className} />;
}

export function Art({ src, type, className }: { src: string | null; type: string; className?: string }) {
  const [failed, setFailed] = useState(false);
  return src && !failed
    ? <img src={src} alt="" loading="lazy" onError={() => setFailed(true)} className={cn("h-full w-full object-cover", className)} />
    : <div className="grid h-full place-items-center text-faint"><KindIcon type={type} className="size-6" /></div>;
}

export function RequestButton({ t, size = "sm", blocked, className }: { t: Title; size?: "sm" | "md"; blocked?: string | null; className?: string }) {
  const req = useRequestTitle();
  return (
    <Button size={size} variant={size === "sm" ? "secondary" : "primary"} className={className} disabled={req.isPending || !!blocked} title={blocked ?? undefined} aria-label={`Request ${t.title}`} onClick={() => req.mutate({ t })}>
      {req.isPending ? <Loader2 className="animate-spin" /> : <Plus />} Request
    </Button>
  );
}

export function TitleTile({ t, onOpen, blocked }: { t: Title; onOpen: (t: Title) => void; blocked?: string | null }) {
  const have = useHave(t);
  return (
    <div className="group flex h-full flex-col overflow-hidden rounded-2xl border border-border bg-card transition-colors hover:border-border-strong">
      <button type="button" onClick={() => onOpen(t)} aria-label={`${t.title}${t.year ? ` (${t.year})` : ""}, details`} className="flex flex-1 flex-col text-start focus-visible:-outline-offset-2">
        <div className="relative aspect-[2/3] w-full overflow-hidden bg-bg-subtle">
          <Art src={t.poster} type={t.type} className="transition-transform group-hover:scale-[1.02]" />
          {t.rating ? (
            <span className="absolute end-1.5 top-1.5 flex items-center gap-1 rounded-lg border border-border bg-card/95 px-1.5 py-0.5 text-[11px] font-medium tabular backdrop-blur">
              <Star aria-hidden className="size-3 text-warn" />{t.rating.toFixed(1)}
            </span>
          ) : null}
        </div>
        <span className="block w-full flex-1 p-2.5 pb-0">
          <span className="line-clamp-2 text-sm font-medium leading-snug">{t.title}</span>
          <span className="mt-0.5 flex items-center gap-1 text-xs text-faint"><KindIcon type={t.type} className="size-3" />{t.type === "series" ? "Show" : "Movie"}{t.year ? ` · ${t.year}` : ""}</span>
        </span>
      </button>
      <div className="flex h-12 items-center p-2.5">
        {have ? <HavePill s={have} /> : <RequestButton t={t} blocked={blocked} className="h-7 w-full px-2 text-xs" />}
      </div>
    </div>
  );
}

export const GRID = "grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6";

export function PartialNote({ errors, what }: { errors: AppError[]; what: string }) {
  if (!errors.length) return null;
  return (
    <p role="status" className="flex items-start gap-2 rounded-xl border border-warn/30 bg-warn/5 px-3 py-2 text-xs">
      <TriangleAlert className="mt-0.5 size-3.5 shrink-0 text-warn" /> Couldn't check {[...new Set(errors.map((e) => e.name))].join(", ")}; {what}
    </p>
  );
}
