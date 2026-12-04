import { useCallback, useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { api } from "./api";
import { appErr } from "./apps";

// ---- Recyclarr v9 API, as normalized by the backend (plan.md §4, D28–D31) ----------------
export type SyncStatus = "pending" | "running" | "succeeded" | "partial" | "failed" | "interrupted" | "skipped" | "notrun";
export type Service = "sonarr" | "radarr";

export interface SyncJob {
  id: string; status: SyncStatus; trigger: "manual" | "scheduled"; preview: boolean; service: Service | null;
  instances: string[]; progress: { name: string; status: SyncStatus }[];
  created: string | null; started: string | null; finished: string | null; scheduled_for: string | null;
  skipped_because: string | null; active: boolean;
}
export interface JobList { items: SyncJob[]; active: SyncJob | null }

export interface Outcome { severity: "error" | "warning" | "info"; message: string; blocking: boolean; subject: string | null }
export interface ChangeDetail { field: string; from?: string | number | null; to?: string | number | null; note?: string | null }
export interface Change { action: "create" | "update" | "delete"; name: string; details: ChangeDetail[]; guide?: boolean }
export interface ResultSection {
  key: string; label: string; status: "succeeded" | "partial" | "failed" | "blocked" | null; blocked_by: string | null;
  outcomes: Outcome[]; changes: Change[]; unchanged: number;
}
export interface InstanceResult {
  name: string; service: Service | null; status: "succeeded" | "partial" | "failed"; failure: string | null; failure_text: string | null;
  fault: string | null; outcomes: Outcome[]; sections: ResultSection[]; counts: { create: number; update: number; delete: number }; total: number;
}
export interface JobResults { id: string; available: boolean; reason?: string; status?: string; fault?: string | null; instances: InstanceResult[]; total: number }

export interface Schedule { enabled: boolean; cron: string | null; time_zone: string | null; previous: string | null; next: string | null }
export interface Diagnostic { id: string; code: string; severity: "error" | "warning" | "info"; message: string }
export interface RecyclarrStatus { schedule: Schedule; diagnostics: Diagnostic[]; last_sync: SyncJob | null; active: SyncJob | null; notices: { tone: string; text: string }[] }
export interface Instance { name: string; service: Service | null }
export interface Template { id: string; service: Service; profile: string; trash_url: string | null }

export interface Scope { service?: Service; instances?: string[] }
export const scopeLabel = (s: Scope) => s.instances?.length ? s.instances.join(", ") : s.service ? `all ${s.service === "sonarr" ? "Sonarr" : "Radarr"} instances` : "all instances";
export const isTerminal = (s: SyncStatus) => !["pending", "running"].includes(s);

const DOW = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
/** Plain-language cron for the common shapes; anything else is shown as-is. */
export function describeCron(cron: string | null | undefined): string {
  if (!cron) return "–";
  const p = cron.trim().split(/\s+/);
  if (p.length !== 5) return cron;
  const [m, h, dom, mon, dow] = p;
  const num = (x: string) => /^\d+$/.test(x);
  const at = num(m) && num(h) ? `${h.padStart(2, "0")}:${m.padStart(2, "0")}` : null;
  if (at && dom === "*" && mon === "*" && dow === "*") return `Daily at ${at}`;
  if (at && dom === "*" && mon === "*" && num(dow)) return `Every ${DOW[Number(dow) % 7]} at ${at}`;
  if (num(m) && /^\*\/\d+$/.test(h) && dom === "*" && mon === "*" && dow === "*") return `Every ${h.slice(2)} hours`;
  if (num(m) && h === "*" && dom === "*" && mon === "*" && dow === "*") return "Every hour";
  return cron;
}

// ---- Where runs come from: Recyclarr (per integration) or ArrHub's built-in engine (D32) ----
export interface SyncSource {
  /** react-query key prefix invalidated after a run */
  key: unknown[];
  start: string;
  jobs: string;
  job: (id: string) => string;
  results: (id: string) => string;
  /** who applies the changes, for wording */
  engine: "Recyclarr" | "ArrHub";
  historyHref: (id: string) => string;
}
export const recyclarrSource = (iid: number): SyncSource => ({
  key: ["app", iid], start: `/api/apps/${iid}/sync`, jobs: `/api/apps/${iid}/sync-jobs?limit=50`,
  job: (id) => `/api/apps/${iid}/sync-jobs/${id}`, results: (id) => `/api/apps/${iid}/sync-jobs/${id}/results`,
  engine: "Recyclarr", historyHref: (id) => `/app/${iid}/history?id=${id}`,
});
export const builtinSource: SyncSource = {
  key: ["trash"], start: "/api/trash/sync", jobs: "/api/trash/jobs?limit=50",
  job: (id) => `/api/trash/jobs/${id}`, results: (id) => `/api/trash/jobs/${id}/results`,
  engine: "ArrHub", historyHref: (id) => `/tools/trash/history?id=${id}`,
};

// ---- Preview → confirm → sync (D29) --------------------------------------------------------
export type FlowPhase = "idle" | "previewing" | "review" | "syncing" | "done";
export interface FlowState {
  phase: FlowPhase; scope: Scope; job: SyncJob | null; results: JobResults | null; previewId: string | null;
  confirm: boolean; error: string | null;
}
const IDLE: FlowState = { phase: "idle", scope: {}, job: null, results: null, previewId: null, confirm: false, error: null };

/**
 * Drives one preview or sync at a time. A preview started from "Sync now" opens the confirmation
 * with the planned changes; nothing is written until the owner confirms. Jobs are polled every
 * second (Recyclarr's own Retry-After) while pending or running.
 */
export function useSyncFlow(src: SyncSource) {
  const qc = useQueryClient();
  const [st, setSt] = useState<FlowState>(IDLE);
  const wantConfirm = useRef(false);
  const alive = useRef(true);
  useEffect(() => () => { alive.current = false; }, []);

  const poll = useCallback(async (id: string): Promise<SyncJob> => {
    for (;;) {
      const j = await api<SyncJob>(src.job(id));
      if (!alive.current) return j;
      setSt((s) => ({ ...s, job: j }));
      if (isTerminal(j.status)) return j;
      await new Promise((r) => setTimeout(r, 1000));
    }
  }, [src]);

  const refresh = useCallback(() => {
    qc.invalidateQueries({ queryKey: src.key });
    qc.invalidateQueries({ queryKey: ["home"] });
    qc.invalidateQueries({ queryKey: ["activity"] });
  }, [qc, src]);

  const preview = useCallback(async (scope: Scope, thenConfirm: boolean) => {
    wantConfirm.current = thenConfirm;
    setSt({ ...IDLE, phase: "previewing", scope });
    try {
      const r = await api<{ id: string }>(src.start, { method: "POST", json: { preview: true, ...scope, ...(thenConfirm ? { for_sync: true } : {}) } });
      const j = await poll(r.id);
      const res = j.status === "skipped" ? null : await api<JobResults>(src.results(r.id));
      if (!alive.current) return;
      const failed = j.status === "failed" || j.status === "interrupted";
      if (thenConfirm && !failed && res?.available && res.total === 0) toast.success("Already in sync", { description: `Nothing to change for ${scopeLabel(scope)}.` });
      setSt((s) => ({ ...s, phase: "review", results: res, previewId: r.id,
        confirm: thenConfirm && !failed && !!res?.available && res.total > 0 }));
      refresh();
    } catch (e) {
      if (alive.current) setSt((s) => ({ ...s, phase: "idle", error: appErr(e) }));
      toast.error("Couldn't run the preview", { description: appErr(e) });
    }
  }, [src, poll, refresh]);

  const sync = useCallback(async () => {
    const { scope, previewId, results } = st;
    setSt((s) => ({ ...s, phase: "syncing", confirm: false, job: null }));
    try {
      const r = await api<{ id: string }>(src.start, { method: "POST",
        json: { preview: false, ...scope, preview_job: previewId, changes: results?.total ?? null } });
      const j = await poll(r.id);
      const res = j.status === "skipped" ? null : await api<JobResults>(src.results(r.id)).catch(() => null);
      if (!alive.current) return;
      setSt((s) => ({ ...s, phase: "done", results: res }));
      const label = scopeLabel(scope);
      if (j.status === "succeeded") toast.success("TRaSH sync finished", { description: `Applied to ${label}.` });
      else if (j.status === "partial") toast.warning("TRaSH sync partly applied", { description: "Some changes weren't applied. See the results below." });
      else toast.error("TRaSH sync didn't finish", { description: `Status: ${j.status}. See the results below.` });
      refresh();
    } catch (e) {
      if (alive.current) setSt((s) => ({ ...s, phase: "review", error: appErr(e) }));
      toast.error("Couldn't start the sync", { description: appErr(e) });
    }
  }, [src, poll, refresh, st]);

  return {
    state: st,
    preview: (scope: Scope) => preview(scope, false),
    syncNow: (scope: Scope) => preview(scope, true),
    openConfirm: () => setSt((s) => ({ ...s, confirm: true })),
    closeConfirm: () => setSt((s) => ({ ...s, confirm: false })),
    confirm: sync,
    reset: () => setSt(IDLE),
    busy: st.phase === "previewing" || st.phase === "syncing",
  };
}
