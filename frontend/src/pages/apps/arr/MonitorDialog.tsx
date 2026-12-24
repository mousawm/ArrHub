import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { appErr } from "@/lib/apps";
import { refreshJourney } from "@/lib/journey";
import type { Integration } from "@/lib/types";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";

/** Turn monitoring of a movie or a whole show on or off. */
export function MonitorDialog({ app, item, onClose }: { app: Integration; item: { id: number; title: string; monitored: boolean }; onClose: () => void }) {
  const qc = useQueryClient();
  const monitor = useMutation({
    mutationFn: (monitored: boolean) => api(`/api/apps/${app.id}/library/monitor`, { method: "POST", json: { ids: [item.id], monitored, labels: [item.title] } }),
    onSuccess: (_r, monitored) => {
      void qc.invalidateQueries({ queryKey: ["app", app.id] });
      refreshJourney(qc);
      onClose();
      toast.success(`${item.title} is ${monitored ? "now monitored" : "no longer monitored"}`, { action: { label: "Undo", onClick: () => monitor.mutate(!monitored) } });
    },
    onError: (e) => toast.error("Couldn't update", { description: appErr(e) }),
  });
  return (
    <ConfirmDialog open onOpenChange={(o) => !o && onClose()} title={`${item.monitored ? "Stop monitoring" : "Monitor"} ${item.title}?`}
      description={item.monitored ? "It won't be searched for or upgraded automatically." : "It will be searched for and upgraded automatically."}
      diff={[{ field: "Monitored", from: item.monitored ? "Yes" : "No", to: item.monitored ? "No" : "Yes" }]}
      confirmLabel={item.monitored ? "Unmonitor" : "Monitor"} busy={monitor.isPending} onConfirm={() => monitor.mutate(!item.monitored)} />
  );
}
