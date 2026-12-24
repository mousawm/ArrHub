import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api } from "./api";
import type { AppError, AppRef, MediaRef } from "./crossapp";

export type Period = "7" | "30" | "90" | "all";
export const PERIODS: { value: Period; label: string; text: string }[] = [
  { value: "7", label: "7 days", text: "the last 7 days" }, { value: "30", label: "30 days", text: "the last 30 days" },
  { value: "90", label: "90 days", text: "the last 90 days" }, { value: "all", label: "All time", text: "all time" },
];
export type Kind = "movie" | "episode" | "other";
export const KINDS: { key: Kind; label: string; color: string }[] = [
  { key: "movie", label: "Movies", color: "var(--viz-1)" }, { key: "episode", label: "Episodes", color: "var(--viz-2)" }, { key: "other", label: "Other", color: "var(--viz-3)" },
];

export interface StatsServer extends AppRef {
  /** When ArrHub started timing plays there; before that, watch time is taken from how long titles are. */
  recording_since: string | null; synced: string | null; syncing: boolean; error: string | null;
  /** What the server remembers: every play, or only the last one of each title. */
  keeps: "all" | "last";
}
export interface Totals {
  seconds: number; timed_seconds: number; plays: number; movies: number; episodes: number; shows: number; kinds: Record<Kind, number>;
  /** Watched at some point, but not known when. Only counted for all time. */
  undated: number; people: number | null; accounts: number | null;
}
export type TimeUnit = "day" | "week" | "month" | "year";
export interface TimePoint extends Record<Kind, number> { date: string }
export interface Share { key: string; plays: number; seconds: number }
export interface Streams { plays: number; seconds: number; methods: Share[]; apps: Share[]; devices: Share[] }
export interface TopTitle {
  key: string; title: string; year: number | null; kind: "movie" | "series" | "other"; image: string | null; ref: MediaRef | null; seconds: number;
  episodes: number | null; viewers: number; people: string[] | null;
}
export interface Person {
  key: string; name: string; server: string | null; last_seen: string | null; seconds: number; plays: number; movies: number; episodes: number;
  last: { title: string; episode: string; at: string; ref: MediaRef | null } | null;
}
export interface Watching {
  days: number | null; history: boolean; first: string | null; servers: StatsServer[]; totals: Totals; over_time: { unit: TimeUnit; points: TimePoint[] };
  /** Seconds watched, by weekday (Monday first) and hour. */
  hours: number[][] | null; streams: Streams | null; titles: TopTitle[]; people?: Person[];
}

export interface MonthPoint { date: string; movies: number | null; shows?: number | null; episodes?: number | null }
export interface UnwatchedTitle { key: string; title: string; year: number | null; kind: "movie" | "series"; size: number; added: string | null; image: string | null; app: AppRef; ref: MediaRef }
export interface LibraryStats {
  apps: AppRef[]; players: AppRef[]; bazarr: boolean; seerr: boolean; errors: AppError[];
  disk: { movies: number | null; shows: number | null; episodes: number | null; size: number; folders: { folder: string; app: AppRef; titles: number; size: number }[] } | null;
  added: MonthPoint[] | null; downloads: MonthPoint[] | null;
  subtitles: { app: AppRef; episodes: number | null; movies: number | null }[] | null;
  unwatched: { items: UnwatchedTitle[]; count: number; size: number; titles: number; not_on_server: number } | null;
  requests: { arrived: number; watched: number; waiting: { title: string; year: number | null; kind: "movie" | "series"; image: string | null; requested: string | null; ref: MediaRef }[] } | null;
}
export interface Quality { label: string; movies: number | null; episodes: number | null; size: number }
export interface QualityStats { qualities: Quality[] | null; errors: AppError[] }

