import { keepPreviousData, useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { api } from "./api";
import { appErr } from "./apps";
import type { AppError, AppRef, MediaRef } from "./crossapp";

export type Kind = "movie" | "series";
export type HaveState = "available" | "partial" | "downloading" | "wanted" | "pending" | "unmonitored";
export interface Have { state: HaveState; app: AppRef | null; item_id: number | null; progress: number | null; importing?: boolean; waiting?: boolean; have?: number | null; want?: number | null }
export interface Title {
  type: Kind; title: string; tmdb: number | null; tvdb: number | null; imdb: string | null; date: string | null; year: number | null;
  overview: string; rating: number | null; poster: string | null; backdrop: string | null; genres: string[]; status: Have | null;
}
export interface TitleDetail extends Title {
  tagline: string | null; runtime: number | null; release_status: string | null; trailer: string | null; networks: string[];
  cast: { name: string; character: string | null; image: string | null }[];
  seasons: { season: number; episodes: number | null; name: string | null; date: string | null }[];
  similar: Title[]; timeline: MediaRef | null; errors: AppError[];
}
export interface TitlePage { items: Title[]; page: number; pages: number; total?: number; errors: AppError[] }
export interface Target { via: "seerr" | "direct"; app: AppRef | null; problem: string | null }
export interface KindSettings { app: number | null; profile_id: number | null; root: string | null; availability?: string; monitor?: string }
export interface DiscoverSettings { via: "auto" | "seerr" | "direct"; movie: KindSettings; series: KindSettings }
export interface DiscoverState {
  provider: "tmdb" | "seerr" | null; charts: { id: string; label: string }[]; targets: Record<Kind, Target>;
  keys: { tmdb: boolean; trakt: boolean }; settings: DiscoverSettings; genres: Record<Kind, { id: number; name: string }[]>;
}
export interface AddChoices extends AppRef {
  kind: Kind; profiles: { id: number; name: string; titles: number }[]; root_folders: { path: string; free: number | null; titles: number }[];
  default_profile: number | null; default_root: string | null;
}

export const discoverKey = ["discover"] as const;
export const titleKey = (t: Pick<Title, "type" | "tmdb" | "tvdb">) => `${t.type}:${t.tmdb ?? `tvdb${t.tvdb}`}`;
/** Address of a title's panel: opens over whatever part of Discover you're on. */
export const titleParam = (t: Pick<Title, "type" | "tmdb" | "tvdb">) => (t.tmdb ? `${t.type}-${t.tmdb}` : `${t.type}-tvdb-${t.tvdb}`);
export function parseTitleParam(v: string | null): { type: Kind; tmdb: number | null; tvdb: number | null } | null {
  const m = /^(movie|series)-(tvdb-)?(\d+)$/.exec(v ?? "");
  return m ? { type: m[1] as Kind, tmdb: m[2] ? null : Number(m[3]), tvdb: m[2] ? Number(m[3]) : null } : null;
}

export const useDiscoverState = () => useQuery({ queryKey: [...discoverKey, "state"], queryFn: () => api<DiscoverState>("/api/discover/state"), staleTime: 30_000 });
export const useChoices = (enabled = true) => useQuery({ queryKey: [...discoverKey, "choices"], queryFn: () => api<{ apps: AddChoices[]; errors: AppError[] }>("/api/discover/choices"), enabled, staleTime: 60_000 });

export const useShelf = (id: string) =>
  useQuery({ queryKey: [...discoverKey, "chart", id], queryFn: () => api<TitlePage>(`/api/discover/chart/${id}?page=1`), staleTime: 5 * 60_000, retry: 1 });

function usePages(key: unknown[], url: (page: number) => string, enabled = true) {
  return useInfiniteQuery({
    queryKey: [...discoverKey, ...key], queryFn: ({ pageParam, signal }) => api<TitlePage>(url(pageParam), { signal }), initialPageParam: 1, enabled, retry: 0,
    getNextPageParam: (l) => (l.page < l.pages ? l.page + 1 : undefined), staleTime: 60_000, placeholderData: keepPreviousData,
  });
}
export const useChart = (id: string, genre: number | null) => usePages(["pages", id, genre], (p) => `/api/discover/chart/${id}?page=${p}${genre ? `&genre=${genre}` : ""}`, !!id);
export const useTitleSearch = (q: string) => usePages(["search", q.toLowerCase()], (p) => `/api/discover/search?q=${encodeURIComponent(q)}&page=${p}`, q.length >= 2);

/** Sources repeat titles across pages now and then. */
export function flat(pages: TitlePage[] | undefined): Title[] {
  const seen = new Set<string>();
  return (pages ?? []).flatMap((p) => p.items).filter((t) => !seen.has(titleKey(t)) && seen.add(titleKey(t)));
}

export function useTitle(r: { type: Kind; tmdb: number | null; tvdb: number | null } | null) {
  const p = r?.tmdb ? `tmdb=${r.tmdb}` : `tvdb=${r?.tvdb}`;
  return useQuery({ queryKey: [...discoverKey, "title", r?.type, p], queryFn: () => api<TitleDetail>(`/api/discover/title?type=${r!.type}&${p}`), enabled: !!r, staleTime: 30_000, retry: 0 });
}

const requestedKey = ["discover-requested"];
/** What was requested from this browser moments ago, before the apps themselves report it. */
export function useRequested(): Record<string, Have> {
  return useQuery<Record<string, Have>>({ queryKey: requestedKey, queryFn: () => ({}), staleTime: Infinity, gcTime: Infinity }).data ?? {};
}

export interface RequestOptions { seasons?: number[] | null; app?: number | null; profile_id?: number | null; root?: string | null }
export function useRequestTitle() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ t, o }: { t: Title; o?: RequestOptions }) =>
      api<{ message: string; state: "pending" | "requested"; app: AppRef; item_id?: number }>("/api/discover/request", {
        method: "POST", json: { type: t.type, title: t.title, year: t.year, tmdb: t.tmdb, tvdb: t.tvdb, ...o } }),
    onSuccess: (r, { t }) => {
      qc.setQueryData<Record<string, Have>>(requestedKey, (old) => ({ ...old, [titleKey(t)]: { state: r.state === "pending" ? "pending" : "wanted", app: r.app, item_id: r.item_id ?? null, progress: null } }));
      toast.success(t.title, { description: r.message });
      void qc.invalidateQueries({ queryKey: [...discoverKey, "title"] });
      void qc.invalidateQueries({ queryKey: ["home"] });
    },
    onError: (e, { t }) => toast.error(`Couldn't request ${t.title}`, { description: appErr(e) }),
  });
}

