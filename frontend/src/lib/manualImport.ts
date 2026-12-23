import type { Reason } from "./reasons";

export interface Quality { quality: { id: number; name: string }; revision?: unknown }
export interface Lang { id: number; name: string }
export interface Episode { id: number; season: number; episode: number; title: string; has_file?: boolean }

export interface ScanItem {
  id: number | null; path: string; relative_path: string; folder_name: string | null; size: number | null; release_group: string | null;
  quality: Quality | null; quality_name: string | null; languages: Lang[]; download_id: string | null; indexer_flags: number;
  rejections: ({ reason: string; type: string } & Partial<Reason>)[]; media_id: number | null; media_title: string | null; media_year?: number | null;
  season?: number | null; episode_ids?: number[]; episodes?: Episode[]; release_type?: string | null;
}

/** Editable row state = scan item + user overrides. */
export interface ImportRow extends ScanItem { key: string; selected: boolean }

export function toRows(items: ScanItem[]): ImportRow[] {
  return items.map((it, i) => ({
    ...it, key: `${i}:${it.path}`,
    // Pre-select files that are fully matched and have no permanent rejection.
    selected: !!it.media_id && !!it.quality && (it.episode_ids === undefined || it.episode_ids.length > 0)
      && !it.rejections.some((r) => r.type === "permanent"),
  }));
}

export function rowErrors(r: ImportRow, isSeries: boolean): string[] {
  const e: string[] = [];
  if (!r.media_id) e.push(isSeries ? "Choose a series" : "Choose a movie");
  if (isSeries && r.media_id && !(r.episode_ids?.length)) e.push("Choose episode(s)");
  if (!r.quality) e.push("Choose a quality");
  return e;
}

export function epLabel(eps: Episode[] | undefined): string {
  if (!eps?.length) return "";
  const sorted = [...eps].sort((a, b) => a.season - b.season || a.episode - b.episode);
  const first = sorted[0];
  const code = (e: Episode) => `S${String(e.season).padStart(2, "0")}E${String(e.episode).padStart(2, "0")}`;
  return sorted.length === 1 ? `${code(first)}${first.title ? ` · ${first.title}` : ""}` : `${code(first)}–E${String(sorted[sorted.length - 1].episode).padStart(2, "0")}`;
}

export function targetLabel(r: ImportRow, isSeries: boolean): string {
  if (!r.media_title) return "—";
  return isSeries ? `${r.media_title} ${epLabel(r.episodes)}`.trim() : `${r.media_title}${r.media_year ? ` (${r.media_year})` : ""}`;
}

export function toPayload(r: ImportRow, isSeries: boolean) {
  return {
    path: r.path, folder_name: r.folder_name, media_id: r.media_id, episode_ids: isSeries ? r.episode_ids ?? [] : [],
    quality: r.quality, languages: r.languages, release_group: r.release_group, download_id: r.download_id,
    indexer_flags: r.indexer_flags, release_type: r.release_type ?? null, label: targetLabel(r, isSeries),
  };
}
