import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { AlertOctagon, CheckCircle2, CircleDashed, ListChecks, Loader2, Play, XCircle } from "lucide-react";
import { api } from "@/lib/api";
import { appErr, isReadOnly, useApp } from "@/lib/apps";
import type { ServerTask } from "@/lib/media";
import type { Integration } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Reasons } from "@/components/Reasons";
import { Bar, Pill } from "@/components/widgets/primitives";
import { EmptyState } from "@/components/States";
import { timeAgo } from "@/lib/utils";

export function TasksTab({ app }: { app: Integration }) {
  const q = useApp<ServerTask[]>(app.id, "tasks", { refetchMs: 5000 });
  const qc = useQueryClient();
  const ro = isReadOnly(app);
  const run = useMutation({
    mutationFn: (t: ServerTask) => api(`/api/apps/${app.id}/tasks/${encodeURIComponent(t.id)}/run`, { method: "POST" }),
    onSuccess: (_d, t) => { toast.success(`Started "${t.name}"`); qc.invalidateQueries({ queryKey: ["app", app.id, "tasks"] }); },
    onError: (e, t) => toast.error(`Couldn't start "${t.name}"`, { description: appErr(e) }),
  });
  if (q.isLoading) return <Skeleton className="h-80 rounded-2xl" />;
  if (q.isError) return <EmptyState icon={AlertOctagon} title="Couldn't load tasks" action={<Button onClick={() => q.refetch()}>Retry</Button>}>{appErr(q.error)}</EmptyState>;
  const tasks = q.data ?? [];
  if (!tasks.length) return <EmptyState icon={ListChecks} title="No tasks reported">{app.name} didn't report any scheduled tasks.</EmptyState>;
  const groups = [...new Set(tasks.map((t) => t.category ?? "Other"))];
  return (
    <div className="space-y-4">
      {app.type === "plex" && <p className="text-xs text-faint">Plex runs these maintenance tasks during its scheduled window. "Run now" starts one immediately; Plex doesn't report progress or results for them.</p>}
      {groups.map((g) => (
        <Card key={g} className="overflow-hidden">
          <h2 className="border-b border-border px-5 py-3 text-sm font-semibold">{g}</h2>
          <ul className="divide-y divide-border">
            {tasks.filter((t) => (t.category ?? "Other") === g).map((t) => {
              const running = t.state === "running";
              const st = t.last?.status;
              return (
                <li key={t.id} className="flex flex-wrap items-center gap-4 px-5 py-3">
                  <div className="min-w-0 flex-1">
                    <p className="text-sm font-medium">{t.name}{t.enabled === false && <span className="ms-2 text-xs font-normal text-faint">(disabled in {app.name})</span>}</p>
                    {t.description && <p className="truncate text-xs text-faint" title={t.description}>{t.description}</p>}
                    {running && t.progress != null && <div className="mt-2 flex max-w-sm items-center gap-2"><Bar value={t.progress} accent={app.accent} label={`${t.name} progress`} /><span className="text-xs tabular text-muted">{Math.round(t.progress)}%</span></div>}
                  </div>
                  <div className="w-44 text-end text-xs text-muted">
                    {running ? <Pill tone="info"><Loader2 className="size-3 animate-spin" />Running</Pill>
                      : st === "completed" ? <Pill tone="ok"><CheckCircle2 className="size-3" />Completed {t.last?.ended ? timeAgo(t.last.ended) : ""}</Pill>
                      : st === "failed" ? <Pill tone="err"><XCircle className="size-3" />Failed {t.last?.ended ? timeAgo(t.last.ended) : ""}</Pill>
                      : t.interval_days ? <span>Every {t.interval_days} day{t.interval_days === 1 ? "" : "s"}</span>
                      : t.next_run || t.next_run_in ? null
                      : <Pill><CircleDashed className="size-3" />{st ? st : "Not run yet"}</Pill>}
                    {!running && (t.next_run_in || t.next_run) && <p className="mt-1 text-faint">Next run {t.next_run_in ? `in ${t.next_run_in}` : new Date(t.next_run!).toLocaleString()}</p>}
                  </div>
                  {!ro && <Button size="sm" variant="secondary" disabled={running || !t.runnable || (run.isPending && run.variables?.id === t.id)} onClick={() => run.mutate(t)} aria-label={`Run ${t.name}`}><Play /> Run now</Button>}
                  {!running && <Reasons reasons={t.last?.reasons} app={app.name} className="-mt-2 basis-full" />}
                </li>
              );
            })}
          </ul>
        </Card>
      ))}
    </div>
  );
}
