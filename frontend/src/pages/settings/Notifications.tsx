import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Ban, Bell, CheckCircle2, FlaskConical, Loader2, Pencil, Plus, RotateCcw, Save, Trash2, XCircle } from "lucide-react";
import { api } from "@/lib/api";
import { appErr } from "@/lib/apps";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { Skeleton } from "@/components/ui/skeleton";
import { Segmented } from "@/components/ui/segmented";
import { ConfirmDialog, type DiffRow } from "@/components/ui/confirm-dialog";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Pill } from "@/components/widgets/primitives";
import { cn, timeAgo } from "@/lib/utils";

interface Rule { id: string; label: string; category: string; unit: string | null; default_threshold: number | null; enabled: boolean; duration: number; threshold?: number }
interface Target { id: number; name: string; kind: "apprise" | "apprise_api"; summary: string[]; enabled: boolean; min_severity: Severity; categories: string[]; on_resolved: boolean }
interface LogRow { ts: string; target: string; title: string; event: string; ok: boolean; error?: string | null }
type Severity = "info" | "warning" | "error";
const SEV_LABEL: Record<Severity, string> = { error: "Errors only", warning: "Warnings and errors", info: "Everything" };
const CAT_LABEL: Record<string, string> = { connection: "App offline", dependency: "Dependencies", download: "Downloads", health: "App health", indexer: "Indexers", proxmox: "Proxmox", requests: "Requests", storage: "Storage", subtitles: "Subtitles", trash: "TRaSH", update: "ArrHub updates" };
const catLabel = (c: string) => CAT_LABEL[c] ?? c.charAt(0).toUpperCase() + c.slice(1);

export function NotificationSettings() {
  return (
    <div className="space-y-6">
      <RulesCard />
      <TargetsCard />
      <AddressCard />
      <LogCard />
    </div>
  );
}