export function useSaveKey() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ name, value }: { name: "tmdb" | "trakt"; value: string }) => api<{ set: boolean }>(`/api/discover/keys/${name}`, { method: "PUT", json: { value } }),
    onSuccess: (r, { name }) => {
      toast.success(r.set ? `${name === "tmdb" ? "TMDB" : "Trakt"} connected` : `${name === "tmdb" ? "TMDB" : "Trakt"} key removed`);
      void qc.invalidateQueries({ queryKey: discoverKey });
      void qc.invalidateQueries({ queryKey: ["lists"] });
    },
  });
}

// ---- lists ----------------------------------------------------------------------------------
export interface ListOptions { media: "both" | Kind; limit: number; every_hours: number; min_rating: number; min_year: number | null }
export interface SyncResult { at: string; ok: boolean; error: string | null; requested: string[]; failed: { title: string; error: string }[]; counts?: Record<string, number> }
/** auto: requests new titles by itself. manual: only shows them, you request what you want. */
export type ListMode = "auto" | "manual";
export interface SyncedList extends ListOptions {
  mode: ListMode;
  id: string; kind: string; value: string; name: string; enabled: boolean; needs: "trakt" | "tmdb" | "tmdb_or_seerr"; last: SyncResult | null; next: string | null; syncing: boolean;
  handled: { requested?: number; exists?: number; failed?: number };
}
export interface ListsState { lists: SyncedList[]; keys: { tmdb: boolean; trakt: boolean }; provider: "tmdb" | "seerr" | null; targets: Record<Kind, Target>; suggestions: { source: string; label: string; from: "TMDB" | "Trakt" }[] }
/** The key a list can't be read without, if it isn't there. */
export const missingKey = (l: SyncedList, d: ListsState): "tmdb" | "trakt" | null =>
  l.needs === "trakt" ? (d.keys.trakt ? null : "trakt") : (l.needs === "tmdb" ? d.keys.tmdb : d.provider) ? null : "tmdb";
export type Verdict = "next" | "later" | "have" | "handled" | "skip";
export interface ListPreview { name: string; kind: string; value: string; items: (Title & { verdict: Verdict; note: string | null })[]; counts: Record<Verdict, number>; errors: AppError[] }
export const DEFAULT_LIST: ListOptions = { media: "both", limit: 10, every_hours: 12, min_rating: 0, min_year: null };

export const listsKey = ["lists"] as const;
export const useLists = () => useQuery({ queryKey: listsKey, queryFn: () => api<ListsState>("/api/lists"), refetchInterval: (q) => (q.state.data?.lists.some((l) => l.syncing) ? 2000 : 30_000) });
export const useListTitles = (id: string) => usePages(["list", id], (p) => `/api/lists/${id}/titles?page=${p}`);
