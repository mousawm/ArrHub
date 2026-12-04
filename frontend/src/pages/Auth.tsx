import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { Loader2 } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { qk } from "@/lib/queries";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

function Shell({ title, subtitle, children }: { title: string; subtitle: string; children: React.ReactNode }) {
  return (
    <div className="relative grid min-h-full place-items-center overflow-hidden px-4 py-12">
      <div aria-hidden className="pointer-events-none absolute inset-0 bg-[radial-gradient(60rem_30rem_at_50%_-10%,color-mix(in_oklab,var(--ring)_14%,transparent),transparent)]" />
      <div className="relative w-full max-w-sm">
        <div className="mb-8 flex flex-col items-center text-center">
          <span className="grid size-12 place-items-center rounded-2xl bg-primary text-primary-fg shadow-lg">
            <svg viewBox="0 0 32 32" className="size-7" aria-hidden><path d="M8 22 16 8l8 14" fill="none" stroke="currentColor" strokeWidth="2.8" strokeLinecap="round" strokeLinejoin="round" /><circle cx="16" cy="19" r="2.6" fill="#34d399" /></svg>
          </span>
          <h1 className="mt-5 text-xl font-semibold tracking-tight">{title}</h1>
          <p className="mt-1.5 text-sm text-muted">{subtitle}</p>
        </div>
        <div className="rounded-2xl border border-border bg-card p-6 shadow-[var(--shadow-card)]">{children}</div>
      </div>
    </div>
  );
}

export function LoginPage() {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const qc = useQueryClient();
  const navigate = useNavigate();
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await api("/api/auth/login", { method: "POST", json: { username, password } });
      await qc.invalidateQueries({ queryKey: qk.auth });
      navigate("/", { replace: true });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Login failed");
    } finally {
      setBusy(false);
    }
  };
  return (
    <Shell title="Sign in to ArrHub" subtitle="Your homelab media stack, in one place.">
      <form onSubmit={submit} className="space-y-4">
        <div className="space-y-1.5"><Label htmlFor="u">Username</Label><Input id="u" autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} autoFocus required /></div>
        <div className="space-y-1.5"><Label htmlFor="p">Password</Label><Input id="p" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required /></div>
        {error && <p role="alert" className="text-sm text-err">{error}</p>}
        <Button type="submit" variant="primary" className="w-full" disabled={busy}>{busy && <Loader2 className="animate-spin" />} Sign in</Button>
      </form>
    </Shell>
  );
}

export function SetupPage() {
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const qc = useQueryClient();
  const navigate = useNavigate();
  const tooShort = password.length > 0 && password.length < 10;
  const mismatch = confirm.length > 0 && confirm !== password;
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (password.length < 10 || password !== confirm) return;
    setBusy(true);
    setError("");
    try {
      await api("/api/auth/setup", { method: "POST", json: { username, password } });
      await qc.invalidateQueries({ queryKey: qk.auth });
      navigate("/", { replace: true });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Setup failed");
    } finally {
      setBusy(false);
    }
  };
  return (
    <Shell title="Welcome to ArrHub" subtitle="Create the admin account to get started.">
      <form onSubmit={submit} className="space-y-4" noValidate>
        <div className="space-y-1.5"><Label htmlFor="su">Username</Label><Input id="su" autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} required pattern="[A-Za-z0-9_.\-]+" minLength={3} /></div>
        <div className="space-y-1.5">
          <Label htmlFor="sp">Password</Label>
          <Input id="sp" type="password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} invalid={tooShort} aria-describedby="sp-help" />
          <p id="sp-help" className={tooShort ? "text-xs text-err" : "text-xs text-faint"}>At least 10 characters.</p>
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="sc">Confirm password</Label>
          <Input id="sc" type="password" autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)} invalid={mismatch} />
          {mismatch && <p className="text-xs text-err">Passwords don't match.</p>}
        </div>
        {error && <p role="alert" className="text-sm text-err">{error}</p>}
        <Button type="submit" variant="primary" className="w-full" disabled={busy || password.length < 10 || password !== confirm || username.length < 3}>
          {busy && <Loader2 className="animate-spin" />} Create account
        </Button>
      </form>
    </Shell>
  );
}