// ---- Alert rules ---------------------------------------------------------------------------------------
function RulesCard() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["notify", "rules"], queryFn: () => api<{ rules: Rule[]; categories: string[] }>("/api/notifications/rules") });
  const [draft, setDraft] = useState<Record<string, Partial<Rule>>>({});
  const [confirm, setConfirm] = useState(false);
  useEffect(() => { setDraft({}); }, [q.data]);
  const save = useMutation({
    mutationFn: () => api("/api/notifications/rules", { method: "PUT", json: { rules: draft } }),
    onSuccess: () => { setConfirm(false); toast.success("Alert rules saved"); qc.invalidateQueries({ queryKey: ["notify", "rules"] }); },
    onError: (e) => { setConfirm(false); toast.error("Couldn't save the rules", { description: appErr(e) }); },
  });
  if (q.isLoading) return <Skeleton className="h-80 rounded-2xl" />;
  if (!q.data) return <Card className="p-6 text-sm text-err">{appErr(q.error)}</Card>;
  const rules = q.data.rules;
  const val = <K extends keyof Rule>(r: Rule, k: K) => (draft[r.id]?.[k] ?? r[k]) as Rule[K];
  const set = (id: string, patch: Partial<Rule>) => setDraft((d) => ({ ...d, [id]: { ...d[id], ...patch } }));
  const diff: DiffRow[] = [];
  for (const r of rules) {
    const d = draft[r.id];
    if (!d) continue;
    if (d.enabled !== undefined && d.enabled !== r.enabled) diff.push({ field: r.label, from: r.enabled ? "On" : "Off", to: d.enabled ? "On" : "Off" });
    if (d.duration !== undefined && d.duration !== r.duration) diff.push({ field: `${r.label}: wait`, from: dur(r.duration), to: dur(d.duration) });
    if (d.threshold !== undefined && d.threshold !== r.threshold) diff.push({ field: `${r.label}: threshold`, from: `${r.threshold}${r.unit ?? ""}`, to: `${d.threshold}${r.unit ?? ""}` });
  }
  const bad = rules.some((r) => r.threshold !== undefined && (val(r, "threshold")! < 50 || val(r, "threshold")! > 99));
  return (
    <Card className="p-6">
      <h2 className="text-base font-semibold">Alert rules</h2>
      <p className="mt-1 text-sm text-muted">What raises an alert on the Notifications page. "Wait" holds an alert back until the problem has lasted that long, so short blips stay quiet.</p>
      <div className="mt-4 overflow-x-auto rounded-xl border border-border">
        <table className="w-full text-sm" aria-label="Alert rules">
          <thead className="bg-bg-subtle text-xs text-faint"><tr>
            <th className="px-3 py-2 text-start font-medium">Rule</th><th className="px-3 py-2 text-start font-medium">On</th>
            <th className="px-3 py-2 text-start font-medium">Wait (minutes)</th><th className="px-3 py-2 text-start font-medium">Threshold</th></tr></thead>
          <tbody className="divide-y divide-border/60">
            {rules.map((r) => (
              <tr key={r.id} className={cn(draft[r.id] && "bg-info/[0.04]")}>
                <td className="px-3 py-2"><span className="font-medium">{r.label}</span><span className="block text-xs text-faint">{catLabel(r.category)}</span></td>
                <td className="px-3 py-2"><Switch aria-label={`${r.label} enabled`} checked={val(r, "enabled")} onCheckedChange={(v) => set(r.id, { enabled: v })} /></td>
                <td className="px-3 py-2"><Input type="number" min={0} max={1440} aria-label={`${r.label} wait in minutes`} className="h-8 w-24" disabled={!val(r, "enabled")}
                  value={String(val(r, "duration"))} onChange={(e) => set(r.id, { duration: Math.max(0, Math.min(1440, Math.trunc(Number(e.target.value) || 0))) })} /></td>
                <td className="px-3 py-2">{r.threshold !== undefined ? (
                  <span className="flex items-center gap-1.5"><Input type="number" min={50} max={99} aria-label={`${r.label} threshold`} className="h-8 w-20" disabled={!val(r, "enabled")}
                    value={String(val(r, "threshold"))} onChange={(e) => set(r.id, { threshold: Math.trunc(Number(e.target.value) || 0) })} /><span className="text-xs text-muted">{r.unit}</span></span>
                ) : <span className="text-xs text-faint">—</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {bad && <p className="mt-3 flex items-center gap-2 text-sm text-err" role="alert"><XCircle className="size-4" /> Thresholds must be between 50 and 99.</p>}
      <div className="mt-4 flex flex-wrap gap-2">
        <Button variant="primary" disabled={!diff.length || bad} onClick={() => setConfirm(true)}><Save /> Review {diff.length || ""} change{diff.length === 1 ? "" : "s"}</Button>
        {diff.length > 0 && <Button variant="ghost" onClick={() => setDraft({})}><RotateCcw /> Discard</Button>}
      </div>
      <ConfirmDialog open={confirm} onOpenChange={setConfirm} busy={save.isPending} wide title="Save alert rules?" confirmLabel="Save" diff={diff} onConfirm={() => save.mutate()}
        description="Applies from the next check (within a minute). Alerts already open stay open until their problem clears." />
    </Card>
  );
}
const dur = (m: number) => (m === 0 ? "Immediately" : `${m} min`);

// ---- Targets -----------------------------------------------------------------------------------------
function TargetsCard() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["notify", "targets"], queryFn: () => api<Target[]>("/api/notifications/targets") });
  const cats = useQuery({ queryKey: ["notify", "rules"], queryFn: () => api<{ rules: Rule[]; categories: string[] }>("/api/notifications/rules") });
  const [edit, setEdit] = useState<Target | "new" | null>(null);
  const [del, setDel] = useState<Target | null>(null);
  const test = useMutation({
    mutationFn: (t: Target) => api<{ ok: boolean; message: string }>(`/api/notifications/targets/${t.id}/test`, { method: "POST" }),
    onSuccess: (r, t) => { qc.invalidateQueries({ queryKey: ["notify", "log"] }); return r.ok ? toast.success(`${t.name}: test sent`) : toast.error(`${t.name}: test failed`, { description: r.message }); },
    onError: (e) => toast.error("Test couldn't run", { description: appErr(e) }),
  });
  const remove = useMutation({
    mutationFn: (t: Target) => api(`/api/notifications/targets/${t.id}`, { method: "DELETE" }),
    onSuccess: (_, t) => { setDel(null); toast.success(`Removed ${t.name}`); qc.invalidateQueries({ queryKey: ["notify", "targets"] }); },
    onError: (e) => toast.error("Couldn't remove it", { description: appErr(e) }),
  });
  return (
    <Card className="p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold">Where alerts go</h2>
          <p className="mt-1 max-w-2xl text-sm text-muted">Send alerts to phone, chat or email through <a className="text-info hover:underline" href="https://github.com/caronc/apprise/wiki" target="_blank" rel="noreferrer">Apprise</a>:
            either built into ArrHub, or through your own Apprise API container. Addresses and tokens are encrypted and never shown again.</p>
        </div>
        <Button onClick={() => setEdit("new")}><Plus /> Add target</Button>
      </div>
      {q.isLoading ? <Skeleton className="mt-4 h-20 rounded-xl" /> : (
        <ul className="mt-4 divide-y divide-border rounded-xl border border-border" aria-label="Notification targets">
          {!q.data?.length && <li className="flex items-center gap-2 px-3 py-4 text-sm text-muted"><Bell className="size-4" /> No targets yet. Alerts only show inside ArrHub.</li>}
          {q.data?.map((t) => (
            <li key={t.id} className="flex flex-wrap items-center gap-3 px-3 py-2.5 text-sm">
              <span className="min-w-0 flex-1"><span className="font-medium">{t.name}</span>
                <span className="block text-xs text-muted">{t.kind === "apprise" ? "Built-in Apprise" : "Apprise API"} · {t.summary.join(", ")} · {SEV_LABEL[t.min_severity]}
                  {t.categories.length ? ` · ${t.categories.map(catLabel).join(", ")}` : ""}{t.on_resolved ? " · also when resolved" : ""}</span></span>
              {t.enabled ? <Pill tone="ok"><CheckCircle2 className="size-3" />On</Pill> : <Pill><Ban className="size-3" />Paused</Pill>}
              <Button size="sm" variant="ghost" disabled={test.isPending && test.variables?.id === t.id} onClick={() => test.mutate(t)}>
                {test.isPending && test.variables?.id === t.id ? <Loader2 className="animate-spin" /> : <FlaskConical />} Test</Button>
              <Button size="sm" variant="secondary" onClick={() => setEdit(t)}><Pencil /> Edit</Button>
              <Button size="icon-sm" variant="ghost" aria-label={`Remove ${t.name}`} onClick={() => setDel(t)}><Trash2 /></Button>
            </li>
          ))}
        </ul>
      )}
      {edit && <TargetForm orig={edit === "new" ? null : edit} categories={cats.data?.categories ?? []} onClose={() => setEdit(null)} />}
      <ConfirmDialog open={!!del} onOpenChange={(o) => !o && setDel(null)} destructive busy={remove.isPending} title={`Remove ${del?.name}?`} confirmLabel="Remove"
        onConfirm={() => del && remove.mutate(del)} description="ArrHub stops sending alerts there. Its stored address and tokens are deleted." />
    </Card>
  );
}

