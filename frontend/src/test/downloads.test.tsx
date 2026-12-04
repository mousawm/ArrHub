import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { TooltipProvider } from "@/components/ui/tooltip";
import { DownloadsTab } from "@/pages/apps/downloads/DownloadsTab";
import { deleteConfirmText, filterItems, groupCounts, parseHms, type DownloadItem, type DownloadsData } from "@/lib/downloads";
import { integration } from "./fixtures";

const t = (over: Partial<DownloadItem>): DownloadItem => ({ id: "a".repeat(40), name: "Dune.2021.2160p", state: "downloading", group: "downloading", label: "Downloading",
  progress: 50, size: 100, size_left: 50, dl_speed: 10, ul_speed: 1, eta: 60, ratio: 0.5, seeds: 1, seeds_total: 2, peers: 0, peers_total: 1, category: "radarr", tags: [], ...over });

describe("download helpers", () => {
  it("counts and filters by group, category and search", () => {
    const items = [t({}), t({ id: "b".repeat(40), group: "seeding", category: "tv-sonarr", name: "Show.S01" }), t({ id: "c".repeat(40), group: "error" })];
    expect(groupCounts(items)).toEqual({ all: 3, downloading: 1, seeding: 1, error: 1 });
    expect(filterItems(items, "all", "tv-sonarr", "").map((i) => i.name)).toEqual(["Show.S01"]);
    expect(filterItems(items, "downloading", "all", "dune")).toHaveLength(1);
  });
  it("requires typing only when files will be deleted (D3/D14)", () => {
    expect(deleteConfirmText(1, false)).toBeUndefined();
    expect(deleteConfirmText(3, true)).toBe("remove 3");
    expect(parseHms("1:02:03")).toBe(3723);
  });
});

function renderTab(readOnly: boolean) {
  const app = integration("qbittorrent", "qBit", { options: { read_only: readOnly } });
  const data: DownloadsData = { client: "qbittorrent", speed: { dl: 1000, ul: 10, dl_limit: 0, ul_limit: 0 }, alt_speed: false, paused: null, speed_limit_pct: null,
    categories: ["radarr"], items: [t({ owner: { integration_id: 9, name: "Radarr 4K", type: "radarr" } })] };
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity, refetchInterval: false } } });
  qc.setQueryData(["app", app.id, "downloads"], data);
  qc.setQueryData(["home"], { strip: { health: { online: 1, total: 1, warnings: 0 } }, widgets: {}, generated_at: "" });
  render(<QueryClientProvider client={qc}><TooltipProvider><MemoryRouter><DownloadsTab app={app} /></MemoryRouter></TooltipProvider></QueryClientProvider>);
}

describe("Downloads tab", () => {
  // jsdom has no layout; give the virtualized scroll container a size so rows render.
  beforeAll(() => {
    // @tanstack/virtual-core measures the scroll element with clientWidth/clientHeight.
    Object.defineProperty(HTMLElement.prototype, "clientHeight", { configurable: true, get: () => 800 });
    Object.defineProperty(HTMLElement.prototype, "clientWidth", { configurable: true, get: () => 1200 });
  });
  it("links each item to its owning *arr instance", () => {
    renderTab(false);
    expect(screen.getByRole("link", { name: "Radarr 4K" })).toHaveAttribute("href", "/app/9/queue");
    expect(screen.getByRole("switch", { name: /Alternative speed limits/ })).toBeInTheDocument();
  });
  it("hides every control in read-only mode", () => {
    renderTab(true);
    expect(screen.getByText("Dune.2021.2160p")).toBeInTheDocument(); // rows do render
    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Actions for/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  });
  it("asks to type 'remove 1' only when deleting files", async () => {
    const user = userEvent.setup();
    renderTab(false);
    await user.click(screen.getByRole("button", { name: /Actions for Dune/ }));
    await user.click(await screen.findByRole("menuitem", { name: /Remove/ }));
    const dlg = await screen.findByRole("alertdialog");
    expect(within(dlg).getByRole("button", { name: "Remove" })).toBeEnabled();
    await user.click(within(dlg).getByRole("switch", { name: /Also delete downloaded files/ }));
    expect(within(dlg).getByRole("button", { name: "Remove" })).toBeDisabled();
    await user.type(within(dlg).getByLabelText("Type remove 1 to confirm"), "remove 1");
    expect(within(dlg).getByRole("button", { name: "Remove" })).toBeEnabled();
  });
});
