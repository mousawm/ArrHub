import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { appErr } from "@/lib/apps";
import type { Integration } from "@/lib/types";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";

export type Decision = "approve" | "decline";
export interface RequestRef { id: number; title?: string | null; year?: number | null }

/** Approve or decline requests that are waiting in Seerr. */
export function RequestDecision({ app, action, items, onClose, onDone }: {
  app: Integration; action: Decision; items: RequestRef[]; onClose: () => void; onDone?: () => void;
}) {
  const qc = useQueryClient();
  const approve = action === "approve";
  const act = useMutation({
    mutationFn: () => api(`/api/apps/${app.id}/requests/action`, { method: "POST", json: { action, ids: items.map((i) => i.id), labels: items.map((i) => i.title ?? `#${i.id}`) } }),
    onSuccess: () => {
      const what = items.length === 1 ? `"${items[0].title ?? `Request #${items[0].id}`}"` : `${items.length} requests`;
      toast.success(`${approve ? "Approved" : "Declined"} ${what}`, { description: approve ? "Seerr sends it to Sonarr/Radarr to search." : undefined });
      qc.invalidateQueries({ queryKey: ["app", app.id, "requests"] });
      onDone?.(); onClose();
    },
    onError: (e) => toast.error("Couldn't update the request", { description: appErr(e) }),
  });
  return (
    <ConfirmDialog open onOpenChange={(o) => !o && onClose()} destructive={!approve} hold={false} busy={act.isPending}
      title={`${approve ? "Approve" : "Decline"} ${items.length === 1 ? `"${items[0].title ?? `request #${items[0].id}`}"` : `${items.length} requests`}?`}
      description={approve ? "Seerr sends approved requests to Sonarr/Radarr, which start searching right away." : "The requester is notified. They can request it again later."}
      diff={items.slice(0, 6).map((i) => ({ field: `${i.title ?? `#${i.id}`}${i.year ? ` (${i.year})` : ""}`, from: "Pending", to: approve ? "Approved" : "Declined" }))}
      confirmLabel={approve ? "Approve" : "Decline"} onConfirm={() => act.mutate()}>
      {items.length > 6 && <p className="text-xs text-muted">…and {items.length - 6} more.</p>}
    </ConfirmDialog>
  );
}