const zone = () => encodeURIComponent(Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC");
/** While a server's history is still being read, look again soon; after that once a minute is plenty. */
const again = (d: Watching | undefined) => (d?.servers.some((s) => s.syncing && !s.synced) ? 4000 : 60_000);

export function useWatching(period: Period, enabled = true) {
  return useQuery({ queryKey: ["stats", "watching", period], queryFn: () => api<Watching>(`/api/stats/watching?days=${period}&tz=${zone()}`), placeholderData: keepPreviousData, refetchInterval: (q) => again(q.state.data), retry: 1, enabled });
}
export function usePerson(key: string | null, period: Period) {
  return useQuery({
    queryKey: ["stats", "person", key, period], queryFn: () => api<Watching>(`/api/stats/person?key=${encodeURIComponent(key!)}&days=${period}&tz=${zone()}`),
    // keep what's shown while the period changes, but never show one person's numbers under another's name
    placeholderData: (prev, q) => (q?.queryKey[2] === key ? prev : undefined), refetchInterval: 60_000, retry: 1, enabled: !!key,
  });
}
export const useLibraryStats = () => useQuery({ queryKey: ["stats", "library"], queryFn: () => api<LibraryStats>(`/api/stats/library?tz=${zone()}`), refetchInterval: 300_000, retry: 1 });
export const useQualityStats = (enabled: boolean) => useQuery({ queryKey: ["stats", "quality"], queryFn: () => api<QualityStats>("/api/stats/quality"), staleTime: 300_000, retry: 1, enabled });

/** "255h 47m", "42m". Hours are never turned into days. */
export function watchTime(seconds: number): string {
  if (seconds > 0 && seconds < 60) return "under 1m";
  const m = Math.round(seconds / 60);
  return m < 60 ? `${m}m` : `${new Intl.NumberFormat().format(Math.floor(m / 60))}h ${m % 60}m`;
}

/** "37%", and "under 1%" rather than "0%" for something that is there. */
export function share(part: number, whole: number): string {
  if (!whole) return "–";
  const p = (100 * part) / whole;
  return p > 0 && p < 1 ? "under 1%" : p > 99 && p < 100 ? "over 99%" : `${Math.round(p)}%`;
}

/** Round steps for an axis of watch time, in seconds: 0, 1h, 2h… rather than 0, 50m, 1h 40m. */
export function timeTicks(max: number): number[] {
  const steps = [300, 600, 900, 1800, 3600, 7200, 10_800, 18_000, 36_000];
  let step = steps.find((s) => max / s <= 4);
  for (let s = 72_000; !step; s *= 2) if (max / s <= 4) step = s;
  return Array.from({ length: Math.max(1, Math.ceil(max / step)) + 1 }, (_, i) => i * step!);
}

const local = (iso: string) => new Date(`${iso}T00:00:00`);
export function pointLabel(iso: string, unit: TimeUnit): string {
  if (unit === "year") return iso.slice(0, 4);
  return local(iso).toLocaleDateString([], unit === "month" ? { month: "short", year: "2-digit" } : { month: "short", day: "numeric" });
}

export const WEEKDAYS = Array.from({ length: 7 }, (_, i) => new Date(2024, 0, 1 + i)); // a Monday first
export const weekday = (i: number, style: "long" | "short" = "long") => WEEKDAYS[i].toLocaleDateString([], { weekday: style });
export const hourLabel = (h: number) => new Date(2024, 0, 1, h).toLocaleTimeString([], { hour: "numeric" });

/** The day and the hour with the most watch time. Each on its own: one long evening shouldn't decide both. */
export function busiest(hours: number[][]): { day: number; hour: number } | null {
  const days = hours.map((h) => h.reduce((a, b) => a + b, 0));
  const byHour = Array.from({ length: 24 }, (_, h) => hours.reduce((a, d) => a + d[h], 0));
  const top = (xs: number[]) => xs.indexOf(Math.max(...xs));
  return days.some(Boolean) ? { day: top(days), hour: top(byHour) } : null;
}

export const METHOD: Record<string, { label: string; help: string }> = {
  direct_play: { label: "Direct play", help: "sent as it is" },
  direct_stream: { label: "Direct stream", help: "repackaged, picture untouched" },
  transcode: { label: "Transcoding", help: "converted while playing, which is work for the server" },
  unknown: { label: "Unknown", help: "the server didn't say" },
};

const list = (xs: string[]) => (xs.length < 2 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs.at(-1)}`);
const date = (iso: string) => new Date(iso).toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" });

/** How sure the watch time is, in a sentence or two. Null when ArrHub timed all of it. */
export function accuracy(w: Watching): string | null {
  const out: string[] = [];
  const since = w.servers.map((s) => s.recording_since).filter((x): x is string => !!x).sort()[0];
  if (w.totals.seconds > w.totals.timed_seconds) {
    out.push(since ? `ArrHub has timed what plays since ${date(since)}. For the rest, watch time is the length of the title.` : "Watch time is the length of each title until ArrHub has timed plays itself.");
    const last = w.servers.filter((s) => s.keeps === "last").map((s) => s.name);
    if (last.length) out.push(`${list(last)} only ${last.length > 1 ? "keep" : "keeps"} the last time each person watched a title, so earlier plays are missing.`);
  }
  if (w.totals.undated) out.push(`${w.totals.undated === 1 ? "1 title was" : `${new Intl.NumberFormat().format(w.totals.undated)} titles and episodes were`} marked as watched or have no date: counted as watched, but not in the watch time.`);
  return out.length ? out.join(" ") : null;
}
