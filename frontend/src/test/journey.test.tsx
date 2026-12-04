import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { Timeline, TimelineStep } from "@/lib/crossapp";
import { currentStage, journeyHref, journeyStages, missingSummary, seasonsOf, shelfOf, stageHint, type Episode, type JourneysData, type LibraryData, type LibraryTitle } from "@/lib/journey";
import { JourneyPage } from "@/pages/JourneyPage";
import { TooltipProvider } from "@/components/ui/tooltip";
import { integration } from "./fixtures";

const step = (key: string, state: TimelineStep["state"], title = key, extra: Partial<TimelineStep> = {}): TimelineStep =>
  ({ key, state, title, detail: "", ts: null, app: null, href: null, external: null, ...extra });
const names = { arr: "Radarr", seerr: "Seerr", client: "qBittorrent", bazarr: "Bazarr", lingarr: "Lingarr", media: "Jellyfin" };
const ep = (id: number, season: number, episode: number, over: Partial<Episode> = {}): Episode => ({
  id, season, episode, title: `Episode ${episode}`, has_file: false, air_date: "2024-01-01T00:00:00Z", monitored: true, aired: true,
  quality: null, size: null, file: null, download: null, ...over,
});

describe("journey stages", () => {
  const apps = ["radarr", "seerr", "qbittorrent", "jellyfin"];
  it("follows a request that is downloading right now", () => {
    const s = journeyStages({ apps_considered: apps, steps: [step("requested", "done"), step("added", "done", "In Radarr"), step("grabbed", "done", "Grabbed"),
      step("downloading", "active", "Downloading", { progress: 40 }), step("available", "pending", "Not in Jellyfin yet")] }, "movie");
    expect(s.map((x) => x.key)).toEqual(["requested", "added", "search", "download", "import", "available"]);  // no Bazarr/Lingarr configured, and no "watched"
    const now = currentStage(s);
    expect(s[now].key).toBe("download");
    expect(s[now].state).toBe("active");
    expect(stageHint(s[now], names)).toMatch(/Downloading in qBittorrent/);
  });
  it("fills in steps that must have happened and ends when it's ready to watch", () => {
    const s = journeyStages({ apps_considered: apps, steps: [step("requested", "pending", "Not requested"), step("added", "done"),
      step("imported", "done", "On disk"), step("available", "done", "Available in Jellyfin")] }, "movie");
    const by = Object.fromEntries(s.map((x) => [x.key, x]));
    expect(by.search.state).toBe("done");
    expect(by.search.implied).toBe(true);
    expect(by.requested.state).toBe("pending"); // "not requested" is an honest answer
    expect(s[currentStage(s)].key).toBe("available");
    expect(s[currentStage(s)].state).toBe("done");
  });
  it("puts a show that is downloading an episode at the download step", () => {
    const s = journeyStages({ apps_considered: ["sonarr", "qbittorrent"], steps: [step("added", "done", "In Sonarr"), step("grabbed", "pending", "Waiting for a release"),
      step("downloading", "active", "Downloading", { progress: 65 })] }, "series");
    const by = Object.fromEntries(s.map((x) => [x.key, x]));
    expect(by.search.state).toBe("done");
    expect(by.search.implied).toBe(true);
    expect(s[currentStage(s)].key).toBe("download");
  });
  it("treats 'Not in Radarr' as not added yet", () => {
    const s = journeyStages({ apps_considered: ["radarr", "seerr"], steps: [step("requested", "waiting"), step("grabbed", "pending", "Not in Radarr")] }, "movie");
    const by = Object.fromEntries(s.map((x) => [x.key, x]));
    expect(by.added.state).toBe("pending");
    expect(by.search.steps).toHaveLength(0);
    expect(s[currentStage(s)].key).toBe("requested");
    expect(stageHint(by.requested, names)).toMatch(/Waiting for approval in Seerr/);
  });
  it("links journeys like timelines", () => {
    expect(journeyHref({ type: "series", tvdb: 121361, title: "Game of Thrones" })).toBe("/journey?type=series&tvdb=121361&title=Game+of+Thrones");
  });
});

