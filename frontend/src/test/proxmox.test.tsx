import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { TooltipProvider } from "@/components/ui/tooltip";
import { GuestsTab } from "@/pages/apps/proxmox/GuestsTab";
import { PowerDialog } from "@/pages/apps/proxmox/PowerDialog";
import { formatUptime, type GuestList } from "@/lib/proxmox";
import { integration } from "./fixtures";

const list = (power: boolean): GuestList => ({
  power_enabled: power, arrhub_vmid: "110",
  items: [
    { vmid: 105, name: "sonarr", type: "lxc", node: "pve", status: "running", template: false, lock: null, tags: ["media"], cpu: 3.2, cpus: 2, mem: 512e6, maxmem: 1024e6,
      mem_pct: 50, disk: 1e9, maxdisk: 8e9, disk_pct: 12.5, netin: 1e6, netout: 2e6, uptime: 90000, apps: [{ id: 2, name: "Sonarr", type: "sonarr" }], is_arrhub: false },
    { vmid: 110, name: "arrhub", type: "lxc", node: "pve", status: "running", template: false, lock: null, tags: [], cpu: 1, cpus: 1, mem: 1, maxmem: 2,
      mem_pct: 50, disk: null, maxdisk: null, disk_pct: null, netin: null, netout: null, uptime: 60, apps: [], is_arrhub: true },
    { vmid: 120, name: "old", type: "qemu", node: "pve", status: "stopped", template: false, lock: null, tags: [], cpu: 0, cpus: 4, mem: null, maxmem: 4e9,
      mem_pct: null, disk: null, maxdisk: null, disk_pct: null, netin: null, netout: null, uptime: null, apps: [], is_arrhub: false },
  ],
});

function wrap(ui: React.ReactNode, data?: GuestList, id = 9) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity, refetchInterval: false } } });
  if (data) qc.setQueryData(["app", id, "guests"], data);
  return render(<QueryClientProvider client={qc}><TooltipProvider><MemoryRouter>{ui}</MemoryRouter></TooltipProvider></QueryClientProvider>);
}

describe("Proxmox guests", () => {
  it("hides power buttons unless power actions are enabled (D22)", () => {
    const app = integration("proxmox", "PVE", { id: 9 });
    const { unmount } = wrap(<GuestsTab app={app} />, list(false));
    expect(screen.queryByRole("button", { name: /Reboot LXC 105/ })).not.toBeInTheDocument();
    expect(screen.getByText(/off \(the safe default\)/)).toBeInTheDocument();
    unmount();
    wrap(<GuestsTab app={app} />, list(true));
    const rows = within(screen.getByRole("list", { name: "Containers and VMs" })).getAllByRole("listitem");
    expect(within(rows[0]).getByRole("button", { name: "Reboot LXC 105 (sonarr)" })).toBeInTheDocument();
    expect(within(rows[0]).getByRole("button", { name: "Shut down LXC 105 (sonarr)" })).toBeInTheDocument();
    expect(within(rows[2]).getByRole("button", { name: "Start VM 120 (old)" })).toBeInTheDocument();
    expect(within(rows[2]).queryByRole("button", { name: /Reboot/ })).not.toBeInTheDocument();
    expect(within(rows[1]).getByText("ArrHub runs here")).toBeInTheDocument();
    expect(within(rows[0]).getByRole("link", { name: "Sonarr" })).toHaveAttribute("href", "/app/2");
  });
  it("hides power buttons in read-only mode even when enabled", () => {
    wrap(<GuestsTab app={integration("proxmox", "PVE", { id: 9, options: { read_only: true } })} />, list(true));
    expect(screen.queryByRole("button", { name: /Reboot/ })).not.toBeInTheDocument();
  });
});

describe("PowerDialog", () => {
  const g = { vmid: 110, name: "arrhub", type: "lxc", status: "running" };
  it("plain confirm, with a strong warning for ArrHub's own container (D23/D24)", () => {
    wrap(<PowerDialog guest={g} action="shutdown" isArrhub onConfirm={() => {}} onClose={() => {}} />);
    const dlg = screen.getByRole("alertdialog");
    expect(within(dlg).getByText(/This is the container ArrHub runs in/)).toBeInTheDocument();
    expect(within(dlg).getByText(/start this container again from the Proxmox web UI/)).toBeInTheDocument();
    expect(within(dlg).queryByRole("textbox")).not.toBeInTheDocument();
    expect(within(dlg).getByRole("button", { name: "Shut down" })).toBeEnabled();
  });
  it("no warning for other guests", () => {
    wrap(<PowerDialog guest={{ ...g, vmid: 105, name: "sonarr" }} action="reboot" isArrhub={false} apps={[{ name: "Sonarr" }]} onConfirm={() => {}} onClose={() => {}} />);
    expect(screen.queryByText(/ArrHub runs in/)).not.toBeInTheDocument();
    expect(screen.getByText("Sonarr")).toBeInTheDocument();
  });
  it("formats uptime", () => {
    expect(formatUptime(90000)).toBe("1d 1h");
    expect(formatUptime(3700)).toBe("1h 1m");
    expect(formatUptime(null)).toBe("–");
  });
});
