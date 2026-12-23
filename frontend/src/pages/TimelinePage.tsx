import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { motion } from "framer-motion";
import { ChevronDown, CircleCheck, CircleDashed, CirclePause, CircleHelp, CircleX, ExternalLink, GitCommitHorizontal, ImageOff, LoaderCircle, RefreshCw, Search,
  TriangleAlert, Wand2, type LucideIcon } from "lucide-react";
import { parseRef, useTimeline, type StepState, type TimelineStep } from "@/lib/crossapp";
import { useConnectorMap, useIntegrations } from "@/lib/queries";
import { appErr, isReadOnly } from "@/lib/apps";
import type { TranslateTarget } from "@/lib/subtitles";
import { TranslateDialog } from "@/components/TranslateDialog";
import { AppIcon } from "@/components/AppIcon";
import { EventIcon, EVENT_KINDS } from "@/components/ActivityFeed";
import { DownloadFiles } from "@/components/DownloadFiles";
import { AppErrors, Reasons } from "@/components/Reasons";
import { shownSteps } from "@/lib/journey";
import { EmptyState } from "@/components/States";
import { Bar } from "@/components/widgets/primitives";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { cn, timeAgo } from "@/lib/utils";

const STATE: Record<StepState, { icon: LucideIcon; label: string; cls: string }> = {
  done: { icon: CircleCheck, label: "Done", cls: "text-ok" },
  active: { icon: LoaderCircle, label: "In progress", cls: "text-sky-500" },
  waiting: { icon: CirclePause, label: "Waiting", cls: "text-amber-500" },
  failed: { icon: CircleX, label: "Problem", cls: "text-err" },
  pending: { icon: CircleDashed, label: "Not yet", cls: "text-faint" },
  unknown: { icon: CircleHelp, label: "Unknown", cls: "text-warn" },
};
const STEP_LABEL: Record<string, string> = {
  requested: "Request", added: "Library", grabbed: "Grab", downloading: "Download", imported: "Import",
  subtitles: "Subtitles", translated: "Translation", available: "Playback",
};

export function TimelinePage() {
  const [params] = useSearchParams();
  const ref = parseRef(params);
  const q = useTimeline(ref);
  const meta = useConnectorMap();
  const integrations = useIntegrations().data ?? [];
  const accents = Object.fromEntries(integrations.map((i) => [i.id, i.accent]));
  const readOnly = new Set(integrations.filter(isReadOnly).map((i) => i.id));
  const [showHistory, setShowHistory] = useState(false);
  const [translate, setTranslate] = useState<{ step: TimelineStep; target: TranslateTarget } | null>(null);

  if (!ref) {
    return <EmptyState icon={GitCommitHorizontal} title="Pick a title to follow">
      Open the Media Timeline from a movie or series in Sonarr/Radarr, a Seerr request, the activity feed, or search (<kbd className="rounded border border-border px-1">Ctrl K</kbd>).
    </EmptyState>;
  }
  if (q.isLoading) return <div className="space-y-4"><Skeleton className="h-40 rounded-2xl" /><Skeleton className="h-96 rounded-2xl" /></div>;
  if (q.isError) return <EmptyState icon={TriangleAlert} title="Couldn't build the timeline" action={<Button onClick={() => q.refetch()}><RefreshCw /> Retry</Button>}>{appErr(q.error)}</EmptyState>;
  const t = q.data!;
  const title = t.meta.title ?? ref.title ?? "Unknown title";
  const icon = (type: string) => meta[type]?.icon ?? "";
  const nothing = t.steps.length === 0;

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <Card className="flex gap-4 p-4 sm:gap-5 sm:p-5">
        <div className="aspect-[2/3] w-16 shrink-0 self-start overflow-hidden rounded-xl border border-border bg-bg-subtle sm:w-28">
          {t.meta.poster ? <img src={t.meta.poster} alt="" className="h-full w-full object-cover" /> : <div className="grid h-full place-items-center text-faint"><ImageOff className="size-5" /></div>}
        </div>
        <div className="min-w-0 flex-1">
          <p className="flex items-center gap-1.5 text-[11px] font-medium uppercase tracking-wider text-faint"><GitCommitHorizontal className="size-3.5" />Media timeline · {t.meta.type === "series" ? "Series" : "Movie"}</p>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight">{title}{t.meta.year ? <span className="font-normal text-faint"> ({t.meta.year})</span> : null}</h1>
          {t.meta.overview && <p className="mt-2 line-clamp-3 text-sm text-muted">{t.meta.overview}</p>}
          <div className="mt-3 flex flex-wrap gap-2">
            {t.meta.links.map((l, i) => (
              <span key={i} className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-card px-2 py-1 text-xs">
                <AppIcon icon={icon(l.app.type)} accent={accents[l.app.id] ?? ""} size="xs" />
                {l.href ? <Link to={l.href} className="font-medium hover:underline">{l.app.name}</Link> : <span className="font-medium">{l.app.name}</span>}
                {l.external && <a href={l.external} target="_blank" rel="noreferrer" aria-label={`Open in ${l.app.name}`} className="text-faint hover:text-fg"><ExternalLink className="size-3" /></a>}
              </span>
            ))}
          </div>
        </div>
        <Button variant="ghost" size="sm" className="self-start" onClick={() => q.refetch()} disabled={q.isFetching} aria-label="Refresh timeline">
          <RefreshCw className={cn(q.isFetching && "animate-spin")} />
        </Button>
      </Card>

      <AppErrors errors={t.errors} what="parts of this timeline may be missing." />

      {nothing ? (
        <EmptyState icon={Search} title="Nothing found for this title">
          None of your apps know about it yet. Request it in Seerr or add it in {t.meta.type === "series" ? "Sonarr" : "Radarr"}.
        </EmptyState>
      ) : (
        <Card className="p-5">
          <ol aria-label="Timeline steps" className="relative">
            {shownSteps(t.steps).map((s, i, all) => <Step key={i} s={s} last={i === all.length - 1} index={i} icon={icon} accents={accents}
              onTranslate={s.translate && !readOnly.has(s.translate.integration_id) ? () => setTranslate({ step: s, target: {
                integrationId: s.translate!.integration_id, mediaType: s.translate!.media_type, mediaId: s.translate!.media_id, title: s.translate!.title } }) : undefined} />)}
          </ol>
        </Card>
      )}

      {t.events.length > 0 && (
        <Card className="p-5">
          <button className="flex w-full items-center justify-between text-sm font-semibold" onClick={() => setShowHistory((v) => !v)} aria-expanded={showHistory}>
            Full history <span className="flex items-center gap-1 text-xs font-normal text-muted">{t.events.length} event{t.events.length === 1 ? "" : "s"} <ChevronDown className={cn("size-4 transition-transform", showHistory && "rotate-180")} /></span>
          </button>
          {showHistory && (
            <ul className="mt-3 divide-y divide-border">
              {[...t.events].reverse().map((e, i) => (
                <li key={i} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2 text-[13px]">
                  <EventIcon kind={e.kind} />
                  <span className="w-28 shrink-0 font-medium">{EVENT_KINDS[e.kind]?.label ?? e.kind}</span>
                  <span className={cn("min-w-0 flex-1 text-muted", e.kind === "failed" ? "break-words max-sm:order-last max-sm:basis-full" : "truncate")}>{e.title}{e.detail ? ` · ${e.detail}` : ""}</span>
                  {e.ts && <time dateTime={e.ts} title={new Date(e.ts).toLocaleString()} className="ms-auto shrink-0 text-xs text-faint tabular">{new Date(e.ts).toLocaleDateString()}</time>}
                </li>
              ))}
            </ul>
          )}
        </Card>
      )}
      <TranslateDialog target={translate?.target ?? null} done={translate?.step.translate?.done} onClose={() => setTranslate(null)} />
    </div>
  );
}

