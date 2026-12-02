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
import { catalog, integration } from "./fixtures";

function wrap(ui: React.ReactNode, integrations: Integration[]) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity, refetchInterval: false } } });
  qc.setQueryData(qk.catalog, catalog);
  qc.setQueryData(qk.integrations, integrations);
  qc.setQueryData(qk.status, Object.fromEntries(integrations.map((i) => [i.id, i.status])));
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
    expect(screen.getByText("1 app needs attention")).toBeInTheDocument();
  });
});

describe("App sub-tabs", () => {
  it("are generated from connector capabilities", () => {
    expect(tabsFor(catalog.connectors[0].capabilities).map((t) => t.label)).toEqual(["Status", "Queue", "Library"]);
    expect(tabsFor(catalog.connectors[3].capabilities).map((t) => t.label)).toEqual(["Status", "Now Playing"]);
  });
});
