import { useEffect, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { CheckCircle2, ExternalLink, Loader2, RefreshCw, TriangleAlert } from "lucide-react";
import { api } from "@/lib/api";
import { appErr } from "@/lib/apps";
import { discoverKey, useChoices, useDiscoverState, useSaveKey, type AddChoices, type DiscoverSettings, type Kind, type KindSettings } from "@/lib/discover";
import { EmptyState } from "@/components/States";
import { Pill } from "@/components/widgets/primitives";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Label } from "@/components/ui/label";
import { fieldId, SecretInput } from "@/components/ui/secret-input";
import { Segmented } from "@/components/ui/segmented";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { formatBytes } from "@/lib/utils";

const KEYS = {
  tmdb: { name: "TMDB", what: "Posters, trending titles, search and TMDB lists.", label: "API key or read access token", url: "https://www.themoviedb.org/settings/api",
    where: "Free: sign in to TMDB, then Settings → API." },
  trakt: { name: "Trakt", what: "Trakt lists, watchlists and charts.", label: "Client ID", url: "https://trakt.tv/oauth/applications/new",
    where: "Free: create an app on Trakt (any name, redirect urn:ietf:wg:oauth:2.0:oob) and copy its Client ID. Only public lists and profiles can be read." },
} as const;

export function KeyForm({ name, onDone }: { name: "tmdb" | "trakt"; onDone?: () => void }) {
  const k = KEYS[name];
  const [value, setValue] = useState("");
  const save = useSaveKey();
  const id = fieldId("catalog", name);
  return (
    <form className="space-y-1.5" onSubmit={(e) => { e.preventDefault(); if (value.trim()) save.mutate({ name, value: value.trim() }, { onSuccess: () => { setValue(""); onDone?.(); } }); }}>
      <Label htmlFor={id}>{k.name} {k.label}</Label>
      <div className="flex gap-2">
        <SecretInput id={id} value={value} onChange={(e) => { setValue(e.target.value); save.reset(); }} invalid={save.isError} className="font-mono" />
        <Button type="submit" variant="primary" disabled={!value.trim() || save.isPending}>{save.isPending && <Loader2 className="animate-spin" />} Connect</Button>
      </div>
      {save.isError ? <p className="text-xs text-err" role="alert">{appErr(save.error)}</p>
        : <p className="text-xs text-faint">{k.where} <a href={k.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-0.5 text-muted underline underline-offset-2 hover:text-fg">Get one <ExternalLink className="size-3" /></a></p>}
    </form>
  );
}

function KeyCard({ name, set }: { name: "tmdb" | "trakt"; set: boolean }) {
  const [change, setChange] = useState(false);
  const [remove, setRemove] = useState(false);
  const save = useSaveKey();
  const k = KEYS[name];
  return (
    <Card className="p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div><h2 className="text-sm font-semibold">{k.name}</h2><p className="mt-1 text-sm text-muted">{k.what}</p></div>
        {set && <Pill tone="ok"><CheckCircle2 className="size-3" />Connected</Pill>}
      </div>
      {set && !change ? (
        <div className="mt-4 flex gap-2"><Button size="sm" onClick={() => setChange(true)}>Replace key</Button><Button size="sm" variant="ghost" onClick={() => setRemove(true)}>Remove</Button></div>
      ) : <div className="mt-4"><KeyForm name={name} onDone={() => setChange(false)} /></div>}
      <ConfirmDialog open={remove} onOpenChange={setRemove} title={`Remove the ${k.name} key?`} confirmLabel="Remove key" destructive busy={save.isPending}
        description={name === "tmdb" ? "Discover falls back to Seerr if you have it. TMDB lists stop syncing until you add a key again." : "Trakt lists stop syncing until you add a key again."}
        onConfirm={() => save.mutate({ name, value: "" }, { onSuccess: () => setRemove(false), onError: (e) => toast.error("Couldn't remove the key", { description: appErr(e) }) })} />
    </Card>
  );
}

export function DiscoverSettingsTab() {
  const st = useDiscoverState();
  const choices = useChoices();
  const qc = useQueryClient();
  const [f, setF] = useState<DiscoverSettings | null>(null);
  useEffect(() => { if (st.data) setF((cur) => cur ?? st.data.settings); }, [st.data]);
  const save = useMutation({
    mutationFn: (v: DiscoverSettings) => api("/api/discover/settings", { method: "PUT", json: v }),
    onSuccess: () => { toast.success("Request settings saved"); void qc.invalidateQueries({ queryKey: discoverKey }); },
    onError: (e) => toast.error("Couldn't save", { description: appErr(e) }),
  });
  if (st.isError) return <EmptyState icon={TriangleAlert} title="Couldn't load the settings" action={<Button onClick={() => st.refetch()}><RefreshCw /> Retry</Button>}>{appErr(st.error)}</EmptyState>;
  if (!st.data || !f) return <div className="space-y-4"><Skeleton className="h-40 rounded-2xl" /><Skeleton className="h-60 rounded-2xl" /></div>;
  const dirty = JSON.stringify(f) !== JSON.stringify(st.data.settings);
  const apps = choices.data?.apps ?? [];
  return (
    <div className="space-y-6">
      <div className="grid gap-4 lg:grid-cols-2"><KeyCard name="tmdb" set={st.data.keys.tmdb} /><KeyCard name="trakt" set={st.data.keys.trakt} /></div>
      <Card className="p-5">
        <h2 className="text-sm font-semibold">Where requests go</h2>
        <p className="mt-1 text-sm text-muted">{{ auto: "To Seerr if you have it, otherwise straight to Radarr and Sonarr.", seerr: "Always to Seerr, which applies its own approval rules, quality and folders.", direct: "Straight to Radarr and Sonarr, with the choices below." }[f.via]}</p>
        <Segmented className="mt-4 w-fit" label="Where requests go" value={f.via} onChange={(via) => setF({ ...f, via })} options={[{ value: "auto", label: "Automatic" }, { value: "seerr", label: "Seerr" }, { value: "direct", label: "Radarr and Sonarr" }]} />
        {f.via !== "seerr" && (choices.isLoading ? <Skeleton className="mt-5 h-40 rounded-xl" /> : (
          <div className="mt-5 grid gap-6 border-t border-border pt-5 lg:grid-cols-2">
            <KindForm kind="movie" v={f.movie} apps={apps} onChange={(movie) => setF({ ...f, movie })} />
            <KindForm kind="series" v={f.series} apps={apps} onChange={(series) => setF({ ...f, series })} />
          </div>
        ))}
        <div className="mt-5 flex items-center justify-end gap-3 border-t border-border pt-4">
          <span className="text-xs text-muted">{dirty ? "You have unsaved changes" : ""}</span>
          <Button variant="primary" disabled={!dirty || save.isPending} onClick={() => save.mutate(f)}>Save</Button>
        </div>
      </Card>
    </div>
  );
}

function KindForm({ kind, v, apps, onChange }: { kind: Kind; v: KindSettings; apps: AddChoices[]; onChange: (v: KindSettings) => void }) {
  const mine = apps.filter((a) => a.kind === kind);
  const app = mine.find((a) => a.id === v.app) ?? mine[0];
  const what = kind === "movie" ? "Movies" : "Shows";
  if (!app) return <div><h3 className="text-sm font-medium">{what}</h3><p className="mt-1 text-sm text-muted">Add {kind === "movie" ? "Radarr" : "Sonarr"} to choose quality and folder.</p></div>;
  const id = (x: string) => `${kind}-${x}`;
  return (
    <fieldset className="space-y-3">
      <legend className="text-sm font-medium">{what}</legend>
      {mine.length > 1 && <div className="space-y-1.5"><Label htmlFor={id("app")}>Send to</Label>
        <Select id={id("app")} value={app.id} onChange={(e) => onChange({ ...v, app: Number(e.target.value), profile_id: null, root: null })}>{mine.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</Select></div>}
      <div className="space-y-1.5"><Label htmlFor={id("profile")}>Quality profile</Label>
        <Select id={id("profile")} value={v.profile_id ?? ""} onChange={(e) => onChange({ ...v, profile_id: Number(e.target.value) || null })}>
          <option value="">Most used ({app.profiles.find((p) => p.id === app.default_profile)?.name ?? "none"})</option>{app.profiles.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</Select></div>
      <div className="space-y-1.5"><Label htmlFor={id("root")}>Folder</Label>
        <Select id={id("root")} value={v.root ?? ""} onChange={(e) => onChange({ ...v, root: e.target.value || null })}>
          <option value="">Most used ({app.default_root ?? "none"})</option>{app.root_folders.map((r) => <option key={r.path} value={r.path}>{r.path}{r.free != null ? ` (${formatBytes(r.free, 0)} free)` : ""}</option>)}</Select></div>
      {kind === "movie" ? (
        <div className="space-y-1.5"><Label htmlFor={id("avail")}>Start looking when it's</Label>
          <Select id={id("avail")} value={v.availability} onChange={(e) => onChange({ ...v, availability: e.target.value })}>
            <option value="released">Released digitally or on disc</option><option value="inCinemas">In cinemas</option><option value="announced">Announced</option></Select></div>
      ) : (
        <div className="space-y-1.5"><Label htmlFor={id("monitor")}>Episodes to get</Label>
          <Select id={id("monitor")} value={v.monitor} onChange={(e) => onChange({ ...v, monitor: e.target.value })}>
            <option value="all">All episodes</option><option value="future">Only upcoming episodes</option><option value="firstSeason">First season</option><option value="latestSeason">Latest season</option><option value="pilot">Only the first episode</option></Select></div>
      )}
    </fieldset>
  );
}
