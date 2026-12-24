import { useQuery, type QueryClient } from "@tanstack/react-query";
import { api } from "./api";
import { timelineHref, type AppError, type AppRef, type MediaRef, type StepState, type Timeline, type TimelineStep } from "./crossapp";
import type { CommandState } from "./apps";
import type { Reason } from "./reasons";
import { formatBytes, formatProgress } from "./utils";

// ---- the board: titles on their way (GET /api/journeys) ----------------------------------------------
export interface JourneyItem {
  key: string; ref: MediaRef; type: "movie" | "series"; title: string | null; year: number | null; image: string | null;
  stage: string; state: StepState; detail: string; ts: string | null; progress: number | null; app: AppRef; href: string | null;
  reached: string[]; events: number; group: JourneyGroup;
  /** The title is on disk already: this is about a new file for it. */
  upgrade?: boolean;
  /** Downloaded: Sonarr/Radarr is taking it in, or is about to. */
  importing?: boolean;
}
/** Sections of the board: something's wrong, still going on, or arrived (or declined). */
export type JourneyGroup = "attention" | "moving" | "finished";
export interface JourneysData { stages: { key: string; label: string }[]; items: JourneyItem[]; errors: AppError[]; days: number }

export function useJourneys() {
  return useQuery({ queryKey: ["journeys"], queryFn: () => api<JourneysData>("/api/journeys"), refetchInterval: 30_000, retry: 1 });
}

/** How a download is doing, in the same words on every page: waiting, downloading, importing. */
export function downloadLabel(d: { attention?: boolean; waiting?: boolean; importing?: boolean; stuck?: boolean; progress?: number | null; upgrade?: boolean; to?: string | null }): string {
  const w = d.attention ? "needs attention"
    : d.importing ? (d.waiting ? "waiting to import" : "importing")
    : d.stuck ? `stuck${d.progress != null ? ` at ${formatProgress(Math.min(99.9, d.progress))}` : ""}`
    : d.waiting ? "waiting to download"
    : `downloading${d.progress != null ? ` ${formatProgress(Math.min(99.9, d.progress))}` : ""}`; // 100% is importing
  return d.upgrade ? `Upgrade${d.to ? ` to ${d.to}` : ""}: ${w}` : w[0].toUpperCase() + w.slice(1);
}

/** Where a title is now, in words that need no legend. */
export function whereLabel(j: Pick<JourneyItem, "stage" | "state" | "progress" | "group" | "upgrade" | "importing">): string {
  switch (j.stage) {
    case "requested": return j.state === "waiting" ? "Waiting for approval" : j.state === "failed" ? "Request failed" : "Requested";
    case "approved": return j.state === "failed" ? "Declined" : "Approved, no release yet";
    case "grabbed": return j.group === "attention" ? "Never imported" : j.upgrade ? "Upgrade grabbed" : "Grabbed";
    case "downloading":
      return downloadLabel({ ...j, attention: j.state === "failed", waiting: j.state === "waiting" });
    case "imported": return j.upgrade ? "Upgraded" : "In your library";
    default: return j.stage;
  }
}

/** What an upgrade goes through: it starts from the file that's there, not from a request. */
const UPGRADE_STEPS = [{ key: "have", label: "On disk" }, { key: "grabbed", label: "New release grabbed" }, { key: "downloading", label: "Download" }, { key: "imported", label: "File replaced" }];

export interface CardStep { key: string; label: string; at: "done" | "now" | "todo" }
/** The steps on a title's card, and how far it is. */
export function cardSteps(j: Pick<JourneyItem, "stage" | "reached" | "upgrade">, stages: { key: string; label: string }[]): CardStep[] {
  const route = j.upgrade ? UPGRADE_STEPS : stages;
  const at = route.findIndex((s) => s.key === j.stage);
  // a title added straight to Sonarr/Radarr was never requested, so those steps stay blank instead of counting as done
  return route.map((s, n) => ({ ...s, at: n === at ? "now" : j.reached.includes(s.key) || (n < at && s.key !== "requested" && s.key !== "approved") ? "done" : "todo" }));
}

// ---- one title's journey, derived from its Media Timeline ---------------------------------------------
export type StageKey = "have" | "requested" | "added" | "search" | "download" | "import" | "subtitles" | "translate" | "available";
export interface JourneyStage {
  key: StageKey; label: string; apps: string[]; what: string;
  state: StepState; steps: TimelineStep[]; implied: boolean;
  /** Not reached, and the title doesn't need it: nobody had to request it, or nothing had to be translated. */
  optional: boolean;
  /** Part of replacing a file that's there already, instead of getting the first one. */
  upgrade?: boolean;
}

