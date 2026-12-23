import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Captions, ClipboardX, HardDrive, ListPlus, MonitorPlay, RefreshCcwDot, ScanSearch, SearchCheck, Trash2, type LucideIcon } from "lucide-react";
import { api } from "./api";
import { appErr } from "./apps";
import type { AppRef, MediaRef } from "./crossapp";
import type { Reason } from "./reasons";

export type Mode = "off" | "ask" | "auto";
export const MODES: { value: Mode; label: string }[] = [{ value: "off", label: "Off" }, { value: "ask", label: "Ask me" }, { value: "auto", label: "Automatic" }];
export const RULE_ICON: Record<string, LucideIcon> = {
  cleanup: Trash2, stuck: RefreshCcwDot, imports: ClipboardX, search_all: ScanSearch, search: SearchCheck, subtitles: Captions, scan: MonitorPlay, storage: HardDrive, lists: ListPlus,
};
/** What saying yes to a suggestion does, on its button. */
const VERB: Record<string, string> = { cleanup: "Remove", stuck: "Replace", imports: "Clear", search_all: "Search all", search: "Search", subtitles: "Find", scan: "Scan" };
export const verb = (rule: string) => VERB[rule] ?? "Do it";
export type ParamValue = number | boolean | string;
export interface RuleField { key: string; label: string; type: "number" | "bool" | "select"; unit: string; min: number; max: number; step: number; help: string; default: ParamValue; options: { value: string; label: string }[] }
export interface Rule {
  id: string; label: string; summary: string; destructive: boolean; mode: Mode; params: Record<string, ParamValue>; fields: RuleField[];
  needs: string[][]; apps: AppRef[]; read_only: string[]; seen: { at: string; open: number } | null;
}
export interface Decision {
  id: number; ts: string; rule: string; rule_label: string; status: "suggested" | "done" | "failed" | "dismissed"; title: string; action: string; reason: string; automatic: boolean;
  app: AppRef | null; error: string | null; reasons?: Reason[]; destructive: boolean; size: number | null; image: string | null; timeline: MediaRef | null; details: string[];
}
export interface Totals { days: number; actions: number; by_rule: Record<string, number>; freed: number; waiting: number; failed: number }
export interface BrainState {
  enabled: boolean; protect: { tags: string[]; categories: string[]; trackers: string[] }; rules: Rule[]; at: string | null; running: boolean; every_minutes: number;
  /** `queue`: nothing is wrong, the rule only waits until the app has fewer than this many downloads. */
  notes: { rule: string; text: string; app_id: number | null; app?: string; queue?: number }[]; totals: Totals; suggestions: Decision[];
}
export interface BrainBrief extends Totals { enabled: boolean; available: number; auto: number; ask: number; at: string | null }
export type SeedState = "ready" | "seeding" | "importing" | "protected" | "not_imported" | "unknown";
export interface SeedItem {
  id: string; client_id: number; client: string; name: string; title: string | null; image: string | null; timeline: MediaRef | null; size: number | null; category: string | null;
  ratio: number | null; seeded_hours: number | null; progress: number; state: SeedState; why: string;
}

export const brainKey = ["brain"] as const;
export const useBrain = () => useQuery({ queryKey: brainKey, queryFn: () => api<BrainState>("/api/brain"), refetchInterval: 20_000 });
export const useBrainBrief = () => useQuery({ queryKey: [...brainKey, "brief"], queryFn: () => api<BrainBrief>("/api/brain/brief"), refetchInterval: 60_000, retry: 0 });
export const useSeeding = () => useQuery({ queryKey: [...brainKey, "seeding"], queryFn: () => api<{ at: string | null; items: SeedItem[] }>("/api/brain/seeding"), refetchInterval: 60_000 });
interface LogPage { items: Decision[]; next: number | null }
export const useBrainLog = (rule: string, status: string) => useInfiniteQuery({
  queryKey: [...brainKey, "log", rule, status], initialPageParam: 0, refetchInterval: 60_000, getNextPageParam: (l: LogPage) => l.next ?? undefined,
  queryFn: ({ pageParam }: { pageParam: number }) => api<LogPage>(`/api/brain/log?limit=50${rule ? `&rule=${rule}` : ""}${status ? `&status=${status}` : ""}${pageParam ? `&before=${pageParam}` : ""}`),
});

export function useBrainActions() {
  const qc = useQueryClient();
  const refresh = () => { void qc.invalidateQueries({ queryKey: brainKey }); void qc.invalidateQueries({ queryKey: ["home"] }); };
  const run = useMutation({ mutationFn: (rule?: string) => api<{ done: number }>(`/api/brain/run${rule ? `?rule=${rule}` : ""}`, { method: "POST" }), onSettled: refresh, onError: (e) => toast.error("The Brain couldn't look around", { description: appErr(e) }) });
  const approve = useMutation({
    mutationFn: (ids: number[]) => api<{ done: number; failed: number; gone: number }>("/api/brain/approve", { method: "POST", json: { ids } }),
    onSuccess: (r) => {
      if (r.failed) toast.error(`${r.failed} didn't work`, { description: "The log says why." });
      else if (r.done) toast.success(r.done === 1 ? "Done" : `${r.done} done`, { description: r.gone ? `${r.gone} no longer applied and ${r.gone === 1 ? "was" : "were"} skipped.` : undefined });
      else toast.info("Nothing to do", { description: "Things changed since it was suggested, so it was skipped." });
    },
    onError: (e) => toast.error("Couldn't do that", { description: appErr(e) }), onSettled: refresh,
  });
  const restore = useMutation({ mutationFn: (ids: number[]) => api("/api/brain/restore", { method: "POST", json: { ids } }), onSettled: refresh });
  const dismiss = useMutation({
    mutationFn: (ids: number[]) => api("/api/brain/dismiss", { method: "POST", json: { ids } }),
    onSuccess: (_, ids) => toast.success(ids.length === 1 ? "Kept as it is" : `${ids.length} kept as they are`, { description: "The Brain won't bring this up again.", action: { label: "Undo", onClick: () => restore.mutate(ids) } }),
    onError: (e) => toast.error("Couldn't dismiss", { description: appErr(e) }), onSettled: refresh,
  });
  const settings = useMutation({
    mutationFn: (v: { enabled?: boolean; mode_all?: Mode; tags?: string[]; categories?: string[]; trackers?: string[] }) => api("/api/brain/settings", { method: "PUT", json: v }),
    onError: (e) => toast.error("Couldn't save", { description: appErr(e) }), onSettled: refresh,
  });
  const rule = useMutation({
    mutationFn: ({ id, ...v }: { id: string; mode?: Mode; params?: Record<string, ParamValue> }) => api(`/api/brain/rules/${id}`, { method: "PUT", json: v }),
    onError: (e) => toast.error("Couldn't save", { description: appErr(e) }), onSettled: refresh,
  });
  return { run, approve, dismiss, restore, settings, rule };
}
