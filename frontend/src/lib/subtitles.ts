import { useEffect, useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { api } from "./api";
import { appErr } from "./apps";
import type { Reason } from "./reasons";

// ---- Bazarr --------------------------------------------------------------------------
export interface SubLang { code: string; name: string; forced: boolean; hi: boolean }
export interface WantedItem {
  kind: "movie" | "episode"; id: number; series_id?: number; title: string; episode?: string; episode_title?: string;
  missing: SubLang[]; tags: string[]; scene: string | null;
}
export interface BazarrJob { id: number; name: string; status: "pending" | "running"; message: string | null; progress: number | null }
export interface WantedPage { items: WantedItem[]; total: number; start: number; length: number; jobs: BazarrJob[] | null }
export interface SubHistoryItem {
  ts: string | null; action: string; action_label: string; title: string; episode?: string | null; episode_title?: string | null;
  language: SubLang | null; provider: string | null; score: string | null; description: string | null; upgradable: boolean; blacklisted: boolean;
  id: number | null; series_id: number | null;
}
export interface SubHistoryPage { items: SubHistoryItem[]; total: number; start: number; length: number }
export interface SubStats { timeframe: string; days: { date: string; episodes: number; movies: number }[]; total_episodes: number; total_movies: number }
export interface Provider { name: string; status: string | null; retry: string | null; throttled: boolean; reasons?: Reason[] }
export interface LangProfile {
  id: number; name: string; cutoff: string | null; tag: string | null; must_contain: string[]; must_not_contain: string[];
  languages: { code: string; name: string; forced: boolean; hi: boolean; audio_exclude: boolean }[];
}

export function langLabel(l: { name: string; forced?: boolean; hi?: boolean }) {
  return `${l.name}${l.forced ? " (forced)" : ""}${l.hi ? " (HI)" : ""}`;
}

// ---- Lingarr -------------------------------------------------------------------------
export type JobStatus = "pending" | "in_progress" | "completed" | "failed" | "cancelled" | "interrupted";
export interface TranslationJob {
  id: number; title: string; source: string | null; target: string | null; media_type: string; media_id: number | null;
  status: JobStatus; created: string | null; updated: string | null; completed: string | null; error: string | null; reasons?: Reason[]; progress: number | null;
}
export interface JobPage { items: TranslationJob[]; total: number; page: number; page_size: number }
export interface JobDetail extends TranslationJob {
  events: { ts: string | null; status: JobStatus; message: string | null }[]; stack: string | null; source_file: string | null; translated_file: string | null;
}
export interface Lang { code: string; name: string }
export interface Languages { source: Lang[]; target: Lang[] }
export interface LingarrMedia {
  id: number; media_type: "Movie" | "Show"; arr_id: number | null; title: string; added: string | null; include: boolean;
  subtitles?: { language: string; caption: string | null; format: string | null; file: string | null }[]; seasons?: number; episodes?: number | null;
}
export interface MediaPage { items: LingarrMedia[]; total: number; page: number; page_size: number }
export interface Counted { name: string; count: number }
export interface LingarrStats {
  days: number; totals: Record<"files" | "lines" | "characters" | "movies" | "episodes" | "subtitles", number | null>;
  by_service: Counted[]; by_model: Counted[]; by_language: Counted[]; by_media_type: Counted[]; daily: { date: string; count: number }[];
}

export const JOB_STATUS: Record<JobStatus, { label: string; tone: "ok" | "warn" | "err" | "info" | "muted" }> = {
  pending: { label: "Queued", tone: "muted" },
  in_progress: { label: "Translating", tone: "info" },
  completed: { label: "Completed", tone: "ok" },
  failed: { label: "Failed", tone: "err" },
  cancelled: { label: "Cancelled", tone: "muted" },
  interrupted: { label: "Interrupted", tone: "warn" },
};
export const isActive = (s: JobStatus) => s === "pending" || s === "in_progress";

export interface TranslateTarget { integrationId: number; mediaType: "Movie" | "Show" | "Season" | "Episode"; mediaId: number; title: string }

/** Start a Lingarr translation (Lingarr picks the source subtitle and language itself). */
export function useTranslate(onDone?: () => void) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ t, target }: { t: TranslateTarget; target: string }) =>
      api(`/api/apps/${t.integrationId}/translate`, { method: "POST", json: { media_type: t.mediaType, media_ids: [t.mediaId], target, title: t.title } }),
    onSuccess: (_d, { t, target }) => {
      toast.success(`Translation queued: ${t.title}`, { description: `Lingarr will translate it to ${target} and add the subtitle next to the video.` });
      qc.invalidateQueries({ queryKey: ["app", t.integrationId] });
      qc.invalidateQueries({ queryKey: ["timeline"] });
      onDone?.();
    },
    onError: (e) => toast.error("Couldn't start the translation", { description: appErr(e) }),
  });
}

// ---- live logs (SSE relayed by ArrHub's backend, D26) ---------------------------------
export interface LiveLog { time: string | null; level: string; logger: string; message: string; exception?: string }
export type StreamState = "connecting" | "live" | "reconnecting" | "error";
const MAX_LINES = 1000;

export function useLiveLogs(iid: number, paused: boolean) {
  const [lines, setLines] = useState<LiveLog[]>([]);
  const [state, setState] = useState<StreamState>("connecting");
  const [error, setError] = useState<string | null>(null);
  const [nonce, setNonce] = useState(0);
  const [pending, setPending] = useState(0);
  const seen = useRef(new Set<string>());
  const buffer = useRef<LiveLog[]>([]);
  const pausedRef = useRef(paused);
  pausedRef.current = paused;

  useEffect(() => {
    const es = new EventSource(`/api/apps/${iid}/logs/stream`);
    setState("connecting");
    setError(null);
    const flush = () => {
      if (pausedRef.current) { setPending(buffer.current.length); return; }
      if (!buffer.current.length) return;
      const add = buffer.current.reverse();
      buffer.current = [];
      setLines((cur) => [...add, ...cur].slice(0, MAX_LINES));
    };
    const timer = window.setInterval(flush, 400);
    es.onopen = () => setState("live");
    es.onmessage = (e) => {
      try {
        const l = JSON.parse(e.data) as LiveLog;
        const key = `${l.time}|${l.level}|${l.message}`;
        if (seen.current.has(key)) return; // Lingarr resends its last 100 lines on every reconnect
        seen.current.add(key);
        if (seen.current.size > 5000) seen.current = new Set([...seen.current].slice(-2000));
        buffer.current.push(l);
        setState("live");
      } catch { /* ignore malformed lines */ }
    };
    es.addEventListener("app_error", (e) => {
      try { setError((JSON.parse((e as MessageEvent).data) as { message: string }).message); } catch { setError("The log stream failed"); }
      setState("error");
      es.close();
    });
    es.onerror = () => { if (es.readyState !== EventSource.CLOSED) setState("reconnecting"); };
    return () => { window.clearInterval(timer); es.close(); };
  }, [iid, nonce]);

  useEffect(() => {
    if (!paused) setPending(0);
    if (!paused && buffer.current.length) {
      const add = buffer.current.reverse();
      buffer.current = [];
      setLines((cur) => [...add, ...cur].slice(0, MAX_LINES));
    }
  }, [paused]);

  return {
    lines, state, error, pending,
    clear: () => setLines([]),
    retry: () => setNonce((n) => n + 1),
  };
}