/** The fixed route a title takes, and which app types do the work at each step. */
export const STAGES: { key: StageKey; label: string; apps: string[]; what: string }[] = [
  { key: "requested", label: "Requested", apps: ["seerr"], what: "Someone asks for a movie or show." },
  { key: "added", label: "In the library", apps: ["sonarr", "radarr"], what: "Sonarr/Radarr add the title and monitor it with a quality profile." },
  { key: "search", label: "Search & grab", apps: ["prowlarr", "sonarr", "radarr"], what: "Indexers are searched and the best matching release is grabbed." },
  { key: "download", label: "Download", apps: ["qbittorrent", "sabnzbd"], what: "The download client fetches the release." },
  { key: "import", label: "Import", apps: ["sonarr", "radarr"], what: "The finished download is renamed and moved into the library." },
  { key: "subtitles", label: "Subtitles", apps: ["bazarr"], what: "Bazarr finds subtitles in your languages." },
  { key: "translate", label: "Translation", apps: ["lingarr"], what: "Lingarr translates subtitles into the languages that are still missing." },
  { key: "available", label: "Ready to watch", apps: ["jellyfin", "plex"], what: "The media server adds it to your library." },
];

const PRIORITY: StepState[] = ["active", "failed", "waiting", "unknown", "done", "pending"];
const NOT_IN = /^Not in /;

function stageOf(s: TimelineStep): StageKey | null {
  switch (s.key) {
    case "requested": return "requested";
    case "added": return "added";
    case "grabbed": return NOT_IN.test(s.title) ? "added" : "search";
    case "downloading": return s.manual_import ? "import" : "download"; // downloaded, but the import is what's holding it up
    case "imported": return "import";
    case "subtitles": return "subtitles";
    case "translated": return "translate";
    case "available": return "available";
    default: return null;
  }
}

/** stageOf for all steps of a title: what the download client says goes with the Sonarr/Radarr step about the same download, also when that one is waiting to import. */
function placed(steps: TimelineStep[]): (s: TimelineStep) => StageKey | null {
  const at = new Map<string, StageKey | null>();
  for (const s of steps) if (s.queue?.download_id && at.get(s.queue.download_id) !== "download") at.set(s.queue.download_id, stageOf(s));
  return (s) => (s.key === "downloading" && !s.queue && s.download_id && at.get(s.download_id)) || stageOf(s);
}

/** The state that counts among some steps, as they're shown: a download is as far as its client says, not Sonarr/Radarr's older news. */
const stateOf = (steps: TimelineStep[]): StepState => { const shown = shownSteps(steps); return PRIORITY.find((p) => shown.some((s) => s.state === p)) ?? "pending"; };

/** Collapse timeline steps into the fixed journey stages. Stages whose apps aren't configured are left out. */
export function journeyStages(t: Pick<Timeline, "steps" | "apps_considered">, kind: "movie" | "series"): JourneyStage[] {
  const live = t.steps.filter((s) => s.queue);
  if (live.length && live.every((s) => s.upgrade)) return upgradeStages(t);
  const have = new Set(t.apps_considered);
  const arr = kind === "movie" ? "radarr" : "sonarr";
  const byStage = new Map<StageKey, TimelineStep[]>(), place = placed(t.steps);
  for (const s of t.steps) {
    const k = place(s);
    if (k) byStage.set(k, [...(byStage.get(k) ?? []), s]);
  }
  const stages: JourneyStage[] = STAGES
    .filter((d) => {
      if (["added", "search", "import"].includes(d.key)) return have.has(arr);
      if (d.key === "download") return have.has(arr) || d.apps.some((a) => have.has(a));
      return d.apps.some((a) => have.has(a));
    })
    .map((d) => {
      const steps = byStage.get(d.key) ?? [];
      let state = stateOf(steps);
      if (d.key === "added" && steps.some((s) => s.key === "added")) state = "done";
      return { ...d, state, steps, implied: false, optional: false };
    });
  // a later stage that's done or under way means earlier ones without news happened too
  // (e.g. imported before history was kept, or an episode is downloading while the series itself waits for more)
  const started = (s: JourneyStage) => ["download", "import"].includes(s.key) && ["waiting", "failed"].includes(s.state); // it's in the queue, so it was grabbed
  // Sonarr/Radarr has the title but no file: that it's in the media server doesn't mean it was grabbed and downloaded
  const noFile = byStage.get("added")?.some((s) => s.key === "added") && !byStage.has("import");
  for (let i = stages.length - 2; i >= 0; i--) {
    // what's in the queue right now is news, whatever arrived before: an older season doesn't mean this one is done
    if (stages[i].key === "download" && stages[i].steps.some((s) => s.state === "waiting")) continue;
    const later = stages.slice(i + 1).some((s) => !(noFile && s.key === "available" && ["search", "download"].includes(stages[i].key)) && (s.state === "done" || s.state === "active" || started(s)) && s.key !== "subtitles" && s.key !== "translate");
    if (later && (stages[i].state === "pending" || stages[i].state === "waiting") && ["requested", "added", "search", "download"].includes(stages[i].key)) {
      if (stages[i].key === "requested" && stages[i].steps.length) continue; // "not requested" is a real answer, not a gap
      stages[i] = { ...stages[i], state: "done", implied: true };
    }
  }
  return stages.map((s, i) => {
    if (s.state !== "pending") return s;
    const later = stages.slice(i + 1).some((x) => x.state === "done");
    return { ...s, optional: s.key === "translate" || (["requested", "subtitles"].includes(s.key) && later) };
  });
}

