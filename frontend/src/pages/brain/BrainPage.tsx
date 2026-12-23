import { useState } from "react";
import { Link, Navigate, Route, Routes } from "react-router-dom";
import { toast } from "sonner";
import { Brain, Check, ChevronDown, Hourglass, Loader2, Plus, RefreshCw, ShieldCheck, Sparkles, TriangleAlert, X } from "lucide-react";
import { MODES, RULE_ICON, verb, useBrain, useBrainActions, type BrainState, type Decision, type Mode, type ParamValue, type Rule } from "@/lib/brain";
import { timelineHref } from "@/lib/crossapp";
import { appErr } from "@/lib/apps";
import { utc } from "@/lib/home";
import { useConnectorMap } from "@/lib/queries";
import { EmptyState } from "@/components/States";
import { Pill, Stat, StatGrid } from "@/components/widgets/primitives";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Segmented } from "@/components/ui/segmented";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { RouteTabs } from "@/components/ui/tabs";
import { cn, formatBytes, formatNumber, timeAgo } from "@/lib/utils";
import { LogTab } from "./Log";
import { SeedingTab } from "./Seeding";

/** The Brain (D41): rules that make the apps work together, and what they want to do. */
export function BrainPage() {
  const q = useBrain();
  const a = useBrainActions();
  if (q.isLoading) return <div className="mx-auto max-w-6xl space-y-6"><Skeleton className="h-14 rounded-2xl" /><Skeleton className="h-24 rounded-2xl" /><Skeleton className="h-96 rounded-2xl" /></div>;
  if (q.isError || !q.data) return <EmptyState icon={TriangleAlert} title="Couldn't load the Brain" action={<Button onClick={() => q.refetch()}><RefreshCw /> Retry</Button>}>{appErr(q.error)}</EmptyState>;
  const d = q.data;
  const busy = a.run.isPending || d.running;
  const look = () => a.run.mutate(undefined, { onSuccess: (r) => toast.success(r.done ? `${r.done} thing${r.done === 1 ? "" : "s"} done` : "Everything checked", { description: r.done ? "See the log for details." : "Suggestions are up to date." }) });
  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Brain</h1>
          <p className="mt-1 text-sm text-muted">{d.enabled ? `Watches all your apps and keeps them working together. ${d.at ? `Last checked ${timeAgo(utc(d.at))}.` : `Checks every ${d.every_minutes} minutes.`}` : "Switched off. Nothing is checked, suggested or done."}</p>
        </div>
        <div className="flex items-center gap-3">
          <Button size="sm" variant="secondary" onClick={look} disabled={busy || !d.enabled}><RefreshCw className={cn(busy && "animate-spin")} /> {busy ? "Checking…" : "Check now"}</Button>
          <label className="flex items-center gap-2 text-sm"><span className="text-muted">{d.enabled ? "On" : "Off"}</span>
            <Switch checked={d.enabled} aria-label="Brain" onCheckedChange={(enabled) => a.settings.mutate({ enabled }, { onSuccess: () => toast.success(enabled ? "The Brain is on" : "The Brain is off", { action: { label: "Undo", onClick: () => a.settings.mutate({ enabled: !enabled }) } }) })} /></label>
        </div>
      </div>
      <RouteTabs layoutId="tabs-brain" tabs={[{ to: "/brain", label: "Overview", end: true }, { to: "/brain/seeding", label: "Seeding" }, { to: "/brain/log", label: "Log" }]} />
      <Routes>
        <Route index element={<Overview d={d} />} />
        <Route path="seeding" element={<SeedingTab d={d} />} />
        <Route path="log" element={<LogTab d={d} />} />
        <Route path="*" element={<Navigate to="/brain" replace />} />
      </Routes>
    </div>
  );
}

