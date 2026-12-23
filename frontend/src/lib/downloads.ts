import type { Reason } from "./reasons";

export interface Owner { integration_id: number; name: string; type: string; guessed?: boolean }

export interface DownloadItem {
  id: string; name: string; state: string; group: string; label: string; progress: number; size: number | null; size_left: number | null;
  dl_speed: number | null; ul_speed: number | null; eta?: number | null; time_left?: string | null; ratio?: number; seeds?: number; seeds_total?: number;
  peers?: number; peers_total?: number; category: string; tags: string[]; added?: string | null; completed?: string | null; save_path?: string | null;
  tracker?: string | null; priority?: string | null; age?: string | null; owner?: Owner | null; reasons?: Reason[];
  /** What a queued download is waiting for. Not a problem, so it's kept apart from the reasons. */
  in_line?: Reason[];
}

export interface DownloadsData {
  client: "qbittorrent" | "sabnzbd";
  speed: { dl: number | null; ul: number | null; dl_limit: number | null; ul_limit: number | null };
  alt_speed: boolean | null; paused: boolean | null; speed_limit_pct: number | null;
  time_left?: string; size_left?: string; disk_free?: string; categories: string[]; items: DownloadItem[]; _partial?: string[] | null;
}

export interface HistoryItem {
  id: string; name: string; status: string; fail_message: string; category: string; size: number | null; completed: string | null;
  download_time: number | null; storage: string | null; action: string; reasons?: Reason[];
}

export const GROUPS: Record<DownloadsData["client"], { id: string; label: string }[]> = {
  qbittorrent: [
    { id: "all", label: "All" }, { id: "downloading", label: "Downloading" }, { id: "seeding", label: "Seeding" }, { id: "completed", label: "Completed" },
    { id: "paused", label: "Paused" }, { id: "stalled", label: "Stalled" }, { id: "queued", label: "Queued" }, { id: "checking", label: "Checking" }, { id: "error", label: "Errored" },
  ],
  sabnzbd: [
    { id: "all", label: "All" }, { id: "downloading", label: "Downloading" }, { id: "queued", label: "Queued" }, { id: "paused", label: "Paused" }, { id: "processing", label: "Processing" },
  ],
};

export const GROUP_TONE: Record<string, "ok" | "warn" | "err" | "muted" | "info"> = {
  downloading: "info", seeding: "ok", completed: "ok", paused: "muted", stalled: "warn", queued: "muted", checking: "info", processing: "info", error: "err", other: "muted",
};

export const isPaused = (i: DownloadItem) => i.group === "paused" || (i.group === "completed" && /stopped|paused/i.test(i.state));

export function groupCounts(items: DownloadItem[]): Record<string, number> {
  const c: Record<string, number> = { all: items.length };
  for (const i of items) c[i.group] = (c[i.group] ?? 0) + 1;
  return c;
}

export function filterItems(items: DownloadItem[], group: string, category: string, search: string): DownloadItem[] {
  const q = search.trim().toLowerCase();
  return items.filter((i) => (group === "all" || i.group === group) && (category === "all" || i.category === category)
    && (!q || `${i.name} ${i.category} ${i.tags.join(" ")}`.toLowerCase().includes(q)));
}

/**
 * D3/D14: deleting data on disk requires typing a confirmation. Release names are long, so
 * download clients always use the bulk form "remove N". Removing without files is a plain confirm.
 */
export function deleteConfirmText(count: number, deleteFiles: boolean): string | undefined {
  return deleteFiles ? `remove ${count}` : undefined;
}

export function parseHms(t?: string | null): number | null {
  if (!t) return null;
  const parts = t.split(":").map(Number);
  if (parts.some(Number.isNaN)) return null;
  return parts.reduce((acc, p) => acc * 60 + p, 0);
}
