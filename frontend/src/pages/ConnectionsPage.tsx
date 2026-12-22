import { useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { ArrowRight, CheckCircle2, CircleMinus, CircleSlash, KeyRound, Loader2, Plus, Radar, RefreshCw, TriangleAlert, Unplug, Wand2 } from "lucide-react";
import { foundKey, openFinds, useAdopt, useConnect, useFix, useRefreshConnect, useScan, type ConnectState, type FoundApp, type WireLink } from "@/lib/connect";
import { appErr } from "@/lib/apps";
import { useConnectorMap, useIntegrations } from "@/lib/queries";
import { AppIcon } from "@/components/AppIcon";
import { EmptyState } from "@/components/States";
import { Pill } from "@/components/widgets/primitives";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import { IntegrationForm } from "./settings/IntegrationForm";

const KIND: Record<WireLink["kind"], { label: string; what: string }> = {
  indexers: { label: "Indexers", what: "Prowlarr hands its indexers to Sonarr and Radarr, so you set them up once." },
  downloads: { label: "Downloads", what: "Sonarr and Radarr send what they find to your download clients." },
  requests: { label: "Requests", what: "Seerr passes approved requests on." },
  subtitles: { label: "Subtitles", what: "Bazarr finds subtitles for what Sonarr and Radarr import." },
  translation: { label: "Translation", what: "Lingarr translates subtitles when a language can't be found." },
  hardlinks: { label: "Disk space", what: "With hardlinks, a file that's still seeding doesn't take up space twice." },
};

/** Connections (D44): find your apps, add them, and connect them to each other. */
export function ConnectionsPage() {
  const q = useConnect();
  const refresh = useRefreshConnect();
  const meta = useConnectorMap();
  const integrations = useIntegrations().data ?? [];
  const [form, setForm] = useState<FoundApp | { type: string } | null>(null);
  const close = () => { setForm(null); void refresh(); };
  const m = form ? meta[form.type] : undefined;
  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Connections</h1>
          <p className="mt-1 text-sm text-muted">Find your apps, add them, and make sure they all work together.</p>
        </div>
        <Button size="sm" variant="ghost" onClick={() => q.refetch()} disabled={q.isFetching}><RefreshCw className={cn(q.isFetching && "animate-spin")} /> Check again</Button>
      </div>
      {q.isLoading ? <><Skeleton className="h-40 rounded-2xl" /><Skeleton className="h-80 rounded-2xl" /></>
        : q.isError || !q.data ? <EmptyState icon={TriangleAlert} title="Couldn't check your connections" action={<Button onClick={() => q.refetch()}><RefreshCw /> Retry</Button>}>{appErr(q.error)}</EmptyState>
        : <><Finder d={q.data} onAdd={setForm} /><Wiring d={q.data} /><More d={q.data} onAdd={setForm} /></>}
      {form && m && (
        <IntegrationForm meta={m} open onOpenChange={(o) => { if (!o) close(); }} takenNames={integrations.map((i) => i.name)}
          prefill={"host" in form ? { host: form.host, port: String(form.port), use_https: form.https, url_base: form.path ? `/${form.path}` : "", ...(form.username ? { username: form.username } : {}) } : undefined} />
      )}
    </div>
  );
}