function Overview({ d }: { d: BrainState }) {
  const usable = d.rules.filter((r) => !r.needs.length);
  const waiting = d.rules.filter((r) => r.needs.length);
  const t = d.totals;
  const notes = d.notes.filter((n) => n.queue == null);
  const busy = d.notes.filter((n, i) => n.queue != null && d.notes.findIndex((x) => x.queue != null && x.app_id === n.app_id) === i); // once per app, whichever rules wait
  return (
    <div className={cn("space-y-6", !d.enabled && "opacity-60")}>
      <Card className="p-5">
        <StatGrid>
          <Stat label="Waiting for you" value={formatNumber(t.waiting)} tone={t.waiting ? "warn" : undefined} />
          <Stat label={`Done in ${t.days} days`} value={formatNumber(t.actions)} />
          <Stat label="Downloads removed" value={formatBytes(t.freed)} />
          <Stat label="Searches and requests" value={formatNumber((t.by_rule.search ?? 0) + (t.by_rule.search_all ?? 0) + (t.by_rule.lists ?? 0))} />
        </StatGrid>
      </Card>
      {d.enabled && busy.length > 0 && (
        <p role="status" className="flex items-start gap-2 text-sm text-muted"><Hourglass className="mt-0.5 size-4 shrink-0" />
          <span>Some searches wait until there are fewer downloads: {busy.map((n) => `${n.app} has ${n.queue}`).join(", ")}.</span></p>
      )}
      {d.enabled && notes.length > 0 && (
        <div role="status" className="flex items-start gap-2 rounded-xl border border-warn/30 bg-warn/5 px-4 py-3 text-sm">
          <TriangleAlert className="mt-0.5 size-4 shrink-0 text-warn" /><ul className="space-y-1">{notes.map((n, i) => <li key={i}>{n.text}</li>)}</ul>
        </div>
      )}
      {usable.length === 0 ? (
        <EmptyState icon={Brain} title="Give the Brain something to work with" action={<Button variant="primary" asChild><Link to="/connections"><Plus /> Connect your apps</Link></Button>}>
          Add Sonarr or Radarr and your download client. The Brain then cleans up finished torrents, replaces stuck downloads and keeps looking for what's missing.
        </EmptyState>
      ) : <Suggestions items={d.suggestions} asks={usable.some((r) => r.mode === "ask")} checked={!!d.at} />}
      {usable.length > 0 && (
        <section aria-labelledby="rules" className="space-y-3">
          <div className="flex flex-wrap items-end justify-between gap-3">
            <div><h2 id="rules" className="text-base font-semibold">What it does</h2>
              <p className="text-sm text-muted">“Ask me” shows what it would do and waits. “Automatic” does it and writes it in the log.</p></div>
            <AllAutomatic rules={usable} />
          </div>
          <ul className="space-y-2">{usable.map((r) => <RuleCard key={r.id} r={r} />)}</ul>
        </section>
      )}
      {waiting.length > 0 && <NeedsApps rules={waiting} />}
      {usable.length > 0 && <Protect key={JSON.stringify(d.protect)} v={d.protect} />}
    </div>
  );
}

// ---- suggestions -------------------------------------------------------------------------------------
function Suggestions({ items, asks, checked }: { items: Decision[]; asks: boolean; checked: boolean }) {
  const a = useBrainActions();
  const [confirm, setConfirm] = useState<Decision[] | null>(null);
  if (!items.length) {
    if (!asks) return null;
    return <Card className="flex items-center gap-3 p-5"><Check className="size-5 text-ok" /><p className="text-sm">{checked ? "Nothing needs your decision right now." : "The first check runs within a minute or two."}</p></Card>;
  }
  const groups = [...new Set(items.map((i) => i.rule))].map((r) => ({ rule: r, label: items.find((i) => i.rule === r)!.rule_label, items: items.filter((i) => i.rule === r) }));
  const act = (list: Decision[]) => (list.some((i) => i.destructive) ? setConfirm(list) : a.approve.mutate(list.map((i) => i.id)));
  const size = (confirm ?? []).reduce((n, i) => n + (i.size ?? 0), 0);
  return (
    <section aria-labelledby="suggestions" className="space-y-3">
      <h2 id="suggestions" className="text-base font-semibold">Waiting for you</h2>
      {groups.map((g) => {
        const Icon = RULE_ICON[g.rule] ?? Sparkles;
        return (
          <Card key={g.rule} className="p-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="flex items-center gap-2 text-sm font-semibold"><Icon className="size-4 text-muted" />{g.label} <span className="font-normal text-faint tabular">{g.items.length}</span></h3>
              {g.items.length > 1 && (
                <div className="flex gap-2">
                  <Button size="sm" variant="ghost" disabled={a.dismiss.isPending} onClick={() => a.dismiss.mutate(g.items.map((i) => i.id))}>Leave them all</Button>
                  <Button size="sm" variant="secondary" disabled={a.approve.isPending} onClick={() => act(g.items)}>{verb(g.rule)} all {g.items.length}</Button>
                </div>
              )}
            </div>
            <ul className="mt-2 divide-y divide-border">{g.items.map((i) => <Suggestion key={i.id} i={i} busy={a.approve.isPending} onDo={() => act([i])} onLeave={() => a.dismiss.mutate([i.id])} />)}</ul>
          </Card>
        );
      })}
      <ConfirmDialog open={!!confirm} onOpenChange={(o) => { if (!o) setConfirm(null); }} destructive busy={a.approve.isPending}
        title={confirm?.length ? `${verb(confirm[0].rule)} ${confirm.length === 1 ? confirm[0].title : `these ${confirm.length}`}?` : ""} confirmLabel={confirm?.length ? `${verb(confirm[0].rule)}${confirm.length > 1 ? ` all ${confirm.length}` : ""}` : "Confirm"}
        description={confirm?.length === 1 ? <>{confirm[0].action}. {confirm[0].reason}</> : <>{[...new Set((confirm ?? []).map((i) => i.action))].map((x) => <span key={x} className="block">{x} ({confirm!.filter((i) => i.action === x).length})</span>)}</>}
        onConfirm={() => a.approve.mutate(confirm!.map((i) => i.id), { onSettled: () => setConfirm(null) })}>
        <p className="text-sm text-muted">{size ? `Removes ${formatBytes(size)} of downloads. ` : ""}Each one is checked again first, and anything that changed is skipped. This can't be undone.</p>
      </ConfirmDialog>
    </section>
  );
}