describe("library helpers", () => {
  const title = (copy: Partial<LibraryTitle["copies"][number]>): LibraryTitle => ({
    key: "k", ref: { type: "series", title: "X" }, title: "X", sort_title: "x", year: null, image: null, journey: null,
    copies: [{ app: { id: 1, name: "Sonarr", type: "sonarr" }, id: 1, title: "X", year: null, monitored: true, status: null, missing: 0, has_file: false, added: null, size: null, ...copy }],
  });
  it("places titles on shelves", () => {
    expect(shelfOf(title({ have: 10, want: 10 }), "series")).toBe("complete");
    expect(shelfOf(title({ have: 8, want: 10, missing: 2 }), "series")).toBe("missing");
    expect(shelfOf(title({ have: 8, want: 10, missing: 2, monitored: false }), "series")).toBe("unmonitored");
    expect(shelfOf(title({ has_file: false, available: false }), "movie")).toBe("upcoming");
    expect(shelfOf(title({ has_file: true }), "movie")).toBe("complete");
  });
  it("groups episodes into seasons with specials last", () => {
    const s = seasonsOf([ep(1, 0, 1), ep(2, 2, 1, { has_file: true }), ep(3, 1, 2), ep(4, 1, 1, { download: { progress: 10, status: "downloading", state: null, attention: false, messages: [] } }),
      ep(5, 1, 3, { aired: false })]);
    expect(s.map((x) => x.season)).toEqual([1, 2, 0]);
    expect(s[0].episodes.map((e) => e.episode)).toEqual([1, 2, 3]);
    expect([s[0].have, s[0].missing, s[0].downloading, s[0].upcoming]).toEqual([0, 1, 1, 1]);
  });
  it("explains what asking for the missing pieces did", () => {
    expect(missingSummary({ episodes: 3, searching: 2, upcoming: 1, monitored: 2, series_monitored: true, command: null }, "Sonarr", "series"))
      .toBe("Sonarr is searching for 2 episodes now; 1 more is grabbed as it airs; the series is monitored again.");
    expect(missingSummary({ episodes: 0, searching: 1, upcoming: 0, monitored: 1, series_monitored: false, command: null }, "Radarr", "movie"))
      .toBe("Radarr is searching for it now; it's monitored now.");
  });
});

function setup(path: string, seed: (qc: QueryClient, sonarr: ReturnType<typeof integration>) => void) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity, refetchInterval: false } } });
  const radarr = integration("radarr", "Radarr");
  const sonarr = integration("sonarr", "Sonarr");
  qc.setQueryData(["integrations"], [radarr, sonarr]);
  seed(qc, sonarr);
  render(<QueryClientProvider client={qc}><TooltipProvider><MemoryRouter initialEntries={[path]}><JourneyPage /></MemoryRouter></TooltipProvider></QueryClientProvider>);
  return { qc, radarr, sonarr };
}