/** The route of an upgrade: what you have (and can watch) comes first, then the new file on its way to take its place. */
function upgradeStages(t: Pick<Timeline, "steps" | "apps_considered">): JourneyStage[] {
  const have = new Set(t.apps_considered);
  const place = placed(t.steps);
  const of = (...keys: StageKey[]) => t.steps.filter((s) => keys.includes(place(s)!));
  const stage = (key: StageKey, over: Partial<JourneyStage>): JourneyStage => ({ ...STAGES.find((d) => d.key === key)!, state: "pending", steps: [], implied: false, optional: false, upgrade: true, ...over });
  const swap = of("import").filter((s) => s.key === "downloading"), get = of("download");
  return [
    stage("import", { key: "have", label: "On disk", what: "The file you have now. It stays, and you can watch it, until the new one takes its place.", state: "done",
      steps: [...of("requested").filter((s) => s.state !== "pending"), ...of("added"), ...of("import").filter((s) => s.key !== "downloading"), ...of("available")] }),
    ...(["subtitles", "translate"] as const).filter((k) => STAGES.find((d) => d.key === k)!.apps.some((a) => have.has(a)))
      .map((k) => stage(k, { steps: of(k), state: stateOf(of(k)), optional: stateOf(of(k)) === "pending" })),
    stage("search", { label: "New release", what: "A release to replace your file with is found and grabbed.", state: "done", steps: of("search") }),
    stage("download", { steps: get, state: swap.length && !get.some((s) => s.queue) ? "done" : stateOf(get) }),
    stage("import", { label: "Replace file", what: "The new file goes into the library and the old one is removed.", steps: swap, state: stateOf(swap) }),
  ];
}

/** Index of the last stage the title needs: an optional one after it isn't where the journey ends. */
const lastNeeded = (stages: JourneyStage[]) => stages.reduce((at, s, i) => (s.optional ? at : i), -1);

/** Index of the stage a title is at now: the first one that isn't finished and still has to happen. */
export function currentStage(stages: JourneyStage[]): number {
  const skip = (s: JourneyStage) => s.state === "done" || s.optional || (s.key === "requested" && s.state === "pending")
    || (!!s.upgrade && ["subtitles", "translate"].includes(s.key)); // those are about the file you have, not the one on its way
  const i = stages.findIndex((s) => !skip(s));
  return i === -1 ? lastNeeded(stages) : i;
}

/** The one-line answer for a title: can I watch it, and if not (or not fully), what's in the way. */
export function journeySummary(stages: JourneyStage[], missingEpisodes = 0): { lead: string; rest: string } {
  const now = stages[currentStage(stages)];
  const last = stages[lastNeeded(stages)];
  const eps = new Set(now.steps.map((s) => s.queue?.label.match(/^S\d+E\d+/i)?.[0]).filter(Boolean)).size;
  const live = now.steps.filter((s) => s.queue), ups = live.filter((s) => s.upgrade).length;
  const some = ups > 0 && ups < live.length ? `, ${ups} of them ${ups === 1 ? "an upgrade" : "upgrades"}` : "";
  const open = now.state === "done" ? "" : `${ups && !some ? "Upgrade" : now.label}: ${STATE_WORD[now.state]}${eps > 1 ? ` (${eps} episodes${some})` : ""}`;
  const missing = missingEpisodes > 0 ? `${missingEpisodes} episode${missingEpisodes === 1 ? "" : "s"} still missing` : "";
  if (stages[0].key === "have") return { lead: stages[0].steps.some((s) => s.key === "available" && s.state === "done") ? "Ready to watch" : "In your library", rest: [open, missing].filter(Boolean).join(" · ") };
  if (last.state === "done" && (last.key === "available" || !open)) {
    return { lead: last.key === "available" ? "Ready to watch" : "In your library", rest: [open, missing].filter(Boolean).join(" · ") };
  }
  const need = stages.filter((s) => !s.optional);
  return { lead: open, rest: `${need.filter((s) => s.state === "done").length} of ${need.length} steps done` };
}
const STATE_WORD: Record<StepState, string> = { done: "done", active: "in progress", waiting: "waiting", failed: "needs attention", pending: "not yet", unknown: "couldn't be checked" };

