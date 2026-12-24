import { useState, type ReactNode } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Captions, CircleAlert, Clapperboard, Languages, LoaderCircle, PartyPopper, RotateCcw, Search, Sparkles, type LucideIcon } from "lucide-react";
import { api } from "@/lib/api";
import { appErr, isReadOnly } from "@/lib/apps";
import {
  canTranslate, episodeRanges, langState, translateSource, type Coverage, type CoverageItem, type Gap, type LangState, type TranslationState, type Unit,
} from "@/lib/journey";
import { appErrorLines, whyText, type Reason } from "@/lib/reasons";
import { useIntegrations } from "@/lib/queries";
import { Reasons } from "@/components/Reasons";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { cn } from "@/lib/utils";

// ---- actions: search Bazarr, translate with Lingarr, retry failed translations --------------------------------
type Act =
  | { kind: "search"; lang: string; units: Unit[] }
  | { kind: "translate"; lang: string; units: Unit[] }
  | { kind: "retry"; lang: string; units: Unit[] };

export function useCoverageActions(cov: Coverage | undefined, kind: "movie" | "series", itemId: number, title: string) {
  const qc = useQueryClient();
  const integrations = useIntegrations().data ?? [];
  const bazarr = integrations.find((i) => i.id === cov?.bazarr?.id);
  const lingarr = integrations.find((i) => i.id === cov?.lingarr?.id);
  const name = (code: string) => cov?.languages.find((l) => l.code === code)?.name ?? code;
  const what = (units: Unit[]) => (kind === "movie" ? title : units.length === 1 ? `${title} ${units[0].label}` : `${units.length} episodes of ${title}`);
  const m = useMutation({
    mutationFn: async (a: Act) => {
      const items = a.units.map((u) => ({ u, it: cov?.items[u.key] }));
      if (a.kind === "search") {
        let n = 0;
        for (const { u, it } of items.slice(0, 100)) {
          const sub = it?.subs.find((s) => s.code === a.lang);
          if (!it?.bazarr_id || !bazarr) continue;
          await api(`/api/apps/${bazarr.id}/subtitles/search`, { method: "POST", json: {
            kind: kind === "movie" ? "movie" : "episode", id: it.bazarr_id, series_id: kind === "movie" ? undefined : itemId,
            language: a.lang, forced: !!sub?.forced, hi: !!sub?.hi, title: kind === "movie" ? title : `${title} ${u.label}` } });
          n++;
        }
        return `${bazarr?.name ?? "Bazarr"} is searching for ${name(a.lang)} subtitles for ${n === 1 && kind === "series" ? a.units[0].label : what(a.units)}.`;
      }
      if (a.kind === "translate") {
        const ids = items.map(({ it }) => it?.lingarr_id).filter((x): x is number => !!x).slice(0, 200);
        if (!lingarr || !ids.length) throw new Error("Lingarr doesn't know these episodes yet");
        const r = await api<TranslateResult>(`/api/apps/${lingarr.id}/translate`, { method: "POST", json: {
          media_type: kind === "movie" ? "Movie" : "Episode", media_ids: ids, target: a.lang, title: what(a.units),
          show_id: kind === "movie" ? undefined : cov?.lingarr?.media_id ?? undefined, show_title: kind === "movie" ? "" : title } });
        return translateOutcome(r, lingarr.name, name(a.lang), labelOf(a.units, cov));
      }
      const jobs = items.map(({ it }) => it?.translations.find((t) => t.target?.toLowerCase() === a.lang)?.job_id).filter((x): x is number => !!x);
      if (!lingarr || !jobs.length) throw new Error("No failed translations to retry");
      for (const id of jobs) await api(`/api/apps/${lingarr.id}/jobs/${id}/retry`, { method: "POST" });
      return `${lingarr.name} is retrying ${jobs.length === 1 ? "the translation" : `${jobs.length} translations`} into ${name(a.lang)}.`;
    },
    onSuccess: (msg) => {
      if (typeof msg === "string") toast.success(msg);
      else if (msg.ok) toast.success(msg.title, { description: msg.description });
      else toast.warning(msg.title, { description: msg.description });
      qc.invalidateQueries({ queryKey: ["journey-coverage"] });
      qc.invalidateQueries({ queryKey: ["timeline"] });
    },
    onError: (e) => toast.error("That didn't work", { description: appErr(e) }),
  });
  return {
    run: m.mutate, runAsync: m.mutateAsync, busy: m.isPending, pending: m.variables, bazarr,
    can: { search: !!bazarr && !isReadOnly(bazarr), translate: !!lingarr && !isReadOnly(lingarr) },
    names: { bazarr: bazarr?.name ?? "Bazarr", lingarr: lingarr?.name ?? "Lingarr" }, name,
  };
}
export type CoverageActions = ReturnType<typeof useCoverageActions>;

