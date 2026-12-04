import { useMemo, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { AlertTriangle, ExternalLink, Lock, Pencil, Plus, RotateCcw, Save, Sparkles, Trash2, XCircle } from "lucide-react";
import { api } from "@/lib/api";
import { appErr } from "@/lib/apps";
import {
  customFormatChanges, perHour, settingsKey, showValue, useCustomFormats, useQualityDefinitions, useResources,
  type CfSpec, type Change, type CustomFormat, type ResourceField, type ResourceItem, type ResourceKind,
} from "@/lib/arrSettings";
import type { Integration } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Tooltip } from "@/components/ui/tooltip";
import { Pill } from "@/components/widgets/primitives";
import { cn } from "@/lib/utils";
import { LoadError, Loading, OptionSelect, SchemaField, TagPicker, ValueInput, selectCls } from "./shared";

const plural = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;

// ---- simple lists: delay/release/sync profiles, remote path mappings, list exclusions, tags ------------------------
export function ResourceSection({ app, res, title, intro, ro }: { app: Integration; res: ResourceKind; title: string; intro?: string; ro: boolean }) {
  const q = useResources(app.id, res);
  const qc = useQueryClient();
  const [edit, setEdit] = useState<ResourceItem | "new" | null>(null);
  const [del, setDel] = useState<ResourceItem | null>(null);
  const remove = useMutation({
    mutationFn: (it: ResourceItem) => api(`/api/apps/${app.id}/settings/resources/${res}/${encodeURIComponent(String(it.id))}`, { method: "DELETE" }),
    onSuccess: (_, it) => { toast.success(`Removed ${it.title}`); setDel(null); qc.invalidateQueries({ queryKey: settingsKey(app.id) }); },
    onError: (e) => { setDel(null); toast.error(`Couldn't remove it`, { description: appErr(e) }); },
  });
  if (q.isLoading) return <Loading />;
  if (q.isError || !q.data) return <LoadError error={q.error} retry={() => q.refetch()} />;
  const d = q.data;
  const tagNames = new Map(d.tags.map((t) => [t.id, t.label]));
  const canCreate = d.can_create !== false, canEdit = d.can_edit !== false && d.fields.length > 0, canDelete = d.can_delete !== false;
  return (
    <Card className="p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="font-semibold">{title}</h2>
          {intro && <p className="mt-1 text-sm text-muted">{intro}</p>}
        </div>
        {!ro && canCreate && <Button onClick={() => setEdit("new")}><Plus /> Add {d.one}</Button>}
      </div>
      <ul className="mt-4 divide-y divide-border rounded-xl border border-border" aria-label={title}>
        {d.items.length === 0 && <li className="px-3 py-4 text-sm text-muted">Nothing here yet.</li>}
        {d.items.map((it) => {
          const tags = Array.isArray(it.values.tags) ? (it.values.tags as number[]) : [];
          return (
            <li key={it.id} className="flex flex-wrap items-center gap-3 px-3 py-2.5 text-sm">
              <span className="min-w-0 flex-1">
                <span className="font-medium">{it.title}</span>
                {it.protected && <Pill tone="muted"><Lock className="size-3" />Built in</Pill>}
                <span className="block break-words text-xs text-muted">{it.subtitle}</span>
                {tags.length > 0 && res !== "delayprofile" && <span className="mt-1 flex flex-wrap gap-1">{tags.map((t) => <Pill key={t}>{tagNames.get(t) ?? t}</Pill>)}</span>}
              </span>
              {canEdit && <Button size="sm" variant="secondary" onClick={() => setEdit(it)}>{ro ? "View" : <><Pencil /> Edit</>}</Button>}
              {!ro && canDelete && !it.protected && (
                it.in_use
                  ? <Tooltip content="In use: remove it from everything that uses it first"><span><Button size="icon-sm" variant="ghost" disabled aria-label={`Remove ${it.title}`}><Trash2 /></Button></span></Tooltip>
                  : <Button size="icon-sm" variant="ghost" aria-label={`Remove ${it.title}`} onClick={() => setDel(it)}><Trash2 /></Button>
              )}
            </li>
          );
        })}
      </ul>
      {edit && <ResourceEditor app={app} res={res} one={d.one} fields={d.fields} tags={d.tags} defaults={d.defaults} item={edit === "new" ? null : edit} ro={ro} onClose={() => setEdit(null)} />}
      <ConfirmDialog open={!!del} onOpenChange={(o) => !o && setDel(null)} busy={remove.isPending} destructive title={`Remove ${del?.title}?`}
        confirmLabel="Remove" onConfirm={() => del && remove.mutate(del)} description={`${app.name} deletes this ${d.one}. This can't be undone from ArrHub.`} />
    </Card>
  );
}

