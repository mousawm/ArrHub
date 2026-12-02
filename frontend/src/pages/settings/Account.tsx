import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Laptop, Loader2 } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Badge } from "@/components/ui/badge";
import { timeAgo } from "@/lib/utils";

interface SessionRow { id: string; current: boolean; created_at: string; last_seen: string; ip: string; user_agent: string }
interface AuditRow { id: number; ts: string; username: string; action: string; target: string; details: Record<string, unknown>; ip: string }

export function AccountSettings() {
  return (
    <div className="space-y-6">
      <PasswordCard />
      <SessionsCard />
      <AuditCard />
    </div>
  );
}

function PasswordCard() {
  const [cur, setCur] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const m = useMutation({
    mutationFn: () => api("/api/auth/password", { method: "POST", json: { current_password: cur, new_password: next } }),
    onSuccess: () => { toast.success("Password changed", { description: "Other sessions were signed out." }); setCur(""); setNext(""); setConfirm(""); },
    onError: (e) => toast.error("Couldn't change password", { description: e instanceof ApiError ? e.message : String(e) }),
  });
  const ok = cur && next.length >= 10 && next === confirm;
  const submit = (e: FormEvent) => { e.preventDefault(); if (ok) m.mutate(); };
  return (
    <Card className="p-6">
      <h2 className="text-base font-semibold">Change password</h2>
      <form onSubmit={submit} className="mt-4 grid max-w-md gap-4">
        <div className="space-y-1.5"><Label htmlFor="cp">Current password</Label><Input id="cp" type="password" autoComplete="current-password" value={cur} onChange={(e) => setCur(e.target.value)} /></div>
        <div className="space-y-1.5"><Label htmlFor="np">New password</Label><Input id="np" type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} invalid={next.length > 0 && next.length < 10} /><p className="text-xs text-faint">At least 10 characters.</p></div>
        <div className="space-y-1.5"><Label htmlFor="cnp">Confirm new password</Label><Input id="cnp" type="password" autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)} invalid={confirm.length > 0 && confirm !== next} /></div>
        <div><Button type="submit" variant="primary" disabled={!ok || m.isPending}>{m.isPending && <Loader2 className="animate-spin" />} Update password</Button></div>
      </form>
    </Card>
  );
}

function SessionsCard() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["sessions"], queryFn: () => api<SessionRow[]>("/api/auth/sessions") });
  const revoke = useMutation({
    mutationFn: (id: string) => api(`/api/auth/sessions/${id}`, { method: "DELETE" }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["sessions"] }); toast.success("Session revoked"); },
  });
  return (
    <Card className="p-6">
      <h2 className="text-base font-semibold">Active sessions</h2>
      <div className="mt-4 divide-y divide-border">
        {q.isLoading ? <Skeleton className="h-12" /> : q.data?.map((s) => (
          <div key={s.id} className="flex items-center gap-3 py-3">
            <Laptop className="size-4 shrink-0 text-faint" />
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm">{s.user_agent || "Unknown device"}</p>
              <p className="text-xs text-faint">{s.ip} · active {timeAgo(s.last_seen)}</p>
            </div>
            {s.current ? <Badge className="text-ok border-ok/25 bg-ok/10">This device</Badge> : <Button size="sm" variant="danger-outline" onClick={() => revoke.mutate(s.id)}>Revoke</Button>}
          </div>
        ))}
      </div>
    </Card>
  );
}

function AuditCard() {
  const q = useQuery({ queryKey: ["audit"], queryFn: () => api<AuditRow[]>("/api/audit?limit=100") });
  return (
    <Card className="overflow-hidden">
      <div className="p-6 pb-4">
        <h2 className="text-base font-semibold">Audit log</h2>
        <p className="mt-1 text-sm text-muted">Every write action, with secrets redacted.</p>
      </div>
      <div className="max-h-[28rem] overflow-auto scrollbar-thin">
        <table className="w-full text-[13px]">
          <thead className="sticky top-0 bg-elevated text-faint">
            <tr className="border-y border-border"><th className="px-6 py-2 text-start font-medium">When</th><th className="px-3 py-2 text-start font-medium">User</th><th className="px-3 py-2 text-start font-medium">Action</th><th className="px-3 py-2 text-start font-medium">Target</th><th className="px-6 py-2 text-start font-medium">IP</th></tr>
          </thead>
          <tbody>
            {q.data?.map((r) => (
              <tr key={r.id} className="border-b border-border last:border-0 hover:bg-fg/[0.02]" title={JSON.stringify(r.details)}>
                <td className="whitespace-nowrap px-6 py-2 text-muted tabular">{new Date(r.ts.endsWith("Z") || r.ts.includes("+") ? r.ts : r.ts + "Z").toLocaleString()}</td>
                <td className="px-3 py-2">{r.username || "–"}</td>
                <td className="px-3 py-2 font-mono text-xs">{r.action}</td>
                <td className="max-w-56 truncate px-3 py-2">{r.target}</td>
                <td className="px-6 py-2 text-muted">{r.ip}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}
