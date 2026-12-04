import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import {
  AlertTriangle, Ban, CheckCircle2, ExternalLink, FlaskConical, FolderOpen, Loader2, Lock, Pencil, Plus, RotateCcw, Save, Sparkles, Trash2, XCircle,
} from "lucide-react";
import { api } from "@/lib/api";
import { appErr, isReadOnly } from "@/lib/apps";
import {
  PROVIDER_LABEL, SECRET, fmtBytes, providerChanges, settingsKey, show, useConfig, useProfiles, useProviderSchema, useProviders, useRootFolders,
  type Change, type ConfigArea, type ConfigField, type Provider, type ProviderField, type ProviderKind, type QualityProfile,
} from "@/lib/arrSettings";
import type { Integration } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { fieldId, SecretInput } from "@/components/ui/secret-input";
import { Switch } from "@/components/ui/switch";
import { Skeleton } from "@/components/ui/skeleton";
import { ConfirmDialog, type DiffRow } from "@/components/ui/confirm-dialog";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { EmptyState } from "@/components/States";
import { Pill } from "@/components/widgets/primitives";
import { cn } from "@/lib/utils";

type SectionId = ConfigArea | "rootfolders" | ProviderKind | "profiles";
const SECTIONS: { id: SectionId; label: string }[] = [
  { id: "mediamanagement", label: "Media management" },
  { id: "naming", label: "Naming" },
  { id: "rootfolders", label: "Root folders" },
  { id: "profiles", label: "Quality profiles" },
  { id: "downloadclient", label: "Download clients" },
  { id: "indexer", label: "Indexers" },
  { id: "importlist", label: "Import lists" },
  { id: "notification", label: "Connections" },
];
const selectCls = "h-9 w-full rounded-xl border border-border bg-bg px-3 text-sm disabled:opacity-60";

/** Sonarr/Radarr → Settings: edit the app's own settings through its API, with a before/after confirmation. */
export function ArrSettingsTab({ app }: { app: Integration }) {
  const [params, setParams] = useSearchParams();
  const cur = (SECTIONS.find((s) => s.id === params.get("s"))?.id ?? "mediamanagement") as SectionId;
  const ro = isReadOnly(app);
  return (
    <div className="flex flex-col gap-6 lg:flex-row">
      <nav aria-label={`${app.name} settings`} className="flex shrink-0 gap-1 overflow-x-auto lg:w-48 lg:flex-col scrollbar-thin">
        {SECTIONS.map((s) => (
          <button key={s.id} type="button" aria-current={cur === s.id ? "page" : undefined}
            onClick={() => setParams((p) => { p.set("s", s.id); return p; }, { replace: true })}
            className={cn("whitespace-nowrap rounded-xl px-3 py-2 text-start text-sm transition-colors", cur === s.id ? "bg-fg/[0.08] font-medium" : "text-muted hover:bg-fg/[0.05] hover:text-fg")}>
            {s.label}
          </button>
        ))}
      </nav>
      <div className="min-w-0 flex-1 space-y-4">
        {ro && <p className="flex items-center gap-2 rounded-xl border border-info/30 bg-info/[0.06] p-3 text-sm"><Lock className="size-4 text-info" /> {app.name} is read-only in ArrHub: you can look, but not change anything.</p>}
        {cur === "mediamanagement" || cur === "naming" ? <ConfigSection key={cur} app={app} area={cur} ro={ro} />
          : cur === "rootfolders" ? <RootFolders app={app} ro={ro} />
          : cur === "profiles" ? <Profiles app={app} ro={ro} />
          : <Providers key={cur} app={app} kind={cur} ro={ro} />}
      </div>
    </div>
  );
}

function Loading() {
  return <div className="space-y-3"><Skeleton className="h-10 w-1/2 rounded-xl" /><Skeleton className="h-64 w-full rounded-2xl" /></div>;
}

function LoadError({ error, retry }: { error: unknown; retry: () => void }) {
  return <EmptyState icon={XCircle} title="Couldn't load these settings" action={<Button onClick={retry}>Retry</Button>}>{appErr(error)}</EmptyState>;
}

// ---- Media management / naming --------------------------------------------------------------------
const CONFIG_INTRO: Record<ConfigArea, string> = {
  mediamanagement: "How files are imported, upgraded, deleted and given permissions.",
  naming: "File and folder names. Tokens like {Series Title} are filled in by the app.",
};

