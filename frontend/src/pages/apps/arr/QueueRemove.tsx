import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { appErr } from "@/lib/apps";
import type { QueueRef } from "@/lib/crossapp";
import type { Integration } from "@/lib/types";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";

interface RemoveOpts { remove_from_client: boolean; blocklist: boolean; skip_redownload: boolean }

/** Take downloads out of the Sonarr/Radarr queue, and block the release so another one is searched for if asked. */
export function QueueRemoveDialog({ app, items, blocklist = false, onClose, onDone }: {
  app: Integration; items: QueueRef[]; blocklist?: boolean; onClose: () => void; onDone?: () => void;
}) {
  const qc = useQueryClient();
  const releases = [...items.reduce((m, i) => m.set(i.release, (m.get(i.release) ?? 0) + 1), new Map<string, number>())]; // a season pack is in the queue once per episode
  const [opts, setOpts] = useState<RemoveOpts>({ remove_from_client: true, blocklist, skip_redownload: false });
  const remove = useMutation({
    mutationFn: () => api(`/api/apps/${app.id}/queue/remove`, { method: "POST", json: { ids: items.map((i) => i.id), ...opts, labels: items.map((i) => `${i.media_title} ${i.label}`.trim()) } }),
    onSuccess: () => {
      toast.success(`Removed ${items.length === 1 ? items[0].media_title : `${items.length} items`} from the queue`,
        { description: [opts.remove_from_client && "deleted from client", opts.blocklist && "release blocklisted", opts.blocklist && !opts.skip_redownload && "searching for another release"].filter(Boolean).join(" · ") });
      qc.invalidateQueries({ queryKey: ["app", app.id, "queue"] });
      onDone?.(); onClose();
    },
    onError: (e) => toast.error("Couldn't remove", { description: appErr(e) }),
  });
  return (
    <ConfirmDialog open onOpenChange={(o) => !o && onClose()} destructive busy={remove.isPending}
      title={items.length === 1 ? `Remove "${items[0].media_title}" from the queue?` : `Remove ${items.length} items from the queue?`}
      description={<ul className="mt-1 max-h-28 space-y-0.5 overflow-auto text-xs">{releases.slice(0, 6).map(([name, n]) => <li key={name} className="truncate">• {n > 1 ? `${n} × ` : ""}{name}</li>)}{releases.length > 6 && <li>…and {releases.length - 6} more</li>}</ul>}
      diff={[{ field: "In queue", from: `${items.length} item${items.length === 1 ? "" : "s"}`, to: "removed" },
        ...(opts.remove_from_client ? [{ field: "Download client", from: "kept", to: "deleted (with data)" }] : []),
        ...(opts.blocklist ? [{ field: "Release", from: "allowed", to: "blocklisted" }] : [])]}
      confirmLabel="Remove" onConfirm={() => remove.mutate()}>
      <div className="space-y-3 rounded-xl border border-border p-3">
        <OptRow id="o-client" label="Remove from download client" help="Deletes the download and its files from the client." checked={opts.remove_from_client} onChange={(v) => setOpts((o) => ({ ...o, remove_from_client: v }))} />
        <OptRow id="o-block" label="Add release to blocklist" help="Prevents this exact release from being grabbed again." checked={opts.blocklist} onChange={(v) => setOpts((o) => ({ ...o, blocklist: v, skip_redownload: v ? o.skip_redownload : false }))} />
        {opts.blocklist && <OptRow id="o-skip" label="Don't search for a replacement" help="By default a blocklisted item triggers a new search." checked={opts.skip_redownload} onChange={(v) => setOpts((o) => ({ ...o, skip_redownload: v }))} />}
      </div>
    </ConfirmDialog>
  );
}

/** Send delayed queue items to the download client right away. */
export function useQueueGrab(app: Integration, onDone?: () => void) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (ids: number[]) => api(`/api/apps/${app.id}/queue/grab`, { method: "POST", json: { ids } }),
    onSuccess: () => { toast.success("Sent to download client"); qc.invalidateQueries({ queryKey: ["app", app.id, "queue"] }); onDone?.(); },
    onError: (e) => toast.error("Couldn't grab", { description: appErr(e) }),
  });
}

function OptRow({ id, label, help, checked, onChange }: { id: string; label: string; help: string; checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <div className="flex items-start justify-between gap-3">
      <div><Label htmlFor={id}>{label}</Label><p className="text-xs text-faint">{help}</p></div>
      <Switch id={id} checked={checked} onCheckedChange={onChange} />
    </div>
  );
}