function ResourceValue({ f, value, disabled, tags, onChange }: { f: ResourceField; value: unknown; disabled: boolean; tags: { id: number; label: string }[]; onChange: (v: unknown) => void }) {
  const id = `res-${f.key}`;
  if (f.type === "bool") return <Switch id={id} checked={!!value} disabled={disabled} onCheckedChange={onChange} />;
  if (f.type === "tags") return <TagPicker legend="" tags={tags} value={(value as number[]) ?? []} disabled={disabled} onChange={onChange} />;
  if (f.type !== "select" && f.type !== "list" && f.type !== "int" && f.type !== "text" && f.type !== "path")
    return <ValueInput id={id} type={f.type} label={f.label} value={value} options={f.options} disabled={disabled} onChange={onChange} />;
  if (f.type === "select" && f.options) return <OptionSelect id={id} className="mt-1" value={value} options={f.options} disabled={disabled} onChange={onChange} />;
  if (f.type === "list") {
    const list = (value as string[]) ?? [];
    return <textarea id={id} className="mt-1 min-h-20 w-full rounded-xl border border-border bg-bg px-3 py-2 font-mono text-xs disabled:opacity-60" dir="ltr" disabled={disabled}
      placeholder="One term per line" value={list.join("\n")} onChange={(e) => onChange(e.target.value.split("\n"))} />;
  }
  if (f.type === "int") {
    return <Input id={id} type="number" className="mt-1" disabled={disabled} value={value === null || value === undefined ? "" : String(value)}
      onChange={(e) => onChange(e.target.value === "" ? 0 : Math.trunc(Number(e.target.value)))} />;
  }
  return <Input id={id} className={cn("mt-1", f.type === "path" && "font-mono text-xs")} dir={f.type === "path" ? "ltr" : undefined} disabled={disabled}
    value={String(value ?? "")} onChange={(e) => onChange(e.target.value)} />;
}