function ConfigSection({ app, area, ro }: { app: Integration; area: ConfigArea; ro: boolean }) {
  const q = useConfig(app.id, area);
  const qc = useQueryClient();
  const [draft, setDraft] = useState<Record<string, unknown>>({});
  const [confirm, setConfirm] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { setDraft({}); }, [q.data]);
  const fields = q.data?.fields ?? [];
  const byKey = useMemo(() => new Map(fields.map((f) => [f.key, f])), [fields]);
  const changes = Object.entries(draft).filter(([k, v]) => JSON.stringify(v) !== JSON.stringify(byKey.get(k)?.value));
  const save = useMutation({
    mutationFn: () => api<{ changed: Change[] }>(`/api/apps/${app.id}/settings/config/${area}`, { method: "PUT", json: { changes: Object.fromEntries(changes) } }),
    onSuccess: (r) => {
      setConfirm(false); setError(null);
      toast.success(r.changed.length ? `Saved ${r.changed.length} change${r.changed.length === 1 ? "" : "s"} in ${app.name}` : "Nothing changed");
      qc.invalidateQueries({ queryKey: settingsKey(app.id, "config", area) });
    },
    onError: (e) => { setConfirm(false); setError(appErr(e)); toast.error("Couldn't save", { description: appErr(e) }); },
  });
  if (q.isLoading) return <Loading />;
  if (q.isError || !q.data) return <LoadError error={q.error} retry={() => q.refetch()} />;
  const value = (f: ConfigField) => (f.key in draft ? draft[f.key] : f.value);
  const set = (k: string, v: unknown) => { setError(null); setDraft((d) => ({ ...d, [k]: v })); };
  const bools = fields.filter((f) => f.type === "bool");
  const others = fields.filter((f) => f.type !== "bool");
  return (
    <Card className="p-5">
      <h2 className="font-semibold">{SECTIONS.find((s) => s.id === area)?.label}</h2>
      <p className="mt-1 text-sm text-muted">{CONFIG_INTRO[area]}</p>
      <div className="mt-5 grid gap-x-6 gap-y-4 md:grid-cols-2">
        {others.map((f) => (
          <label key={f.key} className={cn("text-sm", f.type === "format" && "md:col-span-2")}>
            <span className="font-medium">{f.label}</span>
            {f.type === "select" ? (
              <select className={cn(selectCls, "mt-1")} disabled={ro} value={String(value(f))}
                onChange={(e) => { const o = f.options!.find((x) => String(x.value) === e.target.value); set(f.key, o ? o.value : e.target.value); }}>
                {f.options!.map((o) => <option key={String(o.value)} value={String(o.value)}>{o.label}</option>)}
              </select>
            ) : (
              <Input className={cn("mt-1", f.type === "format" && "font-mono text-xs")} dir={f.type === "format" ? "ltr" : undefined} disabled={ro}
                type={f.type === "int" || f.type === "float" ? "number" : "text"} step={f.type === "float" ? "any" : undefined}
                value={value(f) === null || value(f) === undefined ? "" : String(value(f))}
                onChange={(e) => set(f.key, f.type === "int" ? (e.target.value === "" ? 0 : Math.trunc(Number(e.target.value)))
                  : f.type === "float" ? Number(e.target.value) : e.target.value)} />
            )}
          </label>
        ))}
      </div>
      {bools.length > 0 && (
        <ul className="mt-5 divide-y divide-border rounded-xl border border-border">
          {bools.map((f) => (
            <li key={f.key} className="flex items-center justify-between gap-4 px-3 py-2.5 text-sm">
              <label htmlFor={`cfg-${f.key}`}>{f.label}</label>
              <Switch id={`cfg-${f.key}`} disabled={ro} checked={!!value(f)} onCheckedChange={(v) => set(f.key, v)} />
            </li>
          ))}
        </ul>
      )}
      {error && <p className="mt-4 flex items-start gap-2 text-sm text-err" role="alert"><XCircle className="mt-0.5 size-4 shrink-0" /> {error}</p>}
      {!ro && (
        <div className="mt-5 flex flex-wrap items-center gap-2">
          <Button variant="primary" disabled={!changes.length} onClick={() => setConfirm(true)}><Save /> Review {changes.length || ""} change{changes.length === 1 ? "" : "s"}</Button>
          {changes.length > 0 && <Button variant="ghost" onClick={() => { setDraft({}); setError(null); }}><RotateCcw /> Discard</Button>}
        </div>
      )}
      <ConfirmDialog open={confirm} onOpenChange={setConfirm} busy={save.isPending} title={`Change ${changes.length} setting${changes.length === 1 ? "" : "s"} in ${app.name}?`}
        confirmLabel="Save to app" onConfirm={() => save.mutate()} wide
        description={`ArrHub writes these to ${app.name} right away. Nothing else in ${SECTIONS.find((s) => s.id === area)?.label} changes.`}
        diff={changes.map(([k, v]) => { const f = byKey.get(k)!; return { field: f.label, from: show(f.value, f.options), to: show(v, f.options) }; })} />
    </Card>
  );
}

