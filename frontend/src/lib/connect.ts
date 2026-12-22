import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./api";
import type { AppError, AppRef } from "./crossapp";
import { qk } from "./queries";
import type { Integration } from "./types";

export interface WireLink {
  id: string; kind: "indexers" | "downloads" | "requests" | "subtitles" | "translation" | "hardlinks"; from: AppRef; to: AppRef | null; state: "ok" | "missing" | "off" | "unknown";
  title: string; detail: string; fix: string | null; blocked: string | null;
}
export interface FoundApp { type: string; name: string; host: string; port: number; https: boolean; path: string; username: string; source: AppRef | null; ready: boolean; sure: boolean }
export interface ConnectState { links: WireLink[]; errors: AppError[]; learned: FoundApp[]; targets: string[]; apps: number; missing: { type: string; name: string; description: string }[] }

const key = ["connect"] as const;
export const useConnect = () => useQuery({ queryKey: key, queryFn: () => api<ConnectState>("/api/connect"), staleTime: 15_000 });
export const useScan = () => useMutation({ mutationFn: (targets: string[]) => api<{ found: FoundApp[]; known: number }>("/api/connect/scan", { method: "POST", json: { targets } }) });
export function useFix() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (ids: string[]) => api<{ results: { id: string; ok: boolean; title: string; message: string }[] }>("/api/connect/fix", { method: "POST", json: { ids } }),
    onSettled: () => qc.invalidateQueries({ queryKey: key }),
  });
}
export function useAdopt() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (f: FoundApp) => api<Integration>("/api/connect/adopt", { method: "POST", json: { type: f.type, host: f.host, port: f.port, source_id: f.source!.id } }),
    onSuccess: () => { void qc.invalidateQueries({ queryKey: qk.integrations }); void qc.invalidateQueries({ queryKey: key }); },
  });
}
export const useRefreshConnect = () => { const qc = useQueryClient(); return () => qc.invalidateQueries({ queryKey: key }); };
/** Everything that can still be added: scan results without what was added since, using any key another app turned out to hold. */
export function openFinds(scanned: FoundApp[], learned: FoundApp[], have: Pick<Integration, "type" | "host" | "port">[]): FoundApp[] {
  const fresh = scanned.filter((f) => !have.some((i) => i.type === f.type && i.port === f.port && i.host.toLowerCase() === f.host.toLowerCase()));
  const same = (f: FoundApp) => learned.filter((l) => l.type === f.type && l.port === f.port);
  const out = fresh.map((f) => {
    const l = same(f).find((x) => x.host === f.host) ?? (same(f).length === 1 ? same(f)[0] : undefined);
    return l && !f.ready ? { ...f, ready: l.ready, source: l.source, path: l.path, https: l.https, username: l.username } : f;
  });
  return [...out, ...learned.filter((l) => !out.some((f) => f.type === l.type && f.port === l.port && (f.host === l.host || same(f).length === 1)))];
}
export const foundKey = (f: FoundApp) => `${f.type}@${f.host}:${f.port}`;