/** The file a download replaces and what comes in its place, in the same words for both. Null when it's the first file. */
export function swapOf(x: TimelineStep): { have: string; file: string | null; next: string } | null {
  const all = x.group ?? [x], ups = all.flatMap((s) => (s.upgrade ? [s.upgrade] : []));
  if (!ups.length) return null;
  const say = (...bits: (string | null | undefined)[]) => bits.filter(Boolean).join(" · ") || "Quality unknown";
  const u = ups[0], size = (n: number | null) => (n ? formatBytes(n) : null);
  if (all.length < 2) return { have: say(u.have, size(u.size)), file: u.file ?? null, next: say(u.new, size(u.new_size)) };
  const have = [...new Set(ups.map((q) => q.have).filter(Boolean))].join(" and ");
  return { have: say(ups.length === all.length ? `All ${all.length} episodes` : `${ups.length} of these ${all.length} episodes`, have), file: null, next: say(u.new) };
}

/** The queue items that are one download: a season pack is in the queue once per episode. */
export const sameDownload = (x: TimelineStep, steps: TimelineStep[]) =>
  (x.queue?.download_id ? steps.filter((s) => s.queue?.download_id === x.queue!.download_id && s.app?.id === x.app?.id) : [x]);

/** One download, told by both Sonarr/Radarr and its download client. The client knows best how it's going, until it's done or Sonarr/Radarr has a problem with it. */
function withClient(x: TimelineStep, via: TimelineStep): TimelineStep {
  const leads = x.state !== "failed" && !x.importing && via.state !== "done";
  const name = (s: string) => s.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, "");
  const more = via.release && name(via.release) !== name(x.release ?? "") ? via.release : null;
  const ours = (x.reasons ?? []).filter((r) => !via.reasons?.some((v) => (v.fix ?? v.why) === (r.fix ?? r.why))); // the client's is the more precise one
  return { ...x, via, title: leads ? via.title : x.title, state: leads ? via.state : x.state, stuck: leads && via.stuck, progress: via.progress ?? x.progress,
    detail: leads ? via.detail : [via.title, via.detail].filter(Boolean).join(" · "), release: [x.release, more].filter(Boolean).join(" · ") || null, reasons: [...ours, ...(via.reasons ?? [])] };
}

/**
 * Steps as they're shown. A season pack is in the queue once per episode, so what's the same for all of them is said once,
 * and a download is one step, not one for Sonarr/Radarr and another for the download client.
 */
export function shownSteps(steps: TimelineStep[]): TimelineStep[] {
  const like = (a: TimelineStep, b: TimelineStep) => a === b || (a.state === b.state && a.title === b.title && a.manual_import === b.manual_import && JSON.stringify(a.reasons ?? []) === JSON.stringify(b.reasons ?? []));
  const out: TimelineStep[] = [];
  const said = new Set<TimelineStep>();
  const clients = new Map(steps.filter((s) => s.key === "downloading" && !s.queue && s.download_id).map((s) => [s.download_id!, s]));
  for (const s of steps) if (s.queue?.download_id && clients.has(s.queue.download_id)) said.add(clients.get(s.queue.download_id)!);
  for (const x of steps) {
    if (said.has(x)) continue;
    const same = x.queue ? sameDownload(x, steps).filter((s) => like(s, x)) : [x];
    same.forEach((s) => said.add(s));
    const via = x.queue?.download_id ? clients.get(x.queue.download_id) : undefined;
    if (via) clients.delete(x.queue!.download_id!);
    const one = via ? withClient(x, via) : x;
    if (same.length < 2) { out.push(one); continue; }
    const units = same.flatMap((s) => { const m = /S(\d+)E(\d+)/i.exec(s.queue!.label); return m ? [{ season: +m[1], episode: +m[2] } as Unit] : []; });
    out.push({ ...one, detail: [`${same.length} episodes${units.length ? ` (${episodeRanges(units)})` : ""}`, one.detail].filter(Boolean).join(" · "), group: same });
  }
  return out;
}

/** After something was done about a title: its steps, the board and the library all show the new state. */
export function refreshJourney(qc: QueryClient) {
  for (const k of ["timeline", "journeys", "journey-library"]) void qc.invalidateQueries({ queryKey: [k] });
}

export interface AppNames { arr: string; seerr: string; client: string; bazarr: string; lingarr: string; media: string }