function Suggestion({ i, busy, onDo, onLeave }: { i: Decision; busy: boolean; onDo: () => void; onLeave: () => void }) {
  const [open, setOpen] = useState(false);
  const tl = timelineHref(i.timeline);
  const many = i.details.length > 1;
  return (
    <li className="flex flex-wrap items-center gap-3 py-3">
      <div className="min-w-0 flex-1 basis-64">
        <p className="text-sm font-medium">{tl ? <Link to={tl} className="hover:underline">{i.title}</Link> : i.title}{i.size ? <span className="font-normal text-faint tabular"> · {formatBytes(i.size)}</span> : null}</p>
        <p className="mt-0.5 text-sm text-muted">{i.action}. {i.reason}</p>
        {many ? (
          <>
            <button type="button" onClick={() => setOpen((v) => !v)} aria-expanded={open} className="mt-1 flex items-center gap-1 text-xs text-faint hover:text-fg"><ChevronDown className={cn("size-3.5 transition-transform", open && "rotate-180")} />{open ? "Hide" : "Show"} the {i.details.length} titles</button>
            {open && <ul className="mt-1 space-y-0.5 text-xs text-muted">{i.details.map((x, n) => <li key={n}>{x}</li>)}</ul>}
          </>
        ) : i.details[0] && i.details[0] !== i.title ? <p className="mt-0.5 break-all font-mono text-xs text-faint">{i.details[0]}</p> : null}
      </div>
      <div className="flex gap-2">
        <Button size="sm" variant="ghost" onClick={onLeave} aria-label={`Leave ${i.title} as it is`}><X /> Leave it</Button>
        <Button size="sm" onClick={onDo} disabled={busy} aria-label={`${verb(i.rule)}: ${i.title}`}>{busy ? <Loader2 className="animate-spin" /> : <Check />} {verb(i.rule)}</Button>
      </div>
    </li>
  );
}

// ---- rules ----------------------------------------------------------------------------------------------
function AllAutomatic({ rules }: { rules: Rule[] }) {
  const a = useBrainActions();
  const [open, setOpen] = useState(false);
  if (rules.every((r) => r.mode === "auto")) return null;
  const change = rules.filter((r) => r.mode !== "auto");
  return (
    <>
      <Button variant="secondary" size="sm" onClick={() => setOpen(true)}><Sparkles /> Everything on automatic</Button>
      <ConfirmDialog open={open} onOpenChange={setOpen} title="Let the Brain work on its own?" confirmLabel="Turn on automatic" busy={a.settings.isPending}
        description="From the next check on, it does these without asking. Everything it does is in the log, and you can switch any of them back."
        diff={change.map((r) => ({ field: r.label, from: MODES.find((m) => m.value === r.mode)!.label, to: "Automatic" }))}
        onConfirm={() => a.settings.mutate({ mode_all: "auto" }, { onSuccess: () => { setOpen(false); toast.success("The Brain works on its own now"); } })} />
    </>
  );
}

