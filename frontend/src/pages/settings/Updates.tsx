import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { ArrowUpCircle, CheckCircle2, ExternalLink, Info, Loader2, PlugZap, RefreshCw, TriangleAlert, XCircle } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { appErr } from "@/lib/apps";
import { UPDATE_KEY, useUpdateStatus, waitForVersion, type UpdateStatus } from "@/lib/updates";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Switch } from "@/components/ui/switch";
import { Skeleton } from "@/components/ui/skeleton";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Pill } from "@/components/widgets/primitives";
import { timeAgo } from "@/lib/utils";

const DONE_KEY = "arrhub:updated-to";
const COMPOSE = `services:
  arrhub:
    labels:
      - com.centurylinklabs.watchtower.enable=true
  watchtower:
    image: nickfedor/watchtower:latest
    profiles: ["updater"]
    restart: unless-stopped
    command: --http-api-endpoints update --label-enable --cleanup
    environment:
      - WATCHTOWER_HTTP_API_TOKEN=\${WATCHTOWER_HTTP_API_TOKEN}
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock`;

/** The update this page waits for; `id` once ArrHub has confirmed it. */
type Waiting = { from: string; to: string | null; id?: string };

export function UpdatesSettings() {
  const q = useUpdateStatus();
  const qc = useQueryClient();
  const [waiting, setWaiting] = useState<Waiting | null>(null);
  useEffect(() => {
    const v = sessionStorage.getItem(DONE_KEY);
    if (v) { sessionStorage.removeItem(DONE_KEY); toast.success(`ArrHub updated to ${v}`); }
  }, []);
  const pending = q.data?.pending;
  useEffect(() => { if (pending && waiting?.id !== pending.started_at) setWaiting({ from: pending.from, to: pending.to, id: pending.started_at }); }, [pending, waiting]);
  const start = (w: Waiting) => { setWaiting(w); qc.invalidateQueries({ queryKey: UPDATE_KEY }); };
  // forget the attempt before asking again, or this window would open again at once
  const giveUp = () => { qc.setQueryData<UpdateStatus>(UPDATE_KEY, (d) => d && { ...d, pending: null }); setWaiting(null); qc.invalidateQueries({ queryKey: UPDATE_KEY }); };
  const set = (d: UpdateStatus) => qc.setQueryData(UPDATE_KEY, d);
  const check = useMutation({
    mutationFn: () => api<UpdateStatus>("/api/system/update/check", { method: "POST" }),
    onSuccess: (d) => { set(d); if (d.error) toast.error("Update check didn't finish", { description: d.error }); else toast.success(d.update_available ? `ArrHub ${d.latest} is available` : "ArrHub is up to date"); },
    onError: (e) => toast.error("Update check failed", { description: appErr(e) }),
  });
  const settings = useMutation({
    mutationFn: (b: Partial<Pick<UpdateStatus, "auto_check" | "allow_apply">>) => api<UpdateStatus>("/api/system/update/settings", { method: "PUT", json: b }),
    onSuccess: (d) => { set(d); toast.success("Saved"); },
    onError: (e) => toast.error("Couldn't save", { description: appErr(e) }),
  });
  if (q.isLoading) return <Skeleton className="h-72 rounded-2xl" />;
  if (!q.data) return <Card className="p-6 text-sm text-err">{appErr(q.error)}</Card>;
  const d = q.data;
  return (
    <div className="space-y-6">
      <Card className="p-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold">ArrHub version</h2>
            <p className="mt-1 text-sm text-muted">
              Running <strong className="text-fg" data-testid="current-version">{d.dev ? "a development build" : d.current}</strong>
              {d.checked_at && <> · checked {timeAgo(d.checked_at)}</>}
            </p>
          </div>
          <Button onClick={() => check.mutate()} disabled={check.isPending}>{check.isPending ? <Loader2 className="animate-spin" /> : <RefreshCw />} Check now</Button>
        </div>
        <div className="mt-4" role="status">
          {d.update_available ? <Pill tone="info"><ArrowUpCircle className="size-3" />Update available: {d.latest}</Pill>
            : d.dev && d.latest ? <Pill tone="muted"><Info className="size-3" />Latest release: {d.latest}</Pill>
            : d.latest ? <Pill tone="ok"><CheckCircle2 className="size-3" />Up to date</Pill>
            : <Pill tone="muted"><Info className="size-3" />No release information yet</Pill>}
        </div>
        {d.error && <p className="mt-3 flex items-start gap-2 text-sm text-warn"><TriangleAlert className="mt-0.5 size-4 shrink-0" />{d.error}</p>}
        {d.dev && <p className="mt-3 text-sm text-muted">This copy was built from source, so ArrHub can't tell which release it matches. Switching to the published image (see below) gives you version numbers and update notices.</p>}
        {d.last && (
          <p className="mt-3 flex items-start gap-2 text-sm">
            {d.last.ok ? <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-ok" /> : <XCircle className="mt-0.5 size-4 shrink-0 text-err" />}
            {d.last.ok ? `Updated from ${d.last.from} to ${d.last.to} ${timeAgo(d.last.at)}.` : `The update to ${d.last.to} didn't happen: ${d.last.error}`}
          </p>
        )}
        {d.release && (d.update_available || d.dev) && (
          <div className="mt-4 rounded-xl border border-border p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="font-medium">{d.release.name}</h3>
              <span className="text-xs text-muted">{d.release.published_at && `Released ${timeAgo(d.release.published_at)}`}
                {d.release.url && <> · <a className="inline-flex items-center gap-0.5 text-info hover:underline" href={d.release.url} target="_blank" rel="noreferrer">GitHub <ExternalLink className="size-3" /></a></>}</span>
            </div>
            <pre className="mt-2 max-h-64 overflow-y-auto whitespace-pre-wrap font-sans text-sm text-muted scrollbar-thin" aria-label="Release notes">{d.release.notes || "No release notes."}</pre>
          </div>
        )}
        <label className="mt-5 flex items-center justify-between gap-3 text-sm">
          <span>Check for updates daily<span className="block text-xs text-muted">Asks GitHub for the latest release of {d.repo}. No data about your setup is sent.</span></span>
          <Switch checked={d.auto_check} onCheckedChange={(v) => settings.mutate({ auto_check: v })} />
        </label>
        <p className="mt-3 text-xs text-muted">New releases also appear in Notifications and go to your notification targets. Turn this off with the "ArrHub update available" rule in <Link className="text-info hover:underline" to="/settings/notifications">Notifications</Link>.</p>
      </Card>
      <ApplyCard d={d} onSaved={set} onStarted={start} settingsBusy={settings.isPending} setAllow={(v) => settings.mutate({ allow_apply: v })} />
      <Card className="p-6">
        <h2 className="text-base font-semibold">Update by hand</h2>
        <p className="mt-1 text-sm text-muted">Works with or without Watchtower. Run in ArrHub's folder on its LXC (your data in ./config and .env is kept):</p>
        <pre className="mt-3 overflow-x-auto rounded-xl border border-border bg-bg-subtle p-3 text-xs" dir="ltr">{"cd /opt/arrhub\ndocker compose pull\ndocker compose up -d"}</pre>
      </Card>
      {waiting && <WaitDialog from={waiting.from} to={waiting.to} dropped={!!waiting.id && !d.pending && d.current === waiting.from} onGiveUp={giveUp} />}
    </div>
  );
}

function ApplyCard({ d, onSaved, onStarted, settingsBusy, setAllow }: {
  d: UpdateStatus; onSaved: (d: UpdateStatus) => void; onStarted: (w: Waiting) => void; settingsBusy: boolean; setAllow: (v: boolean) => void;
}) {
  const [confirm, setConfirm] = useState(false);
  const [allowConfirm, setAllowConfirm] = useState(false);
  const test = useMutation({
    mutationFn: () => api<{ ok: boolean; message: string }>("/api/system/update/watchtower/test", { method: "POST" }),
    onSuccess: (r) => (r.ok ? toast.success(r.message) : toast.error("Watchtower check failed", { description: r.message })),
    onError: (e) => toast.error("Check failed", { description: appErr(e) }),
  });
  const apply = useMutation({
    mutationFn: () => api<{ started: boolean; from: string; to: string }>("/api/system/update/apply", { method: "POST" }),
    onSuccess: (r) => { setConfirm(false); onStarted({ from: r.from, to: r.to }); },
    onError: (e) => {
      setConfirm(false);
      // No answer at all: Watchtower restarted ArrHub before it could reply. Wait for it to come back.
      if (!(e instanceof ApiError) || e.status === 502 && !String(e.message).includes("Watchtower")) { onStarted({ from: d.current, to: d.latest }); return; }
      toast.error("Update didn't start", { description: appErr(e) });
      api<UpdateStatus>("/api/system/update").then(onSaved).catch(() => {});
    },
  });
  const can = d.allow_apply && d.watchtower.configured && (d.update_available || (d.dev && !!d.latest));
  return (
    <Card className="p-6">
      <h2 className="text-base font-semibold">Update from ArrHub</h2>
      <p className="mt-1 text-sm text-muted">Optional. A small <strong>Watchtower</strong> container next to ArrHub does the update: it pulls the new image and restarts ArrHub. ArrHub only asks it to; Watchtower holds the Docker access, and only for containers labelled for it.</p>
      <div className="mt-4 flex flex-wrap items-center gap-3 text-sm">
        {d.watchtower.configured ? <Pill tone="ok"><CheckCircle2 className="size-3" />Watchtower set up ({d.watchtower.host})</Pill> : <Pill tone="muted"><XCircle className="size-3" />Watchtower not set up</Pill>}
        {d.watchtower.configured && <Button size="sm" variant="ghost" onClick={() => test.mutate()} disabled={test.isPending}>{test.isPending ? <Loader2 className="animate-spin" /> : <PlugZap />} Test connection</Button>}
      </div>
      {!d.watchtower.configured && (
        <ol className="mt-4 list-decimal space-y-2 ps-5 text-sm text-muted">
          <li>Add a token to <code>.env</code>: <code className="text-fg">WATCHTOWER_HTTP_API_TOKEN=</code> followed by the output of <code>openssl rand -hex 32</code>.</li>
          <li>The bundled <code>docker-compose.yml</code> already has the Watchtower service (shown below). Start it with <code className="text-fg">docker compose --profile updater up -d</code>.</li>
          <li>Reload this page.</li>
        </ol>
      )}
      {!d.watchtower.configured && <pre className="mt-3 overflow-x-auto rounded-xl border border-border bg-bg-subtle p-3 text-xs" dir="ltr">{COMPOSE}</pre>}
      <label className="mt-5 flex items-center justify-between gap-3 text-sm">
        <span>Allow updating from ArrHub<span className="block text-xs text-muted">Off by default. When on, an Update now button appears here when a release is available.</span></span>
        <Switch checked={d.allow_apply} disabled={settingsBusy} onCheckedChange={(v) => (v ? setAllowConfirm(true) : setAllow(false))} />
      </label>
      {can && (
        <div className="mt-5 flex flex-wrap items-center gap-3">
          <Button variant="primary" onClick={() => setConfirm(true)}><ArrowUpCircle /> {d.dev ? `Switch to release ${d.latest}` : `Update now to ${d.latest}`}</Button>
          <span className="text-xs text-muted">ArrHub is unavailable for about a minute while it restarts.</span>
        </div>
      )}
      <ConfirmDialog open={allowConfirm} onOpenChange={setAllowConfirm} title="Allow updating ArrHub from the web UI?" confirmLabel="Allow"
        onConfirm={() => { setAllowConfirm(false); setAllow(true); }} diff={[{ field: "Update now button", from: "Off", to: "On" }]}
        description="Anyone signed in to ArrHub can then start an update. Updates only install published ArrHub releases." />
      <ConfirmDialog open={confirm} onOpenChange={setConfirm} busy={apply.isPending} title={`Update ArrHub to ${d.latest}?`} confirmLabel="Update now"
        onConfirm={() => apply.mutate()} diff={[{ field: "Version", from: d.dev ? "development build" : d.current, to: d.latest ?? "" }]}
        description={<>Watchtower downloads the new image and restarts ArrHub; this page reconnects by itself. Your settings and data are kept. If you want a copy first, <Link className="text-info hover:underline" to="/settings/backup">export your settings</Link>.</>} />
    </Card>
  );
}

function WaitDialog({ from, to, dropped, onGiveUp }: { from: string; to: string | null; dropped: boolean; onGiveUp: () => void }) {
  const [timedOut, setTimedOut] = useState(false);
  const failed = timedOut || dropped; // ArrHub gave up on it, or it never answered
  const ctl = useRef<AbortController | null>(null);
  useEffect(() => {
    const c = new AbortController(); ctl.current = c;
    waitForVersion(to, from, c.signal)
      .then((v) => { sessionStorage.setItem(DONE_KEY, v); window.location.reload(); })
      .catch(() => { if (!c.signal.aborted) setTimedOut(true); });
    return () => c.abort();
  }, [from, to]);
  return (
    <Dialog open onOpenChange={() => {}}>
      <DialogContent title={failed ? "ArrHub hasn't come back on the new version" : `Updating ArrHub to ${to ?? "the latest release"}…`} hideClose className="max-w-md"
        description={failed ? "It's been 10 minutes. Check Watchtower's log on the LXC (docker logs watchtower), or update by hand." : "Watchtower is downloading the new image and restarting ArrHub. This page reloads when it's back."}>
        <div className="flex items-center gap-3 px-6 pb-6 pt-3 text-sm" role="status">
          {failed ? <><XCircle className="size-5 text-err" /> <span className="flex-1">Still on {from}.</span><Button onClick={() => { ctl.current?.abort(); onGiveUp(); }}>Close</Button></>
            : <><Loader2 className="size-5 animate-spin text-info" /> Waiting for ArrHub to restart…</>}
        </div>
      </DialogContent>
    </Dialog>
  );
}
