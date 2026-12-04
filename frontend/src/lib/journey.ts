import { useQuery } from "@tanstack/react-query";
import { api } from "./api";
import { timelineHref, type AppError, type AppRef, type MediaRef, type StepState, type Timeline, type TimelineStep } from "./crossapp";

// ---- the board: titles on their way (GET /api/journeys) ----------------------------------------------
export interface JourneyItem {
  key: string; ref: MediaRef; type: "movie" | "series"; title: string | null; year: number | null; image: string | null;
  stage: string; state: StepState; detail: string; ts: string | null; progress: number | null; app: AppRef; href: string | null;
  reached: string[]; events: number;
}
export interface JourneysData { stages: { key: string; label: string }[]; items: JourneyItem[]; errors: AppError[]; days: number }

export function useJourneys() {
  return useQuery({ queryKey: ["journeys"], queryFn: () => api<JourneysData>("/api/journeys"), refetchInterval: 30_000, retry: 1 });
}

// ---- one title's journey, derived from its Media Timeline ---------------------------------------------
export type StageKey = "requested" | "added" | "search" | "download" | "import" | "subtitles" | "translate" | "available" | "watched";
export interface JourneyStage {
  key: StageKey; label: string; apps: string[]; what: string;
  state: StepState; steps: TimelineStep[]; implied: boolean;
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
  { key: "watched", label: "Watched", apps: ["jellyfin", "plex"], what: "Someone presses play." },
];

const PRIORITY: StepState[] = ["active", "failed", "waiting", "unknown", "done", "pending"];
const NOT_IN = /^Not in /;

function stageOf(s: TimelineStep): StageKey | null {
  switch (s.key) {
    case "requested": return "requested";
    case "added": return "added";
    case "grabbed": return NOT_IN.test(s.title) ? "added" : "search";
    case "downloading": return "download";
    case "imported": return "import";
    case "subtitles": return "subtitles";
    case "translated": return "translate";
    case "available": return "available";
    default: return null;
  }
}

/** Collapse timeline steps into the fixed journey stages. Stages whose apps aren't configured are left out. */
export function journeyStages(t: Pick<Timeline, "steps" | "apps_considered">, kind: "movie" | "series"): JourneyStage[] {
  const have = new Set(t.apps_considered);
  const arr = kind === "movie" ? "radarr" : "sonarr";
  const byStage = new Map<StageKey, TimelineStep[]>();
  for (const s of t.steps) {
    const k = stageOf(s);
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
      let state: StepState = steps.length ? PRIORITY.find((p) => steps.some((s) => s.state === p)) ?? "pending" : "pending";
      if (d.key === "watched") {
        const avail = byStage.get("available") ?? [];
        const watched = avail.filter((s) => s.watched);
        state = watched.length ? "done" : avail.some((s) => s.state === "done") ? "waiting" : "pending";
        return { ...d, state, steps: watched, implied: false };
      }
      if (d.key === "added" && steps.some((s) => s.key === "added")) state = "done";
      return { ...d, state, steps, implied: false };
    });
  // a later stage that's done means earlier ones without news happened too (e.g. imported before history was kept)
  for (let i = stages.length - 2; i >= 0; i--) {
    const later = stages.slice(i + 1).some((s) => s.state === "done" && s.key !== "watched" && s.key !== "subtitles" && s.key !== "translate");
    if (later && (stages[i].state === "pending" || stages[i].state === "waiting") && ["requested", "added", "search", "download"].includes(stages[i].key)) {
      if (stages[i].key === "requested" && stages[i].steps.length) continue; // "not requested" is a real answer, not a gap
      stages[i] = { ...stages[i], state: "done", implied: true };
    }
  }
  return stages;
}

/** Index of the stage a title is at now: the first one that isn't finished. */
export function currentStage(stages: JourneyStage[]): number {
  const skip = (s: JourneyStage) => s.state === "done" || (s.key === "requested" && s.state === "pending");
  const i = stages.findIndex((s) => !skip(s));
  return i === -1 ? stages.length - 1 : i;
}

export interface AppNames { arr: string; seerr: string; client: string; bazarr: string; lingarr: string; media: string }

