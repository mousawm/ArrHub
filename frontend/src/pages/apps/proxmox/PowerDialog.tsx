import { TriangleAlert } from "lucide-react";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { guestLabel, POWER_LABEL, powerTarget, type PowerAction } from "@/lib/proxmox";

const HELP: Record<PowerAction, string> = {
  start: "Boots the guest. Apps inside it come back once their services start.",
  shutdown: "Asks the guest to shut down cleanly (like pressing the power button). Apps inside it stop until it's started again.",
  reboot: "Shuts the guest down cleanly and starts it again. Apps inside it are unavailable for a short time.",
};

/** D23: plain confirmation (no typing). D24: ArrHub's own guest gets a strong warning, same dialog. */
export function PowerDialog({ guest, action, isArrhub, apps, busy, onConfirm, onClose }: {
  guest: { vmid: number; name: string | null; type: string; status: string }; action: PowerAction; isArrhub: boolean;
  apps?: { name: string }[]; busy?: boolean; onConfirm: () => void; onClose: () => void;
}) {
  return (
    <ConfirmDialog open onOpenChange={(o) => !o && onClose()} title={`${POWER_LABEL[action]} ${guestLabel(guest)}?`}
      description={HELP[action]} destructive={action !== "start"} hold={false} confirmLabel={POWER_LABEL[action]} busy={busy} onConfirm={onConfirm}
      diff={[{ field: "Status", from: guest.status, to: action === "reboot" ? "running (after restart)" : powerTarget(action) }]}>
      {apps && apps.length > 0 && (
        <p className="text-sm text-muted">Affects: <span className="font-medium text-fg">{apps.map((a) => a.name).join(", ")}</span></p>
      )}
      {isArrhub && action !== "start" && (
        <div role="alert" className="mt-3 flex gap-2.5 rounded-xl border border-err/40 bg-err/10 p-3 text-sm">
          <TriangleAlert className="mt-0.5 size-4 shrink-0 text-err" />
          <div>
            <p className="font-semibold text-err">This is the container ArrHub runs in.</p>
            <p className="mt-0.5 text-muted">{action === "shutdown"
              ? "ArrHub will go offline and stay offline. You'll have to start this container again from the Proxmox web UI."
              : "ArrHub will go offline while the container restarts, usually under a minute. Reload this page afterwards."}</p>
          </div>
        </div>
      )}
    </ConfirmDialog>
  );
}
