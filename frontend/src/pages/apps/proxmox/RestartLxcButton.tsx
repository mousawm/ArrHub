import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { RotateCw } from "lucide-react";
import { api } from "@/lib/api";
import { usePower } from "@/lib/proxmox";
import type { LxcInfo } from "@/lib/home";
import type { Integration } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { PowerDialog } from "./PowerDialog";

/** D25: shown in a mapped app's header only when its Proxmox integration allows power actions. */
export function RestartLxcButton({ app, lxc, proxmox }: { app: Integration; lxc: LxcInfo & { proxmox_id?: number }; proxmox: Integration | undefined }) {
  const [open, setOpen] = useState(false);
  const [params, setParams] = useSearchParams();
  const asked = params.get("restart") === "1";
  const allowed = !!proxmox && proxmox.enabled && !!proxmox.options.allow_power_actions && !proxmox.options.read_only && lxc.status === "running";
  // From the command palette ("Restart LXC: app"): open the same confirmation, never restart directly.
  useEffect(() => {
    if (!asked) return;
    if (allowed) setOpen(true);
    setParams((p) => { p.delete("restart"); return p; }, { replace: true });
  }, [asked, allowed, setParams]);
  const own = useQuery({ queryKey: ["arrhub-guest"], queryFn: () => api<{ integration_id: number | null; vmid: string | null }>("/api/settings/arrhub-guest"), staleTime: 60_000 });
  const power = usePower(proxmox?.id ?? 0);
  if (!proxmox || !allowed) return null;
  const guest = { vmid: lxc.vmid, name: lxc.name, type: lxc.type, status: lxc.status };
  const isArrhub = own.data?.integration_id === proxmox.id && own.data?.vmid === String(lxc.vmid);
  return (
    <>
      <Button variant="ghost" size="sm" onClick={() => setOpen(true)} disabled={power.isPending} aria-label={`Restart LXC ${lxc.vmid} (${app.name})`}>
        <RotateCw className={power.isPending ? "animate-spin" : undefined} /> Restart {lxc.type === "lxc" ? "LXC" : "VM"}
      </Button>
      {open && <PowerDialog guest={guest} action="reboot" isArrhub={isArrhub} apps={[{ name: app.name }]} busy={power.isPending}
        onClose={() => setOpen(false)} onConfirm={() => { power.mutate({ guest, action: "reboot" }); setOpen(false); }} />}
    </>
  );
}
