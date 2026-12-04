import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Sidebar } from "@/components/layout/Sidebar";
import { TooltipProvider } from "@/components/ui/tooltip";
import { HomePage } from "@/pages/Home";
import { tabsFor } from "@/pages/AppTab";
import { buildNav } from "@/lib/nav";
import { qk } from "@/lib/queries";
import type { Integration } from "@/lib/types";
import type { HomeData, HomeLayout } from "@/lib/home";
import { catalog, integration } from "./fixtures";

function wrap(ui: React.ReactNode, integrations: Integration[], home?: HomeData, layout?: Partial<HomeLayout>) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity, refetchInterval: false } } });
  qc.setQueryData(qk.catalog, catalog);
  qc.setQueryData(qk.integrations, integrations);
  qc.setQueryData(qk.status, Object.fromEntries(integrations.map((i) => [i.id, i.status])));
  qc.setQueryData(["pref", "home_settings"], {});
  qc.setQueryData(["pref", "home_layout"], layout ?? {});
  qc.setQueryData(["alerts", "open"], []);
  qc.setQueryData(["home"], home ?? { strip: { health: { online: 0, total: 0, warnings: 0 } }, widgets: {}, generated_at: new Date().toISOString() });
  return render(
    <QueryClientProvider client={qc}><TooltipProvider><MemoryRouter>{ui}</MemoryRouter></TooltipProvider></QueryClientProvider>,
  );
}

describe("Sidebar", () => {
  it("renders Home and Settings even with no apps", () => {
    wrap(<Sidebar sections={buildNav(catalog, [])} collapsed={false} />, []);
    expect(screen.getByRole("link", { name: /home/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /settings/i })).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Media Management" })).not.toBeInTheDocument();
  });

  it("lists configured apps under their section with a status dot", () => {
    const apps = [integration("sonarr", "Sonarr 4K"), integration("plex", "Living Room Plex", { status: { id: 0, state: "offline", version: null, latency_ms: null, error_kind: "unreachable", message: "", hint: "", checked_at: null, details: {} } })];
    wrap(<Sidebar sections={buildNav(catalog, apps)} collapsed={false} />, apps);
    const media = screen.getByRole("group", { name: "Media Management" });
    expect(within(media).getByText("Sonarr 4K")).toBeInTheDocument();
    const playback = screen.getByRole("group", { name: "Requests & Playback" });
    expect(within(playback).getByRole("img", { name: /offline/i })).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Infrastructure" })).not.toBeInTheDocument();
  });
});

describe("Home", () => {
  it("shows the welcome state when no apps are configured", () => {
    wrap(<HomePage />, []);
    expect(screen.getByRole("link", { name: /add your first app/i })).toHaveAttribute("href", "/settings/integrations?add=1");
  });

  it("renders one widget per enabled app and none for disabled ones", () => {
    wrap(<HomePage />, [integration("sonarr", "Sonarr"), integration("radarr", "Radarr Anime"), integration("plex", "Plex", { enabled: false })]);
    const widgets = screen.getByRole("region", { name: "App widgets" });
    expect(within(widgets).getByText("Sonarr")).toBeInTheDocument();
    expect(within(widgets).getByText("Radarr Anime")).toBeInTheDocument();
    expect(within(widgets).queryByText("Plex")).not.toBeInTheDocument();
  });

  it("isolates a failing app to its own widget with an Edit connection link", () => {
    const bad = integration("qbittorrent", "qBit", { status: { id: 0, state: "error", version: null, latency_ms: null, error_kind: "auth", message: "HTTP 401", hint: "Check key", checked_at: null, details: {} } });
    wrap(<HomePage />, [integration("sonarr", "Sonarr"), bad]);
    expect(screen.getByText("Invalid credentials", { selector: "p" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /edit connection/i })).toHaveAttribute("href", `/settings/integrations?edit=${bad.id}`);
  });
});

describe("App sub-tabs", () => {
  it("are generated from connector capabilities", () => {
    expect(tabsFor(catalog.connectors[0].capabilities).map((t) => t.label)).toEqual(["Status", "Queue", "Library"]);
    expect(tabsFor(catalog.connectors.find((c) => c.type === "plex")!.capabilities).map((t) => t.label)).toEqual(["Status", "Now Playing"]);
    expect(tabsFor(catalog.connectors.find((c) => c.type === "prowlarr")!.capabilities).map((t) => t.label)).toEqual(["Status", "Indexers", "Stats", "Apps", "Logs"]);
  });
});

describe("Home layout & strip", () => {
  it("respects saved order and hides hidden widgets", () => {
    const a = integration("sonarr", "Alpha"), b = integration("radarr", "Bravo"), c = integration("plex", "Charlie");
    wrap(<HomePage />, [a, b, c], undefined, { order: [c.id, a.id], hidden: [b.id], sizes: {} });
    const widgets = screen.getByRole("region", { name: "App widgets" });
    const names = within(widgets).getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
    expect(names).toEqual(["Charlie", "Alpha"]);
    expect(screen.getByText(/1 hidden widget/)).toBeInTheDocument();
  });

  it("only shows strip items the backend returned (no Seerr → no Pending requests)", () => {
    const home: HomeData = { strip: { health: { online: 1, total: 1, warnings: 0 }, downloads: { dl_speed: 2048, active: 2, clients_online: 1, clients: 1 } }, widgets: {}, generated_at: new Date().toISOString() };
    wrap(<HomePage />, [integration("qbittorrent", "qBit")], home);
    const strip = screen.getByRole("region", { name: "Stack summary" });
    expect(within(strip).getByText("Download speed")).toBeInTheDocument();
    expect(within(strip).getByText("2.0 KB/s")).toBeInTheDocument();
    expect(within(strip).queryByText("Pending requests")).not.toBeInTheDocument();
    expect(within(strip).queryByText("Now playing")).not.toBeInTheDocument();
  });

  it("renders app stats from the widget summary", () => {
    const s = integration("sonarr", "Sonarr");
    const home: HomeData = { strip: { health: { online: 1, total: 1, warnings: 0 } }, generated_at: new Date().toISOString(),
      widgets: { [s.id]: { summary: { series: 120, missing: 7, queue: { total: 3, attention: 1 }, upcoming_count: 4, upcoming: [], health: [] }, summary_error: null, history: [], lxc: { vmid: 105, name: "sonarr", type: "lxc", status: "running", cpu: 2.5, mem: 512 * 1024 * 1024, maxmem: 1024 ** 3, mem_pct: 50 } } } };
    wrap(<HomePage />, [s], home);
    expect(screen.getByText("120")).toBeInTheDocument();
    expect(screen.getByText("LXC 105")).toBeInTheDocument();
  });
});
