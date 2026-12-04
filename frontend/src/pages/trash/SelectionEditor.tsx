import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { AlertTriangle, ArrowLeft, ChevronDown, ExternalLink, Lock, Plus, Settings2, Trash2, XCircle } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { appErr } from "@/lib/apps";
import {
  conflictsFor, profileCfs, stripHtml, trashKey, useCatalog, type Catalog, type CatalogProfile, type ProfileSel, type Selection,
  type SelectionResponse, type TrashOverview,
} from "@/lib/trashBuiltin";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Pill } from "@/components/widgets/primitives";
import { EmptyState } from "@/components/States";
import { cn } from "@/lib/utils";

const svcName = (s: string) => (s === "sonarr" ? "Sonarr" : "Radarr");
const EMPTY: Selection = { enabled: true, profiles: [], quality_size: null, naming: null, delete_unused: true };

// ---- Profiles tab: one card per Sonarr/Radarr ------------------------------------------------
export function ProfilesTab({ d }: { d: TrashOverview }) {
  if (!d.instances.length) {
    return <EmptyState icon={Settings2} title="No Sonarr or Radarr yet" action={<Button asChild variant="primary"><Link to="/settings/integrations"><Plus /> Add an app</Link></Button>}>
      Add Sonarr or Radarr in Integrations, then choose which TRaSH profiles they get.</EmptyState>;
  }
  return (
    <ul className="grid gap-4 md:grid-cols-2" aria-label="Instances">
      {d.instances.map((i) => {
        const s = i.selection;
        return (
          <li key={i.id}>
            <Card className="flex h-full flex-col p-5">
              <div className="flex items-start gap-3">
                <div className="min-w-0 flex-1">
                  <h2 className="font-semibold">{i.name}</h2>
                  <p className="text-xs text-faint">{svcName(i.service)}{!i.enabled && " · disabled"}</p>
                </div>
                {i.read_only && <Pill tone="info"><Lock className="size-3" />Read-only</Pill>}
                {s ? (s.enabled ? <Pill tone="ok">Managed</Pill> : <Pill>Paused</Pill>) : <Pill>Not managed</Pill>}
              </div>
              {s ? (
                <dl className="mt-3 space-y-1.5 text-sm">
                  <div><dt className="sr-only">Profiles</dt><dd>{s.profiles.length ? s.profiles.map((p) => (
                    <span key={p.trash_id} className="me-1.5 mb-1 inline-flex items-center gap-1 rounded-lg border border-border px-2 py-0.5 text-xs">
                      {p.missing && <AlertTriangle className="size-3 text-warn" aria-label="No longer in the guide" />}{p.name}
                      {p.custom_formats != null && <span className="text-faint">· {p.custom_formats} CFs</span>}</span>)) : <span className="text-muted">No quality profiles</span>}</dd></div>
                  <div className="flex gap-2 text-xs text-muted"><dt>Quality sizes:</dt><dd>{s.quality_size ?? "left as is"}</dd></div>
                  <div className="flex gap-2 text-xs text-muted"><dt>Naming:</dt><dd>{s.naming ? "TRaSH formats" : "left as is"}</dd></div>
                </dl>
              ) : <p className="mt-3 text-sm text-muted">ArrHub doesn't change anything in this app until you choose TRaSH profiles.</p>}
              <div className="mt-auto pt-4">
                <Button asChild size="sm" variant={s ? "secondary" : "primary"}><Link to={`/tools/trash/profiles/${i.id}`}>{s ? "Edit TRaSH choices" : "Choose TRaSH profiles"}</Link></Button>
              </div>
            </Card>
          </li>
        );
      })}
    </ul>
  );
}

// ---- Editor --------------------------------------------------------------------------------
export function SelectionEditor({ d }: { d: TrashOverview }) {
  const { iid } = useParams();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const inst = d.instances.find((i) => String(i.id) === iid);
  const cat = useCatalog(inst?.service, !!inst && d.guide.available);
  const cur = useQuery({ queryKey: [...trashKey, "selection", iid], queryFn: () => api<SelectionResponse>(`/api/trash/instances/${iid}/selection`), enabled: !!inst });
  const [sel, setSel] = useState<Selection | null>(null);
  const [errors, setErrors] = useState<string[]>([]);
  const [confirmClear, setConfirmClear] = useState(false);
  useEffect(() => { if (cur.data && sel === null) setSel(cur.data.selection ?? EMPTY); }, [cur.data, sel]);

  const save = useMutation({
    mutationFn: (s: Selection) => api(`/api/trash/instances/${iid}/selection`, { method: "PUT", json: s }),
    onSuccess: () => {
      toast.success(`Saved TRaSH choices for ${inst?.name}`, { description: "Nothing changed in the app yet. Preview to see what will." });
      qc.invalidateQueries({ queryKey: trashKey });
      navigate("/tools/trash/sync");
    },
    onError: (e) => {
      const det = e instanceof ApiError ? (e.body as { detail?: { errors?: string[] } } | undefined)?.detail : undefined;
      setErrors(det?.errors ?? [appErr(e)]);
      toast.error("Couldn't save", { description: appErr(e) });
    },
  });
  const clear = useMutation({
    mutationFn: () => api(`/api/trash/instances/${iid}/selection`, { method: "DELETE" }),
    onSuccess: () => { toast.success(`ArrHub stopped managing TRaSH for ${inst?.name}`); qc.invalidateQueries({ queryKey: trashKey }); navigate("/tools/trash/profiles"); },
    onError: (e) => toast.error("Couldn't remove", { description: appErr(e) }),
  });

  if (!inst) return <EmptyState icon={XCircle} title="This app isn't configured">It may have been removed.</EmptyState>;
  if (!d.guide.available) return <EmptyState icon={XCircle} title="Download the TRaSH Guides first" action={<Button asChild><Link to="/tools/trash/sync">Go to Sync</Link></Button>}>The profile list comes from the guides.</EmptyState>;
  if (cat.isLoading || cur.isLoading || !sel) return <Skeleton className="h-96 rounded-2xl" />;
  if (cat.isError || !cat.data) return <EmptyState icon={XCircle} title="Couldn't load the TRaSH catalog" action={<Button onClick={() => cat.refetch()}>Retry</Button>}>{appErr(cat.error)}</EmptyState>;
  const c = cat.data;
  const byId = new Map(c.profiles.map((p) => [p.trash_id, p]));
  const problems = sel.profiles.flatMap((ps) => {
    const p = byId.get(ps.trash_id);
    return p ? conflictsFor(c, new Set(profileCfs(p, ps).keys())).map((m) => `${ps.name || p.name}: ${m}`) : [];
  });
  const update = (fn: (s: Selection) => Selection) => { setErrors([]); setSel((s) => (s ? fn(s) : s)); };
  const suggestedSize = sel.profiles.map((ps) => byId.get(ps.trash_id)?.quality_size).find(Boolean) ?? null;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-3">
        <Button asChild variant="ghost" size="sm"><Link to="/tools/trash/profiles"><ArrowLeft className="rtl:rotate-180" /> All instances</Link></Button>
        <h2 className="text-lg font-semibold">{inst.name} <span className="text-sm font-normal text-faint">· {svcName(inst.service)}</span></h2>
        {inst.read_only && <Pill tone="info"><Lock className="size-3" />Read-only: preview only</Pill>}
      </div>

      <Card className="p-5">
        <h3 className="font-semibold">Quality profiles</h3>
        <p className="mt-1 text-sm text-muted">Each TRaSH profile becomes a quality profile in {svcName(inst.service)} with its qualities, custom formats and scores. A profile with the same name is updated in place.</p>
        <div className="mt-4 space-y-3">
          {sel.profiles.map((ps, idx) => {
            const p = byId.get(ps.trash_id);
            return p ? <ProfileEditor key={ps.trash_id} p={p} ps={ps}
              onChange={(np) => update((s) => ({ ...s, profiles: s.profiles.map((x, i) => (i === idx ? np : x)) }))}
              onRemove={() => update((s) => ({ ...s, profiles: s.profiles.filter((_, i) => i !== idx) }))} />
              : <p key={ps.trash_id} className="flex items-center gap-2 text-sm text-warn"><AlertTriangle className="size-4" /> Profile {ps.trash_id} is no longer in the guide.
                <Button size="sm" variant="ghost" onClick={() => update((s) => ({ ...s, profiles: s.profiles.filter((_, i) => i !== idx) }))}>Remove</Button></p>;
          })}
          <AddProfile cat={c} taken={new Set(sel.profiles.map((p) => p.trash_id))} iid={inst.id}
            onAdd={(ps) => update((s) => ({ ...s, profiles: [...s.profiles, ps], quality_size: s.quality_size ?? byId.get(ps.trash_id)?.quality_size ?? null }))} />
        </div>
      </Card>

      <Card className="p-5">
        <h3 className="font-semibold">Quality sizes</h3>
        <p className="mt-1 text-sm text-muted">Minimum, preferred and maximum file sizes per quality, from the guide.</p>
        <select aria-label="Quality sizes" value={sel.quality_size ?? ""} onChange={(e) => update((s) => ({ ...s, quality_size: e.target.value || null }))}
          className="mt-3 h-9 rounded-xl border border-border bg-bg px-3 text-sm">
          <option value="">Leave as is</option>
          {c.quality_sizes.map((t) => <option key={t} value={t}>{t}{t === suggestedSize ? " (suggested)" : ""}</option>)}
        </select>
      </Card>

      <Card className="p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="font-semibold">Media naming</h3>
            <p className="mt-1 text-sm text-muted">TRaSH's recommended folder and file names. Turning this on also turns on renaming.</p>
          </div>
          <label className="flex items-center gap-2 text-sm">Manage naming
            <Switch checked={sel.naming !== null} onCheckedChange={(v) => update((s) => ({ ...s, naming: v ? Object.fromEntries(Object.entries(c.naming).map(([k, f]) => [k, Object.keys(f.options)[0]])) : null }))} /></label>
        </div>
        {sel.naming && (
          <div className="mt-4 space-y-3">
            {Object.entries(c.naming).map(([k, f]) => (
              <div key={k}>
                <label className="text-sm font-medium" htmlFor={`nm-${k}`}>{f.label}</label>
                <select id={`nm-${k}`} value={sel.naming?.[k] ?? ""} onChange={(e) => update((s) => {
                  const n = { ...(s.naming ?? {}) };
                  if (e.target.value) n[k] = e.target.value; else delete n[k];
                  return { ...s, naming: n };
                })} className="mt-1 h-9 w-full rounded-xl border border-border bg-bg px-3 text-sm sm:w-auto">
                  <option value="">Leave as is</option>
                  {Object.keys(f.options).map((o) => <option key={o} value={o}>{o}</option>)}
                </select>
                {sel.naming?.[k] && <p className="mt-1 break-all rounded-lg bg-fg/[0.04] px-2 py-1 font-mono text-xs text-muted" dir="ltr">{f.options[sel.naming[k]]}</p>}
              </div>
            ))}
          </div>
        )}
      </Card>

      <Card className="space-y-3 p-5">
        <h3 className="font-semibold">Options</h3>
        <label className="flex items-start justify-between gap-4 text-sm"><span>Include in syncs<span className="block text-xs text-muted">Turn off to pause TRaSH syncs for this app without losing your choices.</span></span>
          <Switch checked={sel.enabled} onCheckedChange={(v) => update((s) => ({ ...s, enabled: v }))} /></label>
        <label className="flex items-start justify-between gap-4 text-sm"><span>Remove custom formats ArrHub added that you no longer use<span className="block text-xs text-muted">Only formats ArrHub created or adopted. Your own custom formats are never touched.</span></span>
          <Switch checked={sel.delete_unused} onCheckedChange={(v) => update((s) => ({ ...s, delete_unused: v }))} /></label>
      </Card>

      {(problems.length > 0 || errors.length > 0) && (
        <div className="rounded-xl border border-err/30 bg-err/[0.06] p-3 text-sm" role="alert">
          <p className="font-medium text-err">Fix before saving</p>
          <ul className="mt-1 list-disc ps-5">{[...problems, ...errors].map((m, i) => <li key={i}>{m}</li>)}</ul>
        </div>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="primary" disabled={save.isPending || problems.length > 0} onClick={() => save.mutate(sel)}>Save choices</Button>
        <Button asChild variant="ghost"><Link to="/tools/trash/profiles">Cancel</Link></Button>
        {cur.data?.selection && <Button variant="ghost" className="ms-auto text-err" onClick={() => setConfirmClear(true)}><Trash2 /> Stop managing</Button>}
      </div>
      <ConfirmDialog open={confirmClear} onOpenChange={setConfirmClear} busy={clear.isPending} title={`Stop managing TRaSH for ${inst.name}?`}
        confirmLabel="Stop managing" onConfirm={() => clear.mutate()}
        diff={[{ field: "TRaSH sync", from: "Managed by ArrHub", to: "Not managed" }]}
        description="ArrHub forgets these choices and won't sync this app any more. Nothing is removed from the app: its profiles and custom formats stay as they are." />
    </div>
  );
}

function AddProfile({ cat, taken, iid, onAdd }: { cat: Catalog; taken: Set<string>; iid: number; onAdd: (p: ProfileSel) => void }) {
  const [pick, setPick] = useState("");
  const add = useMutation({
    mutationFn: (tid: string) => api<ProfileSel>(`/api/trash/instances/${iid}/default-profile/${tid}`),
    onSuccess: (ps) => { onAdd({ ...ps, name: null }); setPick(""); },
    onError: (e) => toast.error("Couldn't add the profile", { description: appErr(e) }),
  });
  const groups = useMemo(() => {
    const m = new Map<string, CatalogProfile[]>();
    for (const p of cat.profiles) if (!taken.has(p.trash_id)) m.set(p.group, [...(m.get(p.group) ?? []), p]);
    return [...m.entries()];
  }, [cat, taken]);
  return (
    <div className="flex flex-wrap items-center gap-2 rounded-xl border border-dashed border-border-strong p-3">
      <select aria-label="TRaSH profile to add" value={pick} onChange={(e) => setPick(e.target.value)} className="h-9 min-w-0 flex-1 rounded-xl border border-border bg-bg px-3 text-sm">
        <option value="">Choose a TRaSH profile…</option>
        {groups.map(([g, ps]) => <optgroup key={g} label={g}>{ps.map((p) => <option key={p.trash_id} value={p.trash_id}>{p.name}</option>)}</optgroup>)}
      </select>
      <Button size="sm" disabled={!pick || add.isPending} onClick={() => add.mutate(pick)}><Plus /> Add profile</Button>
    </div>
  );
}

function ProfileEditor({ p, ps, onChange, onRemove }: { p: CatalogProfile; ps: ProfileSel; onChange: (p: ProfileSel) => void; onRemove: () => void }) {
  const [open, setOpen] = useState(true);
  const [showScores, setShowScores] = useState(false);
  const cfs = profileCfs(p, ps);
  const cfInfo = new Map<string, { name: string; score: number }>();
  for (const c of p.custom_formats) cfInfo.set(c.trash_id, c);
  for (const g of p.groups) for (const c of g.custom_formats) if (!cfInfo.has(c.trash_id)) cfInfo.set(c.trash_id, c);
  const overrides = Object.keys(ps.scores).length;
  return (
    <section className="rounded-xl border border-border" aria-label={`${ps.name || p.name} profile`}>
      <div className="flex items-center gap-3 px-3 py-2.5">
        <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} className="flex min-w-0 flex-1 items-center gap-2 text-start">
          <ChevronDown className={cn("size-4 shrink-0 text-faint transition-transform", !open && "-rotate-90 rtl:rotate-90")} />
          <span className="min-w-0"><span className="font-medium">{ps.name || p.name}</span>
            <span className="block text-xs text-muted">{cfs.size} custom formats · cutoff {p.cutoff ?? "–"}{overrides ? ` · ${overrides} score override${overrides === 1 ? "" : "s"}` : ""}</span></span>
        </button>
        {p.url && <a href={p.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs text-info hover:underline">Guide <ExternalLink className="size-3" /></a>}
        <Button size="sm" variant="ghost" onClick={onRemove} aria-label={`Remove ${p.name}`}><Trash2 /></Button>
      </div>
      {open && (
        <div className="space-y-4 border-t border-border px-3 py-3">
          {p.description && <p className="whitespace-pre-line text-xs text-muted">{stripHtml(p.description)}</p>}
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="text-sm"><span className="text-muted">Name in the app</span>
              <Input value={ps.name ?? ""} placeholder={p.name} maxLength={100} onChange={(e) => onChange({ ...ps, name: e.target.value || null })} className="mt-1" /></label>
            <div className="text-sm"><span className="text-muted">Qualities (best first)</span><p className="mt-1.5 text-xs">{p.qualities.join(" · ")}</p></div>
          </div>
          <div>
            <h4 className="text-xs font-semibold uppercase tracking-wide text-faint">Always included ({p.custom_formats.length})</h4>
            <p className="mt-1 text-xs text-muted">{p.custom_formats.map((c) => c.name).join(", ") || "None"}</p>
          </div>
          {p.groups.length > 0 && (
            <div>
              <h4 className="text-xs font-semibold uppercase tracking-wide text-faint">Optional groups</h4>
              <ul className="mt-2 space-y-2">
                {p.groups.map((g) => {
                  const on = g.trash_id in ps.groups;
                  const chosen = ps.groups[g.trash_id] ?? [];
                  return (
                    <li key={g.trash_id} className="rounded-lg border border-border/70 p-2.5">
                      <label className="flex items-start gap-2 text-sm">
                        <input type="checkbox" className="mt-0.5 size-4 accent-emerald-600" checked={on} onChange={(e) => {
                          const groups = { ...ps.groups };
                          if (e.target.checked) groups[g.trash_id] = g.custom_formats.filter((c) => c.default && !c.required).map((c) => c.trash_id);
                          else delete groups[g.trash_id];
                          onChange({ ...ps, groups });
                        }} />
                        <span><span className="font-medium">{g.name}</span>{g.default && <span className="text-xs text-faint"> · recommended</span>}
                          {g.description && <span className="block text-xs text-muted">{stripHtml(g.description)}</span>}</span>
                      </label>
                      {on && (
                        <ul className="ms-6 mt-2 grid gap-1 sm:grid-cols-2">
                          {g.custom_formats.map((c) => (
                            <li key={c.trash_id}>
                              <label className="flex items-center gap-2 text-xs">
                                <input type="checkbox" className="size-3.5 accent-emerald-600" disabled={c.required} checked={c.required || chosen.includes(c.trash_id)}
                                  onChange={(e) => onChange({ ...ps, groups: { ...ps.groups, [g.trash_id]: e.target.checked ? [...chosen, c.trash_id] : chosen.filter((x) => x !== c.trash_id) } })} />
                                <span>{c.name}</span>{c.required && <span className="inline-flex items-center gap-0.5 text-faint"><Lock className="size-3" />required</span>}
                                <span className="ms-auto tabular-nums text-faint">{c.score}</span>
                              </label>
                            </li>
                          ))}
                        </ul>
                      )}
                    </li>
                  );
                })}
              </ul>
            </div>
          )}
          <div>
            <button type="button" className="flex items-center gap-1 text-xs font-semibold uppercase tracking-wide text-faint" onClick={() => setShowScores(!showScores)} aria-expanded={showScores}>
              <ChevronDown className={cn("size-3.5 transition-transform", !showScores && "-rotate-90 rtl:rotate-90")} /> Scores ({cfs.size})
            </button>
            {showScores && (
              <table className="mt-2 w-full text-xs" aria-label={`${p.name} scores`}>
                <thead className="text-faint"><tr><th className="py-1 text-start font-medium">Custom format</th><th className="text-start font-medium">From</th><th className="text-end font-medium">Guide</th><th className="w-28 text-end font-medium">Your score</th></tr></thead>
                <tbody className="divide-y divide-border/60">
                  {[...cfs.entries()].sort((a, b) => (cfInfo.get(a[0])?.name ?? "").localeCompare(cfInfo.get(b[0])?.name ?? "")).map(([id, why]) => {
                    const info = cfInfo.get(id);
                    return (
                      <tr key={id}>
                        <td className="py-1">{info?.name ?? id}</td><td className="text-muted">{why}</td>
                        <td className="text-end tabular-nums">{info?.score ?? 0}</td>
                        <td className="text-end"><Input type="number" inputMode="numeric" aria-label={`Score for ${info?.name ?? id}`} className="h-7 w-24 text-end text-xs ms-auto"
                          value={ps.scores[id] ?? ""} placeholder={String(info?.score ?? 0)} onChange={(e) => {
                            const scores = { ...ps.scores };
                            if (e.target.value === "") delete scores[id]; else scores[id] = Math.trunc(Number(e.target.value));
                            onChange({ ...ps, scores });
                          }} /></td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
