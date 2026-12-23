import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { AlertOctagon, AlertTriangle, BellOff, CheckCheck, CheckCircle2, Clock, ExternalLink, Info, MoreHorizontal, Search, Undo2 } from "lucide-react";
import { api } from "@/lib/api";
import { useAlerts, utc, type AlertRow } from "@/lib/home";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { EmptyState } from "@/components/States";
import { cn, timeAgo } from "@/lib/utils";

const SEV = {
  error: { Icon: AlertOctagon, cls: "text-err bg-err/10 border-err/20", label: "Error" },
  warning: { Icon: AlertTriangle, cls: "text-warn bg-warn/10 border-warn/20", label: "Warning" },
  info: { Icon: Info, cls: "text-sky-500 bg-sky-500/10 border-sky-500/20", label: "Info" },
} as const;

export function SeverityIcon({ severity }: { severity: AlertRow["severity"] }) {
  const s = SEV[severity];
  return <span className={cn("grid size-7 shrink-0 place-items-center rounded-lg border", s.cls)} role="img" aria-label={s.label}><s.Icon className="size-3.5" /></span>;
}

const SNOOZE = [{ m: 60, l: "1 hour" }, { m: 480, l: "8 hours" }, { m: 1440, l: "1 day" }, { m: 10080, l: "1 week" }];