function ResourceEditor({ app, res, one, fields: listFields, tags, defaults, item, ro, onClose }: {
  app: Integration; res: ResourceKind; one: string; fields: ResourceField[]; tags: { id: number; label: string }[]; defaults: Record<string, unknown>;
  item: ResourceItem | null; ro: boolean; onClose: () => void;
}) {
  const qc = useQueryClient();
  // choices that belong to this item (e.g. one server's quality profiles) replace the list-wide ones
  const fields: ResourceField[] = listFields.map((f) => (item?.options?.[f.key]
    ? { ...f, type: f.type === "multi" || f.type === "flags" ? f.type : "select", options: item.options[f.key] } : f));
  const orig = useMemo(() => ({ ...defaults, ...(item?.values ?? {}) }), [defaults, item]);
  const [draft, setDraft] = useState<Record<string, unknown>>(() => structuredClone(orig));
  const [confirm, setConfirm] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const isNew = item === null;
  const clean = (f: ResourceField, v: unknown) => (f.type === "list" ? ((v as string[]) ?? []).map((s) => s.trim()).filter(Boolean) : v);
  const changed = fields.filter((f) => JSON.stringify(clean(f, draft[f.key])) !== JSON.stringify(clean(f, orig[f.key])));
  const tagName = new Map(tags.map((t) => [t.id, t.label]));
  const fmt = (f: ResourceField, v: unknown) => f.type === "tags" ? (((v as number[]) ?? []).map((t) => tagName.get(t) ?? t).join(", ") || "(none)") : showValue(f.type, clean(f, v), f.options);
  const values = Object.fromEntries((isNew ? fields.filter((f) => f.key in draft) : changed).map((f) => [f.key, clean(f, draft[f.key])]));
  const save = useMutation({
    mutationFn: () => api<{ changed: Change[] }>(`/api/apps/${app.id}/settings/resources/${res}${isNew ? "" : `/${encodeURIComponent(String(item!.id))}`}`, { method: isNew ? "POST" : "PUT", json: { values } }),
    onSuccess: () => { toast.success(isNew ? `Added the ${one}` : `Saved ${item!.title}`); qc.invalidateQueries({ queryKey: settingsKey(app.id) }); onClose(); },
    onError: (e) => { setConfirm(false); setError(appErr(e)); },
  });
  const lockTags = res === "delayprofile" && item?.protected;
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent title={isNew ? `Add a ${one}` : `${ro ? "" : "Edit "}${item!.title}`} description={`${one[0].toUpperCase()}${one.slice(1)} in ${app.name}.`} className="max-w-xl">
        <div className="space-y-4 overflow-y-auto px-6 pb-2 pt-3">
          <div className="grid gap-x-6 gap-y-4 sm:grid-cols-2">
            {fields.map((f) => (
              <div key={f.key} className={cn("text-sm", (["list", "tags", "path", "long", "multi", "flags"].includes(f.type) || f.help) && "sm:col-span-2")}>
                <label htmlFor={`res-${f.key}`} className="flex items-center justify-between gap-3 font-medium">
                  <span>{f.label}{f.unit && <span className="ms-1 text-xs font-normal text-faint">({f.unit})</span>}</span>
                  {f.type === "bool" && <ResourceValue f={f} value={draft[f.key]} disabled={ro} tags={tags} onChange={(v) => { setError(null); setDraft((d) => ({ ...d, [f.key]: v })); }} />}
                </label>
                {f.type !== "bool" && <ResourceValue f={f} value={draft[f.key]} disabled={ro || (f.type === "tags" && !!lockTags) || (!isNew && !!f.fixed)} tags={tags}
                  onChange={(v) => { setError(null); setDraft((d) => ({ ...d, [f.key]: v })); }} />}
                {f.type === "tags" && lockTags && <p className="mt-1 text-xs text-muted">The default profile applies to everything without a tagged profile, so it has no tags.</p>}
                {f.type === "tags" && !tags.length && <p className="mt-1 text-xs text-muted">No tags yet. Create them under Tags.</p>}
                {f.help && <p className="mt-1 text-xs text-muted">{f.help}</p>}
              </div>
            ))}
          </div>
          {error && <p className="flex items-start gap-2 text-sm text-err" role="alert"><XCircle className="mt-0.5 size-4 shrink-0" /> {error}</p>}
        </div>
        <div className="flex flex-wrap items-center justify-end gap-2 border-t border-border px-6 py-4">
          <Button variant="ghost" onClick={onClose}>{ro ? "Close" : "Cancel"}</Button>
          {!ro && <Button variant="primary" disabled={!isNew && !changed.length} onClick={() => setConfirm(true)}><Save /> {isNew ? "Review and add" : `Review ${plural(changed.length, "change")}`}</Button>}
        </div>
        <ConfirmDialog open={confirm} onOpenChange={setConfirm} busy={save.isPending} wide confirmLabel={isNew ? "Add to app" : "Save to app"} onConfirm={() => save.mutate()}
          title={isNew ? `Add this ${one} to ${app.name}?` : `Save ${plural(changed.length, "change")}?`}
          description={`${app.name} applies this right away.`}
          diff={(isNew ? fields : changed).map((f) => ({ field: f.label, from: isNew ? "(new)" : fmt(f, orig[f.key]), to: fmt(f, draft[f.key]) }))} />
      </DialogContent>
    </Dialog>
  );
}

