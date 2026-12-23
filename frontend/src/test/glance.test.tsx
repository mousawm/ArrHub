import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { NeedsAttention } from "@/components/NeedsAttention";
import { Sidebar } from "@/components/layout/Sidebar";
import { SummaryStrip } from "@/components/SummaryStrip";
import { ActivityFeed } from "@/components/ActivityFeed";
import { StatusDot } from "@/components/Status";
import { TooltipProvider } from "@/components/ui/tooltip";
import { BrainPage } from "@/pages/brain/BrainPage";
import { InfoStatusTab } from "@/pages/apps/InfoStatusTab";
import { downloadLabel } from "@/lib/journey";
import { buildNav } from "@/lib/nav";
import { qk } from "@/lib/queries";
import type { AttentionItem, HomeStrip } from "@/lib/home";
import type { Integration } from "@/lib/types";
import { catalog, integration } from "./fixtures";

function show(ui: React.ReactNode, integrations: Integration[] = [], data: [readonly unknown[], unknown][] = []) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity, refetchInterval: false } } });
  qc.setQueryData(qk.catalog, catalog);
  qc.setQueryData(qk.integrations, integrations);
  for (const [k, v] of data) qc.setQueryData(k, v);
  return render(<QueryClientProvider client={qc}><TooltipProvider><MemoryRouter initialEntries={["/"]}>{ui}</MemoryRouter></TooltipProvider></QueryClientProvider>);
}
const problem = (n: number, over: Partial<AttentionItem> = {}): AttentionItem => ({ key: `k${n}`, severity: "warning", title: `Problem ${n}`, detail: "", apps: [{ id: 1, name: "Sonarr", type: "sonarr" }],
  action: { label: "Open queue", href: "/app/1/queue" }, since: null, unalerted: false, ...over });