// ---- Root folders --------------------------------------------------------------------------------------
function RootFolders({ app, ro }: { app: Integration; ro: boolean }) {
  const q = useRootFolders(app.id);
  const qc = useQueryClient();
  const [path, setPath] = useState("");
  const [del, setDel] = useState<{ id: number; path: string } | null>(null);
  const [adding, setAdding] = useState(false);
  const done = () => qc.invalidateQueries({ queryKey: settingsKey(app.id, "roots") });
  const add = useMutation({
    mutationFn: () => api<{ path: string }>(`/api/apps/${app.id}/settings/rootfolders`, { method: "POST", json: { path } }),
    onSuccess: (r) => { toast.success(`Root folder added: ${r.path}`); setPath(""); setAdding(false); done(); },
    onError: (e) => { setAdding(false); toast.error("Couldn't add the root folder", { description: appErr(e) }); },
  });
  const remove = useMutation({
    mutationFn: (id: number) => api(`/api/apps/${app.id}/settings/rootfolders/${id}`, { method: "DELETE" }),
    onSuccess: () => { toast.success("Root folder removed"); setDel(null); done(); },
    onError: (e) => toast.error("Couldn't remove the root folder", { description: appErr(e) }),
  });
  if (q.isLoading) return <Loading />;
  if (q.isError || !q.data) return <LoadError error={q.error} retry={() => q.refetch()} />;
  return (
    <Card className="p-5">
      <h2 className="font-semibold">Root folders</h2>
      <p className="mt-1 text-sm text-muted">Where {app.name} keeps your library. Paths are as {app.name} sees them inside its LXC.</p>
      <ul className="mt-4 divide-y divide-border rounded-xl border border-border" aria-label="Root folders">
        {q.data.length === 0 && <li className="px-3 py-4 text-sm text-muted">No root folders yet.</li>}
        {q.data.map((r) => (
          <li key={r.id} className="flex flex-wrap items-center gap-3 px-3 py-2.5 text-sm">
            <FolderOpen className="size-4 text-faint" />
            <span className="min-w-0 flex-1 break-all font-mono text-xs" dir="ltr">{r.path}</span>
            {r.accessible ? <Pill tone="ok"><CheckCircle2 className="size-3" />Accessible</Pill> : <Pill tone="err"><XCircle className="size-3" />Not accessible</Pill>}
            <span className="text-xs text-muted">{fmtBytes(r.free)} free{r.unmapped ? ` · ${r.unmapped} unmapped folder${r.unmapped === 1 ? "" : "s"}` : ""}</span>
            {!ro && <Button size="icon-sm" variant="ghost" aria-label={`Remove ${r.path}`} onClick={() => setDel(r)}><Trash2 /></Button>}
          </li>
        ))}
      </ul>
      {!ro && (
        <form className="mt-4 flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); if (path.trim()) setAdding(true); }}>
          <Input value={path} onChange={(e) => setPath(e.target.value)} placeholder="/data/media/movies" aria-label="New root folder path" dir="ltr" className="min-w-0 flex-1 font-mono text-xs" />
          <Button type="submit" disabled={!path.trim()}><Plus /> Add root folder</Button>
        </form>
      )}
      <ConfirmDialog open={adding} onOpenChange={setAdding} busy={add.isPending} title={`Add a root folder to ${app.name}?`} confirmLabel="Add"
        onConfirm={() => add.mutate()} diff={[{ field: "Root folders", from: `${q.data.length}`, to: `${q.data.length + 1} (+ ${path.trim()})` }]}
        description={`${app.name} checks that the folder exists and that it can write to it.`} />
      <ConfirmDialog open={!!del} onOpenChange={(o) => !o && setDel(null)} busy={remove.isPending} destructive confirmText={del?.path}
        title="Remove this root folder?" confirmLabel="Remove" onConfirm={() => del && remove.mutate(del.id)}
        description={`${app.name} stops using ${del?.path}. No files are deleted, but series/movies in it can't be added there any more.`} />
    </Card>
  );
}

