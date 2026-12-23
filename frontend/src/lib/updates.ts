import { useQuery } from "@tanstack/react-query";
import { api } from "./api";

export interface UpdateStatus {
  current: string; dev: boolean; latest: string | null; update_available: boolean;
  release: { version: string; tag: string; name: string; url: string | null; published_at: string | null; notes: string } | null;
  checked_at: string | null; error: string | null; repo: string; auto_check: boolean; allow_apply: boolean;
  watchtower: { configured: boolean; host: string | null };
  pending: { from: string; to: string | null; started_at: string; by: string } | null;
  last: { from: string; to: string | null; ok: boolean; at: string; error?: string } | null;
}

export const UPDATE_KEY = ["update-status"];
export const useUpdateStatus = () =>
  useQuery({ queryKey: UPDATE_KEY, queryFn: () => api<UpdateStatus>("/api/system/update"), staleTime: 30 * 60_000,
    refetchInterval: (q) => (q.state.data?.pending ? 10_000 : 60 * 60_000) }); // during an update, notice soon when ArrHub gives up on it

/** Poll /api/health until ArrHub answers with `version` (it restarts during an update). */
export async function waitForVersion(version: string | null, from: string, signal: AbortSignal, timeoutMs = 10 * 60_000): Promise<string> {
  const end = Date.now() + timeoutMs;
  while (Date.now() < end && !signal.aborted) {
    await new Promise((r) => setTimeout(r, 3000));
    try {
      const r = await fetch("/api/health", { cache: "no-store", signal });
      if (r.ok) {
        const v = (await r.json()).version as string;
        if ((version && v === version) || (!version && v !== from)) return v;
      }
    } catch { /* restarting */ }
  }
  throw new Error("timeout");
}