/** Plain-language "what's going on / what happens next" for a stage. */
export function stageHint(s: JourneyStage, n: AppNames): string {
  const k = `${s.key}:${s.state}`;
  if (s.implied) return "Done: later steps have happened, so this one did too (the app may not keep history this far back).";
  if (s.upgrade) {
    switch (k) {
      case "have:done": return `You have it already. The file stays where it is until ${n.arr} has imported the new one.`;
      case "search:done": return `A new release was picked and sent to ${n.client}.`;
      case "download:active": return s.steps.some((x) => x.importing && x.state === "active")
        ? `${n.arr} is copying the new file into the library. It removes the old one first, so it may not play until this is done.`
        : "The file you have stays, and you can watch it, until the new one is in place.";
      case "download:done": return `${n.client} finished the download. ${n.arr} replaces your file next.`;
      case "import:pending": return `Once the download finishes, ${n.arr} puts the new file in the library and removes the old one.`;
      case "import:waiting": return `Downloaded, but ${n.arr} hasn't replaced your file yet. If it stays here, import it by hand below.`;
      case "import:failed": return `It's downloaded, but ${n.arr} didn't replace your file with it. Import it by hand if you want the new one, or remove it and keep what you have.`;
      case "import:active": return `${n.arr} is replacing your file now.`;
    }
  }
  switch (k) {
    case "requested:waiting": return `Waiting for approval in ${n.seerr}. Once an admin approves it (below, or in ${n.seerr}), ${n.seerr} sends it to ${n.arr}.`;
    case "requested:failed": return `The request was declined or failed in ${n.seerr}. It won't go further unless someone requests it again or adds it to ${n.arr} directly.`;
    case "requested:pending": return `There's no request for it in ${n.seerr}: it was added to ${n.arr} directly, or nobody has asked for it yet.`;
    case "requested:done": return `Approved. ${n.seerr} handed it to ${n.arr}.`;
    case "added:pending": return `Not in ${n.arr} yet. Approved requests normally arrive within a minute; if it doesn't, check ${n.seerr}'s connection to ${n.arr} (${n.seerr} → Settings → Services).`;
    case "added:done": return `${n.arr} tracks it and uses its quality profile to decide which releases are good enough.`;
    case "search:active": return `${n.arr} is searching your indexers for a release right now.`;
    case "search:waiting": return `Monitored and waiting for a release that fits the quality profile. ${n.arr} checks the indexers' RSS feeds every 15 minutes or so; you can also search right away below.`;
    case "search:pending": return `Not monitored, so ${n.arr} won't look for it. Ask for it below to start.`;
    case "search:done": return `A release was picked and sent to ${n.client}.`;
    case "download:active": return `${n.arr} puts it in your library once ${n.client} has downloaded it.`;
    case "download:waiting": return `Queued, paused or stalled in ${n.client}. If it doesn't move, resume it or pick another release below.`;
    case "download:failed": return `The download failed or needs attention. ${n.arr} grabs another release automatically when "Redownload failed" is on (Settings → Download clients). If the download is still listed below, you can block it and search for another.`;
    case "download:done": return `${n.client} finished the download.`;
    case "download:pending": return `Nothing is downloading yet. This starts once a release is grabbed.`;
    case "import:waiting": return `Downloaded and waiting for ${n.arr} to import it. If it stays here, something is blocking it: import it by hand below.`;
    case "import:failed": return `It's downloaded, but ${n.arr} couldn't import it on its own. Import it by hand and pick what each file is, or block this release and search for another.`;
    case "import:active": return `${n.arr} is importing it now.`;
    case "import:done": return `Renamed and moved into your library folder.`;
    case "import:pending": return `${n.arr} imports it as soon as the download finishes.`;
    case "subtitles:active": return `${n.bazarr} is searching subtitle providers right now.`;
    case "subtitles:waiting": return `${n.bazarr} is still missing some languages and retries on its schedule.`;
    case "subtitles:done": return `Subtitles in your languages are in place.`;
    case "subtitles:pending": return `${n.bazarr} picks it up after its next sync with ${n.arr}, then searches for subtitles.`;
    case "translate:active": return `${n.lingarr} is translating subtitles now.`;
    case "translate:waiting": return `Translation is queued in ${n.lingarr}.`;
    case "translate:failed": return `A translation failed in ${n.lingarr}. Retry it below.`;
    case "translate:done": return `Translated subtitles are ready.`;
    case "translate:pending": return `${n.lingarr} can translate existing subtitles into your missing languages. Nothing has been translated for this title yet.`;
    case "available:done": return `It's in ${n.media}, ready to play.`;
    case "available:pending": return `${n.media} hasn't picked it up yet. Library scans run on a schedule, or right away if ${n.arr} notifies ${n.media} (${n.arr} → Settings → Connections).`;
    default:
      return s.state === "unknown" ? "The app couldn't be checked just now. Try again in a moment." : "";
  }
}

/** Link to the Media journey page for a title (same parameters as the timeline). */
export function journeyHref(r: MediaRef): string | null {
  const t = timelineHref(r);
  return t ? t.replace(/^\/timeline/, "/journey") : null;
}

