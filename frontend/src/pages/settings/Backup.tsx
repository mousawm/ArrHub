import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Download, FileLock2, Loader2, ShieldAlert, Upload, XCircle } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { ConfirmDialog, type DiffRow } from "@/components/ui/confirm-dialog";

const MIN_PASSPHRASE = 12;

interface Plan {
  integrations: { added: { name: string; type: string; address: string }[]; removed: { name: string; type: string; address: string }[];
    changed: { name: string; type: string; changes: { field: string; from: unknown; to: unknown }[] }[]; unchanged: number };
  settings: { field: string; change: string }[];
  preferences: string[];
  notification_targets: { added: { name: string }[]; removed: { name: string }[]; changed: { name: string }[]; unchanged: number };
  total: number;
}
interface Preview { created: string | null; counts: { integrations: number; notification_targets: number } | null; plan: Plan }

const errText = (e: unknown) => (e instanceof ApiError ? e.message : String(e));

export function BackupSettings() {
  return (
    <div className="space-y-6">
      <Card className="flex items-start gap-3 p-5 text-sm">
        <FileLock2 className="mt-0.5 size-5 shrink-0 text-info" />
        <p className="text-muted">An export holds <strong className="text-fg">everything</strong> ArrHub is configured with: every app with its address and API key, TRaSH choices, alert rules,
          notification targets, and your Home and sidebar layout. It's encrypted with a passphrase you choose (scrypt + AES-256-GCM). User accounts, sessions,
          the audit log and history are not included. Keep the passphrase somewhere safe: without it the file can't be opened.</p>
      </Card>
      <ExportCard />
      <ImportCard />
    </div>
  );
}

function ExportCard() {
  const [pp, setPp] = useState("");
  const [pp2, setPp2] = useState("");
  const [pw, setPw] = useState("");
  const [confirm, setConfirm] = useState(false);
  const ex = useMutation({
    mutationFn: async () => {
      const res = await fetch("/api/backup/export", {
        method: "POST", credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-Requested-With": "ArrHub", Accept: "application/octet-stream" },
        body: JSON.stringify({ password: pw, passphrase: pp }),
      });
      if (!res.ok) {
        const b = await res.json().catch(() => ({}));
        throw new Error(typeof b.detail === "string" ? b.detail : `${res.status} ${res.statusText}`);
      }
      const name = /filename="([^"]+)"/.exec(res.headers.get("content-disposition") ?? "")?.[1] ?? "arrhub-settings.arrhub";
      const url = URL.createObjectURL(await res.blob());
      const a = Object.assign(document.createElement("a"), { href: url, download: name });
      document.body.append(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 10_000);
      return name;
    },
    onSuccess: (name) => { setConfirm(false); setPw(""); setPp(""); setPp2(""); toast.success("Export downloaded", { description: name }); },
    onError: (e) => { setConfirm(false); toast.error("Couldn't export", { description: errText(e) }); },
  });
  const short = pp.length > 0 && pp.length < MIN_PASSPHRASE;
  const mismatch = pp2.length > 0 && pp !== pp2;
  const ok = pp.length >= MIN_PASSPHRASE && pp === pp2 && pw.length > 0;
  return (
    <Card className="p-6">
      <h2 className="text-base font-semibold">Export settings</h2>
      <form className="mt-4 grid max-w-md gap-3 text-sm" onSubmit={(e) => { e.preventDefault(); if (ok) setConfirm(true); }}>
        <label><span className="font-medium">Passphrase for the file</span>
          <Input className="mt-1" type="password" autoComplete="new-password" value={pp} onChange={(e) => setPp(e.target.value)} invalid={short} aria-describedby="pp-help" />
          <span id="pp-help" className="mt-1 block text-xs text-faint">At least {MIN_PASSPHRASE} characters. A few random words work well.</span></label>
        <label><span className="font-medium">Repeat the passphrase</span>
          <Input className="mt-1" type="password" autoComplete="new-password" value={pp2} onChange={(e) => setPp2(e.target.value)} invalid={mismatch} />
          {mismatch && <span className="mt-1 block text-xs text-err">The passphrases don't match.</span>}</label>
        <label><span className="font-medium">Your ArrHub password</span>
          <Input className="mt-1" type="password" autoComplete="current-password" value={pw} onChange={(e) => setPw(e.target.value)} />
          <span className="mt-1 block text-xs text-faint">The file contains every API key, so ArrHub asks you to confirm it's you.</span></label>
        <div><Button type="submit" variant="primary" disabled={!ok}><Download /> Export…</Button></div>
      </form>
      <ConfirmDialog open={confirm} onOpenChange={setConfirm} busy={ex.isPending} title="Download an encrypted export?" confirmLabel="Download" onConfirm={() => ex.mutate()}
        description="Anyone with this file and its passphrase can read all your app API keys. Store it like a password." />
    </Card>
  );
}

