import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { AlertTriangle, ArrowRight, CheckCircle2, Import, Loader2, Lock, ScanSearch } from "lucide-react";
import { api } from "@/lib/api";
import { appErr, followCommand, isReadOnly, useApp, type CommandState } from "@/lib/apps";
import { refreshJourney } from "@/lib/journey";
import { rowErrors, targetLabel, toPayload, toRows, type Episode, type ImportRow, type Lang, type Quality, type ScanItem } from "@/lib/manualImport";
import type { Integration } from "@/lib/types";
import { Reasons } from "@/components/Reasons";
import { Button } from "@/components/ui/button";
import { Combobox } from "@/components/ui/combobox";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { cn, formatBytes } from "@/lib/utils";
import type { LibraryItem } from "./LibraryTab";

interface Options { qualities: { id: number; name: string; resolution?: number }[]; languages: Lang[] }
export type Source = { kind: "download"; id: string } | { kind: "folder"; path: string };

/** What a scan found, ready to correct and import. It has no frame of its own: it opens under the line it belongs to. */
export function ScanResults({ app, source }: { app: Integration; source: Source }) {
  const isSeries = app.type === "sonarr";
  const qs = source.kind === "download" ? `download_id=${encodeURIComponent(source.id)}` : `folder=${encodeURIComponent(source.path)}`;
  const scan = useQuery({ queryKey: ["app", app.id, "scan", qs], queryFn: () => api<{ items: ScanItem[] }>(`/api/apps/${app.id}/manual-import?${qs}`), staleTime: Infinity, gcTime: 0, retry: 0 }); // closing and scanning again looks again
  const opts = useApp<Options>(app.id, "manual-import/options");
  const library = useApp<LibraryItem[]>(app.id, "library");
  const [rows, setRows] = useState<ImportRow[]>([]);
  const [importMode, setImportMode] = useState<"auto" | "move" | "copy">("auto");
  const [confirm, setConfirm] = useState(false);
  const qc = useQueryClient();
  const ro = isReadOnly(app);
  useEffect(() => { if (scan.data) setRows(toRows(scan.data.items)); }, [scan.data]);

  const mediaOptions = useMemo(() => (library.data ?? []).map((m) => ({ value: String(m.id), label: m.title, hint: m.year ? String(m.year) : undefined })), [library.data]);
  const qualityOptions = (opts.data?.qualities ?? []).map((q) => ({ value: String(q.id), label: q.name }));
  const langOptions = (opts.data?.languages ?? []).map((l) => ({ value: String(l.id), label: l.name }));
  const update = (key: string, patch: Partial<ImportRow>) => setRows((rs) => rs.map((r) => (r.key === key ? { ...r, ...patch } : r)));
  const selected = rows.filter((r) => r.selected);
  const invalid = selected.filter((r) => rowErrors(r, isSeries).length);
  const allSel = rows.length > 0 && rows.every((r) => r.selected);

  const submit = useMutation({
    mutationFn: async () => {
      const cmd = await api<CommandState>(`/api/apps/${app.id}/manual-import`, { method: "POST", json: { import_mode: importMode, files: selected.map((r) => toPayload(r, isSeries)) } });
      setConfirm(false);
      const final = await followCommand(app, cmd, `Import of ${selected.length} file${selected.length === 1 ? "" : "s"}`);
      qc.invalidateQueries({ queryKey: ["app", app.id] });
      refreshJourney(qc);
      return final;
    },
    onError: (e) => { setConfirm(false); toast.error("Import failed", { description: appErr(e) }); },
  });

  const again = <Button size="sm" variant="ghost" onClick={() => scan.refetch()} disabled={scan.isFetching}><ScanSearch /> Rescan</Button>;
  if (scan.isLoading) return <div className="space-y-2 p-4" role="status" aria-label="Scanning"><Skeleton className="h-6 w-48" /><Skeleton className="h-28" /></div>;
  if (scan.isError) return <div className="flex flex-wrap items-center gap-3 p-4 text-sm"><p role="alert" className="min-w-0 flex-1 basis-64 text-err">Scan failed. {appErr(scan.error)}</p>{again}</div>;
  if (!rows.length) return <div className="flex flex-wrap items-center gap-3 p-4 text-sm"><p className="min-w-0 flex-1 basis-64 text-muted">No importable files found. {app.name} found no video files here that aren't already in your library.</p>{again}</div>;

  return (
    <div>
      <div className="flex flex-wrap items-center gap-3 border-b border-border px-4 py-3">
        <h3 className="text-sm font-semibold">{rows.length} file{rows.length === 1 ? "" : "s"} found</h3>
        {source.kind === "folder" && <span className="min-w-0 truncate font-mono text-xs text-faint">{source.path}</span>}
        <div className="ms-auto flex flex-wrap items-center gap-2">
          <span className="text-xs text-faint">Apply to selected:</span>
          <div className="w-40"><Combobox label="Quality for selected" options={qualityOptions} value={[]} placeholder="Quality…" onChange={([v]) => {
            const q = opts.data?.qualities.find((x) => String(x.id) === v);
            if (q) setRows((rs) => rs.map((r) => (r.selected ? { ...r, quality: { quality: { id: q.id, name: q.name } }, quality_name: q.name } : r)));
          }} /></div>
          <div className="w-36"><Combobox label="Language for selected" options={langOptions} value={[]} placeholder="Language…" onChange={([v]) => {
            const l = opts.data?.languages.find((x) => String(x.id) === v);
            if (l) setRows((rs) => rs.map((r) => (r.selected ? { ...r, languages: [l] } : r)));
          }} /></div>
          {again}
        </div>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[1040px] text-sm">
          <thead className="bg-elevated text-xs text-faint">
            <tr className="border-b border-border">
              <th className="w-10 px-3 py-2.5"><input type="checkbox" aria-label="Select all files" checked={allSel} onChange={() => setRows((rs) => rs.map((r) => ({ ...r, selected: !allSel })))} className="size-4" /></th>
              <th className="px-3 py-2.5 text-start font-medium">File</th>
              <th className="w-56 px-3 py-2.5 text-start font-medium">{isSeries ? "Series" : "Movie"}</th>
              {isSeries && <th className="w-56 px-3 py-2.5 text-start font-medium">Episodes</th>}
              <th className="w-40 px-3 py-2.5 text-start font-medium">Quality</th>
              <th className="w-36 px-3 py-2.5 text-start font-medium">Language</th>
              <th className="w-28 px-3 py-2.5 text-start font-medium">Group</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const errs = rowErrors(r, isSeries);
              return (
                <tr key={r.key} className={cn("border-b border-border align-top", r.selected && "bg-fg/[0.025]")}>
                  <td className="px-3 py-3"><input type="checkbox" aria-label={`Select ${r.relative_path}`} checked={r.selected} onChange={() => update(r.key, { selected: !r.selected })} className="size-4" /></td>
                  <td className="max-w-[22rem] px-3 py-3">
                    <p className="truncate font-medium" title={r.path}>{r.relative_path}</p>
                    <p className="text-xs text-faint">{formatBytes(r.size)}{r.folder_name ? ` · ${r.folder_name}` : ""}</p>
                    {r.rejections.length > 0 && (
                      <ul className="mt-1 space-y-1 max-sm:max-w-[12rem]">{r.rejections.map((x, i) => <li key={i} className={cn("flex gap-1 text-xs", x.type === "permanent" ? "text-err" : "text-warn")}><AlertTriangle className="mt-px size-3 shrink-0" />
                        <Reasons reasons={[{ why: x.why ?? null, fix: x.fix ?? null, said: x.said ?? x.reason }]} app={app.name} tone={x.type === "permanent" ? "err" : "warn"} /></li>)}</ul>
                    )}
                    {!r.rejections.length && !errs.length && (
                      <p className="mt-1 flex gap-1 text-xs text-ok max-sm:max-w-[12rem]"><CheckCircle2 className="mt-px size-3 shrink-0" />{app.name} can read this file and knows what it is. Nothing stops the import now.</p>
                    )}
                    {r.selected && errs.length > 0 && <p className="mt-1 text-xs text-err" role="alert">{errs.join(" · ")}</p>}
                  </td>
                  <td className="px-3 py-3">
                    <Combobox label={`${isSeries ? "Series" : "Movie"} for ${r.relative_path}`} options={mediaOptions} value={r.media_id ? [String(r.media_id)] : []}
                      placeholder={library.isLoading ? "Loading…" : "Choose…"} invalid={r.selected && !r.media_id}
                      onChange={([v]) => { const m = library.data?.find((x) => String(x.id) === v); update(r.key, { media_id: m?.id ?? null, media_title: m?.title ?? null, media_year: m?.year ?? null, episode_ids: [], episodes: [] }); }} />
                  </td>
                  {isSeries && <td className="px-3 py-3"><EpisodePicker app={app} row={r} onChange={(eps) => update(r.key, { episode_ids: eps.map((e) => e.id), episodes: eps })} /></td>}
                  <td className="px-3 py-3">
                    <Combobox label={`Quality for ${r.relative_path}`} options={qualityOptions} value={r.quality ? [String(r.quality.quality.id)] : []} invalid={r.selected && !r.quality}
                      onChange={([v]) => { const q = opts.data?.qualities.find((x) => String(x.id) === v); if (q) update(r.key, { quality: { quality: { id: q.id, name: q.name }, revision: r.quality?.revision } as Quality, quality_name: q.name }); }} />
                  </td>
                  <td className="px-3 py-3">
                    <Combobox multiple label={`Languages for ${r.relative_path}`} options={langOptions} value={r.languages.map((l) => String(l.id))} placeholder="Unknown"
                      onChange={(vals) => update(r.key, { languages: (opts.data?.languages ?? []).filter((l) => vals.includes(String(l.id))) })} />
                  </td>
                  <td className="px-3 py-3"><Input value={r.release_group ?? ""} onChange={(e) => update(r.key, { release_group: e.target.value || null })} aria-label={`Release group for ${r.relative_path}`} className="h-8 rounded-lg text-[13px]" /></td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div className="sticky bottom-0 flex flex-wrap items-center gap-3 border-t border-border bg-elevated/95 px-4 py-3 backdrop-blur">
        <span className="text-sm">{selected.length} of {rows.length} selected{invalid.length > 0 && <span className="text-err"> · {invalid.length} need{invalid.length === 1 ? "s" : ""} a match</span>}</span>
        <label className="ms-auto flex items-center gap-2 text-sm text-muted">Mode
          <select value={importMode} onChange={(e) => setImportMode(e.target.value as typeof importMode)} className="h-8 rounded-lg border border-border bg-card px-2 text-sm text-fg" aria-label="Import mode">
            <option value="auto">Auto (client decides)</option><option value="move">Move</option><option value="copy">Copy / hardlink</option>
          </select>
        </label>
        {ro ? <span className="flex items-center gap-1 text-xs text-muted"><Lock className="size-3.5" /> Read-only</span> : (
          <Button variant="primary" disabled={!selected.length || invalid.length > 0 || submit.isPending} onClick={() => setConfirm(true)}>
            {submit.isPending ? <Loader2 className="animate-spin" /> : <Import />} Import {selected.length || ""}
          </Button>
        )}
      </div>
      {confirm && (
        <ConfirmDialog open onOpenChange={setConfirm} title={`Import ${selected.length} file${selected.length === 1 ? "" : "s"} into ${app.name}?`}
          description={importMode === "move" ? "Files will be moved out of the download folder." : importMode === "copy" ? "Files will be copied (or hardlinked) and the download kept for seeding." : `${app.name} picks move or copy based on the download client.`}
          wide diff={selected.slice(0, 8).map((r) => ({ field: r.relative_path.split("/").pop() ?? r.relative_path, from: "Not imported", to: <span className="inline-flex items-center gap-1"><ArrowRight className="size-3 shrink-0" />{targetLabel(r, isSeries)} · {r.quality_name ?? "?"}</span> }))}
          confirmLabel={`Import ${selected.length}`} busy={submit.isPending} onConfirm={() => submit.mutate()}>
          {selected.length > 8 && <p className="text-xs text-muted">…and {selected.length - 8} more.</p>}
        </ConfirmDialog>
      )}
    </div>
  );
}

function EpisodePicker({ app, row, onChange }: { app: Integration; row: ImportRow; onChange: (eps: Episode[]) => void }) {
  const q = useQuery({
    queryKey: ["app", app.id, "episodes", row.media_id],
    queryFn: () => api<Episode[]>(`/api/apps/${app.id}/library/${row.media_id}/episodes`),
    enabled: !!row.media_id, staleTime: 60_000,
  });
  // Union of the series' episode list and the scan's own matches, so a scan match always displays.
  const eps = [...(q.data ?? []), ...(row.episodes ?? []).filter((e) => !(q.data ?? []).some((x) => x.id === e.id))];
  const code = (e: Episode) => `S${String(e.season).padStart(2, "0")}E${String(e.episode).padStart(2, "0")}`;
  const options = [...eps].sort((a, b) => a.season - b.season || a.episode - b.episode)
    .map((e) => ({ value: String(e.id), label: `${code(e)} · ${e.title ?? ""}`.trim(), hint: e.has_file ? "has file" : undefined }));
  if (!row.media_id) return <p className="pt-1.5 text-xs text-faint">Choose a series first</p>;
  return (
    <Combobox multiple label={`Episodes for ${row.relative_path}`} options={options} value={(row.episode_ids ?? []).map(String)}
      placeholder={q.isLoading ? "Loading…" : "Choose…"} invalid={row.selected && !(row.episode_ids?.length)}
      onChange={(vals) => onChange(eps.filter((e) => vals.includes(String(e.id))))} />
  );
}