// ---- Providers: download clients, indexers, import lists, connections ---------------------------------------
function Providers({ app, kind, ro }: { app: Integration; kind: ProviderKind; ro: boolean }) {
  const q = useProviders(app.id, kind);
  const qc = useQueryClient();
  const [edit, setEdit] = useState<Provider | null>(null);
  const [adding, setAdding] = useState(false);
  const [del, setDel] = useState<Provider | null>(null);
  const L = PROVIDER_LABEL[kind];
  const remove = useMutation({
    mutationFn: (p: Provider) => api(`/api/apps/${app.id}/settings/providers/${kind}/${p.id}`, { method: "DELETE" }),
    onSuccess: (_, p) => { toast.success(`Removed ${p.name}`); setDel(null); qc.invalidateQueries({ queryKey: settingsKey(app.id, "providers", kind) }); },
    onError: (e) => toast.error(`Couldn't remove the ${L.one}`, { description: appErr(e) }),
  });
  const test = useMutation({
    mutationFn: (p: Provider) => api<{ ok: boolean; message: string }>(`/api/apps/${app.id}/settings/providers/${kind}/${p.id}/test`, { method: "POST", json: {} }),
    onSuccess: (r, p) => (r.ok ? toast.success(`${p.name}: test passed`) : toast.error(`${p.name}: test failed`, { description: r.message })),
    onError: (e) => toast.error("Test couldn't run", { description: appErr(e) }),
  });
  if (q.isLoading) return <Loading />;
  if (q.isError || !q.data) return <LoadError error={q.error} retry={() => q.refetch()} />;
  const tags = new Map(q.data.tags.map((t) => [t.id, t.label]));
  const enabledOf = (p: Provider) => {
    const flags = p.props.filter((x) => x.type === "bool" && /^enable/.test(x.key));
    return flags.length ? flags.some((x) => x.value) : true;
  };
  return (
    <Card className="p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="font-semibold">{L.many}</h2>
          <p className="mt-1 text-sm text-muted">Edit {app.name}'s {L.many.toLowerCase()} here. Passwords and API keys stay in {app.name}; ArrHub never shows them.</p>
        </div>
        {!ro && <Button onClick={() => setAdding(true)}><Plus /> Add {L.one}</Button>}
      </div>
      <ul className="mt-4 divide-y divide-border rounded-xl border border-border" aria-label={L.many}>
        {q.data.items.length === 0 && <li className="px-3 py-4 text-sm text-muted">No {L.many.toLowerCase()} yet.</li>}
        {q.data.items.map((p) => (
          <li key={p.id} className="flex flex-wrap items-center gap-3 px-3 py-2.5 text-sm">
            <span className="min-w-0 flex-1"><span className="font-medium">{p.name}</span>
              <span className="block text-xs text-muted">{p.implementation_name}{p.protocol ? ` · ${p.protocol}` : ""}{p.tags.length ? ` · tags: ${p.tags.map((t) => tags.get(t) ?? t).join(", ")}` : ""}</span></span>
            {enabledOf(p) ? <Pill tone="ok"><CheckCircle2 className="size-3" />Enabled</Pill> : <Pill><Ban className="size-3" />Disabled</Pill>}
            <Button size="sm" variant="ghost" onClick={() => test.mutate(p)} disabled={test.isPending && test.variables?.id === p.id}>
              {test.isPending && test.variables?.id === p.id ? <Loader2 className="animate-spin" /> : <FlaskConical />} Test</Button>
            <Button size="sm" variant="secondary" onClick={() => setEdit(p)}>{ro ? "View" : <><Pencil /> Edit</>}</Button>
            {!ro && <Button size="icon-sm" variant="ghost" aria-label={`Remove ${p.name}`} onClick={() => setDel(p)}><Trash2 /></Button>}
          </li>
        ))}
      </ul>
      {adding && <AddProvider app={app} kind={kind} onPick={(t) => { setAdding(false); setEdit(t); }} onClose={() => setAdding(false)} />}
      {edit && <ProviderEditor app={app} kind={kind} orig={edit} tags={q.data.tags} ro={ro} onClose={() => setEdit(null)} />}
      <ConfirmDialog open={!!del} onOpenChange={(o) => !o && setDel(null)} busy={remove.isPending} destructive confirmText={del?.name ?? ""}
        title={`Remove ${del?.name}?`} confirmLabel="Remove" onConfirm={() => del && remove.mutate(del)}
        description={`${app.name} deletes this ${L.one} and its settings. Your media and downloads are not touched.`} />
    </Card>
  );
}

