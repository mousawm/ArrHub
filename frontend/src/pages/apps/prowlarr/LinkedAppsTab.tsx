import { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation } from "@tanstack/react-query";
import { toast } from "sonner";
import { AlertOctagon, AlertTriangle, ArrowRight, CheckCircle2, FlaskConical, Loader2, Plus, RefreshCw, Share2, XCircle } from "lucide-react";
import { api } from "@/lib/api";
import { appErr, isReadOnly, useApp, useArrCommand } from "@/lib/apps";
import { SYNC_LEVEL, type AppsData, type TestOutcome } from "@/lib/prowlarr";
import { useConnectorMap } from "@/lib/queries";
import type { Integration } from "@/lib/types";
import { AppIcon } from "@/components/AppIcon";
import { Reasons } from "@/components/Reasons";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { Tooltip } from "@/components/ui/tooltip";
import { Pill } from "@/components/widgets/primitives";
import { EmptyState } from "@/components/States";
import { cn, timeAgo } from "@/lib/utils";

export function LinkedAppsTab({ app }: { app: Integration }) {
  const q = useApp<AppsData>(app.id, "applications", { refetchMs: 30_000 });
  const meta = useConnectorMap();
  const sync = useArrCommand(app);
  const ro = isReadOnly(app);
  const [confirm, setConfirm] = useState(false);
  const [results, setResults] = useState<Record<number, TestOutcome>>({});
  const test = useMutation({
    mutationFn: (id: number) => api<TestOutcome>(`/api/apps/${app.id}/applications/${id}/test`, { method: "POST" }),
    onSuccess: (r) => setResults((s) => ({ ...s, [r.id]: r })),
    onError: (e) => toast.error("Test couldn't run", { description: appErr(e) }),
  });

  if (q.isLoading) return <Skeleton className="h-72 rounded-2xl" />;
  if (q.isError || !q.data) return <EmptyState icon={AlertOctagon} title="Couldn't load linked apps" action={<Button onClick={() => q.refetch()}>Retry</Button>}>{appErr(q.error)}</EmptyState>;
  const { items, last_sync, health } = q.data;
  const syncOk = last_sync?.status === "completed";

  return (
    <div className="space-y-4">
      <Card className="flex flex-wrap items-center gap-4 p-5">
        <span className="grid size-10 place-items-center rounded-xl border border-border bg-bg-subtle text-muted"><Share2 className="size-5" /></span>
        <div className="min-w-0 flex-1">
          <h2 className="text-sm font-semibold">Indexer sync</h2>
          <p className="text-sm text-muted">
            {last_sync ? <>Last sync {timeAgo(last_sync.ended ?? last_sync.queued)} · <span className={syncOk ? "text-ok" : last_sync.status === "failed" ? "text-err" : "text-muted"}>{last_sync.status}</span>{last_sync.status === "failed" && last_sync.message ? <>: {last_sync.message}</> : null}</>
              : "No sync recorded since Prowlarr last restarted."}
          </p>
        </div>
        {!ro && <Button variant="primary" onClick={() => setConfirm(true)} disabled={sync.isPending}>{sync.isPending ? <Loader2 className="animate-spin" /> : <RefreshCw />} Sync now</Button>}
      </Card>

      {health.length > 0 && (
        <Card className="space-y-2 border-warn/30 p-4">
          {health.map((h, k) => <p key={k} className="flex items-start gap-2 text-sm"><AlertTriangle className="mt-0.5 size-4 shrink-0 text-warn" />{h.message}</p>)}
        </Card>
      )}

      {items.length === 0 ? (
        <EmptyState icon={Share2} title="No apps linked" action={!ro ? <Button variant="primary" asChild><Link to={`/app/${app.id}/settings?s=applications`}><Plus /> Add an app</Link></Button> : undefined}>
          Connect Sonarr and Radarr under Settings → Apps. They'll appear here with their sync status.</EmptyState>
      ) : (
        <ul className="grid gap-4 md:grid-cols-2" aria-label="Linked apps">
          {items.map((a) => {
            const type = (a.integration?.type ?? a.implementation ?? "").toLowerCase();
            const m = meta[type];
            const res = results[a.id];
            const level = SYNC_LEVEL[a.sync_level] ?? { label: a.sync_level, help: "" };
            return (
              <li key={a.id}>
                <Card className={cn("flex h-full flex-col p-4", a.failing && "border-err/30")}>
                  <div className="flex items-start gap-3">
                    <AppIcon icon={m?.icon ?? ""} accent={m?.accent ?? "#71717a"} />
                    <div className="min-w-0 flex-1">
                      <h3 className="truncate font-semibold">{a.name}</h3>
                      <p className="truncate text-xs text-faint">{a.implementation} · {a.base_url ?? "no URL"}</p>
                    </div>
                    {a.failing ? <Pill tone="err"><XCircle className="size-3" />Unreachable</Pill> : <Pill tone="ok"><CheckCircle2 className="size-3" />Healthy</Pill>}
                  </div>
                  {a.failing && <Reasons reasons={a.reasons} app={app.name} className="mt-3" />}
                  <div className="mt-3 flex flex-wrap items-center gap-2">
                    <Tooltip content={level.help}><span><Pill tone={a.sync_level === "disabled" ? "muted" : "info"}>{level.label}</Pill></span></Tooltip>
                    {a.integration ? (
                      <Link to={`/app/${a.integration.id}`} className="inline-flex items-center gap-1 text-xs text-muted hover:text-fg">Open {a.integration.name} in ArrHub <ArrowRight className="size-3 rtl:rotate-180" /></Link>
                    ) : (m && (
                      <Link to="/settings/integrations?add=1" className="inline-flex items-center gap-1 text-xs text-muted hover:text-fg"><Plus className="size-3" /> Not added to ArrHub yet</Link>
                    ))}
                  </div>
                  {res && (
                    <div role="status" className={cn("mt-3 rounded-lg px-2.5 py-2 text-xs", res.ok ? "bg-ok/10 text-ok" : "bg-err/[0.08] text-err")}>
                      <p className="flex items-center gap-1.5 font-medium">{res.ok ? <CheckCircle2 className="size-3.5" /> : <XCircle className="size-3.5" />}{res.ok ? "Prowlarr can reach this app" : "Prowlarr can't reach this app"}</p>
                      {res.errors.map((e, k) => <p key={k} className="mt-0.5 text-muted">{e}</p>)}
                    </div>
                  )}
                  <div className="mt-auto pt-4">
                    <Button size="sm" variant="secondary" onClick={() => test.mutate(a.id)} disabled={test.isPending && test.variables === a.id} aria-label={`Test ${a.name}`}>
                      {test.isPending && test.variables === a.id ? <Loader2 className="animate-spin" /> : <FlaskConical />} Test connection
                    </Button>
                  </div>
                </Card>
              </li>
            );
          })}
        </ul>
      )}
      {confirm && (
        <ConfirmDialog open onOpenChange={setConfirm} title="Sync indexers to all linked apps?"
          description="Prowlarr pushes its indexer list to every app with sync enabled. Apps set to Full sync get edits and removals too."
          diff={[{ field: "Command", from: "idle", to: "ApplicationIndexerSync" }]} confirmLabel="Sync now"
          onConfirm={() => { setConfirm(false); sync.mutate({ action: "sync_apps", label: "Indexer sync" }); }} />
      )}
    </div>
  );
}
