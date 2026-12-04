import { AlertOctagon, ShieldCheck, Users } from "lucide-react";
import { appErr, useApp } from "@/lib/apps";
import type { Quota, SeerrUser } from "@/lib/media";
import type { Integration } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Bar, Pill } from "@/components/widgets/primitives";
import { EmptyState } from "@/components/States";
import { timeAgo } from "@/lib/utils";

function QuotaCell({ q, accent }: { q: Quota | null; accent: string }) {
  if (!q || !q.limit) return <span className="text-xs text-faint">Unlimited</span>;
  const pct = q.limit ? (100 * (q.used ?? 0)) / q.limit : 0;
  return (
    <div className="w-36">
      <p className="text-xs tabular">{q.used ?? 0} / {q.limit} <span className="text-faint">per {q.days ?? "?"} days</span></p>
      <Bar value={pct} accent={q.restricted ? "var(--color-err)" : accent} auto={!q.restricted} label="Quota used" className="mt-1" />
    </div>
  );
}

export function UsersTab({ app }: { app: Integration }) {
  const q = useApp<SeerrUser[]>(app.id, "users", { refetchMs: 120_000 });
  if (q.isLoading) return <Skeleton className="h-72 rounded-2xl" />;
  if (q.isError) return <EmptyState icon={AlertOctagon} title="Couldn't load users" action={<Button onClick={() => q.refetch()}>Retry</Button>}>{appErr(q.error)}</EmptyState>;
  const users = q.data ?? [];
  if (!users.length) return <EmptyState icon={Users} title="No users">Seerr has no users yet.</EmptyState>;
  return (
    <Card className="overflow-hidden">
      <div className="flex items-center justify-between px-5 py-3"><h2 className="text-sm font-semibold">{users.length} users</h2><p className="text-xs text-faint">Read-only. Manage users and quotas in Seerr.</p></div>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[720px] text-sm">
          <thead className="bg-elevated text-xs text-faint"><tr className="border-y border-border">
            <th className="px-5 py-2 text-start font-medium">User</th><th className="px-3 py-2 text-start font-medium">Account</th><th className="px-3 py-2 text-end font-medium">Requests</th>
            <th className="px-3 py-2 text-start font-medium">Movie quota</th><th className="px-3 py-2 text-start font-medium">Series quota</th><th className="px-5 py-2 text-end font-medium">Joined</th>
          </tr></thead>
          <tbody>
            {users.map((u) => (
              <tr key={u.id} className="border-b border-border last:border-0">
                <td className="px-5 py-2.5 font-medium">{u.name}{u.admin && <Pill tone="info"><ShieldCheck className="size-3" />Admin</Pill>}</td>
                <td className="px-3 py-2.5 text-muted">{u.type}</td>
                <td className="px-3 py-2.5 text-end tabular">{u.requests ?? "–"}</td>
                <td className="px-3 py-2.5"><QuotaCell q={u.quota.movie} accent={app.accent} /></td>
                <td className="px-3 py-2.5"><QuotaCell q={u.quota.tv} accent={app.accent} /></td>
                <td className="px-5 py-2.5 text-end text-xs text-muted">{timeAgo(u.created_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}
