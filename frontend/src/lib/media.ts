import type { Reason } from "./reasons";

export interface Stream {
  id: string; user: string | null; device: string | null; client: string | null; title: string; subtitle: string; kind: string | null;
  image: string | null; progress: number | null; position_ms: number | null; duration_ms: number | null;
  state: "playing" | "paused" | "buffering" | string; paused: boolean; method: "direct_play" | "direct_stream" | "transcode"; transcode: boolean;
  video: { source: string | null; target: string | null; decision: string }; audio: { source: string | null; target: string | null; decision: string };
  reasons: string[]; hw: boolean; hw_type: string | null; quality: string | null; bitrate_kbps: number | null; local: boolean | null; address: string | null;
  server?: { integration_id: number; name: string; type: string; accent: string | null; can_stop: boolean };
}
export interface NowPlayingData {
  servers: { integration_id: number; name: string; type: string; accent: string | null; can_stop: boolean; error: string | null; count: number }[];
  streams: Stream[];
}
export interface Library { id: string; name: string; type: string; count: number | null; episodes?: number | null; locations: string[]; refreshing: boolean; scanned_at?: number | null }
export interface RecentItem { id: string | number | null; title: string; subtitle: string; type: string | null; added_at: string | number | null; image: string | null }
export interface ServerTask {
  id: string; name: string; category: string | null; description: string | null; state: string; progress: number | null;
  last: { status: string | null; started: string | null; ended: string | null; error?: string | null; reasons?: Reason[] } | null; enabled?: boolean; interval_days?: number; runnable: boolean;
  next_run?: string | null; next_run_in?: string | null;
}
export interface InfoStatus { sections: { title: string; rows: { label: string; value: string; tone: string | null }[] }[]; notices: { tone: string; text: string }[]; _partial?: string[] | null }
export interface SeerrRequest {
  id: number; type: "movie" | "tv"; is4k: boolean; status: string; media_status: string; requested_by: string | null; modified_by: string | null;
  created_at: string | null; updated_at: string | null; seasons: number[]; tmdb_id: number | null; tvdb_id: number | null;
  title?: string; year?: number | null; poster?: string | null; overview?: string; reasons?: Reason[];
}
export interface SeerrUser {
  id: number; name: string; type: string; admin: boolean; requests: number | null; created_at: string | null;
  quota: { movie: Quota | null; tv: Quota | null };
}
export interface Quota { limit: number | null; days: number | null; used: number | null; remaining: number | null; restricted: boolean }

export const METHOD: Record<Stream["method"], { label: string; tone: "ok" | "info" | "warn" }> = {
  direct_play: { label: "Direct play", tone: "ok" },
  direct_stream: { label: "Direct stream", tone: "info" },
  transcode: { label: "Transcode", tone: "warn" },
};

export function clock(ms: number | null | undefined): string {
  if (ms == null) return "–";
  const s = Math.floor(ms / 1000), h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
  return h ? `${h}:${String(m).padStart(2, "0")}:${String(sec).padStart(2, "0")}` : `${m}:${String(sec).padStart(2, "0")}`;
}

export function mbps(kbps: number | null | undefined): string {
  return kbps ? `${(kbps / 1000).toFixed(kbps >= 10000 ? 0 : 1)} Mb/s` : "–";
}

export function seasonsLabel(seasons: number[]): string {
  if (!seasons.length) return "";
  if (seasons.length === 1) return `Season ${seasons[0]}`;
  const contiguous = seasons.every((n, i) => i === 0 || n === seasons[i - 1] + 1);
  return contiguous ? `Seasons ${seasons[0]}–${seasons[seasons.length - 1]}` : `Seasons ${seasons.join(", ")}`;
}

export function summarizeStreams(streams: Stream[]) {
  return {
    total: streams.length,
    transcode: streams.filter((s) => s.transcode).length,
    remote: streams.filter((s) => s.local === false).length,
    kbps: streams.reduce((a, s) => a + (s.bitrate_kbps ?? 0), 0),
  };
}