// ---- finding apps ------------------------------------------------------------------------------------
function Finder({ d, onAdd }: { d: ConnectState; onAdd: (f: FoundApp) => void }) {
  const scan = useScan();
  const adopt = useAdopt();
  const [where, setWhere] = useState(d.targets.join(", "));
  const have = useIntegrations().data ?? [];
  const open = openFinds(scan.data?.found ?? [], d.learned, have);
  const ready = open.filter((f) => f.ready);
  const take = async (list: FoundApp[]) => {
    for (const f of list) {
      try {
        const row = await adopt.mutateAsync(f);
        toast.success(`${row.name} added`, { description: `Using the key ${f.source!.name} already has.` });
      } catch (e) { toast.error(`Couldn't add ${f.name}`, { description: appErr(e) }); }
    }
  };
  return (
    <Card className="p-5">
      <h2 className="text-base font-semibold">Find my apps</h2>
      <p className="mt-1 text-sm text-muted">ArrHub looks for known apps on your own network. It only opens their start pages, and never sends a password.</p>
      <form className="mt-4 flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); scan.mutate(where.split(/[\s,]+/).filter(Boolean)); }}>
        <div className="min-w-0 flex-1 basis-64 space-y-1.5">
          <Label htmlFor="scan-where">Where to look</Label>
          <Input id="scan-where" value={where} onChange={(e) => { setWhere(e.target.value); scan.reset(); }} placeholder="192.168.1.0/24 or 192.168.1.20" invalid={scan.isError} />
        </div>
        <Button type="submit" variant="primary" disabled={scan.isPending}>{scan.isPending ? <Loader2 className="animate-spin" /> : <Radar />} {scan.isPending ? "Looking…" : "Find my apps"}</Button>
      </form>
      {scan.isError ? <p className="mt-1.5 text-xs text-err" role="alert">{appErr(scan.error)}</p>
        : <p className="mt-1.5 text-xs text-faint">An address or a whole network, several separated by commas. {scan.isPending ? "A whole network takes about 15 seconds." : ""}</p>}
      {(open.length > 0 || scan.data) && (
        <div className="mt-4 border-t border-border pt-4" aria-live="polite">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-sm font-medium">{open.length ? `${open.length} app${open.length === 1 ? "" : "s"} you can add` : scan.data?.known || scan.data?.found.length ? "Everything found is already in ArrHub." : "Nothing found. Check the address, or add the app by hand below."}</p>
            {ready.length > 1 && <Button size="sm" onClick={() => void take(ready)} disabled={adopt.isPending}><Plus /> Add the {ready.length} that are ready</Button>}
          </div>
          <ul className="mt-2 divide-y divide-border">{open.map((f) => <Found key={foundKey(f)} f={f} busy={adopt.isPending} onAdopt={() => void take([f])} onAdd={() => onAdd(f)} />)}</ul>
        </div>
      )}
    </Card>
  );
}

function Found({ f, busy, onAdopt, onAdd }: { f: FoundApp; busy: boolean; onAdopt: () => void; onAdd: () => void }) {
  const m = useConnectorMap()[f.type];
  return (
    <li className="flex flex-wrap items-center gap-3 py-3">
      <AppIcon icon={m?.icon ?? ""} accent={m?.accent ?? ""} />
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium">{f.name}{!f.sure && <span className="font-normal text-faint"> (probably)</span>}</p>
        <p className="truncate text-xs text-faint tabular">{f.host}:{f.port}{f.source ? ` · known by ${f.source.name}` : ""}</p>
      </div>
      {f.ready ? (
        <><Pill tone="ok"><KeyRound className="size-3" />Key found</Pill><Button size="sm" variant="primary" onClick={onAdopt} disabled={busy} aria-label={`Add ${f.name} at ${f.host}`}><Plus /> Add</Button></>
      ) : <Button size="sm" onClick={onAdd} aria-label={`Set up ${f.name} at ${f.host}`}>Set up <ArrowRight className="rtl:rotate-180" /></Button>}
    </li>
  );
}

// ---- how they're connected -----------------------------------------------------------------------------
const STATE = {
  ok: { icon: CheckCircle2, label: "Connected", cls: "text-ok" }, missing: { icon: Unplug, label: "Not connected", cls: "text-err" },
  off: { icon: CircleMinus, label: "Off", cls: "text-warn" }, unknown: { icon: CircleSlash, label: "Can't tell", cls: "text-faint" },
};

