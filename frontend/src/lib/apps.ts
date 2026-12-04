import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { api, ApiError } from "./api";
import type { Integration } from "./types";

export function appErr(e: unknown): string {
  if (e instanceof ApiError) {
    const b = e.body as { detail?: { message?: string } | string } | undefined;
    if (b && typeof b.detail === "object" && b.detail?.message) return b.detail.message;
    return e.message;
  }
  return String(e);
}

/** Read an operation of the generic app API: /api/apps/{id}/{op}. */
export function useApp<T>(iid: number, op: string, opts: { refetchMs?: number; enabled?: boolean } = {}) {
  return useQuery({
    queryKey: ["app", iid, op],
    queryFn: () => api<T>(`/api/apps/${iid}/${op}`),
    refetchInterval: opts.refetchMs ?? false,
    enabled: opts.enabled ?? true,
    retry: 1,
  });
}

export interface CommandState { id: number; name: string; status: string; result: string | null; message: string | null }

export const ARR_ACTIONS: Record<string, { id: string; label: string; help: string }[]> = {
  prowlarr: [
    { id: "sync_apps", label: "Sync apps", help: "Push indexer changes to every linked app (Sonarr, Radarr, …) now." },
    { id: "check_health", label: "Run health check", help: "Re-run Prowlarr's health checks so warnings refresh immediately." },
  ],
  sonarr: [
    { id: "rss_sync", label: "RSS Sync", help: "Check indexers for new releases now." },
    { id: "search_missing", label: "Search missing episodes", help: "Search for every monitored episode without a file. Can hit indexers hard." },
    { id: "search_cutoff", label: "Search cutoff unmet", help: "Search for upgrades for episodes below the profile cutoff." },
    { id: "refresh_all", label: "Refresh all series", help: "Refresh metadata and rescan disk for every series." },
    { id: "rescan_all", label: "Rescan all series", help: "Rescan series folders on disk." },
    { id: "check_downloads", label: "Check finished downloads", help: "Re-check download clients and retry pending imports." },
  ],
  radarr: [
    { id: "rss_sync", label: "RSS Sync", help: "Check indexers for new releases now." },
    { id: "search_missing", label: "Search missing movies", help: "Search for every monitored, available movie without a file. Can hit indexers hard." },
    { id: "search_cutoff", label: "Search cutoff unmet", help: "Search for upgrades for movies below the profile cutoff." },
    { id: "refresh_all", label: "Refresh all movies", help: "Refresh metadata and rescan disk for every movie." },
    { id: "rescan_all", label: "Rescan all movies", help: "Rescan movie folders on disk." },
    { id: "check_downloads", label: "Check finished downloads", help: "Re-check download clients and retry pending imports." },
  ],
};

const DONE = new Set(["completed", "failed", "aborted", "cancelled", "orphaned"]);

/** Follow an *arr command in a toast until it finishes. Resolves with the final state. */
export async function followCommand(app: Integration, cmd: CommandState, label: string): Promise<CommandState> {
  const t = toast.loading(`${label} queued on ${app.name}…`);
  let cur = cmd;
  for (let i = 0; i < 120 && !DONE.has((cur.status || "").toLowerCase()); i++) {
    await new Promise((r) => setTimeout(r, i < 5 ? 1000 : 3000));
    try { cur = await api<CommandState>(`/api/apps/${app.id}/commands/${cmd.id}`); } catch { break; }
    if (cur.status === "started") toast.loading(`${label} running on ${app.name}…`, { id: t });
  }
  const st = (cur.status || "").toLowerCase();
  if (st === "completed") toast.success(`${label} finished`, { id: t, description: cur.message ?? undefined });
  else if (DONE.has(st)) toast.error(`${label} ${st}`, { id: t, description: cur.message ?? undefined });
  else toast.message(`${label} is still running in ${app.name}`, { id: t, description: "Check the app for progress." });
  return cur;
}

/** Run an *arr command and follow its progress in a toast until it completes. */
export function useArrCommand(app: Integration) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ action, ids, label }: { action: string; ids?: number[]; label: string }) => {
      const cmd = await api<CommandState>(`/api/apps/${app.id}/actions`, { method: "POST", json: { action, ids } });
      const cur = await followCommand(app, cmd, label);
      qc.invalidateQueries({ queryKey: ["app", app.id] });
      return cur;
    },
    onError: (e, v) => toast.error(`${v.label} failed`, { description: appErr(e) }),
  });
}

export function nativeItemUrl(app: Integration, item: { slug?: string | null; tmdb_id?: number | null; id: number }): string {
  if (app.type === "sonarr") return `${app.native_url}/series/${item.slug ?? item.id}`;
  return `${app.native_url}/movie/${item.slug ?? item.tmdb_id ?? item.id}`;
}

export function imageUrl(app: Integration, path?: string | null): string | null {
  return path ? `/api/integrations/${app.id}/image?path=${encodeURIComponent(path)}` : null;
}

export const isReadOnly = (app: Integration) => !!app.options?.read_only;