type TranslateResult = { ok: boolean; queued: number | null; skipped?: Record<string, number[]> };
type Outcome = { ok: boolean; title: string; description?: string };

/** Lingarr episode ids → "S02E03" labels, for saying which episodes were skipped. */
function labelOf(units: Unit[], cov: Coverage | undefined) {
  const by = new Map<number, string>();
  for (const u of units) {
    const id = cov?.items[u.key]?.lingarr_id;
    if (id) by.set(id, u.label);
  }
  return (id: number) => by.get(id) ?? `#${id}`;
}

const SKIP_TEXT: Record<string, string> = {
  "already translated": "already translated",
  "no subtitle in a source language": "no subtitle in a language Lingarr translates from",
  "no video file in Lingarr": "Lingarr has no video file for it yet (sync Sonarr in Lingarr)",
  "no season folder in Lingarr": "Lingarr has no folder for the season yet (sync Sonarr in Lingarr)",
  "not found in Lingarr": "Lingarr doesn't know the episode yet (sync Sonarr in Lingarr)",
};

/** Say what Lingarr actually took on: how many translations were queued and why the rest were skipped. */
export function translateOutcome(r: TranslateResult, app: string, lang: string, label: (id: number) => string): Outcome {
  if (r.queued == null) return { ok: true, title: `Sent to ${app}: it translates into ${lang} if it finds a subtitle to start from.` };
  const why = Object.entries(r.skipped ?? {}).filter(([, ids]) => ids.length)
    .map(([k, ids]) => `${ids.slice(0, 4).map(label).join(", ")}${ids.length > 4 ? ` +${ids.length - 4}` : ""}: ${SKIP_TEXT[k] ?? k}`);
  const description = why.length ? `Skipped ${why.join(" · ")}` : undefined;
  if (!r.queued) return { ok: false, title: `${app} didn't start a translation into ${lang}`, description };
  return { ok: true, title: `${app} queued ${r.queued === 1 ? "a translation" : `${r.queued} translations`} into ${lang}.`, description };
}

// ---- "What's missing": every gap in one calm list, each with its fix ------------------------------------------------
const TONE = {
  warn: "bg-warn/10 text-warn", info: "bg-sky-500/10 text-sky-500", violet: "bg-violet-500/10 text-violet-500", err: "bg-err/10 text-err",
};

