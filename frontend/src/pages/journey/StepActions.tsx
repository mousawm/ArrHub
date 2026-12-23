import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Ban, Check, ChevronUp, Download, Import, Pause, Play, RotateCcw, Trash2, X } from "lucide-react";
import { api } from "@/lib/api";
import { appErr, isReadOnly } from "@/lib/apps";
import type { TimelineStep } from "@/lib/crossapp";
import { refreshJourney, sameDownload } from "@/lib/journey";
import type { Integration } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { QueueRemoveDialog, useQueueGrab } from "@/pages/apps/arr/QueueRemove";
import { ScanResults } from "@/pages/apps/arr/ScanResults";
import { RequestDecision, type Decision } from "@/pages/apps/seerr/RequestDecision";

/** What can be done about one step, done right here: nothing in it leaves the journey. */
export function StepActions({ step: x, steps, app, title, year }: { step: TimelineStep; steps: TimelineStep[]; app: Integration | undefined; title: string; year: number | null }) {
  if (!app || isReadOnly(app)) return null;
  if (x.request_id) return <RequestActions app={app} item={{ id: x.request_id, title, year }} />;
  if (x.queue) {
    const all = sameDownload(x, steps); // a season pack is in the queue once per episode
    return all[0] === x || x.group?.includes(all[0]) ? <QueueActions app={app} steps={all} /> : <p className="mt-1.5 text-xs text-faint">Part of the same download as {all[0].queue!.label || "above"}.</p>;
  }
  if (x.download) return <ClientActions app={app} d={x.download} />;
  if (x.failed_jobs?.length) return <RetryTranslation app={app} jobs={x.failed_jobs} />;
  return null;
}

function useRefresh() {
  const qc = useQueryClient();
  return () => refreshJourney(qc);
}
const Row = ({ children }: { children: React.ReactNode }) => <div className="mt-3 flex flex-wrap gap-2">{children}</div>;

function RequestActions({ app, item }: { app: Integration; item: { id: number; title: string; year: number | null } }) {
  const [action, setAction] = useState<Decision | null>(null);
  const refresh = useRefresh();
  return (
    <>
      <Row>
        <Button size="sm" variant="primary" onClick={() => setAction("approve")}><Check /> Approve</Button>
        <Button size="sm" variant="danger-outline" onClick={() => setAction("decline")}><X /> Decline</Button>
      </Row>
      {action && <RequestDecision app={app} action={action} items={[item]} onClose={() => setAction(null)} onDone={refresh} />}
    </>
  );
}

function QueueActions({ app, steps }: { app: Integration; steps: TimelineStep[] }) {
  const [importing, setImporting] = useState(false);
  const [removing, setRemoving] = useState<"remove" | "blocklist" | null>(null);
  const refresh = useRefresh();
  const grab = useQueueGrab(app, refresh);
  const items = steps.map((s) => s.queue!);
  const importId = steps.some((s) => s.manual_import) ? items[0].download_id : null;
  const delayed = items.filter((i) => i.delayed).map((i) => i.id);
  return (
    <>
      <Row>
        {importId && (
          <Button size="sm" variant={importing ? "secondary" : "primary"} aria-expanded={importing} onClick={() => setImporting(!importing)}>
            {importing ? <><ChevronUp /> Hide files</> : <><Import /> Import by hand</>}
          </Button>
        )}
        {delayed.length > 0 && <Button size="sm" onClick={() => grab.mutate(delayed)} disabled={grab.isPending}><Download /> Grab now</Button>}
        <Button size="sm" onClick={() => setRemoving("blocklist")}><Ban /> Blocklist & search again</Button>
        <Button size="sm" variant="ghost" onClick={() => setRemoving("remove")}><Trash2 /> Remove</Button>
      </Row>
      {importId && importing && <div className="mt-3 overflow-hidden rounded-xl border border-border bg-card"><ScanResults app={app} source={{ kind: "download", id: importId }} /></div>}
      {removing && <QueueRemoveDialog app={app} items={items} blocklist={removing === "blocklist"} onClose={() => setRemoving(null)} onDone={refresh} />}
    </>
  );
}

function ClientActions({ app, d }: { app: Integration; d: NonNullable<TimelineStep["download"]> }) {
  const qc = useQueryClient();
  const refresh = useRefresh();
  const act = useMutation({
    mutationFn: (action: "pause" | "resume") => api(`/api/apps/${app.id}/downloads/action`, { method: "POST", json: { action, ids: [d.id], delete_files: false, labels: [d.name] } }),
    onSuccess: (_r, action) => toast.success(`${action === "pause" ? "Paused" : "Resumed"} "${d.name}"`),
    onError: (e, action) => toast.error(`Couldn't ${action}`, { description: appErr(e) }),
    onSettled: () => { qc.invalidateQueries({ queryKey: ["app", app.id, "downloads"] }); refresh(); },
  });
  return (
    <Row>
      <Button size="sm" onClick={() => act.mutate(d.paused ? "resume" : "pause")} disabled={act.isPending}>{d.paused ? <><Play /> Resume</> : <><Pause /> Pause</>}</Button>
    </Row>
  );
}

function RetryTranslation({ app, jobs }: { app: Integration; jobs: { id: number; target: string }[] }) {
  const qc = useQueryClient();
  const refresh = useRefresh();
  const act = useMutation({
    mutationFn: async () => { for (const j of jobs) await api(`/api/apps/${app.id}/jobs/${j.id}/retry`, { method: "POST" }); },
    onSuccess: () => toast.success("Translation started again", { description: jobs.map((j) => j.target).join(", ") }),
    onError: (e) => toast.error("Couldn't retry the translation", { description: appErr(e) }),
    onSettled: () => { qc.invalidateQueries({ queryKey: ["app", app.id] }); refresh(); },
  });
  return <Row><Button size="sm" variant="primary" onClick={() => act.mutate()} disabled={act.isPending}><RotateCcw /> Retry {jobs.map((j) => j.target).join(", ")}</Button></Row>;
}