describe("Media journey page", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("shows the route through the stack and what's on its way", () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity, refetchInterval: false } } });
    const radarr = integration("radarr", "Radarr");
    qc.setQueryData(["integrations"], [radarr]);
    const data: JourneysData = {
      days: 21, errors: [],
      stages: [{ key: "requested", label: "Requested" }, { key: "downloading", label: "Downloading" }],
      items: [{ key: "a", ref: { type: "movie", tmdb: 1, title: "Dune" }, type: "movie", title: "Dune", year: 2021, image: null, stage: "downloading",
        state: "active", detail: "Downloading 40%", ts: null, progress: 40, app: { id: radarr.id, name: "Radarr", type: "radarr" }, href: null,
        reached: ["requested", "downloading"], events: 3 }],
    };
    qc.setQueryData(["journeys"], data);
    render(<QueryClientProvider client={qc}><TooltipProvider><MemoryRouter initialEntries={["/journey"]}><JourneyPage /></MemoryRouter></TooltipProvider></QueryClientProvider>);
    expect(screen.getByRole("heading", { name: "Media journey" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /On their way/ })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tab", { name: /Movies/ })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /Shows/ })).toBeInTheDocument();
    const steps = screen.getByRole("list", { name: "Journey steps" });
    expect(within(steps).getByText("Search & grab")).toBeInTheDocument();
    expect(within(steps).queryByText("Watched")).not.toBeInTheDocument();
    const cards = screen.getByRole("list", { name: "Titles on their way" });
    expect(within(cards).getByText("Dune")).toBeInTheDocument();
    expect(within(cards).getByRole("link")).toHaveAttribute("href", "/journey?type=movie&tmdb=1&title=Dune");
  });

  it("lists every show with what it has and where it is on its way", () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity, refetchInterval: false } } });
    const sonarr = integration("sonarr", "Sonarr");
    qc.setQueryData(["integrations"], [sonarr]);
    const app = { id: sonarr.id, name: "Sonarr", type: "sonarr" };
    const copy = { app, id: 1, title: "", year: 2022, monitored: true, status: "continuing", has_file: true, added: null, size: null, seasons: 2 };
    const lib: LibraryData = {
      type: "series", errors: [], apps: [app], stages: [{ key: "downloading", label: "Downloading" }],
      items: [
        { key: "a", ref: { type: "series", tvdb: 2, title: "Andor" }, title: "Andor", sort_title: "andor", year: 2022, image: null, journey: null,
          copies: [{ ...copy, title: "Andor", have: 12, want: 12, missing: 0, percent: 100 }] },
        { key: "s", ref: { type: "series", tvdb: 1, title: "Severance" }, title: "Severance", sort_title: "severance", year: 2022, image: null,
          journey: { stage: "downloading", state: "active", detail: "", progress: 40, ts: null },
          copies: [{ ...copy, title: "Severance", have: 8, want: 10, missing: 2, percent: 80 }] },
      ],
    };
    qc.setQueryData(["journey-library", "series"], lib);
    render(<QueryClientProvider client={qc}><TooltipProvider><MemoryRouter initialEntries={["/journey?tab=shows"]}><JourneyPage /></MemoryRouter></TooltipProvider></QueryClientProvider>);
    expect(screen.getByRole("tab", { name: /Shows/ })).toHaveAttribute("aria-selected", "true");
    const grid = screen.getByRole("list", { name: "Shows in your library" });
    const sev = within(grid).getByText("Severance").closest("a")!;
    expect(sev).toHaveAttribute("href", "/journey?type=series&tvdb=1&title=Severance&from=shows");
    expect(within(sev).getByText("Downloading 40%")).toBeInTheDocument();
    expect(within(sev).getByText("Missing 2")).toBeInTheDocument();
    expect(within(grid).getByText("Andor").closest("a")!).toHaveTextContent("Complete");
    fireEvent.click(screen.getByRole("button", { name: /^Missing/ }));
    expect(within(grid).queryByText("Andor")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /On its way/ }));
    expect(within(grid).getByText("Severance")).toBeInTheDocument();
  });

  it("shows seasons and episodes, and asks Sonarr for the missing ones", async () => {
    const episodes = [
      ep(1, 1, 1, { has_file: true, quality: "WEBDL-1080p", size: 2e9 }), ep(2, 1, 2), ep(3, 2, 1, { monitored: false }),
      ep(4, 2, 2, { download: { progress: 40, status: "downloading", state: null, attention: false, messages: [] } }), ep(5, 2, 3, { aired: false, air_date: null, monitored: false }),
    ];
    let t: Timeline | null = null;
    const { sonarr } = setup("/journey?type=series&tvdb=1&title=Severance&from=shows", (qc, sonarr) => {
    t = {
      ref: { type: "series", tvdb: 1, title: "Severance" }, errors: [], events: [], apps_considered: ["sonarr"],
      meta: { title: "Severance", year: 2022, type: "series", poster: null, links: [],
        arr_items: [{ id: sonarr.id, name: "Sonarr", type: "sonarr", item_id: 7, monitored: true, has_file: true, missing: 2, size: 1, have: 2, want: 4 }] },
      steps: [step("added", "done", "In Sonarr"), step("downloading", "active", "Downloading", { progress: 40 })],
    };
    qc.setQueryData(["timeline", "/timeline?type=series&tvdb=1&title=Severance"], t);
    qc.setQueryData(["app", sonarr.id, "library/7/episodes"], episodes);
    });
    const calls: { url: string; body: unknown }[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, body: init?.body ? JSON.parse(String(init.body)) : null });
      const body = url.includes("/missing") ? { episodes: 1, searching: 1, upcoming: 0, monitored: 0, series_monitored: false, command: null }
        : url.endsWith("/episodes") ? episodes : url.startsWith("/api/timeline") ? t : {};
      return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    }));

    expect(screen.getByRole("link", { name: /All shows/ })).toHaveAttribute("href", "/journey?tab=shows");
    expect(screen.getByRole("list", { name: "Journey" })).toBeInTheDocument();
    expect(screen.queryByText("Watched")).not.toBeInTheDocument();
    const lib = screen.getByRole("region", { name: "In your library" });
    expect(lib).toHaveTextContent("1 of 5 episodes on disk");
    expect(lib).toHaveTextContent("2 missing");
    expect(within(lib).getByRole("button", { name: /Get all missing \(3\)/ })).toBeInTheDocument();

    fireEvent.click(within(lib).getByRole("button", { name: /Season 2/ }));
    const s2 = within(lib).getByRole("list", { name: "Season 2 episodes" });
    expect(s2).toHaveTextContent("Downloading 40%");
    expect(s2).toHaveTextContent("No air date yet");
    expect(s2).toHaveTextContent("not monitored");

    fireEvent.click(within(s2).getByRole("button", { name: "Get Severance S02E01" }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith(`/api/apps/${sonarr.id}/library/7/missing`))).toBe(true));
    expect(calls.find((c) => c.url.includes("/missing"))!.body).toEqual({ label: "Severance S02E01", episode_ids: [3] });

    // a whole season asks first, then sends the season's missing and unaired-unmonitored episodes
    fireEvent.click(within(lib).getByRole("button", { name: "Get missing episodes of season 2" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent("Sonarr will monitor these 2 episodes");
    fireEvent.click(within(dialog).getByRole("button", { name: "Get them" }));
    await waitFor(() => expect(calls.filter((c) => c.url.includes("/missing"))).toHaveLength(2));
    expect(calls.filter((c) => c.url.includes("/missing"))[1].body).toEqual({ label: "Severance season 2", episode_ids: [3, 5], season: 2 });
  });
});