function TargetForm({ orig, categories, onClose }: { orig: Target | null; categories: string[]; onClose: () => void }) {
  const qc = useQueryClient();
  const [name, setName] = useState(orig?.name ?? "");
  const [kind, setKind] = useState<Target["kind"]>(orig?.kind ?? "apprise");
  const [urls, setUrls] = useState("");
  const [apiUrl, setApiUrl] = useState("");
  const [key, setKey] = useState("");
  const [tag, setTag] = useState("");
  const [enabled, setEnabled] = useState(orig?.enabled ?? true);
  const [sev, setSev] = useState<Severity>(orig?.min_severity ?? "warning");
  const [cats, setCats] = useState<string[]>(orig?.categories ?? []);
  const [resolved, setResolved] = useState(orig?.on_resolved ?? false);
  const [confirm, setConfirm] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; message: string } | null>(null);
  const keep = !!orig && orig.kind === kind; // blank secret fields keep the stored ones
  const body = {
    name: name.trim(), kind, enabled, min_severity: sev, categories: cats, on_resolved: resolved,
    urls: urls.trim() ? urls.split(/\n+/).map((u) => u.trim()).filter(Boolean) : keep ? null : kind === "apprise" ? [] : null,
    api_url: apiUrl.trim() || (keep ? null : ""), key: key.trim() || null, tag: tag.trim() || null,
  };
  const save = useMutation({
    mutationFn: () => api<Target>(orig ? `/api/notifications/targets/${orig.id}` : "/api/notifications/targets", { method: orig ? "PUT" : "POST", json: body }),
    onSuccess: (t) => { toast.success(orig ? `Saved ${t.name}` : `Added ${t.name}`); qc.invalidateQueries({ queryKey: ["notify", "targets"] }); onClose(); },
    onError: (e) => { setConfirm(false); setResult({ ok: false, message: appErr(e) }); },
  });
  const test = useMutation({
    mutationFn: () => api<{ ok: boolean; message: string }>(`/api/notifications/test${orig ? `?tid=${orig.id}` : ""}`, { method: "POST", json: body }),
    onSuccess: setResult, onError: (e) => setResult({ ok: false, message: appErr(e) }),
  });
  const hasAddress = kind === "apprise" ? !!urls.trim() || keep : !!apiUrl.trim() || keep;
  const diff: DiffRow[] = [];
  const row = (field: string, a: string, b: string) => { if (a !== b) diff.push({ field, from: a, to: b }); };
  row("Name", orig?.name ?? "(new)", name.trim());
  row("Delivery", orig ? (orig.kind === "apprise" ? "Built-in Apprise" : "Apprise API") : "(new)", kind === "apprise" ? "Built-in Apprise" : "Apprise API");
  if (urls.trim() || apiUrl.trim() || key.trim() || tag.trim() || !keep) diff.push({ field: "Address and tokens", from: orig ? "(stored)" : "(none)", to: "(new, hidden)" });
  row("Sends", orig ? SEV_LABEL[orig.min_severity] : "(new)", SEV_LABEL[sev]);
  row("Categories", orig ? (orig.categories.map(catLabel).join(", ") || "All") : "(new)", cats.map(catLabel).join(", ") || "All");
  row("When resolved", orig ? (orig.on_resolved ? "Send" : "Don't send") : "(new)", resolved ? "Send" : "Don't send");
  row("State", orig ? (orig.enabled ? "On" : "Paused") : "(new)", enabled ? "On" : "Paused");
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent title={orig ? `Edit ${orig.name}` : "Add a notification target"} className="max-w-xl"
        description="ArrHub sends alerts here when they open (and, if you like, when they clear).">
        <div className="space-y-4 overflow-y-auto px-6 pb-2 pt-3 text-sm">
          <label className="block"><span className="font-medium">Name</span><Input className="mt-1" value={name} onChange={(e) => setName(e.target.value)} placeholder="Phone (ntfy)" /></label>
          <div><span className="font-medium">Delivery</span>
            <Segmented className="mt-1 w-fit" label="Delivery" value={kind} onChange={(v) => { setKind(v); setResult(null); }}
              options={[{ value: "apprise", label: "Built-in Apprise" }, { value: "apprise_api", label: "Apprise API container" }]} /></div>
          {kind === "apprise" ? (
            <label className="block"><span className="font-medium">Apprise URLs</span>
              <textarea className="mt-1 h-24 w-full rounded-xl border border-border bg-bg px-3 py-2 font-mono text-xs" dir="ltr" value={urls} onChange={(e) => setUrls(e.target.value)}
                placeholder={keep ? "Stored (leave empty to keep)" : "ntfys://ntfy.sh/my-topic\ntgram://bottoken/ChatID"} aria-describedby="urls-help" />
              <span id="urls-help" className="mt-1 block text-xs text-muted">One per line. ArrHub's container needs outbound access to these services.</span></label>
          ) : (
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="sm:col-span-2"><span className="font-medium">Apprise API address</span>
                <Input className="mt-1 font-mono text-xs" dir="ltr" value={apiUrl} onChange={(e) => setApiUrl(e.target.value)} placeholder={keep ? "Stored (leave empty to keep)" : "http://192.168.1.40:8000"} /></label>
              <label><span className="font-medium">Config key</span><Input className="mt-1" value={key} onChange={(e) => setKey(e.target.value)} placeholder={keep ? "Stored" : "arrhub"} /></label>
              <label><span className="font-medium">Tag <span className="font-normal text-faint">(optional)</span></span><Input className="mt-1" value={tag} onChange={(e) => setTag(e.target.value)} /></label>
              <label className="sm:col-span-2"><span className="font-medium">Or Apprise URLs <span className="font-normal text-faint">(stateless)</span></span>
                <textarea className="mt-1 h-16 w-full rounded-xl border border-border bg-bg px-3 py-2 font-mono text-xs" dir="ltr" value={urls} onChange={(e) => setUrls(e.target.value)} /></label>
            </div>
          )}
          <div><span className="font-medium">Send</span>
            <Segmented className="mt-1 w-fit" label="Minimum severity" value={sev} onChange={setSev}
              options={(["error", "warning", "info"] as Severity[]).map((s) => ({ value: s, label: SEV_LABEL[s] }))} /></div>
          {categories.length > 0 && (
            <fieldset><legend className="font-medium">Categories <span className="font-normal text-faint">(none ticked = all)</span></legend>
              <div className="mt-1 flex flex-wrap gap-2">
                {categories.map((c) => (
                  <label key={c} className="flex items-center gap-1.5 rounded-lg border border-border px-2 py-1 text-xs">
                    <input type="checkbox" className="size-3.5 accent-emerald-600" checked={cats.includes(c)} onChange={(e) => setCats(e.target.checked ? [...cats, c] : cats.filter((x) => x !== c))} />{catLabel(c)}
                  </label>
                ))}
              </div>
            </fieldset>
          )}
          <label className="flex items-center justify-between gap-3"><span>Also send when an alert clears</span><Switch checked={resolved} onCheckedChange={setResolved} /></label>
          <label className="flex items-center justify-between gap-3"><span>On</span><Switch checked={enabled} onCheckedChange={setEnabled} /></label>
          {result && (
            <p role="status" className={cn("flex items-start gap-2 rounded-xl border p-3", result.ok ? "border-ok/30 bg-ok/[0.06]" : "border-err/30 bg-err/[0.06]")}>
              {result.ok ? <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-ok" /> : <XCircle className="mt-0.5 size-4 shrink-0 text-err" />}{result.message}</p>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2 border-t border-border px-6 py-4">
          <Button variant="secondary" disabled={!hasAddress || test.isPending} onClick={() => test.mutate()}>{test.isPending ? <Loader2 className="animate-spin" /> : <FlaskConical />} Send test</Button>
          <span className="ms-auto" />
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button variant="primary" disabled={!name.trim() || !hasAddress || (!!orig && !diff.length)} onClick={() => setConfirm(true)}><Save /> {orig ? "Review changes" : "Review and add"}</Button>
        </div>
        <ConfirmDialog open={confirm} onOpenChange={setConfirm} busy={save.isPending} wide title={orig ? `Save ${orig.name}?` : `Add ${name.trim()}?`} confirmLabel={orig ? "Save" : "Add"}
          diff={diff} onConfirm={() => save.mutate()} description="Addresses and tokens are encrypted at rest and never shown again." />
      </DialogContent>
    </Dialog>
  );
}

// ---- ArrHub address (for links in messages) ------------------------------------------------------------
function AddressCard() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["notify", "settings"], queryFn: () => api<{ base_url: string }>("/api/notifications/settings") });
  const [v, setV] = useState<string | null>(null);
  const cur = v ?? q.data?.base_url ?? "";
  const save = useMutation({
    mutationFn: () => api<{ base_url: string }>("/api/notifications/settings", { method: "PUT", json: { base_url: cur } }),
    onSuccess: () => { setV(null); toast.success("Saved"); qc.invalidateQueries({ queryKey: ["notify", "settings"] }); },
    onError: (e) => toast.error("Couldn't save", { description: appErr(e) }),
  });
  return (
    <Card className="p-6">
      <h2 className="text-base font-semibold">Links in messages</h2>
      <p className="mt-1 text-sm text-muted">The address you open ArrHub at. Messages include a link to the problem when this is set.</p>
      <form className="mt-3 flex max-w-xl flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
        <Input aria-label="ArrHub address" className="min-w-0 flex-1 font-mono text-xs" dir="ltr" value={cur} onChange={(e) => setV(e.target.value)} placeholder="http://192.168.1.10:8765" />
        <Button type="submit" disabled={v === null || save.isPending}>Save</Button>
      </form>
    </Card>
  );
}

