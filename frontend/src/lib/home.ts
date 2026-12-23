import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./api";
import { qk } from "./queries";

export type WidgetSize = "s" | "m" | "l";
export type StripItem = "health" | "downloads" | "playing" | "requests" | "storage";
export const STRIP_ITEMS: { id: StripItem; label: string }[] = [
  { id: "health", label: "Stack health" },
  { id: "downloads", label: "Downloads" },
  { id: "playing", label: "Now playing" },
  { id: "requests", label: "Pending requests" },
  { id: "storage", label: "Free storage" },
];

export interface HomeStrip {
  /** `warnings`: how many problems the attention list has. `rules_off`: alert rules that are off. `checking`: apps without a first answer yet. */
  health: { online: number; total: number; warnings: number; rules_off?: number; checking?: number };
  downloads?: { dl_speed: number | null; active: number | null; waiting?: number | null; clients_online: number; clients: number };
  playing?: { streams: number | null; transcode: number | null };
  requests?: { pending: number | null };
  storage?: { label: string; app: string; integration_id: number; free: number; total: number; pct_free: number; low: boolean; pools: number };
}

export interface LxcInfo { vmid: number; name: string; type: string; status: string; cpu: number; mem: number; maxmem: number; mem_pct: number | null; proxmox_id?: number }

// Summaries are app-specific; widgets narrow them by type.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export type Summary = Record<string, any> & { _partial?: string[] };

export interface WidgetData { summary: Summary | null; summary_error: string | null; history: { t: number; dl: number; ul: number }[]; lxc: LxcInfo | null }
/** One thing that's wrong now, however many apps report it. */
export interface AttentionItem {
  key: string; severity: "warning" | "error"; title: string; detail: string; apps: { id: number; name: string; type: string }[];
  action: { label: string; href: string }; since: string | null;
  /** Its alert rule is off, so it's shown here but doesn't raise an alert. */
  unalerted: boolean;
}
export interface HomeData { strip: HomeStrip; attention?: AttentionItem[]; widgets: Record<string, WidgetData>; generated_at: string }

export interface HomeSettings { refresh_seconds: number; default_size: WidgetSize; strip_hidden: StripItem[]; show_unalerted: boolean }
export const DEFAULT_HOME_SETTINGS: HomeSettings = { refresh_seconds: 30, default_size: "s", strip_hidden: [], show_unalerted: true };

export interface HomeLayout { order: number[]; sizes: Record<string, WidgetSize>; hidden: number[] }
export const EMPTY_LAYOUT: HomeLayout = { order: [], sizes: {}, hidden: [] };

export interface LayoutItem { id: number; size: WidgetSize; hidden: boolean }

/**
 * Merge the saved layout with the current integrations: saved order first, new apps appended in
 * sidebar order, removed apps dropped. Pure so it can be unit-tested.
 */
export function resolveLayout(appIds: number[], layout: HomeLayout, defaultSize: WidgetSize): LayoutItem[] {
  const present = new Set(appIds);
  const ordered = layout.order.filter((id) => present.has(id));
  for (const id of appIds) if (!ordered.includes(id)) ordered.push(id);
  return ordered.map((id) => ({ id, size: layout.sizes[String(id)] ?? defaultSize, hidden: layout.hidden.includes(id) }));
}

export function usePref<T extends object>(key: string, fallback: T) {
  const qc = useQueryClient();
  const query = useQuery({ queryKey: ["pref", key], queryFn: () => api<Partial<T>>(`/api/prefs/${key}`), staleTime: Infinity });
  const value = { ...fallback, ...(query.data ?? {}) } as T;
  const mutation = useMutation({
    mutationFn: (v: T) => api<T>(`/api/prefs/${key}`, { method: "PUT", json: v }),
    onMutate: (v) => { qc.setQueryData(["pref", key], v); },
  });
  return { value, loaded: query.isSuccess || query.isError, save: mutation.mutate };
}

export function useHome(refreshSeconds: number) {
  return useQuery({
    queryKey: ["home"],
    queryFn: () => api<HomeData>("/api/home"),
    refetchInterval: refreshSeconds > 0 ? refreshSeconds * 1000 : false,
  });
}

export function useRefreshAll() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api("/api/home/refresh", { method: "POST" }),
    onSettled: () => {
      qc.invalidateQueries({ queryKey: ["home"] });
      qc.invalidateQueries({ queryKey: qk.status });
      qc.invalidateQueries({ queryKey: ["alerts"] });
    },
  });
}

export interface AlertRow {
  id: number; severity: "info" | "warning" | "error"; category: string; title: string; message: string; link: string;
  integration_id: number | null; integration_name: string | null; first_seen: string; last_seen: string;
  resolved_at: string | null; acknowledged_at: string | null; snoozed_until: string | null;
  state: "active" | "acknowledged" | "snoozed" | "resolved";
}

export function useAlerts(state: "open" | "resolved" | "all" = "open") {
  return useQuery({ queryKey: ["alerts", state], queryFn: () => api<AlertRow[]>(`/api/alerts?state=${state}`), refetchInterval: 20_000 });
}

/** The bell's count, and per app how many problems it has now. */
export function useAlertCount() {
  return useQuery({ queryKey: ["alerts", "count"], queryFn: () => api<{ count: number; apps?: Record<string, number> }>("/api/alerts/count"), refetchInterval: 15_000 });
}

/** Server timestamps are UTC; SQLite may drop the offset. */
export function utc(iso?: string | null): string | null {
  if (!iso) return null;
  return /[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : `${iso}Z`;
}