// ---- quality definitions (size limits) ---------------------------------------------------------------------
export function QualityDefinitions({ app, ro }: { app: Integration; ro: boolean }) {
  const q = useQualityDefinitions(app.id);
  const qc = useQueryClient();
  const [draft, setDraft] = useState<Record<number, { title?: string; min?: number | null; preferred?: number | null; max?: number | null }>>({});
  const [confirm, setConfirm] = useState(false);
  const [filter, setFilter] = useState("");
  const rows = q.data ?? [];
  const byId = new Map(rows.map((r) => [r.id, r]));
  const changes: Record<string, Record<string, unknown>> = {};
  const diff: { field: string; from: string; to: string }[] = [];
  for (const [id, ch] of Object.entries(draft)) {
    const r = byId.get(Number(id));
    if (!r) continue;
    for (const [k, v] of Object.entries(ch) as [keyof typeof ch, unknown][]) {
      if (JSON.stringify(v) === JSON.stringify(r[k])) continue;
      (changes[id] ??= {})[k] = v;
      const unit = k === "title" ? "" : " MB/min";
      diff.push({ field: `${r.quality}: ${k === "min" ? "minimum" : k === "max" ? "maximum" : k}`, from: r[k] === null ? "no limit" : `${r[k]}${unit}`, to: v === null ? "no limit" : `${v}${unit}` });
    }
  }
  const save = useMutation({
    mutationFn: () => api<{ changed: Change[] }>(`/api/apps/${app.id}/settings/qualitydefinitions`, { method: "PUT", json: { changes } }),
    onSuccess: (r) => { setConfirm(false); setDraft({}); toast.success(`Saved ${plural(r.changed.length, "change")}`); qc.invalidateQueries({ queryKey: settingsKey(app.id, "qualitydefinitions") }); },
    onError: (e) => { setConfirm(false); toast.error("Couldn't save the sizes", { description: appErr(e) }); },
  });
  if (q.isLoading) return <Loading />;
  if (q.isError || !q.data) return <LoadError error={q.error} retry={() => q.refetch()} />;
  const val = <K extends "title" | "min" | "preferred" | "max">(id: number, k: K) => (draft[id] && k in draft[id] ? draft[id][k] : byId.get(id)![k]);
  const set = (id: number, k: string, v: unknown) => setDraft((d) => ({ ...d, [id]: { ...d[id], [k]: v } }));
  const num = (s: string, nullable: boolean) => (s === "" ? (nullable ? null : 0) : Math.max(0, Number(s)));
  const bad = (id: number) => {
    const lo = (val(id, "min") as number | null) ?? 0, pref = val(id, "preferred") as number | null, hi = val(id, "max") as number | null;
    return (hi !== null && lo > hi) || (pref !== null && (pref < lo || (hi !== null && pref > hi)));
  };
  const anyBad = rows.some((r) => bad(r.id));
  const shown = rows.filter((r) => `${r.quality} ${r.title}`.toLowerCase().includes(filter.toLowerCase()));
  return (
    <Card className="p-5">
      <h2 className="font-semibold">Quality sizes</h2>
      <p className="mt-1 text-sm text-muted">Size limits per quality, in MB per minute of runtime. A release outside these limits is rejected; the preferred size breaks ties. Empty means no limit.</p>
      <Input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Filter qualities" aria-label="Filter qualities" className="mt-4 h-8 w-56" />
      <div className="mt-3 overflow-x-auto rounded-xl border border-border scrollbar-thin">
        <table className="w-full min-w-[640px] text-sm" aria-label="Quality sizes">
          <thead className="bg-bg-subtle text-xs text-faint"><tr>
            <th className="px-3 py-1.5 text-start font-medium">Quality</th><th className="px-3 py-1.5 text-start font-medium">Title</th>
            <th className="w-24 px-2 py-1.5 text-end font-medium">Min</th><th className="w-24 px-2 py-1.5 text-end font-medium">Preferred</th>
            <th className="w-24 px-2 py-1.5 text-end font-medium">Max</th><th className="px-3 py-1.5 text-end font-medium">Per hour</th></tr></thead>
          <tbody className="divide-y divide-border/60">
            {shown.map((r) => (
              <tr key={r.id} className={cn(draft[r.id] && "bg-info/[0.05]", bad(r.id) && "bg-err/[0.06]")}>
                <td className="px-3 py-1 font-medium">{r.quality}</td>
                <td className="px-3 py-1"><Input aria-label={`Title for ${r.quality}`} className="h-7 text-xs" disabled={ro} value={String(val(r.id, "title") ?? "")} onChange={(e) => set(r.id, "title", e.target.value)} /></td>
                {(["min", "preferred", "max"] as const).map((k) => (
                  <td key={k} className="px-2 py-1"><Input type="number" min={0} step="any" aria-label={`${k} size for ${r.quality}`} className="h-7 w-20 text-end text-xs" disabled={ro}
                    placeholder={k === "min" ? "0" : "∞"} value={val(r.id, k) === null ? "" : String(val(r.id, k))} onChange={(e) => set(r.id, k, num(e.target.value, k !== "min"))} /></td>
                ))}
                <td className="whitespace-nowrap px-3 py-1 text-end text-xs text-muted tabular">{perHour(val(r.id, "min") as number)} – {perHour(val(r.id, "max") as number | null)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {anyBad && <p className="mt-3 flex items-start gap-2 text-sm text-err" role="alert"><AlertTriangle className="mt-0.5 size-4 shrink-0" /> Sizes must go minimum ≤ preferred ≤ maximum.</p>}
      {!ro && (
        <div className="mt-4 flex flex-wrap gap-2">
          <Button variant="primary" disabled={!diff.length || anyBad} onClick={() => setConfirm(true)}><Save /> Review {diff.length || ""} change{diff.length === 1 ? "" : "s"}</Button>
          {diff.length > 0 && <Button variant="ghost" onClick={() => setDraft({})}><RotateCcw /> Discard</Button>}
        </div>
      )}
      <ConfirmDialog open={confirm} onOpenChange={setConfirm} busy={save.isPending} wide confirmLabel="Save to app" onConfirm={() => save.mutate()}
        title={`Save ${plural(diff.length, "size change")} in ${app.name}?`} description="New limits apply to future grabs and upgrades. Files you already have are not touched." diff={diff} />
    </Card>
  );
}

// ---- custom formats -----------------------------------------------------------------------------------------
export function CustomFormats({ app, ro }: { app: Integration; ro: boolean }) {
  const q = useCustomFormats(app.id);
  const qc = useQueryClient();
  const [edit, setEdit] = useState<CustomFormat | "new" | null>(null);
  const [del, setDel] = useState<CustomFormat | null>(null);
  const [filter, setFilter] = useState("");
  const remove = useMutation({
    mutationFn: (cf: CustomFormat) => api(`/api/apps/${app.id}/settings/customformats/${cf.id}`, { method: "DELETE" }),
    onSuccess: (_, cf) => { toast.success(`Removed ${cf.name}`); setDel(null); qc.invalidateQueries({ queryKey: settingsKey(app.id) }); },
    onError: (e) => { setDel(null); toast.error("Couldn't remove the custom format", { description: appErr(e) }); },
  });
  if (q.isLoading) return <Loading />;
  if (q.isError || !q.data) return <LoadError error={q.error} retry={() => q.refetch()} />;
  const list = q.data.formats.filter((c) => c.name.toLowerCase().includes(filter.toLowerCase()));
  return (
    <Card className="p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="font-semibold">Custom formats</h2>
          <p className="mt-1 text-sm text-muted">Rules that tag releases (HDR, x265, release groups…). Quality profiles score them to pick and upgrade releases.</p>
        </div>
        {!ro && <Button onClick={() => setEdit("new")}><Plus /> Add custom format</Button>}
      </div>
      <Input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Filter" aria-label="Filter custom formats" className="mt-4 h-8 w-56" />
      <ul className="mt-3 divide-y divide-border rounded-xl border border-border" aria-label="Custom formats">
        {list.length === 0 && <li className="px-3 py-4 text-sm text-muted">{q.data.formats.length ? "No custom formats match." : "No custom formats yet."}</li>}
        {list.map((cf) => (
          <li key={cf.id} className="flex flex-wrap items-center gap-3 px-3 py-2.5 text-sm">
            <span className="min-w-0 flex-1"><span className="font-medium">{cf.name}</span>
              <span className="block text-xs text-muted">{plural(cf.specifications.length, "condition")}{cf.include_when_renaming ? " · used in renaming" : ""}</span></span>
            {cf.trash_managed && <Pill tone="warn"><Sparkles className="size-3" />TRaSH</Pill>}
            <Button size="sm" variant="secondary" onClick={() => setEdit(cf)}>{ro ? "View" : <><Pencil /> Edit</>}</Button>
            {!ro && <Button size="icon-sm" variant="ghost" aria-label={`Remove ${cf.name}`} onClick={() => setDel(cf)}><Trash2 /></Button>}
          </li>
        ))}
      </ul>
      {edit && <CustomFormatEditor app={app} cf={edit === "new" ? null : edit} schema={q.data.schema} ro={ro} onClose={() => setEdit(null)} />}
      <ConfirmDialog open={!!del} onOpenChange={(o) => !o && setDel(null)} busy={remove.isPending} destructive confirmText={del?.name ?? ""}
        title={`Remove ${del?.name}?`} confirmLabel="Remove" onConfirm={() => del && remove.mutate(del)}
        description={<>{app.name} deletes this custom format and its score in every quality profile.{del?.trash_managed && <span className="mt-2 block text-warn">ArrHub's TRaSH sync manages it, so the next sync may add it back.</span>}</>} />
    </Card>
  );
}

function CustomFormatEditor({ app, cf, schema, ro, onClose }: { app: Integration; cf: CustomFormat | null; schema: CfSpec[]; ro: boolean; onClose: () => void }) {
  const qc = useQueryClient();
  const [d, setD] = useState(() => ({ name: cf?.name ?? "", include_when_renaming: cf?.include_when_renaming ?? false, specifications: structuredClone(cf?.specifications ?? []) }));
  const [adding, setAdding] = useState("");
  const [confirm, setConfirm] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const isNew = cf === null;
  const diff = customFormatChanges(cf, d);
  const names = d.specifications.map((s) => s.name.trim());
  const problem = !d.name.trim() ? "Name is required." : !d.specifications.length ? "Add at least one condition."
    : names.some((n) => !n) ? "Every condition needs a name." : new Set(names).size !== names.length ? "Condition names must be unique." : null;
  const save = useMutation({
    mutationFn: () => api<{ changed: Change[] }>(`/api/apps/${app.id}/settings/customformats${isNew ? "" : `/${cf!.id}`}`, {
      method: isNew ? "POST" : "PUT",
      json: { name: d.name.trim(), include_when_renaming: d.include_when_renaming,
        specifications: d.specifications.map((s) => ({ name: s.name.trim(), implementation: s.implementation, negate: s.negate, required: s.required,
          fields: Object.fromEntries(s.fields.map((f) => [f.name, f.value])) })) },
    }),
    onSuccess: () => { toast.success(isNew ? `Added ${d.name}` : `Saved ${d.name}`); qc.invalidateQueries({ queryKey: settingsKey(app.id) }); onClose(); },
    onError: (e) => { setConfirm(false); setError(appErr(e)); },
  });
  const setSpec = (i: number, patch: Partial<CfSpec>) => { setError(null); setD((x) => ({ ...x, specifications: x.specifications.map((s, n) => (n === i ? { ...s, ...patch } : s)) })); };
  const addSpec = (impl: string) => {
    const t = schema.find((s) => s.implementation === impl);
    if (!t) return;
    let name = t.implementation_name, n = 2;
    while (d.specifications.some((s) => s.name === name)) name = `${t.implementation_name} ${n++}`;
    setD((x) => ({ ...x, specifications: [...x.specifications, { ...structuredClone(t), name }] }));
    setAdding("");
  };
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent title={isNew ? "Add a custom format" : `${ro ? "" : "Edit "}${cf!.name}`} className="max-w-3xl"
        description={<>A custom format matches when every <em>required</em> condition matches and at least one of the others does (if any). Negate inverts a condition.</>}>
        <div className="space-y-5 overflow-y-auto px-6 pb-2 pt-3">
          {cf?.trash_managed && (
            <p className="flex items-start gap-2 rounded-xl border border-warn/30 bg-warn/[0.06] p-3 text-sm" role="note">
              <Sparkles className="mt-0.5 size-4 shrink-0 text-warn" /> ArrHub's TRaSH sync manages this custom format. The next sync puts its conditions back to the TRaSH Guides version.
            </p>
          )}
          <div className="grid gap-4 sm:grid-cols-2">
            <label className="text-sm"><span className="font-medium">Name</span>
              <Input className="mt-1" disabled={ro} value={d.name} onChange={(e) => { setError(null); setD({ ...d, name: e.target.value }); }} /></label>
            <label className="flex items-center justify-between gap-3 self-end text-sm"><span>Include in {"{Custom Formats}"} renaming</span>
              <Switch disabled={ro} checked={d.include_when_renaming} onCheckedChange={(v) => setD({ ...d, include_when_renaming: v })} /></label>
          </div>
          <div>
            <h3 className="text-sm font-semibold">Conditions</h3>
            <ul className="mt-2 space-y-3" aria-label="Conditions">
              {d.specifications.map((s, i) => (
                <li key={i} className="rounded-xl border border-border p-3">
                  <div className="flex flex-wrap items-center gap-3">
                    <Input aria-label="Condition name" className="h-8 min-w-0 flex-1" disabled={ro} value={s.name} onChange={(e) => setSpec(i, { name: e.target.value })} />
                    <Pill tone="info">{s.implementation_name}</Pill>
                    {s.info_link && <a href={s.info_link} target="_blank" rel="noreferrer" className="text-faint hover:text-fg" aria-label="Help"><ExternalLink className="size-3.5" /></a>}
                    <label className="flex items-center gap-1.5 text-xs"><Switch disabled={ro} checked={s.negate} onCheckedChange={(v) => setSpec(i, { negate: v })} /> Negate</label>
                    <label className="flex items-center gap-1.5 text-xs"><Switch disabled={ro} checked={s.required} onCheckedChange={(v) => setSpec(i, { required: v })} /> Required</label>
                    {!ro && <Button size="icon-sm" variant="ghost" aria-label={`Remove condition ${s.name}`} onClick={() => setD((x) => ({ ...x, specifications: x.specifications.filter((_, n) => n !== i) }))}><Trash2 /></Button>}
                  </div>
                  <div className="mt-3 grid gap-x-6 gap-y-3 sm:grid-cols-2">
                    {s.fields.map((f, j) => <SchemaField key={f.name} f={f} disabled={ro} idPrefix={`cf${i}`}
                      onChange={(v) => setSpec(i, { fields: s.fields.map((x, n) => (n === j ? { ...x, value: v } : x)) })} />)}
                  </div>
                </li>
              ))}
            </ul>
            {!ro && (
              <div className="mt-3 flex flex-wrap items-center gap-2">
                <select aria-label="Condition type" className={cn(selectCls, "w-auto min-w-56")} value={adding} onChange={(e) => setAdding(e.target.value)}>
                  <option value="">Choose a condition type…</option>
                  {schema.map((s) => <option key={s.implementation} value={s.implementation}>{s.implementation_name}</option>)}
                </select>
                <Button size="sm" disabled={!adding} onClick={() => addSpec(adding)}><Plus /> Add condition</Button>
              </div>
            )}
          </div>
          {(problem || error) && <p className="flex items-start gap-2 text-sm text-err" role="alert"><AlertTriangle className="mt-0.5 size-4 shrink-0" /> {error ?? problem}</p>}
        </div>
        <div className="flex flex-wrap items-center justify-end gap-2 border-t border-border px-6 py-4">
          <Button variant="ghost" onClick={onClose}>{ro ? "Close" : "Cancel"}</Button>
          {!ro && <Button variant="primary" disabled={!!problem || (!isNew && !diff.length)} onClick={() => setConfirm(true)}><Save /> {isNew ? "Review and add" : `Review ${plural(diff.length, "change")}`}</Button>}
        </div>
        <ConfirmDialog open={confirm} onOpenChange={setConfirm} busy={save.isPending} wide confirmLabel={isNew ? "Add to app" : "Save to app"} onConfirm={() => save.mutate()}
          title={isNew ? `Add ${d.name} to ${app.name}?` : `Save ${plural(diff.length, "change")} to ${cf!.name}?`}
          description={isNew ? "New custom formats score 0 in every profile until you give them a score." : `${app.name} re-checks releases against the new rules from now on.`} diff={diff} />
      </DialogContent>
    </Dialog>
  );
}
