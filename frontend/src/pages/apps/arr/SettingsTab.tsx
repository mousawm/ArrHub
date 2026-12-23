import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import {
  AlertTriangle, Ban, CheckCircle2, Copy, ExternalLink, FlaskConical, FolderOpen, Loader2, Lock, Pencil, Plus, Power, RotateCcw, Save, Sparkles, Trash2, XCircle,
} from "lucide-react";
import { api } from "@/lib/api";
import { appErr, isReadOnly } from "@/lib/apps";
import {
  PROVIDER_LABEL, fmtBytes, providerChanges, providerTemplate, settingsKey, show, showValue, useConfig, useProfiles, useProviderSchema, useProviders,
  useRootFolders, useSettingsSections, type AppSection, type Change, type ConfigArea, type ConfigField, type Provider, type ProviderKind, type ProviderType,
  type QualityProfile, type ResourceKind, type ServarrArea,
} from "@/lib/arrSettings";
import type { Integration } from "@/lib/types";
import { Reasons } from "@/components/Reasons";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { Skeleton } from "@/components/ui/skeleton";
import { ConfirmDialog, type DiffRow } from "@/components/ui/confirm-dialog";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { EmptyState } from "@/components/States";
import { Pill } from "@/components/widgets/primitives";
import { cn } from "@/lib/utils";
import { LoadError, Loading, OptionSelect, SchemaField, TagPicker, ValueInput, selectCls } from "./settings/shared";
import { CustomFormats, QualityDefinitions, ResourceSection } from "./settings/Lists";

type Block =
  | { t: "config"; area: ConfigArea; title?: string; intro?: string; restart?: boolean }
  | { t: "providers"; kind: ProviderKind }
  | { t: "resource"; res: ResourceKind; title: string; intro?: string }
  | { t: "roots" } | { t: "profiles" } | { t: "qualitydefs" } | { t: "customformats" };
interface Section { id: string; label: string; group: string; blocks: Block[] }

const DELAY_INTRO = "Wait before grabbing so a better release has time to show up. Tagged profiles apply to series/movies with a matching tag; everything else uses the default.";
const REMOTE_INTRO = "Needed when the download client runs on another machine or container and sees its download folder under a different path.";
const TAGS_INTRO = "Tags link items to each other: indexers, download clients, delay profiles, lists and connections only apply to items that share a tag.";
const EXCL_INTRO = "Titles your import lists will never add, even if they show up on a list.";

const MEDIA_ARR = (type: "sonarr" | "radarr"): Section[] => [
  { id: "mediamanagement", label: "Media management", group: "Library", blocks: [{ t: "config", area: "mediamanagement" }] },
  { id: "naming", label: "Naming", group: "Library", blocks: [{ t: "config", area: "naming" }] },
  { id: "rootfolders", label: "Root folders", group: "Library", blocks: [{ t: "roots" }] },
  { id: "profiles", label: "Quality profiles", group: "Profiles", blocks: [{ t: "profiles" }] },
  { id: "delayprofile", label: "Delay profiles", group: "Profiles", blocks: [{ t: "resource", res: "delayprofile", title: "Delay profiles", intro: DELAY_INTRO }] },
  ...(type === "sonarr" ? [{ id: "releaseprofile", label: "Release profiles", group: "Profiles", blocks: [{ t: "resource", res: "releaseprofile", title: "Release profiles",
    intro: "Require or reject releases by terms in their name, optionally only for some indexers or tagged series." } as Block] }] : []),
  { id: "qualitydefinitions", label: "Quality sizes", group: "Profiles", blocks: [{ t: "qualitydefs" }] },
  { id: "customformats", label: "Custom formats", group: "Profiles", blocks: [{ t: "customformats" }] },
  { id: "indexer", label: "Indexers", group: "Sources", blocks: [{ t: "providers", kind: "indexer" }, { t: "config", area: "indexer" }] },
  { id: "downloadclient", label: "Download clients", group: "Sources", blocks: [{ t: "providers", kind: "downloadclient" }, { t: "config", area: "downloadclient" },
    { t: "resource", res: "remotepathmapping", title: "Remote path mappings", intro: REMOTE_INTRO }] },
  { id: "importlist", label: "Import lists", group: "Sources", blocks: [{ t: "providers", kind: "importlist" }, { t: "config", area: "importlist" },
    { t: "resource", res: type === "sonarr" ? "importlistexclusion" : "exclusions", title: "List exclusions", intro: EXCL_INTRO }] },
  { id: "notification", label: "Connections", group: "Other", blocks: [{ t: "providers", kind: "notification" }] },
  { id: "metadata", label: "Metadata", group: "Other", blocks: [{ t: "providers", kind: "metadata" }, ...(type === "radarr" ? [{ t: "config", area: "metadata" } as Block] : [])] },
  { id: "tag", label: "Tags", group: "Other", blocks: [{ t: "resource", res: "tag", title: "Tags", intro: TAGS_INTRO }] },
  { id: "host", label: "General", group: "System", blocks: [{ t: "config", area: "host" }] },
  { id: "ui", label: "UI", group: "System", blocks: [{ t: "config", area: "ui" }] },
];
const PROWLARR: Section[] = [
  { id: "indexer", label: "Indexers", group: "Indexers", blocks: [{ t: "providers", kind: "indexer" }] },
  { id: "indexerproxy", label: "Indexer proxies", group: "Indexers", blocks: [{ t: "providers", kind: "indexerproxy" }] },
  { id: "applications", label: "Apps", group: "Apps", blocks: [{ t: "providers", kind: "applications" },
    { t: "resource", res: "appprofile", title: "Sync profiles", intro: "Which searches (RSS, automatic, interactive) an indexer is used for in the apps, and its minimum seeders." }] },
  { id: "downloadclient", label: "Download clients", group: "Apps", blocks: [{ t: "providers", kind: "downloadclient" }] },
  { id: "notification", label: "Connections", group: "Other", blocks: [{ t: "providers", kind: "notification" }] },
  { id: "tag", label: "Tags", group: "Other", blocks: [{ t: "resource", res: "tag", title: "Tags", intro: TAGS_INTRO }] },
  { id: "host", label: "General", group: "System", blocks: [{ t: "config", area: "host" }] },
  { id: "ui", label: "UI", group: "System", blocks: [{ t: "config", area: "ui" }] },
];

