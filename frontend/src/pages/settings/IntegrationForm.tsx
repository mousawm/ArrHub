import { useEffect, useMemo, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { CheckCircle2, Eye, EyeOff, HelpCircle, Loader2, PlugZap, RotateCcw, ShieldAlert, XCircle } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { qk } from "@/lib/queries";
import type { ConnectorMeta, Integration, TestResult } from "@/lib/types";
import { AppIcon } from "@/components/AppIcon";
import { ERROR_LABEL } from "@/components/Status";
import { Button } from "@/components/ui/button";
import { ConfirmDialog, type DiffRow } from "@/components/ui/confirm-dialog";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { fieldId, NO_PASSWORD_MANAGER, SecretInput } from "@/components/ui/secret-input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { Tooltip } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";
import { Combobox } from "@/components/ui/combobox";
import { useHome } from "@/lib/home";

interface FormState {
  name: string; host: string; port: string; url_base: string; use_https: boolean; verify_tls: boolean;
  credentials: Record<string, string>; accent_color: string; poll_interval: string; options: Record<string, boolean>;
  proxmox_vmid: string; enabled: boolean;
}

function initial(meta: ConnectorMeta, existing: Integration | undefined, takenNames: string[]): FormState {
  if (existing) {
    const creds: Record<string, string> = {};
    for (const f of meta.fields) {
      const v = existing.credentials[f.key];
      creds[f.key] = typeof v === "string" ? v : "";
    }
    return {
      name: existing.name, host: existing.host, port: String(existing.port), url_base: existing.url_base,
      use_https: existing.use_https, verify_tls: existing.verify_tls, credentials: creds, accent_color: existing.accent_color ?? "",
      poll_interval: String(existing.poll_interval), options: { ...existing.options }, proxmox_vmid: existing.proxmox_vmid ?? "", enabled: existing.enabled,
    };
  }
  let name = meta.name;
  for (let n = 2; takenNames.includes(name); n++) name = `${meta.name} ${n}`;
  return {
    name, host: "", port: String(meta.default_port), url_base: meta.default_url_base, use_https: meta.default_https,
    verify_tls: meta.default_verify_tls, credentials: Object.fromEntries(meta.fields.map((f) => [f.key, ""])), accent_color: "",
    poll_interval: "30", options: Object.fromEntries([...meta.feature_toggles.map((t) => [t.key, t.default]), ["read_only", false]]),
    proxmox_vmid: "", enabled: true,
  };
}

function validate(f: FormState, meta: ConnectorMeta, existing?: Integration, takenNames: string[] = []) {
  const e: Record<string, string> = {};
  if (!f.name.trim()) e.name = "Give this integration a name";
  else if (takenNames.includes(f.name.trim())) e.name = "Another integration already uses this name";
  if (!f.host.trim()) e.host = "Enter the IP address or hostname of the app's LXC";
  else if (!/^(https?:\/\/)?[A-Za-z0-9.\-[\]:]+$/.test(f.host.trim())) e.host = "Only an IP or hostname, e.g. 192.168.1.20 (no path)";
  const port = Number(f.port);
  if (!Number.isInteger(port) || port < 1 || port > 65535) e.port = "Port must be 1–65535";
  const pi = Number(f.poll_interval);
  if (!Number.isInteger(pi) || pi < 10 || pi > 3600) e.poll_interval = "10–3600 seconds";
  if (f.accent_color && !/^#[0-9a-fA-F]{6}$/.test(f.accent_color)) e.accent_color = "Use a hex color like #0ea5e9";
  for (const fld of meta.fields) {
    const stored = existing && typeof existing.credentials[fld.key] === "object" && (existing.credentials[fld.key] as { set: boolean }).set;
    if (fld.required && !f.credentials[fld.key]?.trim() && !stored) e[`cred.${fld.key}`] = `${fld.label} is required`;
  }
  return e;
}

function payload(type: string, f: FormState) {
  return {
    type, name: f.name.trim(), host: f.host.trim(), port: Number(f.port), url_base: f.url_base.trim(), use_https: f.use_https,
    verify_tls: f.verify_tls, credentials: f.credentials, accent_color: f.accent_color || null, enabled: f.enabled,
    poll_interval: Number(f.poll_interval), options: f.options, proxmox_vmid: f.proxmox_vmid.trim() || null,
  };
}

/** Values already known for a new app (Connections found it), e.g. its address. `username` fills that credential. */
export type Prefill = Partial<Pick<FormState, "host" | "port" | "use_https" | "url_base">> & { username?: string };

export function IntegrationForm({ meta, existing, open, onOpenChange, takenNames, prefill }: {
  meta: ConnectorMeta; existing?: Integration; open: boolean; onOpenChange: (o: boolean) => void; takenNames: string[]; prefill?: Prefill;
}) {
  const otherNames = takenNames.filter((n) => n !== existing?.name);
  const start = useMemo(() => {
    const f = initial(meta, existing, otherNames);
    if (existing || !prefill) return f;
    const { username, ...rest } = prefill;
    return { ...f, ...rest, credentials: username && "username" in f.credentials ? { ...f.credentials, username } : f.credentials };
  }, [meta, existing]); // eslint-disable-line react-hooks/exhaustive-deps
  const [f, setF] = useState<FormState>(start);
  const [touched, setTouched] = useState<Record<string, boolean>>({});
  const [showSecret, setShowSecret] = useState<Record<string, boolean>>({});
  const [test, setTest] = useState<TestResult | null>(null);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [submitted, setSubmitted] = useState(false);
  const qc = useQueryClient();

  useEffect(() => { if (open) { setF(start); setTouched({}); setTest(null); setSubmitted(false); } }, [open, start]);

  const errors = validate(f, meta, existing, otherNames);
  const showErr = (k: string) => (touched[k] || submitted) && errors[k];
  const dirty = JSON.stringify(f) !== JSON.stringify(start);
  const set = <K extends keyof FormState>(k: K, v: FormState[K]) => { setF((s) => ({ ...s, [k]: v })); setTest(null); };
  const setCred = (k: string, v: string) => { setF((s) => ({ ...s, credentials: { ...s.credentials, [k]: v } })); setTest(null); };

  const testMut = useMutation({
    mutationFn: () => api<TestResult>("/api/integrations/test", { method: "POST", json: { ...payload(meta.type, f), id: existing?.id } }),
    onSuccess: setTest,
    onError: (e) => setTest({ ok: false, version: null, latency_ms: null, error_kind: "unknown", message: e.message, hint: "", details: {} }),
  });

  const saveMut = useMutation({
    mutationFn: () =>
      existing
        ? api<Integration>(`/api/integrations/${existing.id}`, { method: "PUT", json: payload(meta.type, f) })
        : api<Integration>("/api/integrations", { method: "POST", json: payload(meta.type, f) }),
    onSuccess: (row) => {
      qc.invalidateQueries({ queryKey: qk.integrations });
      toast.success(existing ? `${row.name} updated` : `${row.name} added`, {
        description: existing ? undefined : "It now appears in the sidebar and on Home.",
      });
      setConfirmOpen(false);
      onOpenChange(false);
    },
    onError: (e) => { setConfirmOpen(false); toast.error("Couldn't save", { description: e instanceof ApiError ? e.message : String(e) }); },
  });

  const diff: DiffRow[] = useMemo(() => {
    if (!existing) return [];
    const rows: DiffRow[] = [];
    const cmp = (field: string, a: unknown, b: unknown) => { if (String(a ?? "") !== String(b ?? "")) rows.push({ field, from: String(a ?? "") || "—", to: String(b ?? "") || "—" }); };
    cmp("Name", start.name, f.name); cmp("Host", start.host, f.host); cmp("Port", start.port, f.port); cmp("URL base", start.url_base, f.url_base);
    cmp("HTTPS", start.use_https ? "on" : "off", f.use_https ? "on" : "off"); cmp("Verify TLS", start.verify_tls ? "on" : "off", f.verify_tls ? "on" : "off");
    cmp("Accent", start.accent_color || "default", f.accent_color || "default"); cmp("Poll interval", `${start.poll_interval}s`, `${f.poll_interval}s`);
    cmp("Proxmox ID", start.proxmox_vmid, f.proxmox_vmid);
    for (const fld of meta.fields) {
      if (fld.secret) { if (f.credentials[fld.key]) rows.push({ field: fld.label, from: "••••••", to: "new value" }); }
      else cmp(fld.label, start.credentials[fld.key], f.credentials[fld.key]);
    }
    for (const t of [...meta.feature_toggles, { key: "read_only", label: "Read-only" }]) cmp(t.label, start.options[t.key] ? "on" : "off", f.options[t.key] ? "on" : "off");
    return rows;
  }, [existing, start, f, meta]);

  const onSave = () => {
    setSubmitted(true);
    if (Object.keys(errors).length) return;
    if (existing) setConfirmOpen(true);
    else saveMut.mutate();
  };

  const accent = f.accent_color && /^#[0-9a-fA-F]{6}$/.test(f.accent_color) ? f.accent_color : meta.accent;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent side="end" title={
        <span className="flex items-center gap-3"><AppIcon icon={meta.icon} accent={accent} />{existing ? `Edit ${existing.name}` : `Add ${meta.name}`}</span>
      } description={meta.description}>
        <form className="flex min-h-0 flex-1 flex-col" onSubmit={(e) => { e.preventDefault(); onSave(); }} noValidate>
          <div className="flex-1 space-y-7 overflow-y-auto px-6 py-6 scrollbar-thin">
            {meta.notes && <p className="rounded-xl border border-border bg-bg-subtle px-3 py-2.5 text-[13px] text-muted">{meta.notes}</p>}

            <Group title="Connection" help="ArrHub reaches each app over your LAN by IP and port, never through shared Docker networks.">
              <div className="grid grid-cols-[1fr_7rem] gap-3">
                <Field id="host" label="IP address / host" error={showErr("host")}>
                  <Input id="host" placeholder="192.168.1.20" value={f.host} onChange={(e) => set("host", e.target.value)} onBlur={() => setTouched((t) => ({ ...t, host: true }))} invalid={!!showErr("host")} autoFocus={!existing} inputMode="url" />
                </Field>
                <Field id="port" label="Port" error={showErr("port")}>
                  <Input id="port" inputMode="numeric" value={f.port} onChange={(e) => set("port", e.target.value.replace(/\D/g, ""))} onBlur={() => setTouched((t) => ({ ...t, port: true }))} invalid={!!showErr("port")} className="tabular" />
                </Field>
              </div>
              <Field id="url_base" label="URL base" optional hint="Only if the app runs under a sub-path, e.g. /sonarr.">
                <Input id="url_base" placeholder="/" value={f.url_base} onChange={(e) => set("url_base", e.target.value)} />
              </Field>
              <ToggleRow id="https" label="Use HTTPS" checked={f.use_https} onChange={(v) => set("use_https", v)} />
              <ToggleRow id="verify" label="Verify TLS certificate" help="Turn off for self-signed certificates (common on Proxmox)." checked={f.use_https && f.verify_tls} disabled={!f.use_https} onChange={(v) => set("verify_tls", v)} />
              <p className="rounded-lg bg-bg-subtle px-3 py-2 font-mono text-xs text-muted break-all">
                {f.use_https ? "https" : "http"}://{f.host.replace(/^https?:\/\//, "") || "host"}:{f.port || meta.default_port}{f.url_base ? "/" + f.url_base.replace(/^\/+|\/+$/g, "") : ""}
              </p>
            </Group>

            <Group title="Credentials" help={`Auth: ${meta.auth_method}. Stored encrypted on the server, never sent back to the browser.`}>
              {meta.fields.map((fld) => {
                const stored = existing && typeof existing.credentials[fld.key] === "object" && (existing.credentials[fld.key] as { set: boolean }).set;
                const err = showErr(`cred.${fld.key}`);
                return (
                  <Field key={fld.key} id={fieldId("cred", fld.key)} label={fld.label} optional={!fld.required} error={err} hint={fld.help} where={fld.where_to_find}>
                    <div className="relative">
                      {fld.secret ? (
                        <SecretInput
                          id={fieldId("cred", fld.key)}
                          revealed={!!showSecret[fld.key]}
                          placeholder={stored ? "•••••••• saved. Leave blank to keep it" : fld.placeholder}
                          value={f.credentials[fld.key] ?? ""}
                          onChange={(e) => setCred(fld.key, e.target.value)}
                          onBlur={() => setTouched((t) => ({ ...t, [`cred.${fld.key}`]: true }))}
                          invalid={!!err}
                          className="pe-10 font-mono"
                        />
                      ) : (
                        <Input
                          id={fieldId("cred", fld.key)}
                          type="text"
                          {...NO_PASSWORD_MANAGER}
                          spellCheck={false}
                          placeholder={fld.placeholder}
                          value={f.credentials[fld.key] ?? ""}
                          onChange={(e) => setCred(fld.key, e.target.value)}
                          onBlur={() => setTouched((t) => ({ ...t, [`cred.${fld.key}`]: true }))}
                          invalid={!!err}
                        />
                      )}
                      {fld.secret && (
                        <button type="button" onClick={() => setShowSecret((s) => ({ ...s, [fld.key]: !s[fld.key] }))} className="absolute inset-y-0 end-0 grid w-9 place-items-center text-faint hover:text-fg" aria-label={showSecret[fld.key] ? `Hide ${fld.label}` : `Show ${fld.label}`}>
                          {showSecret[fld.key] ? <EyeOff className="size-4" /> : <Eye className="size-4" />}
                        </button>
                      )}
                    </div>
                  </Field>
                );
              })}
            </Group>

            <div className="space-y-3">
              <Button type="button" variant="secondary" onClick={() => { setSubmitted(true); if (!Object.keys(errors).length) testMut.mutate(); }} disabled={testMut.isPending} className="w-full">
                {testMut.isPending ? <Loader2 className="animate-spin" /> : <PlugZap />} Test connection
              </Button>
              {test && <TestResultCard r={test} />}
            </div>

            <Group title="Display">
              <Field id="name" label="Display name" error={showErr("name")} hint="Shown in the sidebar and on Home, e.g. 'Sonarr 4K'.">
                <Input id="name" value={f.name} onChange={(e) => set("name", e.target.value)} onBlur={() => setTouched((t) => ({ ...t, name: true }))} invalid={!!showErr("name")} maxLength={64} />
              </Field>
              <Field id="accent" label="Accent color" optional error={showErr("accent_color") || undefined}>
                <div className="flex items-center gap-2">
                  <input type="color" aria-label="Pick accent color" value={accent} onChange={(e) => set("accent_color", e.target.value)} className="h-9 w-12 cursor-pointer rounded-lg border border-border bg-transparent p-1" />
                  <Input id="accent" value={f.accent_color} placeholder={`${meta.accent} (default)`} onChange={(e) => set("accent_color", e.target.value)} className="font-mono" />
                  {f.accent_color && <Button type="button" variant="ghost" size="icon" onClick={() => set("accent_color", "")} aria-label="Reset accent color"><RotateCcw /></Button>}
                </div>
              </Field>
            </Group>

            <Group title="Behaviour">
              <Field id="poll" label="Polling interval (seconds)" error={showErr("poll_interval")} hint="How often ArrHub checks this app in the background. Home reads from this cache.">
                <Input id="poll" inputMode="numeric" value={f.poll_interval} onChange={(e) => set("poll_interval", e.target.value.replace(/\D/g, ""))} invalid={!!showErr("poll_interval")} className="w-32 tabular" />
              </Field>
              <ToggleRow id="read_only" label="Read-only mode" help="Hide every write action for this app." checked={!!f.options.read_only} onChange={(v) => set("options", { ...f.options, read_only: v })} />
              {meta.feature_toggles.map((t) => (
                <ToggleRow key={t.key} id={t.key} label={t.label} help={t.help} danger={t.danger} checked={!!f.options[t.key]} onChange={(v) => set("options", { ...f.options, [t.key]: v })} />
              ))}
              {meta.type !== "proxmox" && (
                <Field id="vmid" label="Proxmox LXC/VM" optional hint="Links this app to its container so its CPU/RAM shows here, and enables Restart LXC when power actions are on.">
                  <GuestPicker value={f.proxmox_vmid} onChange={(v) => set("proxmox_vmid", v)} />
                </Field>
              )}
            </Group>
          </div>

          <div className="sticky bottom-0 flex items-center gap-3 border-t border-border bg-elevated/95 px-6 py-4 backdrop-blur">
            <span className="flex-1 text-xs text-muted">{existing ? (dirty ? "You have unsaved changes" : "No changes") : test?.ok ? "Connection verified" : "Tip: test before saving"}</span>
            <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>Cancel</Button>
            <Button type="submit" variant="primary" disabled={saveMut.isPending || (!!existing && !dirty)}>
              {saveMut.isPending && <Loader2 className="animate-spin" />} {existing ? "Save changes" : `Add ${meta.name}`}
            </Button>
          </div>
        </form>
        <ConfirmDialog open={confirmOpen} onOpenChange={setConfirmOpen} title={`Save changes to ${existing?.name}?`} description="Review what will change:" diff={diff} confirmLabel="Save changes" onConfirm={() => saveMut.mutate()} busy={saveMut.isPending} />
      </DialogContent>
    </Dialog>
  );
}