export function WhatsMissing({ units, gaps, cov, actions, kind, video, children }: {
  units: Unit[]; gaps: Gap[]; cov: Coverage | undefined; actions: CoverageActions; kind: "movie" | "series";
  /** Episodes (or the movie) not on disk, with the button that asks Sonarr/Radarr for them. */
  video?: { units: Unit[]; action: ReactNode; downloading: number; later?: number };
  children?: ReactNode;
}) {
  const [confirm, setConfirm] = useState<Act | null>(null);
  const n = (k: number) => (kind === "movie" ? "" : `${k} episode${k === 1 ? "" : "s"}`);
  const rows: ReactNode[] = [];
  if (video?.units.length) {
    rows.push(<GapRow key="video" icon={Clapperboard} tone="warn" units={kind === "series" ? video.units : []}
      text={kind === "movie" ? <><b>Not downloaded</b> yet</> : <><b>{n(video.units.length)}</b> not downloaded{video.later ? <span className="text-muted"> · {video.later} more not aired yet</span> : null}</>} action={video.action} />);
  }
  if (video?.downloading) {
    rows.push(<GapRow key="dl" icon={LoaderCircle} spin tone="info" units={[]} text={<><b>{n(video.downloading)}</b> downloading right now</>} />);
  }
  for (const g of gaps) {
    const busy = actions.busy && actions.pending?.lang === g.lang.code && actions.pending?.kind === (g.kind === "subs" ? "search" : g.kind === "failed" ? "retry" : "translate");
    const count = kind === "movie" ? "" : ` on ${n(g.units.length)}`;
    const ask = (a: Act) => (a.units.length > 1 ? setConfirm(a) : actions.run(a));
    if (g.kind === "subs") {
      rows.push(<GapRow key={`s-${g.lang.code}`} icon={Captions} tone="warn" units={kind === "series" ? g.units : []}
        text={<><b>{g.lang.name}</b> subtitles missing{count}</>}
        action={actions.can.search && <Button size="sm" variant="secondary" disabled={busy} onClick={() => ask({ kind: "search", lang: g.lang.code, units: g.units })}><Search /> Search {actions.names.bazarr}</Button>} />);
    } else if (g.kind === "translate") {
      const src = translateSource(cov, cov?.items[g.units[0].key], g.lang.code);
      rows.push(<GapRow key={`t-${g.lang.code}`} icon={Sparkles} tone="violet" units={kind === "series" && g.units.length < gapTotal(gaps, g) ? g.units : []}
        text={<>{actions.names.lingarr} can translate {kind === "movie" ? "it" : g.units.length < gapTotal(gaps, g) ? <b>{g.units.length} of them</b> : <b>{g.units.length === 1 ? "it" : `all ${g.units.length}`}</b>} into <b>{g.lang.name}</b>{src ? <> from {src}</> : null}</>}
        action={actions.can.translate && <Button size="sm" variant="secondary" disabled={busy} onClick={() => ask({ kind: "translate", lang: g.lang.code, units: g.units })}><Languages /> Translate</Button>} />);
    } else if (g.kind === "translating") {
      const running = g.units.map((u) => langState(cov?.items[u.key], g.lang.code)).filter((x) => x.state === "translating");
      const pct = running.find((x) => x.tr?.progress != null)?.tr?.progress;
      rows.push(<GapRow key={`r-${g.lang.code}`} icon={LoaderCircle} spin tone="info" units={kind === "series" ? g.units : []}
        text={<><b>{g.lang.name}</b> translation{kind === "movie" ? "" : `s`} under way{count}{pct != null ? ` · ${Math.round(pct)}%` : ""}</>} />);
    } else {
      const why = differentReasons(g.units.map((u) => langState(cov?.items[u.key], g.lang.code).tr));
      rows.push(<GapRow key={`f-${g.lang.code}`} icon={CircleAlert} tone="err" units={kind === "series" ? g.units : []}
        text={<><b>{g.lang.name}</b> translation failed{count}<Reasons reasons={why} app={actions.names.lingarr} className="mb-1 mt-0.5" /></>}
        action={actions.can.translate && <Button size="sm" variant="secondary" disabled={busy} onClick={() => ask({ kind: "retry", lang: g.lang.code, units: g.units })}><RotateCcw /> Retry</Button>} />);
    }
  }
  const onDisk = units.filter((u) => u.hasFile).length;
  return (
    <section aria-label="What's missing" className="rounded-xl border border-border bg-bg-subtle/30 p-3">
      <div className="flex flex-wrap items-center gap-2 px-1">
        <h3 className="text-sm font-semibold">What's missing</h3>
        {cov && cov.languages.length > 0 && <span className="text-xs text-faint">Subtitles checked in {cov.languages.map((l) => l.name).join(", ")}</span>}
        {children}
      </div>
      {rows.length ? <ul className="mt-2 space-y-1.5">{rows}</ul> : (
        <p className="mt-2 flex items-center gap-2 rounded-lg px-1 py-1.5 text-sm text-ok">
          <PartyPopper className="size-4" />
          {kind === "movie" ? "Nothing. It's on disk" : `Nothing. All ${onDisk} episodes are on disk`}{cov?.languages.length ? ` with ${cov.languages.map((l) => l.name).join(" and ")} subtitles` : ""}.
        </p>
      )}
      {!cov?.bazarr && !cov?.lingarr && cov && <p className="mt-2 px-1 text-xs text-faint">Add Bazarr (and Lingarr) to see which subtitles and translations are missing too.</p>}
      {cov && cov.errors.length > 0 && <ul className="mt-2 px-1 text-xs text-warn">{appErrorLines(cov.errors).map((l) => <li key={l.name}>Couldn't check {l.name}: {l.text}</li>)}</ul>}
      {confirm && (
        <ConfirmDialog open onOpenChange={(o) => !o && setConfirm(null)} busy={actions.busy}
          title={confirm.kind === "search" ? `Search ${actions.names.bazarr} for ${actions.name(confirm.lang)} subtitles?` : confirm.kind === "translate" ? `Translate ${confirm.units.length} episodes into ${actions.name(confirm.lang)}?` : `Retry ${confirm.units.length} translations?`}
          description={confirm.kind === "search" ? `${actions.names.bazarr} searches your subtitle providers for ${episodeRanges(confirm.units)}.`
            : confirm.kind === "translate" ? `${actions.names.lingarr} translates an existing subtitle for ${episodeRanges(confirm.units)} using the translation service set in ${actions.names.lingarr}. This can cost API credits.`
            : `${actions.names.lingarr} runs the failed translations for ${episodeRanges(confirm.units)} again.`}
          confirmLabel={confirm.kind === "search" ? "Search" : confirm.kind === "translate" ? "Translate" : "Retry"}
          onConfirm={() => actions.run(confirm, { onSettled: () => setConfirm(null) })} />
      )}
    </section>
  );
}

/** Why these translations failed, each reason once: a whole season usually fails for the same one. */
function differentReasons(trs: (TranslationState | undefined)[]): Reason[] {
  const all = trs.flatMap((t) => t?.reasons ?? (t?.error ? [{ why: null, fix: null, said: t.error }] : []));
  return all.filter((r, i) => all.findIndex((x) => (r.why ? x.why === r.why : x.said === r.said)) === i).slice(0, 3);
}

const gapTotal = (gaps: Gap[], g: Gap) => gaps.find((x) => x.kind === "subs" && x.lang.code === g.lang.code)?.units.length ?? g.units.length;

function GapRow({ icon: Icon, tone, text, units, action, spin }: { icon: LucideIcon; tone: keyof typeof TONE; text: ReactNode; units: Unit[]; action?: ReactNode; spin?: boolean }) {
  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-1.5 rounded-lg bg-card px-2.5 py-2">
      <span className={cn("grid size-7 shrink-0 place-items-center rounded-lg", TONE[tone])}><Icon className={cn("size-4", spin && "animate-spin [animation-duration:2.5s]")} /></span>
      <span className="min-w-[12rem] flex-1 text-sm [&_b]:font-semibold">
        {text}
        {units.length > 0 && <span className="block truncate font-mono text-[11px] text-faint" title={episodeRanges(units, 999)}>{episodeRanges(units)}</span>}
      </span>
      {action && <span className="ms-auto">{action}</span>}
    </li>
  );
}

// ---- per-episode language badges -----------------------------------------------------------------------------------
const BADGE: Record<Exclude<LangState, "none">, { cls: string; label: string }> = {
  have: { cls: "border-ok/30 bg-ok/10 text-ok", label: "on disk" },
  embedded: { cls: "border-ok/30 bg-ok/5 text-ok/80 border-dashed", label: "built into the video" },
  translated: { cls: "border-violet-500/30 bg-violet-500/10 text-violet-500", label: "translated by Lingarr" },
  translating: { cls: "border-sky-500/30 bg-sky-500/10 text-sky-500", label: "translating now" },
  queued: { cls: "border-sky-500/30 bg-sky-500/5 text-sky-500", label: "queued for translation" },
  failed: { cls: "border-err/40 bg-err/10 text-err", label: "translation failed" },
  missing: { cls: "border-warn/40 bg-transparent text-warn border-dashed", label: "missing" },
};

/** Two-letter language chips for one episode/movie; the gaps open a small menu with the fixes. */
export function LangBadges({ unit, cov, actions }: { unit: Unit; cov: Coverage | undefined; actions: CoverageActions }) {
  if (!cov || !cov.languages.length || !unit.hasFile) return null;
  const item: CoverageItem | undefined = cov.items[unit.key];
  return (
    <span className="flex flex-wrap items-center gap-1" aria-label={`${unit.label} subtitles`}>
      {cov.languages.map((l) => {
        const { state, tr } = langState(item, l.code);
        if (state === "none") return null;
        const b = BADGE[state];
        const desc = `${l.name}: ${b.label}${tr?.status === "in_progress" && tr.progress != null ? ` (${Math.round(tr.progress)}%)` : ""}${state === "failed" && (whyText(tr?.reasons) || tr?.error) ? `. ${whyText(tr?.reasons) || tr?.error}` : ""}`;
        const chip = (
          <span className={cn("inline-flex h-5 min-w-7 items-center justify-center gap-0.5 rounded-md border px-1 font-mono text-[10px] font-semibold uppercase", b.cls,
            state === "translating" && "animate-pulse")}>{l.code}</span>
        );
        const fixes = [
          state === "missing" && actions.can.search && { label: `Search ${actions.names.bazarr} for ${l.name}`, icon: Search, run: () => actions.run({ kind: "search", lang: l.code, units: [unit] }) },
          (state === "missing" || state === "failed") && actions.can.translate && canTranslate(cov, item, l.code) && { label: `Translate into ${l.name}`, icon: Languages, run: () => actions.run({ kind: "translate", lang: l.code, units: [unit] }) },
          state === "failed" && actions.can.translate && { label: "Retry the translation", icon: RotateCcw, run: () => actions.run({ kind: "retry", lang: l.code, units: [unit] }) },
        ].filter(Boolean) as { label: string; icon: LucideIcon; run: () => void }[];
        if (!fixes.length) return <span key={l.code} title={desc} aria-label={desc}>{chip}</span>;
        return (
          <DropdownMenu key={l.code}>
            <DropdownMenuTrigger asChild>
              <button type="button" title={desc} aria-label={`${desc}. Options`} className="rounded-md outline-none focus-visible:ring-2 focus-visible:ring-fg/30">{chip}</button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-64">
              <DropdownMenuLabel className="text-xs font-normal text-muted">{unit.label} · {desc}</DropdownMenuLabel>
              {fixes.map((f) => <DropdownMenuItem key={f.label} onSelect={f.run} disabled={actions.busy}><f.icon /> {f.label}</DropdownMenuItem>)}
            </DropdownMenuContent>
          </DropdownMenu>
        );
      })}
    </span>
  );
}

/** "AR 18/24" chips for a season: how many episodes on disk have each language. */
export function SeasonLangs({ units, cov }: { units: Unit[]; cov: Coverage | undefined }) {
  const on = units.filter((u) => u.hasFile);
  if (!cov || !on.length) return null;
  const rows = cov.languages.map((l) => {
    const states = on.map((u) => langState(cov.items[u.key], l.code).state);
    if (states.every((s) => s === "none")) return null;
    const have = states.filter((s) => s === "have" || s === "embedded" || s === "translated").length;
    return { l, have, full: have === on.length };
  }).filter(Boolean) as { l: { code: string; name: string }; have: number; full: boolean }[];
  return (
    <span className="hidden shrink-0 items-center gap-1 whitespace-nowrap lg:flex">
      {rows.map((r) => (
        <span key={r.l.code} title={`${r.l.name} subtitles on ${r.have} of ${on.length} episodes`}
          className={cn("rounded-md px-1 font-mono text-[10px] font-semibold uppercase tabular", r.full ? "bg-ok/10 text-ok" : "bg-warn/10 text-warn")}>
          {r.l.code} {r.have}/{on.length}
        </span>
      ))}
    </span>
  );
}