const SERVARR = new Set(["sonarr", "radarr", "prowlarr"]);

export function settingsSections(type: string): Section[] {
  return type === "prowlarr" ? PROWLARR : type === "sonarr" || type === "radarr" ? MEDIA_ARR(type) : [];
}

/** Settings for any app: Sonarr/Radarr/Prowlarr use the built-in Servarr menu, every other app declares its own. */
export function ArrSettingsTab({ app }: { app: Integration }) {
  const servarr = SERVARR.has(app.type);
  const q = useSettingsSections(app.id, !servarr);
  if (servarr) return <SettingsMenu app={app} sections={settingsSections(app.type)} />;
  if (q.isLoading) return <Loading />;
  if (q.isError || !q.data?.sections) return <LoadError error={q.error} retry={() => q.refetch()} />;
  return <SettingsMenu app={app} sections={q.data.sections as AppSection[] as Section[]} />;
}

function SettingsMenu({ app, sections }: { app: Integration; sections: Section[] }) {
  const [params, setParams] = useSearchParams();
  const cur = sections.find((s) => s.id === params.get("s")) ?? sections[0];
  if (!cur) return <EmptyState icon={Lock} title="Nothing to set here">{app.name} has no settings ArrHub can edit.</EmptyState>;
  const ro = isReadOnly(app);
  const groups = [...new Set(sections.map((s) => s.group))];
  return (
    <div className="flex flex-col gap-6 lg:flex-row">
      <nav aria-label={`${app.name} settings`} className="flex shrink-0 gap-1 overflow-x-auto lg:w-52 lg:flex-col scrollbar-thin">
        {groups.map((g) => (
          <div key={g} className="flex gap-1 lg:mb-3 lg:flex-col">
            <p className="hidden px-3 pb-1 text-[11px] font-medium uppercase tracking-wider text-faint lg:block">{g}</p>
            {sections.filter((s) => s.group === g).map((s) => (
              <button key={s.id} type="button" aria-current={cur.id === s.id ? "page" : undefined}
                onClick={() => setParams((p) => { p.set("s", s.id); return p; }, { replace: true })}
                className={cn("whitespace-nowrap rounded-xl px-3 py-2 text-start text-sm transition-colors", cur.id === s.id ? "bg-fg/[0.08] font-medium" : "text-muted hover:bg-fg/[0.05] hover:text-fg")}>
                {s.label}
              </button>
            ))}
          </div>
        ))}
      </nav>
      <div className="min-w-0 flex-1 space-y-4">
        {ro && <p className="flex items-center gap-2 rounded-xl border border-info/30 bg-info/[0.06] p-3 text-sm"><Lock className="size-4 text-info" /> {app.name} is read-only in ArrHub: you can look, but not change anything.</p>}
        {cur.blocks.map((b, i) => <SectionBlock key={`${cur.id}-${i}`} app={app} b={b} ro={ro} />)}
      </div>
    </div>
  );
}