function RuleCard({ r }: { r: Rule }) {
  const a = useBrainActions();
  const [open, setOpen] = useState(false);
  const [auto, setAuto] = useState(false);
  const Icon = RULE_ICON[r.id] ?? Sparkles;
  const setMode = (mode: Mode) => {
    if (mode === r.mode) return;
    if (mode === "auto" && r.destructive) { setAuto(true); return; }
    const old = r.mode;
    a.rule.mutate({ id: r.id, mode }, { onSuccess: () => toast.success(`${r.label}: ${MODES.find((m) => m.value === mode)!.label}`, { action: { label: "Undo", onClick: () => a.rule.mutate({ id: r.id, mode: old }) } }) });
  };
  return (
    <li>
      <Card className="p-4">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-3">
          <span className={cn("grid size-9 shrink-0 place-items-center rounded-xl border border-border bg-bg-subtle", r.mode === "off" ? "text-faint" : "text-fg")}><Icon className="size-[18px]" /></span>
          <div className="min-w-0 flex-1 basis-64">
            <h3 className="text-sm font-semibold">{r.label}</h3>
            <p className="mt-0.5 text-[13px] text-muted">{r.summary}</p>
            {r.read_only.length > 0 && r.mode !== "off" && <p className="mt-1 flex items-center gap-1.5 text-xs text-warn"><TriangleAlert className="size-3.5" />{r.read_only.join(", ")} {r.read_only.length === 1 ? "is" : "are"} read-only and won't be changed.</p>}
          </div>
          <div className="flex items-center gap-2">
            <Segmented label={r.label} value={r.mode} onChange={setMode} options={MODES} />
            {r.fields.length > 0 ? <Button size="icon-sm" variant="ghost" onClick={() => setOpen((v) => !v)} aria-expanded={open} aria-label={`Settings for ${r.label}`}><ChevronDown className={cn("transition-transform", open && "rotate-180")} /></Button>
              : <span className="size-8 shrink-0" aria-hidden />}
          </div>
        </div>
        {open && <RuleSettings key={JSON.stringify(r.params)} r={r} />}
      </Card>
      <ConfirmDialog open={auto} onOpenChange={setAuto} title={`${r.label} automatically?`} confirmLabel="Turn on automatic" busy={a.rule.isPending}
        description={<>{r.summary} It does this without asking from the next check on, and logs every one.</>}
        diff={[{ field: r.label, from: MODES.find((m) => m.value === r.mode)!.label, to: "Automatic" }]}
        onConfirm={() => a.rule.mutate({ id: r.id, mode: "auto" }, { onSuccess: () => { setAuto(false); toast.success(`${r.label}: Automatic`); } })} />
    </li>
  );
}

function RuleSettings({ r }: { r: Rule }) {
  const a = useBrainActions();
  const [v, setV] = useState<Record<string, ParamValue>>(r.params);
  const dirty = JSON.stringify(v) !== JSON.stringify(r.params);
  const bad = (k: string) => { const f = r.fields.find((x) => x.key === k)!; const n = v[k]; return f.type === "number" && (typeof n !== "number" || Number.isNaN(n) || n < f.min || n > f.max); };
  const save = () => a.rule.mutate({ id: r.id, params: v }, { onSuccess: () => { toast.success("Saved", { description: "Suggestions follow the new settings." }); if (r.mode === "ask") a.run.mutate(r.id); } });
  return (
    <form className="mt-4 border-t border-border pt-4" onSubmit={(e) => { e.preventDefault(); if (!r.fields.some((f) => bad(f.key))) save(); }} noValidate>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {r.fields.map((f) => {
          const id = `${r.id}-${f.key}`;
          if (f.type === "bool") return (
            <div key={f.key} className="flex items-start justify-between gap-4">
              <div><Label htmlFor={id}>{f.label}</Label>{f.help && <p className="mt-0.5 text-xs text-faint">{f.help}</p>}</div>
              <Switch id={id} checked={!!v[f.key]} onCheckedChange={(x) => setV({ ...v, [f.key]: x })} />
            </div>
          );
          return (
            <div key={f.key} className="space-y-1.5">
              <Label htmlFor={id}>{f.label}</Label>
              {f.type === "select" ? (
                <Select id={id} value={String(v[f.key])} onChange={(e) => setV({ ...v, [f.key]: e.target.value })}>{f.options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</Select>
              ) : (
                <div className="flex items-center gap-2"><Input id={id} type="number" min={f.min} max={f.max} step={f.step} invalid={bad(f.key)} value={Number.isNaN(v[f.key]) ? "" : String(v[f.key])} onChange={(e) => setV({ ...v, [f.key]: e.target.valueAsNumber })} className="w-28 tabular" />{f.unit && <span className="text-sm text-muted">{f.unit}</span>}</div>
              )}
              {bad(f.key) ? <p className="text-xs text-err" role="alert">Enter a number from {f.min} to {f.max}</p> : f.help ? <p className="text-xs text-faint">{f.help}</p> : null}
            </div>
          );
        })}
      </div>
      <div className="mt-4 flex justify-end gap-2">
        <Button size="sm" variant="ghost" type="button" disabled={!dirty} onClick={() => setV(r.params)}>Cancel</Button>
        <Button size="sm" variant="primary" type="submit" disabled={!dirty || a.rule.isPending || r.fields.some((f) => bad(f.key))}>Save</Button>
      </div>
    </form>
  );
}

function NeedsApps({ rules }: { rules: Rule[] }) {
  const meta = useConnectorMap();
  const name = (t: string) => meta[t]?.name ?? t;
  return (
    <section aria-labelledby="needs" className="space-y-3">
      <div><h2 id="needs" className="text-base font-semibold">With one more app</h2><p className="text-sm text-muted">The Brain can also do these once you connect what they need.</p></div>
      <ul className="grid gap-3 sm:grid-cols-2">
        {rules.map((r) => {
          const Icon = RULE_ICON[r.id] ?? Sparkles;
          return (
            <li key={r.id} className="flex items-start gap-3 rounded-2xl border border-dashed border-border-strong p-4">
              <Icon className="mt-0.5 size-[18px] shrink-0 text-faint" />
              <div className="min-w-0 flex-1"><h3 className="text-sm font-medium">{r.label}</h3><p className="mt-0.5 text-[13px] text-muted">{r.summary}</p>
                <Link to={`/settings/integrations?add=${r.needs[0][0]}`} className="mt-2 inline-flex items-center gap-1 text-xs text-muted hover:text-fg"><Plus className="size-3" />Add {r.needs.map((g) => g.map(name).join(" or ")).join(", and ")}</Link></div>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function Protect({ v }: { v: BrainState["protect"] }) {
  const a = useBrainActions();
  const start = { tags: v.tags.join(", "), categories: v.categories.join(", "), trackers: v.trackers.join(", ") };
  const [f, setF] = useState(start);
  const dirty = JSON.stringify(f) !== JSON.stringify(start);
  const list = (s: string) => s.split(",").map((x) => x.trim()).filter(Boolean);
  return (
    <Card className="p-5">
      <h2 className="flex items-center gap-2 text-sm font-semibold"><ShieldCheck className="size-4 text-ok" /> Never touch</h2>
      <p className="mt-1 text-sm text-muted">Torrents that match any of these are never removed or replaced. Separate several with commas.</p>
      <form className="mt-4 space-y-4" onSubmit={(e) => { e.preventDefault(); a.settings.mutate({ tags: list(f.tags), categories: list(f.categories), trackers: list(f.trackers) }, { onSuccess: () => toast.success("Saved") }); }}>
        <div className="grid gap-4 sm:grid-cols-3">
          {([["tags", "qBittorrent tags", "keep"], ["categories", "Categories", "manual"], ["trackers", "Trackers", "tracker.example"]] as const).map(([k, label, ph]) => (
            <div key={k} className="space-y-1.5"><Label htmlFor={`protect-${k}`}>{label}</Label><Input id={`protect-${k}`} value={f[k]} placeholder={ph} onChange={(e) => setF({ ...f, [k]: e.target.value })} /></div>
          ))}
        </div>
        <div className="flex justify-end"><Button size="sm" variant="primary" type="submit" disabled={!dirty || a.settings.isPending}>Save</Button></div>
      </form>
    </Card>
  );
}

export function RulePill({ d }: { d: Decision }) {
  return d.status === "failed" ? <Pill tone="err">Failed</Pill> : d.status === "dismissed" ? <Pill>Left alone</Pill> : <Pill tone="ok">Done</Pill>;
}