function TestResultCard({ r }: { r: TestResult }) {
  return (
    <div role="status" className={cn("rounded-xl border p-3.5 text-sm", r.ok ? "border-ok/25 bg-ok/[0.07]" : "border-err/25 bg-err/[0.06]")}>
      <p className={cn("flex items-center gap-2 font-semibold", r.ok ? "text-ok" : "text-err")}>
        {r.ok ? <CheckCircle2 className="size-4" /> : <XCircle className="size-4" />}
        {r.ok ? `Connected${r.version ? `: v${r.version}` : ""}` : (r.error_kind && ERROR_LABEL[r.error_kind]) || "Failed"}
        {r.latency_ms != null && <span className="ms-auto text-xs font-normal text-muted tabular">{r.latency_ms} ms</span>}
      </p>
      {!r.ok && <p className="mt-1 break-words text-[13px]">{r.message}</p>}
      {r.hint && <p className="mt-1 text-[13px] text-muted">{r.hint}</p>}
      {r.ok && r.version === null && <p className="mt-1 text-[13px] text-muted">Reachable. This app doesn't report a version.</p>}
    </div>
  );
}

function Group({ title, help, children }: { title: string; help?: string; children: React.ReactNode }) {
  return (
    <fieldset className="space-y-4">
      <legend className="mb-3 w-full">
        <span className="text-[13px] font-semibold uppercase tracking-wider text-faint">{title}</span>
        {help && <span className="mt-1 block text-[13px] text-muted">{help}</span>}
      </legend>
      {children}
    </fieldset>
  );
}

function Field({ id, label, optional, error, hint, where, children }: { id: string; label: string; optional?: boolean; error?: string | false; hint?: string; where?: string; children: React.ReactNode }) {
  return (
    <div className="space-y-1.5">
      <div className="flex items-center gap-1.5">
        <Label htmlFor={id}>{label}</Label>
        {optional && <span className="text-xs text-faint">optional</span>}
        {where && (
          <Tooltip content={<span><strong className="block">Where do I find this?</strong>{where}</span>}>
            <button type="button" className="ms-auto inline-flex items-center gap-1 text-xs text-faint hover:text-fg"><HelpCircle className="size-3.5" /> Where do I find this?</button>
          </Tooltip>
        )}
      </div>
      {children}
      {error ? <p className="text-xs text-err" role="alert">{error}</p> : hint ? <p className="text-xs text-faint">{hint}</p> : null}
    </div>
  );
}

function ToggleRow({ id, label, help, checked, onChange, disabled, danger }: { id: string; label: string; help?: string; checked: boolean; onChange: (v: boolean) => void; disabled?: boolean; danger?: boolean }) {
  return (
    <div className={cn("flex items-start justify-between gap-4", disabled && "opacity-50")}>
      <div>
        <Label htmlFor={`t-${id}`} className="flex items-center gap-1.5">{danger && <ShieldAlert className="size-3.5 text-warn" />}{label}</Label>
        {help && <p className="mt-0.5 text-xs text-faint">{help}</p>}
      </div>
      <Switch id={`t-${id}`} checked={checked} onCheckedChange={onChange} disabled={disabled} />
    </div>
  );
}

/** Pick from the guests Proxmox reports; falls back to typing an ID when no Proxmox integration is set up. */
function GuestPicker({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const home = useHome(60);
  const guests = Object.values(home.data?.widgets ?? {}).flatMap((w) => Object.values((w.summary?.guests ?? {}) as Record<string, { vmid: number; name: string; type: string; status: string }>));
  if (!guests.length) {
    return <Input id="vmid" inputMode="numeric" placeholder="e.g. 105" value={value} onChange={(e) => onChange(e.target.value.replace(/\D/g, ""))} className="w-32 tabular" />;
  }
  const opts = [{ value: "", label: "None" }, ...guests.sort((a, b) => a.vmid - b.vmid).map((g) => ({ value: String(g.vmid), label: `${g.vmid} · ${g.name ?? "(unnamed)"}`, hint: `${g.type === "lxc" ? "LXC" : "VM"} · ${g.status}` }))];
  if (value && !opts.some((o) => o.value === value)) opts.push({ value, label: `${value} · not found in Proxmox`, hint: "" });
  return <Combobox label="Proxmox LXC/VM" options={opts} value={[value]} onChange={(v) => onChange(v[0] ?? "")} placeholder="Choose a container…" className="w-72" />;
}