function SectionBlock({ app, b, ro }: { app: Integration; b: Block; ro: boolean }) {
  switch (b.t) {
    case "config": return <ConfigSection app={app} area={b.area} ro={ro} title={b.title} intro={b.intro} restartable={b.restart} />;
    case "providers": return <Providers app={app} kind={b.kind} ro={ro} />;
    case "resource": return <ResourceSection app={app} res={b.res} title={b.title} intro={b.intro} ro={ro} />;
    case "roots": return <RootFolders app={app} ro={ro} />;
    case "profiles": return <Profiles app={app} ro={ro} />;
    case "qualitydefs": return <QualityDefinitions app={app} ro={ro} />;
    case "customformats": return <CustomFormats app={app} ro={ro} />;
  }
}

// ---- Config areas: media management, naming, indexer/download/list options, general, UI ------------------------
const CONFIG_META: Record<ServarrArea, { title: string; intro: (app: string) => string }> = {
  mediamanagement: { title: "Media management", intro: () => "How files are imported, upgraded, deleted and given permissions." },
  naming: { title: "Naming", intro: () => "File and folder names. Tokens like {Series Title} are filled in by the app." },
  indexer: { title: "Indexer options", intro: () => "Apply to every indexer: release age and size limits, and how often RSS feeds are checked." },
  downloadclient: { title: "Completed download handling", intro: (a) => `What ${a} does when a download finishes or fails.` },
  importlist: { title: "List sync", intro: () => "What happens to library items that are no longer on any of your lists." },
  metadata: { title: "Metadata options", intro: () => "Which country's certifications (ratings) are used." },
  host: { title: "General", intro: (a) => `Host, security, proxy, logging, updates and backups of ${a} itself. The API key is not shown: ArrHub uses it to connect.` },
  ui: { title: "UI", intro: (a) => `How ${a}'s own web interface shows dates, calendars, language and colours.` },
};