// ---- the whole library: every movie / show, with its journey stage when it's on its way -----------------
export interface LibraryCopy {
  app: AppRef; id: number; title: string; year: number | null; monitored: boolean | null; status: string | null;
  have?: number | null; want?: number | null; missing: number | null; percent?: number | null; has_file: boolean;
  available?: boolean | null; seasons?: number | null; added: string | null; size: number | null; file_quality?: string | null; next_airing?: string | null;
  /** How many of what's missing is on its way: in the queue, without a problem. */
  coming?: number;
  /** Shows: episodes that are out, not on disk, and that Sonarr isn't looking for (so they aren't in `missing`). Null when that couldn't be checked. */
  not_monitored?: number | null;
  /** Episodes on disk (or the movie) that Bazarr has no subtitles for in some language. */
  no_subtitles?: { count: number; languages: string[] } | null;
}
export interface LibraryTitle {
  key: string; ref: MediaRef; title: string; sort_title: string; year: number | null; image: string | null; copies: LibraryCopy[];
  journey: { stage: string; state: StepState; detail: string; progress: number | null; ts: string | null; group: JourneyGroup; upgrade?: boolean } | null;
}
export interface LibraryData { type: "movie" | "series"; items: LibraryTitle[]; errors: AppError[]; unchecked?: AppError[]; stages: { key: string; label: string }[]; apps: AppRef[] }

export function useJourneyLibrary(type: "movie" | "series", enabled = true) {
  return useQuery({ queryKey: ["journey-library", type], queryFn: () => api<LibraryData>(`/api/journeys/library?type=${type}`), refetchInterval: 60_000, retry: 1, enabled });
}

/** How many movies or episodes one app would look for: monitored, out, and not on disk. */
export const missingIn = (lib: LibraryData, appId: number) =>
  lib.items.reduce((n, t) => n + t.copies.reduce((m, c) => m + (c.app.id === appId && c.monitored ? c.missing ?? 0 : 0), 0), 0);

/** Monitored, out, not on disk, and not on its way either. */
const stillMissing = (c: LibraryCopy) => (c.monitored ? Math.max(0, (c.missing ?? 0) - (c.coming ?? 0)) : 0);
/** Episodes that are out and not on disk, but that Sonarr isn't looking for. */
export const notMonitored = (c: LibraryCopy) => c.not_monitored ?? (c.monitored ? 0 : c.missing ?? 0);
/** Every episode of a show that's out: the ones Sonarr looks for and the ones it doesn't. */
export const episodesOut = (c: LibraryCopy) => (c.have ?? 0) + (c.monitored ? c.missing ?? 0 : 0) + notMonitored(c);

export type Shelf = "complete" | "partial" | "missing" | "coming" | "upcoming" | "unmonitored" | "empty";
/** Where a title stands in the library, from its first (primary) Sonarr/Radarr copy. */
export function shelfOf(t: LibraryTitle, kind: "movie" | "series"): Shelf {
  const c = t.copies[0];
  if (kind === "movie") {
    if (c.has_file) return "complete";
    if (c.coming) return "coming";
    if (!c.monitored) return "unmonitored";
    return c.available === false ? "upcoming" : "missing";
  }
  if ((c.missing ?? 0) > 0) return !c.monitored ? "unmonitored" : stillMissing(c) ? "missing" : "coming";
  if ((c.want ?? 0) === 0) return notMonitored(c) ? "unmonitored" : c.monitored ? "upcoming" : "empty";
  return notMonitored(c) ? "partial" : "complete";
}

export interface Mark { kind: "files" | "subs" | "off"; count: number; label: string; full: string }
/** What a title misses, for on its poster: a few words, and all of it for a screen reader or a tooltip. Nothing missing, no marks. */
export function marksOf(t: LibraryTitle, kind: "movie" | "series"): Mark[] {
  const c = t.copies[0], shelf = shelfOf(t, kind), out: Mark[] = [];
  const eps = (n: number) => `${n} episode${n === 1 ? "" : "s"}`;
  if (shelf === "missing") {
    const n = kind === "movie" ? 1 : stillMissing(c);
    out.push(kind === "movie" ? { kind: "files", count: 1, label: "Missing", full: "It's out, but not on disk" } : { kind: "files", count: n, label: `${n} missing`, full: `${eps(n)} missing` });
  }
  if (c.no_subtitles?.count) {
    const { count, languages: l } = c.no_subtitles, one = l.length === 1 ? `${l[0]} ` : "";
    out.push(kind === "movie" ? { kind: "subs", count: 1, label: one ? `No ${one}subs` : "Missing subs", full: `No ${l.join(" or ")} subtitles` }
      : { kind: "subs", count, label: one ? `${count} without ${one}subs` : `${count} missing subs`, full: `${eps(count)} missing ${l.join(" or ")} subtitles` });
  }
  const off = kind === "movie" ? (shelf === "unmonitored" && c.available !== false ? 1 : 0) : notMonitored(c);
  if (off) out.push({ kind: "off", count: off, label: kind === "movie" ? "Not monitored" : `${off} not monitored`, full: kind === "movie" ? "It's out, but not on disk, and not monitored" : `${eps(off)} not on disk and not monitored` });
  return out;
}

