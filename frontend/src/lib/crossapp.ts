import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api } from "./api";
import type { Reason } from "./reasons";

export interface MediaRef { type: "movie" | "series"; title?: string | null; tmdb?: number | null; tvdb?: number | null; imdb?: string | null; year?: number | null }
export interface AppRef { id: number; name: string; type: string }
export interface AppError extends AppRef { message: string; reasons?: Reason[] }

/** An item in the Sonarr/Radarr queue: enough to name it and remove it. */
export interface QueueRef { id: number; media_title: string; label: string; release: string }

export type StepState = "done" | "active" | "waiting" | "failed" | "pending" | "unknown";
export interface TimelineStep {
  key: string; state: StepState; title: string; detail: string; ts: string | null; app: AppRef | null;
  href: string | null; external: string | null; progress?: number | null;
  /** A download: the release, its id, and how its download client says it's doing when that's shown in the same place. */
  release?: string | null; download_id?: string | null; via?: TimelineStep;
  /** Downloaded: Sonarr/Radarr is taking it in, or is about to. */
  importing?: boolean;
  /** Nobody online has the rest of the file. */
  stuck?: boolean;
  /** Why it's a problem, or why it's taking long. */
  reasons?: Reason[];
  /** Downloaded but not imported: where to import it by hand. */
  manual_import?: string | null;
  /** There's a file already, and this download would replace it. */
  upgrade?: { have: string | null; size: number | null; file?: string | null; new: string | null; new_size: number | null } | null;
  /** What the step can be acted on with, without opening the app it belongs to. */
  /** The steps this one stands for, when a season pack is shown once. */
  group?: TimelineStep[];
  request_id?: number | null; queue?: QueueRef & { download_id: string | null; delayed: boolean; quality?: string | null; size?: number | null };
  download?: { id: string; name: string; paused: boolean }; failed_jobs?: { id: number; target: string }[];
  /** Lingarr step: lets the Timeline start a translation for this title (D27). */
  translate?: { integration_id: number; media_type: "Movie" | "Show"; media_id: number; title: string; targets: { code: string; name: string }[]; done: string[] };
}
export interface TimelineEvent { ts: string | null; kind: string; title: string; detail: string; indexer?: string | null; client?: string | null; app: AppRef }
export interface Timeline {
  ref: MediaRef;
  meta: { title: string | null; year: number | null; type: string; poster: string | null; overview?: string | null;
    links: { app: AppRef; href: string | null; external: string | null }[];
    /** Every Sonarr/Radarr copy of the title (e.g. a regular and a 4K instance). */
    arr_items?: ArrCopy[] };
  steps: TimelineStep[]; events: TimelineEvent[]; errors: AppError[]; apps_considered: string[];
}
export interface ArrCopy extends AppRef { item_id: number; monitored: boolean | null; has_file: boolean; missing: number | null; size: number | null; have?: number | null; want?: number | null }
export interface SearchItem { title: string; subtitle?: string | null; image: string | null; timeline: MediaRef | null; href: string | null; external: string | null }
export interface SearchResult { q: string; groups: { app: AppRef; items: SearchItem[] }[]; errors: AppError[] }
export interface ActivityEvent { ts: string; kind: string; title: string; detail: string; timeline: MediaRef | null; app: AppRef; href: string | null; external: string | null }

/** Link to the Media Timeline for a title; null when nothing identifies it. */
export function timelineHref(r: MediaRef | null | undefined): string | null {
  if (!r || !(r.tmdb || r.tvdb || r.imdb || r.title)) return null;
  const p = new URLSearchParams({ type: r.type });
  for (const k of ["tmdb", "tvdb", "imdb", "title", "year"] as const) if (r[k]) p.set(k, String(r[k]));
  return `/timeline?${p}`;
}

export function parseRef(p: URLSearchParams): MediaRef | null {
  const type = p.get("type");
  if (type !== "movie" && type !== "series") return null;
  const num = (k: string) => (Number(p.get(k)) || null);
  const r: MediaRef = { type, title: p.get("title"), tmdb: num("tmdb"), tvdb: num("tvdb"), imdb: p.get("imdb"), year: num("year") };
  return r.tmdb || r.tvdb || r.imdb || r.title ? r : null;
}

export function useTimeline(r: MediaRef | null) {
  const href = timelineHref(r);
  return useQuery({
    queryKey: ["timeline", href],
    queryFn: () => api<Timeline>(`/api${href}`),
    enabled: !!href, refetchInterval: 30_000, retry: 1,
  });
}

export function useSearch(q: string) {
  const term = q.trim();
  return useQuery({
    queryKey: ["search", term.toLowerCase()],
    queryFn: ({ signal }) => api<SearchResult>(`/api/search?q=${encodeURIComponent(term)}`, { signal }),
    enabled: term.length >= 2, staleTime: 30_000, placeholderData: keepPreviousData, retry: 0,
  });
}

export function useActivity(limit = 30) {
  return useQuery({ queryKey: ["activity", limit], queryFn: () => api<{ events: ActivityEvent[]; errors: AppError[] }>(`/api/activity?limit=${limit}`), refetchInterval: 60_000 });
}