export function NotificationsPage() {
  const [tab, setTab] = useState<"open" | "resolved">("open");
  const [sev, setSev] = useState<AlertRow["severity"][]>([]);
  const [app, setApp] = useState<string>("all");
  const [q, setQ] = useState("");
  const alerts = useAlerts(tab);
  const qc = useQueryClient();
  const act = useMutation({
    mutationFn: ({ id, action, minutes }: { id: number; action: "ack" | "unack" | "snooze"; minutes?: number }) =>
      api(`/api/alerts/${id}/${action}`, { method: "POST", json: action === "snooze" ? { minutes } : undefined }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["alerts"] }),
    onError: (e) => toast.error("Action failed", { description: String(e) }),
  });
  const ackAll = useMutation({
    mutationFn: () => api<{ count: number }>("/api/alerts/ack-all", { method: "POST" }),
    onSuccess: (r) => { qc.invalidateQueries({ queryKey: ["alerts"] }); toast.success(`Acknowledged ${r.count} alert${r.count === 1 ? "" : "s"}`); },
  });

  const all = alerts.data ?? [];
  const apps = useMemo(() => [...new Set(all.map((a) => a.integration_name).filter(Boolean))] as string[], [all]);
  const rows = all.filter((a) => (!sev.length || sev.includes(a.severity)) && (app === "all" || a.integration_name === app)
    && (!q || `${a.title} ${a.message}`.toLowerCase().includes(q.toLowerCase())));
  const counts = { error: 0, warning: 0, info: 0 } as Record<AlertRow["severity"], number>;
  for (const a of all) counts[a.severity]++;

  const ackWithUndo = (a: AlertRow) => act.mutate({ id: a.id, action: "ack" }, {
    onSuccess: () => toast.success("Acknowledged", { description: a.title, action: { label: "Undo", onClick: () => act.mutate({ id: a.id, action: "unack" }) } }),
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Notifications</h1>
          <p className="mt-1 text-sm text-muted">Health warnings, failed downloads, failing indexers and resource alerts from every configured app.</p>
        </div>
        {tab === "open" && all.some((a) => a.state === "active") && (
          <Button size="sm" onClick={() => ackAll.mutate()} disabled={ackAll.isPending}><CheckCheck /> Acknowledge all</Button>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <div role="tablist" className="flex rounded-xl border border-border bg-card p-0.5">
          {(["open", "resolved"] as const).map((t) => (
            <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)} className={cn("rounded-lg px-3 py-1.5 text-sm capitalize", tab === t ? "bg-fg/[0.08] font-medium" : "text-muted hover:text-fg")}>
              {t === "open" ? "Open" : "History"}
            </button>
          ))}
        </div>
        {(["error", "warning", "info"] as const).map((s) => {
          const on = sev.includes(s);
          const { Icon } = SEV[s];
          return (
            <button key={s} aria-pressed={on} onClick={() => setSev(on ? sev.filter((x) => x !== s) : [...sev, s])}
              className={cn("flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium transition-colors", on ? SEV[s].cls : "border-border text-muted hover:text-fg")}>
              <Icon className="size-3.5" />{SEV[s].label}<span className="tabular opacity-70">{counts[s]}</span>
            </button>
          );
        })}
        <select value={app} onChange={(e) => setApp(e.target.value)} aria-label="Filter by app" className="h-8 rounded-xl border border-border bg-card px-2.5 text-sm text-fg">
          <option value="all">All apps</option>
          {apps.map((a) => <option key={a} value={a}>{a}</option>)}
        </select>
        <div className="relative ms-auto w-full max-w-xs">
          <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-faint" />
          <Input placeholder="Search alerts" value={q} onChange={(e) => setQ(e.target.value)} className="h-8 ps-9" aria-label="Search alerts" />
        </div>
      </div>

      {alerts.isLoading ? <Skeleton className="h-48 rounded-2xl" /> : rows.length === 0 ? (
        <EmptyState icon={CheckCircle2} title={tab === "open" ? "All clear" : "No history yet"}>
          {tab === "open" ? (all.length ? "No alerts match these filters." : "Nothing needs your attention across the stack.") : "Resolved alerts are kept for 14 days."}
        </EmptyState>
      ) : (
        <Card className="divide-y divide-border overflow-hidden">
          {rows.map((a) => (
            <div key={a.id} className={cn("flex items-start gap-3 px-5 py-4", a.state !== "active" && tab === "open" && "opacity-60")}>
              <SeverityIcon severity={a.severity} />
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <p className="text-sm font-medium">{a.title}</p>
                  {a.state === "acknowledged" && <span className="rounded-full border border-border px-1.5 text-[11px] text-muted">Acknowledged</span>}
                  {a.state === "snoozed" && <span className="flex items-center gap-1 rounded-full border border-border px-1.5 text-[11px] text-muted"><Clock className="size-3" />until {new Date(utc(a.snoozed_until)!).toLocaleString()}</span>}
                </div>
                {a.message && <p className="mt-0.5 whitespace-pre-line break-words text-[13px] text-muted">{a.message}</p>}
                <p className="mt-1 text-xs text-faint">
                  {a.integration_name ?? "ArrHub"} · {a.category} · {tab === "open" ? `since ${timeAgo(utc(a.first_seen))}` : `resolved ${timeAgo(utc(a.resolved_at))}`}
                </p>
              </div>
              <div className="flex shrink-0 items-center gap-1">
                {a.link && (a.link.startsWith("/") ? (
                  <Button variant="ghost" size="sm" asChild><Link to={a.link}>Open</Link></Button>
                ) : (
                  <Button variant="ghost" size="sm" asChild><a href={a.link} target="_blank" rel="noreferrer"><ExternalLink /> Docs</a></Button>
                ))}
                {tab === "open" && (
                  <DropdownMenu>
                    <DropdownMenuTrigger asChild><Button variant="ghost" size="icon-sm" aria-label={`Actions for ${a.title}`}><MoreHorizontal /></Button></DropdownMenuTrigger>
                    <DropdownMenuContent>
                      {a.state === "active" ? <DropdownMenuItem onSelect={() => ackWithUndo(a)}><CheckCheck /> Acknowledge</DropdownMenuItem>
                        : <DropdownMenuItem onSelect={() => act.mutate({ id: a.id, action: "unack" })}><Undo2 /> Mark active again</DropdownMenuItem>}
                      <DropdownMenuSeparator />
                      <DropdownMenuLabel>Snooze for</DropdownMenuLabel>
                      {SNOOZE.map((s) => <DropdownMenuItem key={s.m} onSelect={() => act.mutate({ id: a.id, action: "snooze", minutes: s.m }, { onSuccess: () => toast.success(`Snoozed for ${s.l}`) })}><BellOff /> {s.l}</DropdownMenuItem>)}
                    </DropdownMenuContent>
                  </DropdownMenu>
                )}
              </div>
            </div>
          ))}
        </Card>
      )}
    </div>
  );
}