function Wiring({ d }: { d: ConnectState }) {
  const fix = useFix();
  const [confirm, setConfirm] = useState<WireLink[] | null>(null);
  const broken = d.links.filter((l) => l.state !== "ok");
  const fixable = broken.filter((l) => l.fix);
  const kinds = (Object.keys(KIND) as WireLink["kind"][]).filter((k) => d.links.some((l) => l.kind === k));
  const go = (links: WireLink[]) => fix.mutate(links.map((l) => l.id), {
    onSuccess: ({ results }) => {
      const bad = results.filter((r) => !r.ok);
      if (bad.length) toast.error(`${bad.length} of ${results.length} couldn't be connected`, { description: bad.map((b) => b.message).join(" "), duration: 12_000 });
      else toast.success(results.length === 1 ? results[0].title : `${results.length} connections fixed`);
    },
    onError: (e) => toast.error("Couldn't connect them", { description: appErr(e) }),
    onSettled: () => setConfirm(null),
  });
  if (!d.links.length) {
    return <EmptyState icon={Unplug} title="Nothing to connect yet">{d.errors.length ? `Couldn't check ${d.errors.map((e) => e.name).join(", ")}.` : "Add Sonarr or Radarr and one more app. ArrHub then checks that they know each other, and connects them for you if they don't."}</EmptyState>;
  }
  return (
    <section aria-labelledby="wiring" className="space-y-3">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div><h2 id="wiring" className="text-base font-semibold">How they work together</h2>
          <p className="text-sm text-muted">{broken.length ? `${broken.length} of ${d.links.length} connections need attention.` : `All ${d.links.length} connections are in place.`}</p></div>
        {fixable.length > 1 && <Button variant="primary" size="sm" onClick={() => setConfirm(fixable)}><Wand2 /> Fix all {fixable.length}</Button>}
      </div>
      {d.errors.length > 0 && <p role="status" className="flex items-start gap-2 rounded-xl border border-warn/30 bg-warn/5 px-3 py-2 text-xs"><TriangleAlert className="mt-0.5 size-3.5 shrink-0 text-warn" /> Couldn't check {[...new Set(d.errors.map((e) => e.name))].join(", ")}; some connections aren't shown.</p>}
      <div className="grid items-start gap-4 lg:grid-cols-2">
        {kinds.map((k) => (
          <Card key={k} className="p-5">
            <h3 className="text-sm font-semibold">{KIND[k].label}</h3>
            <p className="mt-0.5 text-[13px] text-muted">{KIND[k].what}</p>
            <ul className="mt-2 divide-y divide-border">{d.links.filter((l) => l.kind === k).map((l) => <Wire key={l.id} l={l} onFix={() => setConfirm([l])} />)}</ul>
          </Card>
        ))}
      </div>
      <ConfirmDialog open={!!confirm} onOpenChange={(o) => { if (!o) setConfirm(null); }} busy={fix.isPending} title={confirm?.length === 1 ? `${confirm[0].fix}?` : `Fix ${confirm?.length ?? 0} connections?`} confirmLabel={fix.isPending ? "Connecting…" : confirm?.length === 1 ? "Connect" : "Fix all"}
        description="ArrHub changes the apps' own settings, using the addresses and keys you saved here. You can change them back in each app." onConfirm={() => confirm && go(confirm)}>
        {(confirm?.length ?? 0) > 1 && <ul className="space-y-1 text-sm">{confirm!.map((l) => <li key={l.id} className="flex items-start gap-2"><Wand2 className="mt-0.5 size-3.5 shrink-0 text-muted" />{l.fix}</li>)}</ul>}
      </ConfirmDialog>
    </section>
  );
}

function Wire({ l, onFix }: { l: WireLink; onFix: () => void }) {
  const meta = useConnectorMap();
  const st = STATE[l.state];
  const tile = (a: NonNullable<WireLink["to"]>) => (
    <Link to={`/app/${a.id}`} className="inline-flex min-w-0 items-center gap-1.5 hover:underline"><AppIcon icon={meta[a.type]?.icon ?? ""} accent={meta[a.type]?.accent ?? ""} size="sm" /><span className="truncate text-sm font-medium">{a.name}</span></Link>
  );
  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-2 py-3">
      <div className="min-w-0 flex-1 basis-56">
        <p className="flex min-w-0 items-center gap-2">{tile(l.from)}{l.to && <><ArrowRight aria-label="to" className="size-3.5 shrink-0 text-faint rtl:rotate-180" />{tile(l.to)}</>}</p>
        {(l.detail || l.blocked) && <p className="mt-1 text-xs text-muted">{l.detail}{l.detail && l.blocked ? ". " : ""}{l.state !== "ok" ? l.blocked : ""}</p>}
      </div>
      <span className={cn("flex items-center gap-1.5 text-xs font-medium", st.cls)}><st.icon className="size-4" />{l.kind === "hardlinks" && l.state === "ok" ? "On" : st.label}</span>
      {l.fix && <Button size="sm" onClick={onFix} aria-label={l.fix}><Wand2 /> {l.kind === "hardlinks" ? "Turn on" : "Connect"}</Button>}
    </li>
  );
}

function More({ d, onAdd }: { d: ConnectState; onAdd: (f: { type: string }) => void }) {
  const meta = useConnectorMap();
  if (!d.missing.length) return null;
  return (
    <section aria-labelledby="more" className="space-y-3">
      <div><h2 id="more" className="text-base font-semibold">Add by hand</h2><p className="text-sm text-muted">Apps you haven't connected yet.</p></div>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {d.missing.map((x) => (
          <Card key={x.type} className="flex items-center gap-3 p-4">
            <AppIcon icon={meta[x.type]?.icon ?? ""} accent={meta[x.type]?.accent ?? ""} />
            <div className="min-w-0 flex-1"><p className="text-sm font-semibold">{x.name}</p><p className="line-clamp-2 text-xs text-muted">{x.description}</p></div>
            <Button size="sm" onClick={() => onAdd({ type: x.type })} aria-label={`Add ${x.name}`}><Plus /> Add</Button>
          </Card>
        ))}
      </div>
    </section>
  );
}