function Step({ s, last, index, icon, accents, onTranslate }: { s: TimelineStep; last: boolean; index: number; icon: (type: string) => string; accents: Record<number, string>; onTranslate?: () => void }) {
  const st = STATE[s.state];
  const Icon = st.icon;
  const named = s.title !== STEP_LABEL[s.key] || !s.detail; // the label above says it already
  return (
    <motion.li initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: Math.min(index * 0.04, 0.3) }}
      className="relative flex gap-4 pb-6 last:pb-0" data-state={s.state} data-step={s.key}>
      {!last && <span aria-hidden className={cn("absolute start-[11px] top-7 bottom-1 w-px", s.state === "done" ? "bg-ok/40" : "bg-border")} />}
      <Icon aria-hidden className={cn("relative z-[1] mt-0.5 size-6 shrink-0 rounded-full bg-card", st.cls, s.state === "active" && "animate-spin [animation-duration:2.5s]")} />
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-baseline gap-x-2">
          <span className="text-[11px] font-medium uppercase tracking-wider text-faint">{STEP_LABEL[s.key] ?? s.key}</span>
          <span className={cn("text-[11px] font-medium", st.cls)}>{st.label}</span>
          {s.ts && <time dateTime={s.ts} title={new Date(s.ts).toLocaleString()} className="ms-auto text-xs text-faint tabular">{timeAgo(s.ts)}</time>}
        </div>
        <p className="mt-0.5 font-medium">{named ? s.title : s.detail}</p>
        {named && s.detail && <p className="mt-0.5 break-words text-sm text-muted">{s.detail}</p>}
        <Reasons reasons={s.reasons} app={s.app?.name} tone={s.state === "failed" ? "err" : "warn"} className="mt-1.5 text-[13px]" />
        {s.progress != null && s.state === "active" && !s.importing && <Bar value={s.progress} accent="#0ea5e9" label={`${s.title} progress`} className="mt-2 max-w-sm" />}
        <DownloadFiles step={s} />
        {onTranslate && <Button size="sm" className="mt-2" onClick={onTranslate}><Wand2 /> Translate…</Button>}
        {(s.app || s.external) && (
          <div className="mt-2 flex flex-wrap items-center gap-3 text-xs">
            {[s, s.via].map((x) => {
              if (!x?.app) return null;
              const name = <><AppIcon icon={icon(x.app.type)} accent={accents[x.app.id] ?? ""} size="xs" />{x.app.name}</>;
              return x.href ? <Link key={x.app.id} to={x.href} className="inline-flex items-center gap-1.5 text-muted underline-offset-2 hover:text-fg hover:underline">{name}</Link>
                : <span key={x.app.id} className="inline-flex items-center gap-1.5 text-faint">{name}</span>;
            })}
            {s.external && <a href={s.external} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-muted hover:text-fg"><ExternalLink className="size-3" />Open app</a>}
          </div>
        )}
      </div>
    </motion.li>
  );
}