function ImportCard() {
  const qc = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [pp, setPp] = useState("");
  const [pw, setPw] = useState("");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [confirm, setConfirm] = useState(false);
  const form = (extra: Record<string, string> = {}) => {
    const f = new FormData();
    f.append("file", file!); f.append("passphrase", pp);
    for (const [k, v] of Object.entries(extra)) f.append(k, v);
    return f;
  };
  const check = useMutation({
    mutationFn: () => api<Preview>("/api/backup/import/preview", { method: "POST", body: form() }),
    onSuccess: setPreview,
    onError: () => setPreview(null),
  });
  const apply = useMutation({
    mutationFn: () => api<{ total: number; removed: number }>("/api/backup/import/apply", { method: "POST", body: form({ password: pw }) }),
    onSuccess: (r) => {
      setConfirm(false); setPreview(null); setPw(""); setPp(""); setFile(null);
      toast.success("Settings restored", { description: `${r.total} change${r.total === 1 ? "" : "s"} applied.` });
      qc.invalidateQueries();
    },
    onError: (e) => toast.error("Couldn't import", { description: errText(e) }),
  });
  const p = preview?.plan;
  const diff: DiffRow[] = p ? [
    ...p.integrations.added.map((i) => ({ field: `App: ${i.name}`, from: "(not set up)", to: `Added (${i.type}, ${i.address})` })),
    ...p.integrations.removed.map((i) => ({ field: `App: ${i.name}`, from: `${i.type}, ${i.address}`, to: "Removed" })),
    ...p.integrations.changed.flatMap((i) => i.changes.map((c) => ({ field: `${i.name}: ${c.field.replace(/_/g, " ")}`, from: String(c.from ?? "(empty)"), to: String(c.to ?? "(empty)") }))),
    ...p.settings.map((s) => ({ field: s.field, from: s.change === "added" ? "(not set)" : "Current", to: s.change === "removed" ? "Removed" : "From file" })),
    ...p.preferences.map((k) => ({ field: `Your ${k}`, from: "Current", to: "From file" })),
    ...p.notification_targets.added.map((t) => ({ field: `Notify: ${t.name}`, from: "(none)", to: "Added" })),
    ...p.notification_targets.removed.map((t) => ({ field: `Notify: ${t.name}`, from: "Current", to: "Removed" })),
    ...p.notification_targets.changed.map((t) => ({ field: `Notify: ${t.name}`, from: "Current", to: "From file" })),
  ] : [];
  return (
    <Card className="p-6">
      <h2 className="text-base font-semibold">Import settings</h2>
      <p className="mt-1 text-sm text-muted">Restores an export. It replaces ArrHub's configuration with the file's: apps not in the file are removed. You'll see every change before anything is written.</p>
      <form className="mt-4 grid max-w-md gap-3 text-sm" onSubmit={(e) => { e.preventDefault(); if (file && pp) check.mutate(); }}>
        <label><span className="font-medium">Export file</span>
          <input type="file" accept=".arrhub,application/json,application/octet-stream" className="mt-1 block w-full text-sm file:me-3 file:rounded-lg file:border file:border-border file:bg-card file:px-3 file:py-1.5 file:text-sm"
            onChange={(e) => { setFile(e.target.files?.[0] ?? null); setPreview(null); check.reset(); }} /></label>
        <label><span className="font-medium">Passphrase</span>
          <Input className="mt-1" type="password" autoComplete="off" value={pp} onChange={(e) => { setPp(e.target.value); setPreview(null); }} /></label>
        <div><Button type="submit" disabled={!file || !pp || check.isPending}>{check.isPending ? <Loader2 className="animate-spin" /> : <Upload />} Check file</Button></div>
        {check.isError && <p role="alert" className="flex items-start gap-2 text-err"><XCircle className="mt-0.5 size-4 shrink-0" />{errText(check.error)}</p>}
      </form>
      {preview && p && (
        <div className="mt-5 space-y-3 rounded-xl border border-border p-4 text-sm" aria-label="Import preview">
          <p>File from {preview.created ? new Date(preview.created).toLocaleString() : "an unknown date"}: {preview.counts?.integrations ?? 0} apps, {preview.counts?.notification_targets ?? 0} notification targets.</p>
          {p.total === 0 ? <p className="text-muted">Nothing would change: ArrHub already matches this file.</p> : (
            <>
              <p><strong>{p.total}</strong> change{p.total === 1 ? "" : "s"}: {p.integrations.added.length} app{p.integrations.added.length === 1 ? "" : "s"} added,{" "}
                {p.integrations.changed.length} changed, {p.integrations.removed.length} removed; {p.settings.length + p.preferences.length} setting{p.settings.length + p.preferences.length === 1 ? "" : "s"};{" "}
                {p.notification_targets.added.length + p.notification_targets.changed.length + p.notification_targets.removed.length} notification target change{p.notification_targets.added.length + p.notification_targets.changed.length + p.notification_targets.removed.length === 1 ? "" : "s"}.</p>
              {p.integrations.removed.length > 0 && <p className="flex items-start gap-2 text-warn"><ShieldAlert className="mt-0.5 size-4 shrink-0" />
                Removed: {p.integrations.removed.map((i) => i.name).join(", ")}. Their alerts and TRaSH choices go too.</p>}
              <label className="block"><span className="font-medium">Your ArrHub password</span>
                <Input className="mt-1 max-w-sm" type="password" autoComplete="current-password" value={pw} onChange={(e) => setPw(e.target.value)} /></label>
              <Button variant="primary" disabled={!pw} onClick={() => setConfirm(true)}>Review and restore…</Button>
            </>
          )}
        </div>
      )}
      <ConfirmDialog open={confirm} onOpenChange={setConfirm} busy={apply.isPending} wide destructive={!!p?.integrations.removed.length}
        title={`Restore ${p?.total ?? 0} change${p?.total === 1 ? "" : "s"} from the file?`} confirmLabel="Restore" onConfirm={() => apply.mutate()} diff={diff}
        description="API keys and tokens are replaced with the file's (values aren't shown). This can't be undone, so export first if you might want today's setup back." />
    </Card>
  );
}