/** The library's entry for a title that came from somewhere else, like the board. */
export const inLibrary = (lib: LibraryData | undefined, r: MediaRef) =>
  lib?.items.find((t) => (["tmdb", "tvdb", "imdb"] as const).some((k) => r[k] && t.ref[k] === r[k]));

export const SHELF: Record<Shelf, { label: string; tone: "ok" | "warn" | "muted" | "info" }> = {
  complete: { label: "Complete", tone: "ok" },
  partial: { label: "Partly on disk", tone: "muted" },
  missing: { label: "Missing", tone: "warn" },
  coming: { label: "On its way", tone: "info" },
  upcoming: { label: "Not out yet", tone: "info" },
  unmonitored: { label: "Not monitored", tone: "muted" },
  empty: { label: "Nothing wanted", tone: "muted" },
};

// ---- what a title has and misses, and asking for the missing pieces ----------------------------------------
export interface Episode {
  id: number; season: number; episode: number; absolute?: number | null; title: string | null; has_file: boolean; air_date: string | null; monitored: boolean; aired: boolean;
  quality: string | null; size: number | null; file: string | null;
  download: { quality?: string | null; progress: number | null; status: string | null; state: string | null; attention: boolean; messages: string[]; reasons?: Reason[] } | null;
}
export type EpisodeState = "have" | "downloading" | "missing" | "upcoming";
export const episodeState = (e: Episode): EpisodeState => (e.has_file ? "have" : e.download ? "downloading" : e.aired ? "missing" : "upcoming");

export interface Season { season: number; episodes: Episode[]; have: number; missing: number; downloading: number; upcoming: number }
/** Group episodes into seasons, regular seasons in order and specials last. */
export function seasonsOf(eps: Episode[]): Season[] {
  const by = new Map<number, Episode[]>();
  for (const e of eps) by.set(e.season, [...(by.get(e.season) ?? []), e]);
  return [...by.entries()]
    .sort(([a], [b]) => (a === 0 ? 1e6 : a) - (b === 0 ? 1e6 : b))
    .map(([season, list]) => {
      const episodes = [...list].sort((a, b) => a.episode - b.episode);
      const count = (s: EpisodeState) => episodes.filter((e) => episodeState(e) === s).length;
      return { season, episodes, have: count("have"), missing: count("missing"), downloading: count("downloading"), upcoming: count("upcoming") };
    });
}

export interface MissingResult { episodes: number; searching: number; upcoming: number; monitored: number; series_monitored: boolean; command: CommandState | null }

/** Plain-language outcome of asking for missing pieces. */
export function missingSummary(r: MissingResult, arr: string, kind: "movie" | "series"): string {
  const bits: string[] = [];
  if (kind === "movie") bits.push(r.searching ? `${arr} is searching for it now` : `It isn't out yet; ${arr} grabs it once it's released`);
  else {
    if (r.searching) bits.push(`${arr} is searching for ${r.searching} episode${r.searching === 1 ? "" : "s"} now`);
    if (r.upcoming) bits.push(`${r.upcoming} more ${r.upcoming === 1 ? "is" : "are"} grabbed as ${r.upcoming === 1 ? "it airs" : "they air"}`);
  }
  if (r.series_monitored) bits.push("the series is monitored again");
  else if (r.monitored) bits.push(kind === "movie" ? "it's monitored now" : `${r.monitored} episode${r.monitored === 1 ? " is" : "s are"} monitored now`);
  const s = bits.join("; ");
  return s ? s[0].toUpperCase() + s.slice(1) + "." : "";
}

// ---- coverage: subtitles (Bazarr) and translations (Lingarr) per episode or movie --------------------------
export interface SubState { code: string; name: string; state: "have" | "embedded" | "missing"; forced: boolean; hi: boolean }
export interface TranslationState { job_id: number; target: string; source: string | null; status: string; progress: number | null; error: string | null; reasons?: Reason[]; updated: string | null }
/** `has` and `files` are variants ("ar", "ar:hi", "ar:forced"): what isn't needed any more, and which subtitle files are there. */
export interface CoverageItem { bazarr_id: number | null; subs: SubState[]; has?: string[]; files?: string[]; lingarr_id: number | null; translations: TranslationState[] }
export interface Coverage {
  title: string; items: Record<string, CoverageItem>; languages: { code: string; name: string }[]; errors: AppError[];
  bazarr: AppRef | null; lingarr: (AppRef & { media_id: number | null; targets: string[]; sources: string[] }) | null;
}

export function useCoverage(kind: "movie" | "series", iid: number, itemId: number) {
  return useQuery({
    queryKey: ["journey-coverage", kind, iid, itemId],
    queryFn: () => api<Coverage>(`/api/journeys/coverage?type=${kind}&app=${iid}&item=${itemId}`),
    refetchInterval: 30_000, retry: 1,
  });
}

