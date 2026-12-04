import { useQuery } from "@tanstack/react-query";
import { api } from "./api";
import type { Service, SyncJob } from "./trash";

// ---- Built-in TRaSH engine (D32–D35), /api/trash/* --------------------------------------------
export type Engine = "builtin" | "recyclarr" | "off";

export interface GuideStatus {
  available: boolean; commit: string | null; commit_date: string | null; fetched_at: string | null; checked_at: string | null;
  last_error: string | null; last_error_at: string | null; files: number; source: string;
  counts: Record<Service, { custom_formats: number; profiles: number }> | null;
}
export interface SelectionSummary {
  enabled: boolean; quality_size: string | null; naming: boolean; delete_unused: boolean;
  profiles: { trash_id: string; name: string; custom_formats: number | null; missing: boolean }[];
}
export interface TrashInstance { id: number; name: string; service: Service; enabled: boolean; read_only: boolean; selection: SelectionSummary | null }
export interface TrashOverview {
  engine: Engine; guide: GuideStatus;
  schedule: { enabled: boolean; time: string; next: string | null; time_zone: string };
  instances: TrashInstance[]; last_sync: SyncJob | null; active: SyncJob | null;
  recyclarr: { id: number; name: string; schedule_enabled: boolean | null } | null;
}

export interface CatalogCF { trash_id: string; name: string; score: number }
export interface CatalogGroup {
  trash_id: string; name: string; description: string | null; default: boolean;
  custom_formats: (CatalogCF & { required: boolean; default: boolean })[];
}
export interface CatalogProfile {
  trash_id: string; name: string; description: string | null; url: string | null; group: string; score_set: string | null;
  language: string | null; cutoff: string | null; qualities: string[]; custom_formats: CatalogCF[]; groups: CatalogGroup[];
  quality_size: string | null;
}
export interface Catalog {
  service: Service; profiles: CatalogProfile[]; custom_formats: CatalogCF[]; quality_sizes: string[];
  naming: Record<string, { label: string; options: Record<string, string> }>;
  conflicts: Record<string, string>[];
}

export interface ProfileSel { trash_id: string; name: string | null; groups: Record<string, string[]>; extra_cfs: string[]; scores: Record<string, number> }
export interface Selection { enabled: boolean; profiles: ProfileSel[]; quality_size: string | null; naming: Record<string, string> | null; delete_unused: boolean }
export interface SelectionResponse { id: number; name: string; service: Service; selection: Selection | null; managed: { cfs?: Record<string, number>; profiles?: Record<string, number> } }

export const trashKey = ["trash"] as const;
export const useTrashOverview = (poll = 30_000) =>
  useQuery({ queryKey: [...trashKey, "overview"], queryFn: () => api<TrashOverview>("/api/trash/overview"),
    refetchInterval: (q) => (q.state.data?.active ? 2000 : poll) });
export const useCatalog = (service: Service | undefined, enabled = true) =>
  useQuery({ queryKey: [...trashKey, "catalog", service], queryFn: () => api<Catalog>(`/api/trash/catalog/${service}`),
    enabled: !!service && enabled, staleTime: 5 * 60_000 });

/** Custom formats a profile selection will put in the app (mirrors engine.profile_cfs). */
export function profileCfs(p: CatalogProfile, sel: ProfileSel): Map<string, string> {
  const out = new Map<string, string>();
  for (const c of p.custom_formats) out.set(c.trash_id, "Profile");
  for (const g of p.groups) {
    const chosen = sel.groups[g.trash_id];
    if (!chosen) continue;
    for (const c of g.custom_formats) if (c.required || chosen.includes(c.trash_id)) if (!out.has(c.trash_id)) out.set(c.trash_id, g.name);
  }
  for (const c of sel.extra_cfs) if (!out.has(c)) out.set(c, "Added");
  return out;
}

export function conflictsFor(cat: Catalog, ids: Set<string>): string[] {
  return cat.conflicts.flatMap((set) => {
    const hit = Object.entries(set).filter(([id]) => ids.has(id)).map(([, n]) => n);
    return hit.length > 1 ? [`${hit.join(" and ")} can't be used together`] : [];
  });
}

export const stripHtml = (s: string | null | undefined) => (s ?? "").replace(/<br\s*\/?>/gi, "\n").replace(/<[^>]+>/g, "").trim();
export const shortSha = (s: string | null | undefined) => (s ? s.slice(0, 7) : "–");

/** The global TRaSH engine, for places outside the TRaSH page (e.g. the Recyclarr widget). */
export const useTrashEngine = (): Engine | undefined =>
  useQuery({ queryKey: [...trashKey, "overview"], queryFn: () => api<TrashOverview>("/api/trash/overview"), staleTime: 60_000 }).data?.engine;
