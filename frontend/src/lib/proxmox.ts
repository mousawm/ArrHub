import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { api } from "./api";
import { appErr } from "./apps";
import type { Reason } from "./reasons";

export type PowerAction = "start" | "shutdown" | "reboot";
export type Timeframe = "hour" | "day" | "week" | "month";
export interface Guest {
  vmid: number; name: string | null; type: "lxc" | "qemu"; node: string; status: string; template: boolean; lock: string | null; tags: string[];
  cpu: number; cpus: number | null; mem: number | null; maxmem: number | null; mem_pct: number | null; disk: number | null; maxdisk: number | null;
  disk_pct: number | null; netin: number | null; netout: number | null; uptime: number | null;
  apps: { id: number; name: string; type: string }[]; is_arrhub: boolean;
}
export interface GuestList { items: Guest[]; power_enabled: boolean; arrhub_vmid: string | null }
export interface Usage { used: number | null; total: number | null; pct: number | null }
export interface NodeStatus {
  node: string; nodes: { node: string; status: string }[]; version: string | null; pve: string | null; kernel: string | null;
  cpu_model: string | null; cpus: number | null; sockets: number | null; cpu: number | null; load: string[] | null; uptime: number | null;
  mem: Usage; swap: Usage; rootfs: Usage;
  storage: { id: string; type: string; content: string | null; shared: boolean; active: boolean; used: number | null; total: number | null; pct: number | null }[];
}
export interface RrdPoint { t: number; cpu?: number | null; mem?: number | null; maxmem?: number | null; netin?: number | null; netout?: number | null; load?: number | null; diskread?: number | null; diskwrite?: number | null }
export interface PveTask { upid: string; node: string; type: string; label: string; id: string | null; guest: string | null; user: string; start: string | null; end: string | null; state: "running" | "ok" | "warning" | "error"; reasons?: Reason[]; status: string | null }

export const POWER_LABEL: Record<PowerAction, string> = { start: "Start", shutdown: "Shut down", reboot: "Reboot" };
export const guestLabel = (g: { vmid: number; name?: string | null; type: string }) => `${g.type === "lxc" ? "LXC" : "VM"} ${g.vmid}${g.name ? ` (${g.name})` : ""}`;

export function formatUptime(s?: number | null): string {
  if (!s) return "–";
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
  return d ? `${d}d ${h}h` : h ? `${h}h ${m}m` : `${m}m`;
}

/** What the guest's status becomes, for the before/after confirmation diff. */
export function powerTarget(a: PowerAction): string { return a === "shutdown" ? "stopped" : "running"; }

/** Run a power action, then follow the Proxmox task in a toast until it finishes. */
export function usePower(proxmoxId: number) {
  type G = { vmid: number; name?: string | null; type: string };
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ guest, action }: { guest: G; action: PowerAction }) => {
      const label = `${POWER_LABEL[action]} ${guestLabel(guest)}`;
      const res = await api<{ upid: string | null }>(`/api/apps/${proxmoxId}/guests/${guest.vmid}/power`, { method: "POST", json: { action } });
      const t = toast.loading(`${label}…`);
      let done = false, ok = false, exit: string | null = null;
      for (let i = 0; i < 60 && res.upid && !done; i++) {
        await new Promise((r) => setTimeout(r, i < 5 ? 1000 : 2500));
        try {
          const s = await api<{ done: boolean; ok: boolean; exitstatus: string | null }>(`/api/apps/${proxmoxId}/power-task?upid=${encodeURIComponent(res.upid)}`);
          ({ done, ok } = s); exit = s.exitstatus;
        } catch { break; }
      }
      if (ok) toast.success(`${label}: done`, { id: t });
      else if (done) toast.error(`${label} failed`, { id: t, description: exit ?? undefined });
      else toast.message(`${label} is still running in Proxmox`, { id: t, description: "Check Proxmox → Tasks for the result." });
      qc.invalidateQueries({ queryKey: ["app", proxmoxId] });
      qc.invalidateQueries({ queryKey: ["home"] });
      return { ok, done };
    },
    onError: (e, v) => toast.error(`Couldn't ${POWER_LABEL[v.action].toLowerCase()} ${guestLabel(v.guest)}`, { description: appErr(e) }),
  });
}