// ---- Delivery log --------------------------------------------------------------------------------------
function LogCard() {
  const q = useQuery({ queryKey: ["notify", "log"], queryFn: () => api<LogRow[]>("/api/notifications/log"), refetchInterval: 30_000 });
  return (
    <Card className="p-6">
      <h2 className="text-base font-semibold">Recent deliveries</h2>
      <p className="mt-1 text-sm text-muted">The last 50 messages ArrHub tried to send. The same alert isn't re-sent to a target within 15 minutes.</p>
      {q.isLoading ? <Skeleton className="mt-4 h-16 rounded-xl" /> : !q.data?.length ? <p className="mt-4 text-sm text-faint">Nothing sent yet.</p> : (
        <ul className="mt-4 divide-y divide-border rounded-xl border border-border text-sm" aria-label="Delivery log">
          {q.data.map((l, i) => (
            <li key={i} className="flex flex-wrap items-start gap-3 px-3 py-2">
              {l.ok ? <CheckCircle2 className="mt-0.5 size-4 text-ok" aria-hidden /> : <XCircle className="mt-0.5 size-4 text-err" aria-hidden />}
              <span className="min-w-0 flex-1"><span className="sr-only">{l.ok ? "Sent: " : "Failed: "}</span>{l.title}
                <span className="block text-xs text-muted">{l.target} · {l.event}{l.error ? ` · ${l.error}` : ""}</span></span>
              <span className="text-xs text-faint">{timeAgo(l.ts)}</span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