/** One thing that can have subtitles: an episode ("season:episode") or the movie ("movie"). */
export interface Unit { key: string; label: string; hasFile: boolean; season?: number; episode?: number }
export const unitOfEpisode = (e: { season: number; episode: number; has_file: boolean }): Unit =>
  ({ key: `${e.season}:${e.episode}`, label: `S${String(e.season).padStart(2, "0")}E${String(e.episode).padStart(2, "0")}`, hasFile: e.has_file, season: e.season, episode: e.episode });

export type LangState = "have" | "embedded" | "translated" | "translating" | "queued" | "failed" | "missing" | "none";
/** Where one language stands for one episode: on disk wins, then Lingarr's latest job, then Bazarr's "missing". */
export function langState(item: CoverageItem | undefined, code: string): { state: LangState; sub?: SubState; tr?: TranslationState } {
  const sub = item?.subs.find((s) => s.code === code);
  const tr = item?.translations.find((t) => t.target?.toLowerCase() === code);
  if (sub && sub.state !== "missing") return { state: sub.state, sub, tr };
  if (tr?.status === "in_progress") return { state: "translating", sub, tr };
  if (tr?.status === "pending") return { state: "queued", sub, tr };
  if (tr?.status === "completed") return { state: "translated", sub, tr }; // done, Bazarr hasn't rescanned yet
  if (tr && ["failed", "interrupted"].includes(tr.status)) return { state: "failed", sub, tr };
  if (sub) return { state: "missing", sub, tr };
  return { state: "none" };
}
export const HAS_LANG: LangState[] = ["have", "embedded", "translated"];

/** Lingarr can translate into `code` when it's a target and the episode has an external subtitle in a source language. */
export function canTranslate(cov: Coverage | undefined, item: CoverageItem | undefined, code: string): boolean {
  const l = cov?.lingarr;
  return !!(l && item?.lingarr_id && l.targets.includes(code) && item.subs.some((s) => s.state === "have" && s.code !== code && l.sources.includes(s.code)));
}
export function translateSource(cov: Coverage | undefined, item: CoverageItem | undefined, code: string): string | null {
  const s = item?.subs.find((x) => x.state === "have" && x.code !== code && cov?.lingarr?.sources.includes(x.code));
  return s?.name ?? null;
}

/** The same for matching subtitle files to it: also what it's called and the file it has. */
export const videoOfEpisode = (e: Episode) => ({ ...unitOfEpisode(e), title: e.title, absolute: e.absolute, file: e.file });

/** "S01E03, E07–E10 · S02E01": compact episode ranges for a sentence. */
export function episodeRanges(units: Unit[], max = 6): string {
  const by = new Map<number, number[]>();
  for (const u of units) if (u.season != null && u.episode != null) by.set(u.season, [...(by.get(u.season) ?? []), u.episode]);
  const parts: string[] = [];
  for (const [season, eps] of [...by.entries()].sort(([a], [b]) => (a || 1e6) - (b || 1e6))) {
    const sorted = [...new Set(eps)].sort((a, b) => a - b);
    const runs: string[] = [];
    for (let i = 0; i < sorted.length; i++) {
      let j = i;
      while (j + 1 < sorted.length && sorted[j + 1] === sorted[j] + 1) j++;
      const e = (n: number) => `E${String(n).padStart(2, "0")}`;
      runs.push(j > i ? `${e(sorted[i])}–${e(sorted[j])}` : e(sorted[i]));
      i = j;
    }
    parts.push(`S${String(season).padStart(2, "0")}${runs.join(", ")}`);
  }
  return parts.length > max ? `${parts.slice(0, max).join(" · ")} · +${parts.length - max} more` : parts.join(" · ");
}

export type GapKind = "subs" | "translate" | "translating" | "failed";
export interface Gap { kind: GapKind; lang: { code: string; name: string }; units: Unit[] }
/** Per language: episodes on disk still missing it, which of those Lingarr can translate, what's in flight, what failed. */
export function gapsOf(units: Unit[], cov: Coverage | undefined): Gap[] {
  if (!cov) return [];
  const out: Gap[] = [];
  for (const lang of cov.languages) {
    const on = units.filter((u) => u.hasFile);
    const st = (u: Unit) => langState(cov.items[u.key], lang.code).state;
    const missing = on.filter((u) => st(u) === "missing");
    const translatable = missing.filter((u) => canTranslate(cov, cov.items[u.key], lang.code));
    const inFlight = on.filter((u) => ["translating", "queued"].includes(st(u)));
    const failed = on.filter((u) => st(u) === "failed");
    if (missing.length) out.push({ kind: "subs", lang, units: missing });
    if (translatable.length) out.push({ kind: "translate", lang, units: translatable });
    if (inFlight.length) out.push({ kind: "translating", lang, units: inFlight });
    if (failed.length) out.push({ kind: "failed", lang, units: failed });
  }
  return out;
}