function ConfigSection({ app, area, ro, title, intro, restartable }: {
  app: Integration; area: ConfigArea; ro: boolean; title?: string; intro?: string; restartable?: boolean;
}) {
  const q = useConfig(app.id, area);
  const qc = useQueryClient();
  const [draft, setDraft] = useState<Record<string, unknown>>({});
  const [confirm, setConfirm] = useState(false);
  const [restartAsk, setRestartAsk] = useState(false);
  const [needsRestart, setNeedsRestart] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { setDraft({}); }, [q.data]);
  const fields = q.data?.fields ?? [];
  const byKey = useMemo(() => new Map(fields.map((f) => [f.key, f])), [fields]);
  const changes = Object.entries(draft).filter(([k, v]) => JSON.stringify(v) !== JSON.stringify(byKey.get(k)?.value));
  const meta = title ? { title, intro: () => intro ?? "" } : CONFIG_META[area as ServarrArea];
  const canRestart = area === "host" || !!restartable;
  const save = useMutation({
    mutationFn: () => api<{ changed: Change[]; restart?: boolean }>(`/api/apps/${app.id}/settings/config/${area}`, { method: "PUT", json: { changes: Object.fromEntries(changes) } }),
    onSuccess: (r) => {
      setConfirm(false); setError(null);
      toast.success(r.changed.length ? `Saved ${r.changed.length} change${r.changed.length === 1 ? "" : "s"} in ${app.name}` : "Nothing changed");
      if (r.restart) setNeedsRestart(true);
      qc.invalidateQueries({ queryKey: settingsKey(app.id, "config", area) });
    },
    onError: (e) => { setConfirm(false); setError(appErr(e)); toast.error("Couldn't save", { description: appErr(e) }); },
  });
  const restart = useMutation({
    mutationFn: () => api(`/api/apps/${app.id}/settings/restart`, { method: "POST" }),
    onSuccess: () => { setRestartAsk(false); setNeedsRestart(false); toast.success(`${app.name} is restarting`, { description: "It will be back in a few seconds." }); },
    onError: (e) => { setRestartAsk(false); toast.error("Couldn't restart", { description: appErr(e) }); },
  });
  if (q.isLoading) return <Loading />;
  if (q.isError || !q.data) return <LoadError error={q.error} retry={() => q.refetch()} title={`Couldn't load ${meta.title.toLowerCase()}`} />;
  const value = (f: ConfigField) => (f.key in draft ? draft[f.key] : f.value);
  const set = (k: string, v: unknown) => { setError(null); setDraft((d) => ({ ...d, [k]: v })); };
  const groups = [...new Set(fields.map((f) => f.group ?? ""))];
  const risky = changes.some(([k]) => byKey.get(k)?.risky);
  const shown = (f: ConfigField, v: unknown) => showValue(f.type, v, f.options);
  return (
    <Card className="p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="font-semibold">{meta.title}</h2>
          <p className="mt-1 text-sm text-muted">{meta.intro(app.name)}</p>
        </div>
        {canRestart && !ro && <Button variant="secondary" size="sm" onClick={() => setRestartAsk(true)}><Power /> Restart {app.name}</Button>}
      </div>
      {needsRestart && (
        <p role="status" className="mt-4 flex flex-wrap items-center gap-2 rounded-xl border border-warn/30 bg-warn/[0.06] p-3 text-sm">
          <AlertTriangle className="size-4 shrink-0 text-warn" /> Some changes take effect after {app.name} restarts.
          {canRestart && !ro ? <Button size="sm" variant="secondary" className="ms-auto" onClick={() => setRestartAsk(true)}><Power /> Restart now</Button>
            : <span className="text-muted">Restart it from the server or container it runs on.</span>}
        </p>
      )}
      {groups.map((g) => {
        const gf = fields.filter((f) => (f.group ?? "") === g);
        const bools = gf.filter((f) => f.type === "bool");
        const others = gf.filter((f) => f.type !== "bool");
        return (
          <section key={g || "all"} className={cn(g && "mt-6 border-t border-border pt-5 first-of-type:mt-5 first-of-type:border-t-0 first-of-type:pt-0")} aria-label={g || undefined}>
            {g && <h3 className="mb-3 text-sm font-semibold">{g}</h3>}
            {others.length > 0 && (
              <div className={cn("grid gap-x-6 gap-y-4 md:grid-cols-2", !g && "mt-5")}>
                {others.map((f) => {
                  // checkbox groups can't sit inside one <label>: clicking the caption would tick the first box
                  const Wrap = f.type === "multi" || f.type === "flags" ? "div" : "label";
                  return (
                    <Wrap key={f.key} className={cn("text-sm", ["format", "long", "list", "multi", "flags"].includes(f.type) && "md:col-span-2")}>
                      <span className="flex items-center gap-1.5 font-medium">{f.label}{f.unit && <span className="text-xs font-normal text-faint">({f.unit})</span>}
                        {f.risky && <span title="ArrHub connects to the app with this" className="text-warn"><AlertTriangle className="size-3.5" /></span>}
                        {f.restart && <span title="Takes effect after a restart" className="text-faint"><Power className="size-3.5" /></span>}</span>
                      <ValueInput type={f.type} label={f.label} disabled={ro} value={value(f)} options={f.options} onChange={(v) => set(f.key, v)} />
                      {f.help && <span className="mt-1 block text-xs text-muted">{f.help}</span>}
                    </Wrap>
                  );
                })}
              </div>
            )}
            {bools.length > 0 && (
              <ul className={cn("divide-y divide-border rounded-xl border border-border", others.length ? "mt-4" : g ? "" : "mt-5")}>
                {bools.map((f) => (
                  <li key={f.key} className="flex items-center justify-between gap-4 px-3 py-2.5 text-sm">
                    <label htmlFor={`cfg-${area}-${f.key}`}>{f.label}{f.help && <span className="block text-xs text-muted">{f.help}</span>}</label>
                    <Switch id={`cfg-${area}-${f.key}`} disabled={ro} checked={!!value(f)} onCheckedChange={(v) => set(f.key, v)} />
                  </li>
                ))}
              </ul>
            )}
          </section>
        );
      })}
      {error && <p className="mt-4 flex items-start gap-2 text-sm text-err" role="alert"><XCircle className="mt-0.5 size-4 shrink-0" /> {error}</p>}
      {!ro && (
        <div className="mt-5 flex flex-wrap items-center gap-2">
          <Button variant="primary" disabled={!changes.length} onClick={() => setConfirm(true)}><Save /> Review {changes.length || ""} change{changes.length === 1 ? "" : "s"}</Button>
          {changes.length > 0 && <Button variant="ghost" onClick={() => { setDraft({}); setError(null); }}><RotateCcw /> Discard</Button>}
        </div>
      )}
      <ConfirmDialog open={confirm} onOpenChange={setConfirm} busy={save.isPending} title={`Change ${changes.length} setting${changes.length === 1 ? "" : "s"} in ${app.name}?`}
        confirmLabel="Save to app" onConfirm={() => save.mutate()} wide
        description={<>ArrHub writes these to {app.name} right away. Nothing else in {meta.title} changes.
          {risky && <span className="mt-2 block text-warn">ArrHub reaches {app.name} through these host or login settings. If you change the port, URL base, SSL or bind address, update {app.name} in Settings → Integrations to match, or ArrHub loses the connection.</span>}</>}
        diff={changes.map(([k, v]) => { const f = byKey.get(k)!; return { field: f.label, from: shown(f, f.value), to: f.type === "secret" ? (v ? "(changed)" : "(empty)") : shown(f, v) }; })} />
      <ConfirmDialog open={restartAsk} onOpenChange={setRestartAsk} busy={restart.isPending} title={`Restart ${app.name}?`} confirmLabel="Restart"
        onConfirm={() => restart.mutate()} description={`${app.name} stops and starts again. Running tasks are interrupted and it is unreachable for a few seconds.`} />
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
            {!r.accessible && <Reasons className="basis-full" reasons={[{ why: `${app.name} can't open this folder, so it can't import into it or see what's there.`, said: null,
              fix: `Check that the folder exists, that its drive is mounted inside ${app.name}'s LXC, and that the user ${app.name} runs as can read and write it.` }]} />}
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

// ---- Providers: indexers, download clients, lists, connections, metadata, Prowlarr apps and proxies ------------------
function Providers({ app, kind, ro }: { app: Integration; kind: ProviderKind; ro: boolean }) {
  const q = useProviders(app.id, kind);
  const qc = useQueryClient();
  const [edit, setEdit] = useState<Provider | null>(null);
  const [adding, setAdding] = useState(false);
  const [del, setDel] = useState<Provider | null>(null);
  const [filter, setFilter] = useState("");
  const L = PROVIDER_LABEL[kind];
  const remove = useMutation({
    mutationFn: (p: Provider) => api(`/api/apps/${app.id}/settings/providers/${kind}/${p.id}`, { method: "DELETE" }),
    onSuccess: (_, p) => { toast.success(`Removed ${p.name}`); setDel(null); qc.invalidateQueries({ queryKey: settingsKey(app.id, "providers", kind) }); qc.invalidateQueries({ queryKey: ["app", app.id, "indexers"] }); },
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
    const sync = p.props.find((x) => x.key === "syncLevel");
    if (sync) return sync.value !== "disabled";
    return flags.length ? flags.some((x) => x.value) : true;
  };
  const items = q.data.items.filter((p) => `${p.name} ${p.implementation_name} ${p.definition ?? ""}`.toLowerCase().includes(filter.toLowerCase()));
  return (
    <Card className="p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="font-semibold">{L.many}</h2>
          <p className="mt-1 text-sm text-muted">{L.intro ?? `Edit ${app.name}'s ${L.many.toLowerCase()} here.`} Passwords and API keys stay in {app.name}; ArrHub never shows them.</p>
        </div>
        {!ro && <Button onClick={() => setAdding(true)}><Plus /> Add {L.one}</Button>}
      </div>
      {q.data.items.length > 8 && <Input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Filter" aria-label={`Filter ${L.many.toLowerCase()}`} className="mt-4 h-8 w-56" />}
      <ul className="mt-4 divide-y divide-border rounded-xl border border-border" aria-label={L.many}>
        {q.data.items.length === 0 && <li className="px-3 py-4 text-sm text-muted">No {L.many.toLowerCase()} yet.</li>}
        {items.map((p) => (
          <li key={p.id} className="flex flex-wrap items-center gap-3 px-3 py-2.5 text-sm">
            <span className="min-w-0 flex-1"><span className="font-medium">{p.name}</span>
              <span className="block text-xs text-muted">{[p.definition && p.definition !== p.name ? p.definition : null, p.implementation_name !== p.definition && p.implementation_name !== p.name ? p.implementation_name : null,
                p.protocol && p.protocol !== "unknown" ? p.protocol : null, p.privacy, p.tags.length ? `tags: ${p.tags.map((t) => tags.get(t) ?? t).join(", ")}` : null].filter(Boolean).join(" · ")}</span></span>
            {enabledOf(p) ? <Pill tone="ok"><CheckCircle2 className="size-3" />Enabled</Pill> : <Pill><Ban className="size-3" />Disabled</Pill>}
            {kind !== "metadata" && (
              <Button size="sm" variant="ghost" onClick={() => test.mutate(p)} disabled={test.isPending && test.variables?.id === p.id} aria-label={`Test ${p.name}`}>
                {test.isPending && test.variables?.id === p.id ? <Loader2 className="animate-spin" /> : <FlaskConical />} Test</Button>
            )}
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

const SHOW_MAX = 150;

function AddProvider({ app, kind, onPick, onClose }: { app: Integration; kind: ProviderKind; onPick: (p: Provider) => void; onClose: () => void }) {
  const q = useProviderSchema(app.id, kind, true);
  const [filter, setFilter] = useState("");
  const [protocol, setProtocol] = useState("");
  const [loading, setLoading] = useState<string | null>(null);
  const L = PROVIDER_LABEL[kind];
  const needle = filter.toLowerCase();
  const all = q.data ?? [];
  const protocols = [...new Set(all.map((t) => t.protocol).filter((p): p is string => !!p && p !== "unknown"))];
  const list = all.filter((t) => (!protocol || t.protocol === protocol)
    && `${t.label} ${t.description ?? ""} ${t.language ?? ""} ${t.privacy ?? ""} ${t.presets.join(" ")}`.toLowerCase().includes(needle));
  const pick = async (t: ProviderType, preset?: string) => {
    setLoading(`${t.template}/${preset ?? ""}`);
    try {
      const full = await providerTemplate(app.id, kind, t.template, preset);
      onPick({ ...full, template: t.template, preset: preset ?? null });
    } catch (e) {
      toast.error(`Couldn't load ${t.label}`, { description: appErr(e) });
    } finally {
      setLoading(null);
    }
  };
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent title={`Add ${/^[aeiou]/.test(L.one) ? "an" : "a"} ${L.one}`} description={`Choose the type. You'll fill in its settings next.`} className="max-w-2xl">
        <div className="space-y-3 overflow-y-auto px-6 pb-6 pt-3">
          <div className="flex flex-wrap gap-2">
            <Input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder={all.length > 30 ? `Search ${all.length} types` : "Filter types"} aria-label="Filter types" autoFocus className="min-w-0 flex-1" />
            {protocols.length > 1 && (
              <select aria-label="Protocol" className={cn(selectCls, "w-auto")} value={protocol} onChange={(e) => setProtocol(e.target.value)}>
                <option value="">All protocols</option>
                {protocols.map((p) => <option key={p} value={p}>{p[0].toUpperCase() + p.slice(1)}</option>)}
              </select>
            )}
          </div>
          {q.isLoading ? <Skeleton className="h-40 rounded-xl" /> : q.isError ? <p className="text-sm text-err">{appErr(q.error)}</p> : (
            <>
              <ul className="grid gap-2 sm:grid-cols-2" aria-label={`${L.one} types`}>
                {list.slice(0, SHOW_MAX).map((t) => (
                  <li key={t.template} className="rounded-xl border border-border hover:border-border-strong">
                    <button type="button" onClick={() => pick(t)} disabled={!!loading}
                      className="w-full rounded-xl px-3 py-2 text-start text-sm hover:bg-fg/[0.04] disabled:opacity-60">
                      <span className="flex items-center gap-2 font-medium">{t.label}{loading === `${t.template}/` && <Loader2 className="size-3.5 animate-spin" />}
                        {t.privacy && <Pill tone={t.privacy === "public" ? "muted" : "info"}>{t.privacy}</Pill>}</span>
                      {(t.description || t.language) && <span className="mt-0.5 line-clamp-2 block text-xs text-muted">{[t.description, t.language].filter(Boolean).join(" · ")}</span>}
                    </button>
                    {t.presets.length > 0 && (
                      <div className="flex flex-wrap gap-1 px-3 pb-2">
                        {t.presets.map((pr) => <button key={pr} type="button" disabled={!!loading} onClick={() => pick(t, pr)}
                          className="rounded-md border border-border px-1.5 py-0.5 text-[11px] text-muted hover:text-fg">{pr}</button>)}
                      </div>
                    )}
                  </li>
                ))}
              </ul>
              {list.length > SHOW_MAX && <p className="text-xs text-muted">Showing {SHOW_MAX} of {list.length}. Type to narrow it down.</p>}
              {list.length === 0 && <p className="text-sm text-muted">No types match.</p>}
            </>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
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
  const { body, diff } = providerChanges(isNew ? { ...orig, name: "" } : orig, draft, tagNames);
  const payload = isNew ? { ...body, implementation: draft.implementation, template: draft.template, preset: draft.preset ?? undefined, name: draft.name ?? "" } : body;
  const base = `/api/apps/${app.id}/settings/providers/${kind}`;
  const save = useMutation({
    mutationFn: () => api<{ changed: Change[] }>(isNew ? base : `${base}/${orig.id}`, { method: isNew ? "POST" : "PUT", json: payload }),
    onSuccess: () => {
      toast.success(isNew ? `Added ${draft.name}` : `Saved ${draft.name}`);
      qc.invalidateQueries({ queryKey: settingsKey(app.id, "providers", kind) });
      qc.invalidateQueries({ queryKey: ["app", app.id] });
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
  const typeName = draft.definition && draft.definition !== draft.implementation_name ? (draft.preset ?? draft.definition) : (draft.preset ?? draft.implementation_name);
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent title={isNew ? `Add ${typeName}` : `${ro ? "" : "Edit "}${orig.name}`} className="max-w-2xl"
        description={<>{draft.description ?? `${typeName} ${L.one} in ${app.name}.`}{draft.info_link && <> <a href={draft.info_link} target="_blank" rel="noreferrer" className="inline-flex items-center gap-0.5 text-info hover:underline">Help <ExternalLink className="size-3" /></a></>}</>}>
        <div className="space-y-5 overflow-y-auto px-6 pb-2 pt-3">
          <label className="block text-sm"><span className="font-medium">Name</span>
            <Input className="mt-1" value={draft.name ?? ""} disabled={ro} onChange={(e) => setDraft((d) => ({ ...d, name: e.target.value }))} /></label>
          {draft.props.length > 0 && (
            <div className="grid gap-x-6 gap-y-3 sm:grid-cols-2">
              {draft.props.map((p, i) => p.key === "name" ? null : p.type === "bool" ? (
                <label key={p.key} className="flex items-center justify-between gap-3 text-sm"><span>{p.label}</span>
                  <Switch checked={!!p.value} disabled={ro} onCheckedChange={(v) => setProp(i, v)} /></label>
              ) : p.type === "select" ? (
                <label key={p.key} className="text-sm"><span className="font-medium">{p.label}</span>
                  <OptionSelect className="mt-1" disabled={ro} value={p.value} options={p.options ?? []} onChange={(v) => setProp(i, v)} /></label>
              ) : (
                <label key={p.key} className="text-sm"><span className="font-medium">{p.label}</span>
                  <Input className="mt-1" disabled={ro} type={p.type === "text" ? "text" : "number"} value={p.value === null || p.value === undefined ? "" : String(p.value)}
                    onChange={(e) => setProp(i, p.type === "text" ? e.target.value : p.type === "int" ? Math.trunc(Number(e.target.value)) : Number(e.target.value))} /></label>
              ))}
            </div>
          )}
          <div className="grid gap-x-6 gap-y-4 sm:grid-cols-2">
            {draft.fields.map((f, i) => (!f.advanced || advanced) && <SchemaField key={f.name} f={f} disabled={ro} onChange={(v) => setField(i, v)} />)}
          </div>
          {hasAdvanced && <button type="button" className="text-xs text-info hover:underline" onClick={() => setAdvanced(!advanced)}>{advanced ? "Hide" : "Show"} advanced settings</button>}
          <TagPicker tags={tags} value={draft.tags} disabled={ro} onChange={(t) => setDraft((d) => ({ ...d, tags: t }))} />
          {result && (
            <p role="status" className={cn("flex items-start gap-2 rounded-xl border p-3 text-sm", result.ok ? "border-ok/30 bg-ok/[0.06]" : "border-err/30 bg-err/[0.06]")}>
              {result.ok ? <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-ok" /> : <XCircle className="mt-0.5 size-4 shrink-0 text-err" />}{result.message}</p>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2 border-t border-border px-6 py-4">
          {kind !== "metadata" && <Button variant="secondary" onClick={() => test.mutate()} disabled={test.isPending}>{test.isPending ? <Loader2 className="animate-spin" /> : <FlaskConical />} Test</Button>}
          <span className="ms-auto" />
          <Button variant="ghost" onClick={onClose}>{ro ? "Close" : "Cancel"}</Button>
          {!ro && <Button variant="primary" disabled={(!isNew && !diff.length) || nameMissing} onClick={() => setConfirm(true)}><Save /> {isNew ? "Review and add" : `Review ${diff.length} change${diff.length === 1 ? "" : "s"}`}</Button>}
        </div>
        <ConfirmDialog open={confirm} onOpenChange={setConfirm} busy={save.isPending} wide confirmLabel={isNew ? "Add to app" : "Save to app"} onConfirm={() => save.mutate()}
          title={isNew ? `Add ${draft.name} to ${app.name}?` : `Save ${diff.length} change${diff.length === 1 ? "" : "s"} to ${orig.name}?`}
          description={isNew ? `A new ${typeName} ${L.one} with these settings (others keep their defaults).` : `${app.name} applies these right away.`}
          diff={diff} />
      </DialogContent>
    </Dialog>
  );
}

// ---- Quality profiles + custom format scores --------------------------------------------------------------
function Profiles({ app, ro }: { app: Integration; ro: boolean }) {
  const q = useProfiles(app.id);
  const qc = useQueryClient();
  const [sel, setSel] = useState<number | null>(null);
  const [copyName, setCopyName] = useState<string | null>(null);
  const [del, setDel] = useState(false);
  const p = q.data?.profiles.find((x) => x.id === sel) ?? q.data?.profiles[0];
  const copy = useMutation({
    mutationFn: () => api<{ id: number; name: string }>(`/api/apps/${app.id}/settings/profiles`, { method: "POST", json: { name: (copyName ?? "").trim(), copy_from: p!.id } }),
    onSuccess: (r) => { toast.success(`Created ${r.name}`); setCopyName(null); setSel(r.id); qc.invalidateQueries({ queryKey: settingsKey(app.id, "profiles") }); },
    onError: (e) => toast.error("Couldn't create the profile", { description: appErr(e) }),
  });
  const remove = useMutation({
    mutationFn: () => api(`/api/apps/${app.id}/settings/profiles/${p!.id}`, { method: "DELETE" }),
    onSuccess: () => { toast.success(`Removed ${p!.name}`); setDel(false); setSel(null); qc.invalidateQueries({ queryKey: settingsKey(app.id, "profiles") }); },
    onError: (e) => { setDel(false); toast.error("Couldn't remove the profile", { description: appErr(e) }); },
  });
  if (q.isLoading) return <Loading />;
  if (q.isError || !q.data) return <LoadError error={q.error} retry={() => q.refetch()} />;
  if (!p) return <EmptyState icon={FolderOpen} title="No quality profiles">{app.name} has no quality profiles.</EmptyState>;
  return (
    <div className="space-y-4">
      <Card className="flex flex-wrap items-center gap-3 p-4">
        <label htmlFor="qp" className="text-sm font-medium">Quality profile</label>
        <select id="qp" className={cn(selectCls, "w-auto min-w-48")} value={p.id} onChange={(e) => setSel(Number(e.target.value))}>
          {q.data.profiles.map((x) => <option key={x.id} value={x.id}>{x.name}{x.trash_managed ? " (TRaSH)" : ""}</option>)}
        </select>
        {!ro && (
          <span className="ms-auto flex gap-2">
            <Button size="sm" variant="secondary" onClick={() => setCopyName(`${p.name} (copy)`)}><Copy /> Duplicate</Button>
            <Button size="sm" variant="ghost" disabled={p.trash_managed} title={p.trash_managed ? "Managed by ArrHub's TRaSH sync" : undefined} onClick={() => setDel(true)}><Trash2 /> Delete</Button>
          </span>
        )}
      </Card>
      <ProfileEditor key={`${p.id}-${q.dataUpdatedAt}`} app={app} p={p} cfs={q.data.custom_formats} languages={q.data.languages ?? []} ro={ro} />
      <Dialog open={copyName !== null} onOpenChange={(o) => !o && setCopyName(null)}>
        <DialogContent title={`Duplicate ${p.name}`} description="The new profile starts with the same qualities, cutoff and custom format scores." className="max-w-md">
          <form className="space-y-4 px-6 pb-6 pt-3" onSubmit={(e) => { e.preventDefault(); if ((copyName ?? "").trim()) copy.mutate(); }}>
            <label className="block text-sm"><span className="font-medium">Name</span>
              <Input className="mt-1" autoFocus value={copyName ?? ""} onChange={(e) => setCopyName(e.target.value)} /></label>
            <div className="flex justify-end gap-2">
              <Button type="button" variant="ghost" onClick={() => setCopyName(null)}>Cancel</Button>
              <Button type="submit" variant="primary" disabled={!(copyName ?? "").trim() || copy.isPending}>{copy.isPending ? <Loader2 className="animate-spin" /> : <Plus />} Create</Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>
      <ConfirmDialog open={del} onOpenChange={setDel} busy={remove.isPending} destructive confirmText={p.name} title={`Delete ${p.name}?`} confirmLabel="Delete"
        onConfirm={() => remove.mutate()} description={`${app.name} refuses if any series, movie or list still uses this profile. Move them to another profile first.`} />
    </div>
  );
}

function ProfileEditor({ app, p, cfs, languages, ro }: { app: Integration; p: QualityProfile; cfs: { id: number; name: string }[]; languages: { value: string | number; label: string }[]; ro: boolean }) {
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
  if (d.language != null && d.language !== p.language) {
    body.language = d.language;
    const ln = (id: number | null | undefined) => languages.find((l) => l.value === id)?.label ?? String(id ?? "");
    diff.push({ field: "Language", from: ln(p.language), to: ln(d.language) });
  }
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
        {p.language != null && languages.length > 0 && (
          <label className="text-sm"><span className="font-medium">Language</span>
            <OptionSelect className="mt-1" disabled={ro} value={d.language} options={languages} onChange={(v) => setD({ ...d, language: Number(v) })} /></label>
        )}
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