describe("Needs attention", () => {
  it("says what is wrong, in which apps, and where to fix it", () => {
    show(<NeedsAttention items={[
      problem(1, { title: "3 indexers are failing", detail: "Alpha, Beta and Gamma", apps: [{ id: 5, name: "Prowlarr", type: "prowlarr" }, { id: 1, name: "Sonarr", type: "sonarr" }], action: { label: "Open indexers", href: "/app/5/indexers" } }),
      problem(2, { severity: "error", action: { label: "How to fix", href: "https://wiki.servarr.com/x" }, unalerted: true })]} />);
    expect(screen.getByRole("heading", { name: "Needs attention 2" })).toBeInTheDocument();
    const [a, b] = within(screen.getByRole("list", { name: "Needs attention" })).getAllByRole("listitem");
    expect(within(a).getByText("Alpha, Beta and Gamma")).toBeInTheDocument();
    expect(within(a).getByRole("link", { name: "Prowlarr" })).toHaveAttribute("href", "/app/5");
    expect(within(a).getByRole("link", { name: "Sonarr" })).toHaveAttribute("href", "/app/1");
    expect(within(a).getByRole("link", { name: "Open indexers: 3 indexers are failing" })).toHaveAttribute("href", "/app/5/indexers");
    expect(within(b).getByRole("img", { name: "Error" })).toBeInTheDocument();
    expect(within(b).getByRole("link", { name: "How to fix: Problem 2 (opens in a new tab)" })).toHaveAttribute("href", "https://wiki.servarr.com/x");
    expect(screen.getByText(/^1 of these doesn't send an alert/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Alert rules" })).toHaveAttribute("href", "/settings/notifications");
  });
  it("starts with five and shows the rest on request", () => {
    show(<NeedsAttention items={[1, 2, 3, 4, 5, 6, 7].map((n) => problem(n))} />);
    expect(screen.queryByText("Problem 6")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show more (2 left)" }));
    expect(screen.getByText("Problem 7")).toBeInTheDocument();
    expect(screen.getByText("Problem 6").closest("li")).toContainElement(document.activeElement as HTMLElement); // the keyboard goes on there
    expect(screen.queryByRole("button", { name: /show more/i })).not.toBeInTheDocument();
    expect(screen.queryByText(/alert rule/i)).not.toBeInTheDocument();
  });
  it("takes no room when there's nothing to do", () => {
    const { container } = show(<NeedsAttention items={[]} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("Stack summary", () => {
  const strip = (health: Partial<HomeStrip["health"]>, rest: Partial<HomeStrip> = {}): HomeStrip => ({ health: { online: 9, total: 9, warnings: 0, ...health }, ...rest });
  it.each([
    [{}, "Nothing needs attention"],
    [{ warnings: 1 }, "1 needs attention"],
    [{ warnings: 8, rules_off: 5 }, "8 need attention · 5 alert rules off"],
    [{ rules_off: 1 }, "Nothing needs attention · 1 alert rule off"],
    [{ online: 7, checking: 2 }, "Checking 2 apps…"],
    [{ online: 8 }, "1 app down"],
  ])("%j reads %s", (health, text) => {
    show(<SummaryStrip strip={strip(health)} hidden={[]} />);
    expect(screen.getByText(text)).toBeInTheDocument();
  });
  it("doesn't call it quiet when the app that knows is offline", () => {
    show(<SummaryStrip strip={strip({}, { playing: { streams: null, transcode: null }, requests: { pending: null } })} hidden={[]} />);
    expect(screen.getByText("Media server offline")).toBeInTheDocument();
    expect(screen.getByText("Seerr offline")).toBeInTheDocument();
    expect(screen.queryByText("Nobody is watching")).not.toBeInTheDocument();
    expect(screen.queryByText("All caught up")).not.toBeInTheDocument();
  });
  it("counts the downloads that wait too", () => {
    show(<SummaryStrip strip={strip({}, { downloads: { dl_speed: 1024, active: 3, waiting: 64, clients: 1, clients_online: 1 } })} hidden={[]} />);
    expect(screen.getByText("3 downloading · 64 waiting")).toBeInTheDocument();
  });
});

describe("Sidebar", () => {
  it("is green only for an app without problems", () => {
    const [a, b] = [integration("sonarr", "Sonarr"), integration("radarr", "Radarr")];
    const c = integration("plex", "Plex", { status: { ...a.status, state: "offline" } });
    show(<Sidebar sections={buildNav(catalog, [a, b, c], [], { [a.id]: 2, [c.id]: 1 })} collapsed={false} />, [a, b, c]);
    expect(within(screen.getByRole("link", { name: /Sonarr/ })).getByRole("img", { name: "Online, 2 need attention" })).toBeInTheDocument();
    expect(within(screen.getByRole("link", { name: /Sonarr/ })).getByText("2")).toBeInTheDocument();
    expect(within(screen.getByRole("link", { name: /Radarr/ })).getByRole("img", { name: "Online" })).toBeInTheDocument();
    expect(within(screen.getByRole("link", { name: /Plex/ })).getByRole("img", { name: "Offline" })).toBeInTheDocument();
  });
  it("says it when collapsed", () => {
    const a = integration("sonarr", "Sonarr");
    show(<Sidebar sections={buildNav(catalog, [a], [], { [a.id]: 1 })} collapsed />, [a]);
    expect(screen.getByRole("link", { name: "Sonarr (online, 1 needs attention)" })).toBeInTheDocument();
  });
  it("stays red for an app that is offline", () => {
    render(<StatusDot state="offline" warnings={3} />);
    expect(screen.getByRole("img")).toHaveAccessibleName("Offline");
  });
});

describe("Words for a download", () => {
  it.each([
    [{ waiting: true, progress: 0 }, "Waiting to download"],
    [{ progress: 39.6 }, "Downloading 40%"],
    [{ progress: 99.8 }, "Downloading 99.8%"],
    [{ progress: 99.9, waiting: true, stuck: true }, "Stuck at 99.9%"],
    [{}, "Downloading"],
    [{ importing: true, progress: 100 }, "Importing"],
    [{ importing: true, waiting: true, progress: 100 }, "Waiting to import"],
    [{ attention: true, importing: true }, "Needs attention"],
    [{ importing: true, upgrade: true, progress: 100 }, "Upgrade: importing"],
  ])("%j reads %s", (d, text) => expect(downloadLabel(d)).toBe(text));
});

describe("Recent activity", () => {
  it("shows an upgrade as one", () => {
    const e = { title: "Dune", timeline: null, href: null, external: null, app: { id: 1, name: "Radarr", type: "radarr" } };
    show(<ActivityFeed />, [], [[["activity", 40], { errors: [], events: [{ ...e, ts: "2026-01-02T00:00:00Z", kind: "upgraded", detail: "Replaced the WEBDL-1080p file" }, { ...e, ts: "2026-01-01T00:00:00Z", kind: "replacing", detail: "The old file" }] }]]);
    const [a, b] = screen.getAllByRole("listitem");
    expect(a).toHaveTextContent("Upgraded · Dune");
    expect(b).toHaveTextContent("Old file removed · Dune");
  });
});

describe("Brain", () => {
  it("doesn't warn about searches that only wait for downloads", () => {
    const note = (rule: string, app_id: number, app: string, queue?: number) => ({ rule, app_id, text: `${app} ${rule}`, ...(queue ? { app, queue } : {}) });
    show(<BrainPage />, [], [[["brain"], { enabled: true, protect: { tags: [], categories: [], trackers: [] }, rules: [], at: null, running: false, every_minutes: 15, suggestions: [],
      totals: { days: 30, actions: 0, by_rule: {}, freed: 0, waiting: 0, failed: 0 }, notes: [note("search_all", 1, "Sonarr", 47), note("search", 1, "Sonarr", 47), note("search_all", 2, "Radarr", 9), note("stuck", 3, "qBit")] }]]);
    // BrainPage's own routes start at /brain; its overview is the index
    expect(screen.getByText("Some searches wait until there are fewer downloads: Sonarr has 47, Radarr has 9.")).toBeInTheDocument();
    expect(screen.getAllByRole("status").at(-1)).toHaveTextContent(/^qBit stuck$/);
  });
});

describe("App status", () => {
  it("shows when an app started the way the other pages do", () => {
    const a = integration("bazarr", "Bazarr");
    const day = new Date(Date.now() - 3 * 86400_000).toISOString();
    show(<InfoStatusTab app={a} />, [a], [[["app", a.id, "status"], { notices: [], sections: [{ title: "Bazarr", rows: [{ label: "Started", value: day, tone: null }, { label: "Version", value: "1.5", tone: null }] }] }]]);
    expect(screen.getByText("3d ago")).toHaveAttribute("title", new Date(day).toLocaleString());
    expect(screen.getByText("1.5")).toBeInTheDocument();
  });
});
