import type { Reason } from "./reasons";

export interface Indexer {
  id: number; name: string; enabled: boolean; protocol: "torrent" | "usenet" | string; privacy: string | null; priority: number | null;
  definition: string | null; tags: number[]; added: string | null; state: "ok" | "failing" | "disabled";
  disabled_till: string | null; most_recent_failure: string | null; initial_failure: string | null;
  today: { queries: number; grabs: number; failed: number; avg_response_ms: number | null }; reasons?: Reason[];
}
export interface TestOutcome { id: number; ok: boolean; errors: string[] }
export interface DayStat { date: string; queries: number; grabs: number; failed: number; rss: number; avg_response_ms: number | null }
export interface IndexerStat { id: number; name: string; queries: number; grabs: number; failed: number; rss: number; avg_response_ms: number | null }
export interface StatsData { days: number; series: DayStat[]; indexers: IndexerStat[]; user_agents: { name: string; queries: number; grabs: number }[] }
export interface LinkedApp {
  id: number; name: string; implementation: string; sync_level: string; base_url: string | null; prowlarr_url: string | null;
  tags: number[]; failing: boolean; reasons?: Reason[]; integration: { id: number; name: string; type: string } | null;
}
export interface AppsData {
  items: LinkedApp[];
  last_sync: { id: number; status: string; queued: string | null; ended: string | null; message: string | null } | null;
  health: { type: string; source: string; message: string }[];
}

export const SYNC_LEVEL: Record<string, { label: string; help: string }> = {
  fullSync: { label: "Full sync", help: "Indexers are added, updated and removed in the app to match Prowlarr." },
  addOnly: { label: "Add & remove only", help: "New indexers are added and removed ones deleted; edits made in the app are kept." },
  disabled: { label: "Sync disabled", help: "Prowlarr does not push indexers to this app." },
};

export function indexerCounts(items: Indexer[]) {
  return {
    all: items.length,
    enabled: items.filter((i) => i.enabled).length,
    failing: items.filter((i) => i.state === "failing").length,
    disabled: items.filter((i) => !i.enabled).length,
  };
}

/** Successful share of queries in [0,100]; null when there were none. */
export function successRate(queries: number, failed: number): number | null {
  return queries > 0 ? Math.round((100 * Math.max(0, queries - failed)) / queries) : null;
}