function AddProvider({ app, kind, onPick, onClose }: { app: Integration; kind: ProviderKind; onPick: (p: Provider) => void; onClose: () => void }) {
  const q = useProviderSchema(app.id, kind, true);
  const [filter, setFilter] = useState("");
  const L = PROVIDER_LABEL[kind];
  const list = (q.data ?? []).filter((p) => p.implementation_name.toLowerCase().includes(filter.toLowerCase()));
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent title={`Add a ${L.one}`} description={`Choose the type. You'll fill in its settings next.`} className="max-w-xl">
        <div className="space-y-3 overflow-y-auto px-6 pb-6 pt-3">
          <Input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Filter types" aria-label="Filter types" autoFocus />
          {q.isLoading ? <Skeleton className="h-40 rounded-xl" /> : q.isError ? <p className="text-sm text-err">{appErr(q.error)}</p> : (
            <ul className="grid gap-2 sm:grid-cols-2" aria-label={`${L.one} types`}>
              {list.map((p) => (
                <li key={p.implementation}><button type="button" onClick={() => onPick({ ...p, name: "" })}
                  className="w-full rounded-xl border border-border px-3 py-2 text-start text-sm hover:border-border-strong hover:bg-fg/[0.04]">{p.implementation_name}</button></li>
              ))}
            </ul>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}

function FieldInput({ f, disabled, onChange }: { f: ProviderField; disabled: boolean; onChange: (v: unknown) => void }) {
  const t = f.type.toLowerCase();
  const id = fieldId("pf", f.name);
  if (t === "checkbox") return <Switch id={id} checked={!!f.value} disabled={disabled} onCheckedChange={onChange} />;
  if (f.selectOptions?.length && t !== "tag") {
    const multi = Array.isArray(f.value);
    if (multi) {
      const vals = f.value as (string | number)[];
      return (
        <div className="mt-1 flex flex-wrap gap-2">
          {f.selectOptions.map((o) => (
            <label key={String(o.value)} className="flex items-center gap-1.5 rounded-lg border border-border px-2 py-1 text-xs">
              <input type="checkbox" className="size-3.5 accent-emerald-600" disabled={disabled} checked={vals.includes(o.value)}
                onChange={(e) => onChange(e.target.checked ? [...vals, o.value] : vals.filter((v) => v !== o.value))} />{o.name}
            </label>
          ))}
        </div>
      );
    }
    return (
      <select id={id} className={cn(selectCls, "mt-1")} disabled={disabled} value={String(f.value ?? "")}
        onChange={(e) => { const o = f.selectOptions!.find((x) => String(x.value) === e.target.value); onChange(o ? o.value : e.target.value); }}>
        {f.selectOptions.map((o) => <option key={String(o.value)} value={String(o.value)}>{o.name}</option>)}
      </select>
    );
  }
  if (f.secret) {
    const unchanged = f.value === SECRET;
    return <SecretInput id={id} className="mt-1" disabled={disabled} value={unchanged ? "" : String(f.value ?? "")}
      placeholder={unchanged ? "Saved in the app (unchanged)" : ""} onChange={(e) => onChange(e.target.value === "" && unchanged ? SECRET : e.target.value)} />;
  }
  if (Array.isArray(f.value) || t === "tag" || t === "textarea") {
    const v = Array.isArray(f.value) ? (f.value as unknown[]).join(", ") : String(f.value ?? "");
    return <Input id={id} className="mt-1" disabled={disabled} value={v} placeholder="Comma-separated"
      onChange={(e) => onChange(Array.isArray(f.value) || t === "tag" ? e.target.value.split(",").map((s) => s.trim()).filter(Boolean) : e.target.value)} />;
  }
  if (t === "number") {
    return <Input id={id} type="number" step={f.isFloat ? "any" : 1} className="mt-1" disabled={disabled} value={f.value === null || f.value === undefined ? "" : String(f.value)}
      onChange={(e) => onChange(e.target.value === "" ? null : f.isFloat ? Number(e.target.value) : Math.trunc(Number(e.target.value)))} />;
  }
  return <Input id={id} className={cn("mt-1", (t === "path" || t === "url") && "font-mono text-xs")} dir={t === "path" || t === "url" ? "ltr" : undefined}
    disabled={disabled} value={String(f.value ?? "")} onChange={(e) => onChange(e.target.value)} />;
}

function ProviderEditor({ app, kind, orig, tags, ro, onClose }: {
  app: Integration; kind: ProviderKind; orig: Provider; tags: { id: number; label: string }[]; ro: boolean; onClose: () => void;
}) {
  const qc = useQueryClient();
  const [draft, setDraft] = useState<Provider>(() => structuredClone(orig));
  const [advanced, setAdvanced] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; message: string } | null>(null);
  const isNew = orig.id === null;
  const L = PROVIDER_LABEL[kind];
  const tagNames = new Map(tags.map((t) => [t.id, t.label]));
  const { body, diff } = providerChanges(orig, draft, tagNames);
  const payload = isNew ? { ...body, implementation: draft.implementation, name: draft.name ?? "" } : body;
  const base = `/api/apps/${app.id}/settings/providers/${kind}`;
  const save = useMutation({
    mutationFn: () => api<{ changed: Change[] }>(isNew ? base : `${base}/${orig.id}`, { method: isNew ? "POST" : "PUT", json: payload }),
    onSuccess: () => {
      toast.success(isNew ? `Added ${draft.name}` : `Saved ${draft.name}`);
      qc.invalidateQueries({ queryKey: settingsKey(app.id, "providers", kind) });
      onClose();
    },
    onError: (e) => { setConfirm(false); setResult({ ok: false, message: appErr(e) }); },
  });
  const test = useMutation({
    mutationFn: () => api<{ ok: boolean; message: string }>(isNew ? `${base}/test` : `${base}/${orig.id}/test`, { method: "POST", json: payload }),
    onSuccess: setResult,
    onError: (e) => setResult({ ok: false, message: appErr(e) }),
  });
  const setProp = (i: number, v: unknown) => { setResult(null); setDraft((d) => ({ ...d, props: d.props.map((p, n) => (n === i ? { ...p, value: v } : p)) })); };
  const setField = (i: number, v: unknown) => { setResult(null); setDraft((d) => ({ ...d, fields: d.fields.map((f, n) => (n === i ? { ...f, value: v } : f)) })); };
  const hasAdvanced = draft.fields.some((f) => f.advanced);
  const nameMissing = !(draft.name ?? "").trim();
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent title={isNew ? `Add ${draft.implementation_name}` : `${ro ? "" : "Edit "}${orig.name}`} className="max-w-2xl"
        description={<>{draft.implementation_name} {L.one} in {app.name}.{draft.info_link && <> <a href={draft.info_link} target="_blank" rel="noreferrer" className="inline-flex items-center gap-0.5 text-info hover:underline">Help <ExternalLink className="size-3" /></a></>}</>}>
        <div className="space-y-5 overflow-y-auto px-6 pb-2 pt-3">
          <label className="block text-sm"><span className="font-medium">Name</span>
            <Input className="mt-1" value={draft.name ?? ""} disabled={ro} onChange={(e) => setDraft((d) => ({ ...d, name: e.target.value }))} /></label>
          {draft.props.length > 0 && (
            <div className="grid gap-x-6 gap-y-3 sm:grid-cols-2">
              {draft.props.map((p, i) => p.key === "name" ? null : p.type === "bool" ? (
                <label key={p.key} className="flex items-center justify-between gap-3 text-sm"><span>{p.label}</span>
                  <Switch checked={!!p.value} disabled={ro} onCheckedChange={(v) => setProp(i, v)} /></label>
              ) : (
                <label key={p.key} className="text-sm"><span className="font-medium">{p.label}</span>
                  <Input className="mt-1" disabled={ro} type={p.type === "text" ? "text" : "number"} value={p.value === null || p.value === undefined ? "" : String(p.value)}
                    onChange={(e) => setProp(i, p.type === "text" ? e.target.value : p.type === "int" ? Math.trunc(Number(e.target.value)) : Number(e.target.value))} /></label>
              ))}
            </div>
          )}
          <div className="grid gap-x-6 gap-y-4 sm:grid-cols-2">
            {draft.fields.map((f, i) => (!f.advanced || advanced) && (
              <div key={f.name} className={cn("text-sm", (f.type === "textArea" || f.helpText) && "sm:col-span-2")}>
                <label htmlFor={fieldId("pf", f.name)} className="flex items-center justify-between gap-3 font-medium">{f.label ?? f.name}{f.unit && <span className="text-xs font-normal text-faint">{f.unit}</span>}
                  {f.type.toLowerCase() === "checkbox" && <FieldInput f={f} disabled={ro} onChange={(v) => setField(i, v)} />}</label>
                {f.type.toLowerCase() !== "checkbox" && <FieldInput f={f} disabled={ro} onChange={(v) => setField(i, v)} />}
                {f.helpText && <p className="mt-1 text-xs text-muted">{f.helpText}</p>}
              </div>
            ))}
          </div>
          {hasAdvanced && <button type="button" className="text-xs text-info hover:underline" onClick={() => setAdvanced(!advanced)}>{advanced ? "Hide" : "Show"} advanced settings</button>}
          {tags.length > 0 && (
            <fieldset className="text-sm"><legend className="font-medium">Tags</legend>
              <div className="mt-1 flex flex-wrap gap-2">
                {tags.map((t) => (
                  <label key={t.id} className="flex items-center gap-1.5 rounded-lg border border-border px-2 py-1 text-xs">
                    <input type="checkbox" className="size-3.5 accent-emerald-600" disabled={ro} checked={draft.tags.includes(t.id)}
                      onChange={(e) => setDraft((d) => ({ ...d, tags: e.target.checked ? [...d.tags, t.id] : d.tags.filter((x) => x !== t.id) }))} />{t.label}
                  </label>
                ))}
              </div>
            </fieldset>
          )}
          {result && (
            <p role="status" className={cn("flex items-start gap-2 rounded-xl border p-3 text-sm", result.ok ? "border-ok/30 bg-ok/[0.06]" : "border-err/30 bg-err/[0.06]")}>
              {result.ok ? <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-ok" /> : <XCircle className="mt-0.5 size-4 shrink-0 text-err" />}{result.message}</p>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2 border-t border-border px-6 py-4">
          <Button variant="secondary" onClick={() => test.mutate()} disabled={test.isPending}>{test.isPending ? <Loader2 className="animate-spin" /> : <FlaskConical />} Test</Button>
          <span className="ms-auto" />
          <Button variant="ghost" onClick={onClose}>{ro ? "Close" : "Cancel"}</Button>
          {!ro && <Button variant="primary" disabled={(!isNew && !diff.length) || nameMissing} onClick={() => setConfirm(true)}><Save /> {isNew ? "Review and add" : `Review ${diff.length} change${diff.length === 1 ? "" : "s"}`}</Button>}
        </div>
        <ConfirmDialog open={confirm} onOpenChange={setConfirm} busy={save.isPending} wide confirmLabel={isNew ? "Add to app" : "Save to app"} onConfirm={() => save.mutate()}
          title={isNew ? `Add ${draft.name} to ${app.name}?` : `Save ${diff.length} change${diff.length === 1 ? "" : "s"} to ${orig.name}?`}
          description={isNew ? `A new ${draft.implementation_name} ${L.one} with these settings (others keep their defaults).` : `${app.name} applies these right away.`}
          diff={diff} />
      </DialogContent>
    </Dialog>
  );
}

// ---- Quality profiles + custom format scores --------------------------------------------------------------
function Profiles({ app, ro }: { app: Integration; ro: boolean }) {
  const q = useProfiles(app.id);
  const [sel, setSel] = useState<number | null>(null);
  if (q.isLoading) return <Loading />;
  if (q.isError || !q.data) return <LoadError error={q.error} retry={() => q.refetch()} />;
  const p = q.data.profiles.find((x) => x.id === sel) ?? q.data.profiles[0];
  if (!p) return <EmptyState icon={FolderOpen} title="No quality profiles">{app.name} has no quality profiles.</EmptyState>;
  return (
    <div className="space-y-4">
      <Card className="flex flex-wrap items-center gap-3 p-4">
        <label htmlFor="qp" className="text-sm font-medium">Quality profile</label>
        <select id="qp" className={cn(selectCls, "w-auto min-w-48")} value={p.id} onChange={(e) => setSel(Number(e.target.value))}>
          {q.data.profiles.map((x) => <option key={x.id} value={x.id}>{x.name}{x.trash_managed ? " (TRaSH)" : ""}</option>)}
        </select>
      </Card>
      <ProfileEditor key={`${p.id}-${q.dataUpdatedAt}`} app={app} p={p} cfs={q.data.custom_formats} ro={ro} />
    </div>
  );
}

function ProfileEditor({ app, p, cfs, ro }: { app: Integration; p: QualityProfile; cfs: { id: number; name: string }[]; ro: boolean }) {
  const qc = useQueryClient();
  const [d, setD] = useState(() => structuredClone(p));
  const [confirm, setConfirm] = useState(false);
  const [filter, setFilter] = useState("");
  const [onlyScored, setOnlyScored] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const cfName = new Map(cfs.map((c) => [String(c.id), c.name]));
  const itemName = new Map(p.items.map((i) => [i.id, i.name]));
  const diff: DiffRow[] = [];
  const body: Record<string, unknown> = {};
  const simple: [keyof QualityProfile, string, string][] = [
    ["name", "name", "Name"], ["upgrade_allowed", "upgrade_allowed", "Upgrades allowed"], ["min_format_score", "min_format_score", "Minimum custom format score"],
    ["cutoff_format_score", "cutoff_format_score", "Upgrade until custom format score"], ["min_upgrade_format_score", "min_upgrade_format_score", "Minimum score increment"]];
  for (const [k, api_k, label] of simple) if (d[k] !== p[k]) { body[api_k] = d[k]; diff.push({ field: label, from: show(p[k]), to: show(d[k]) }); }
  if (d.cutoff !== p.cutoff) { body.cutoff = d.cutoff; diff.push({ field: "Upgrade until quality", from: itemName.get(p.cutoff) ?? "", to: itemName.get(d.cutoff) ?? "" }); }
  const allowed: Record<string, boolean> = {};
  d.items.forEach((it, i) => { if (it.allowed !== p.items[i].allowed) { allowed[it.key] = it.allowed; diff.push({ field: `Quality ${it.name}`, from: p.items[i].allowed ? "Allowed" : "Not allowed", to: it.allowed ? "Allowed" : "Not allowed" }); } });
  if (Object.keys(allowed).length) body.allowed = allowed;
  const scores: Record<string, number> = {};
  for (const [id, sc] of Object.entries(d.scores)) if (sc !== p.scores[id]) { scores[id] = sc; diff.push({ field: `Score: ${cfName.get(id) ?? id}`, from: String(p.scores[id] ?? 0), to: String(sc) }); }
  if (Object.keys(scores).length) body.scores = scores;
  const allowedItems = d.items.filter((i) => i.allowed);
  const problem = !allowedItems.length ? "Allow at least one quality." : !allowedItems.some((i) => i.id === d.cutoff) ? "The 'upgrade until' quality must be one of the allowed ones." : !d.name.trim() ? "Name is required." : null;
  const save = useMutation({
    mutationFn: () => api<{ changed: Change[] }>(`/api/apps/${app.id}/settings/profiles/${p.id}`, { method: "PUT", json: body }),
    onSuccess: (r) => { setConfirm(false); toast.success(`Saved ${r.changed.length} change${r.changed.length === 1 ? "" : "s"} to ${d.name}`); qc.invalidateQueries({ queryKey: settingsKey(app.id, "profiles") }); },
    onError: (e) => { setConfirm(false); setError(appErr(e)); toast.error("Couldn't save the profile", { description: appErr(e) }); },
  });
  const rows = Object.keys(d.scores).map((id) => ({ id, name: cfName.get(id) ?? `#${id}`, score: d.scores[id] }))
    .filter((r) => r.name.toLowerCase().includes(filter.toLowerCase()) && (!onlyScored || r.score !== 0 || p.scores[r.id] !== 0))
    .sort((a, b) => a.name.localeCompare(b.name));
  const num = (v: string) => (v === "" || v === "-" ? 0 : Math.trunc(Number(v)));
  return (
    <Card className="space-y-5 p-5">
      {p.trash_managed && (
        <p className="flex items-start gap-2 rounded-xl border border-warn/30 bg-warn/[0.06] p-3 text-sm" role="note">
          <Sparkles className="mt-0.5 size-4 shrink-0 text-warn" />
          <span>ArrHub's TRaSH sync manages this profile. The next sync puts its qualities and scores back to your TRaSH choices.
            To keep a change, make it in <Link to={`/tools/trash/profiles/${app.id}`} className="text-info hover:underline">TRaSH Profiles</Link> (score overrides) instead.</span>
        </p>
      )}
      <div className="grid gap-4 sm:grid-cols-2">
        <label className="text-sm"><span className="font-medium">Name</span><Input className="mt-1" disabled={ro} value={d.name} onChange={(e) => setD({ ...d, name: e.target.value })} /></label>
        <label className="text-sm"><span className="font-medium">Upgrade until quality</span>
          <select className={cn(selectCls, "mt-1")} disabled={ro} value={d.cutoff} onChange={(e) => setD({ ...d, cutoff: Number(e.target.value) })}>
            {d.items.filter((i) => i.allowed).map((i) => <option key={i.key} value={i.id}>{i.name}</option>)}
          </select></label>
        <label className="flex items-center justify-between gap-3 text-sm sm:col-span-2"><span>Upgrades allowed<span className="block text-xs text-muted">Keep looking for better releases until the "upgrade until" quality and score are reached.</span></span>
          <Switch disabled={ro} checked={d.upgrade_allowed} onCheckedChange={(v) => setD({ ...d, upgrade_allowed: v })} /></label>
        {([["min_format_score", "Minimum custom format score"], ["cutoff_format_score", "Upgrade until custom format score"], ["min_upgrade_format_score", "Minimum score increment"]] as const)
          .filter(([k]) => p[k] !== null).map(([k, label]) => (
            <label key={k} className="text-sm"><span className="font-medium">{label}</span>
              <Input className="mt-1" type="number" disabled={ro} value={String(d[k] ?? 0)} onChange={(e) => setD({ ...d, [k]: num(e.target.value) })} /></label>
          ))}
      </div>
      <div>
        <h3 className="text-sm font-semibold">Qualities <span className="font-normal text-faint">(best first)</span></h3>
        <ul className="mt-2 grid gap-1.5 sm:grid-cols-2" aria-label="Qualities">
          {d.items.map((it, i) => (
            <li key={it.key}>
              <label className="flex items-start gap-2 rounded-lg border border-border/70 px-2.5 py-1.5 text-sm">
                <input type="checkbox" className="mt-0.5 size-4 accent-emerald-600" disabled={ro} checked={it.allowed}
                  onChange={(e) => setD({ ...d, items: d.items.map((x, n) => (n === i ? { ...x, allowed: e.target.checked } : x)) })} />
                <span>{it.name}{it.qualities.length > 0 && <span className="block text-xs text-muted">{it.qualities.join(" · ")}</span>}</span>
                {it.id === d.cutoff && <span className="ms-auto text-xs text-faint">(cutoff)</span>}
              </label>
            </li>
          ))}
        </ul>
      </div>
      <div>
        <div className="flex flex-wrap items-center gap-3">
          <h3 className="text-sm font-semibold">Custom format scores</h3>
          <Input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Filter" aria-label="Filter custom formats" className="h-8 w-44" />
          <label className="flex items-center gap-2 text-xs text-muted"><Switch checked={onlyScored} onCheckedChange={setOnlyScored} /> Only scored</label>
        </div>
        <div className="mt-2 max-h-96 overflow-y-auto rounded-xl border border-border scrollbar-thin">
          <table className="w-full text-sm" aria-label={`${p.name} custom format scores`}>
            <thead className="sticky top-0 bg-bg-subtle text-xs text-faint"><tr><th className="px-3 py-1.5 text-start font-medium">Custom format</th><th className="w-32 px-3 py-1.5 text-end font-medium">Score</th></tr></thead>
            <tbody className="divide-y divide-border/60">
              {rows.length === 0 && <tr><td colSpan={2} className="px-3 py-3 text-muted">No custom formats match.</td></tr>}
              {rows.map((r) => (
                <tr key={r.id} className={cn(r.score !== p.scores[r.id] && "bg-info/[0.05]")}>
                  <td className="px-3 py-1">{r.name}</td>
                  <td className="px-3 py-1 text-end"><Input type="number" inputMode="numeric" aria-label={`Score for ${r.name}`} disabled={ro} className="ms-auto h-7 w-24 text-end text-xs"
                    value={String(r.score)} onChange={(e) => setD({ ...d, scores: { ...d.scores, [r.id]: num(e.target.value) } })} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      {(problem || error) && <p className="flex items-start gap-2 text-sm text-err" role="alert"><AlertTriangle className="mt-0.5 size-4 shrink-0" /> {problem ?? error}</p>}
      {!ro && (
        <div className="flex flex-wrap gap-2">
          <Button variant="primary" disabled={!diff.length || !!problem} onClick={() => setConfirm(true)}><Save /> Review {diff.length || ""} change{diff.length === 1 ? "" : "s"}</Button>
          {diff.length > 0 && <Button variant="ghost" onClick={() => { setD(structuredClone(p)); setError(null); }}><RotateCcw /> Discard</Button>}
        </div>
      )}
      <ConfirmDialog open={confirm} onOpenChange={setConfirm} busy={save.isPending} wide confirmLabel="Save to app" onConfirm={() => save.mutate()}
        title={`Save ${diff.length} change${diff.length === 1 ? "" : "s"} to ${p.name}?`} diff={diff}
        description={<>{app.name} uses the new profile for future searches and upgrades.{p.trash_managed && <span className="mt-2 block text-warn">The next TRaSH sync will undo changes to TRaSH-managed qualities and scores.</span>}</>} />
    </Card>
  );
}