/** Plain-language "what's going on / what happens next" for a stage. */
export function stageHint(s: JourneyStage, n: AppNames): string {
  const k = `${s.key}:${s.state}`;
  if (s.implied) return "Done: later steps have happened, so this one did too (the app may not keep history this far back).";
  switch (k) {
    case "requested:waiting": return `Waiting for approval in ${n.seerr}. Once an admin approves it (in ${n.seerr} or ArrHub → ${n.seerr} → Requests), ${n.seerr} sends it to ${n.arr}.`;
    case "requested:failed": return `The request was declined or failed in ${n.seerr}. It won't go further unless someone requests it again or adds it to ${n.arr} directly.`;
    case "requested:pending": return `There's no request for it in ${n.seerr}: it was added to ${n.arr} directly, or nobody has asked for it yet.`;
    case "requested:done": return `Approved. ${n.seerr} handed it to ${n.arr}.`;
    case "added:pending": return `Not in ${n.arr} yet. Approved requests normally arrive within a minute; if it doesn't, check ${n.seerr}'s connection to ${n.arr} (${n.seerr} → Settings → Services).`;
    case "added:done": return `${n.arr} tracks it and uses its quality profile to decide which releases are good enough.`;
    case "search:active": return `${n.arr} is searching your indexers for a release right now.`;
    case "search:waiting": return `Monitored and waiting for a release that fits the quality profile. ${n.arr} checks the indexers' RSS feeds every 15 minutes or so; you can also start a search from the Library.`;
    case "search:pending": return `Not monitored, so ${n.arr} won't look for it. Turn monitoring on in the Library to start.`;
    case "search:done": return `A release was picked and sent to ${n.client}.`;
    case "download:active": return `Downloading in ${n.client}. Speed depends on seeders (torrents) or your Usenet provider.`;
    case "download:waiting": return `Queued, paused or stalled in ${n.client}. Check the queue if it doesn't move.`;
    case "download:failed": return `The download failed or needs attention. ${n.arr} grabs another release automatically when "Redownload failed" is on (Settings → Download clients).`;
    case "download:done": return `${n.client} finished the download.`;
    case "download:pending": return `Nothing is downloading yet. This starts once a release is grabbed.`;
    case "import:waiting": return `Downloaded and waiting for ${n.arr} to import it. If it stays here, open Manual Import: something is blocking it.`;
    case "import:active": return `${n.arr} is importing it now.`;
    case "import:done": return `Renamed and moved into your library folder.`;
    case "import:pending": return `${n.arr} imports it as soon as the download finishes.`;
    case "subtitles:active": return `${n.bazarr} is searching subtitle providers right now.`;
    case "subtitles:waiting": return `${n.bazarr} is still missing some languages and retries on its schedule.`;
    case "subtitles:done": return `Subtitles in your languages are in place.`;
    case "subtitles:pending": return `${n.bazarr} picks it up after its next sync with ${n.arr}, then searches for subtitles.`;
    case "translate:active": return `${n.lingarr} is translating subtitles now.`;
    case "translate:waiting": return `Translation is queued in ${n.lingarr}.`;
    case "translate:failed": return `A translation failed in ${n.lingarr}. You can retry it from the timeline or ${n.lingarr}'s Jobs.`;
    case "translate:done": return `Translated subtitles are ready.`;
    case "translate:pending": return `${n.lingarr} can translate existing subtitles into your missing languages. Nothing has been translated for this title yet.`;
    case "available:done": return `It's in ${n.media}, ready to play.`;
    case "available:pending": return `${n.media} hasn't picked it up yet. Library scans run on a schedule, or right away if ${n.arr} notifies ${n.media} (${n.arr} → Settings → Connections).`;
    case "watched:done": return `Watched. That's the end of the journey.`;
    case "watched:waiting": return `Ready, but nobody has watched it yet.`;
    case "watched:pending": return `Once it's in ${n.media}, plays show up here.`;
    default:
      return s.state === "unknown" ? "The app couldn't be checked just now. Try again in a moment." : "";
  }
}

/** Link to the Media journey page for a title (same parameters as the timeline). */
export function journeyHref(r: MediaRef): string | null {
  const t = timelineHref(r);
  return t ? t.replace(/^\/timeline/, "/journey") : null;
}
