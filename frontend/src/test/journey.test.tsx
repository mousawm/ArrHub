import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { TimelineStep } from "@/lib/crossapp";
import { currentStage, journeyHref, journeyStages, stageHint, type JourneysData } from "@/lib/journey";
import { JourneyPage } from "@/pages/JourneyPage";
import { TooltipProvider } from "@/components/ui/tooltip";
import { integration } from "./fixtures";

const step = (key: string, state: TimelineStep["state"], title = key, extra: Partial<TimelineStep> = {}): TimelineStep =>
  ({ key, state, title, detail: "", ts: null, app: null, href: null, external: null, ...extra });
const names = { arr: "Radarr", seerr: "Seerr", client: "qBittorrent", bazarr: "Bazarr", lingarr: "Lingarr", media: "Jellyfin" };

describe("journey stages", () => {
  const apps = ["radarr", "seerr", "qbittorrent", "jellyfin"];
  it("follows a request that is downloading right now", () => {
    const s = journeyStages({ apps_considered: apps, steps: [step("requested", "done"), step("added", "done", "In Radarr"), step("grabbed", "done", "Grabbed"),
      step("downloading", "active", "Downloading", { progress: 40 }), step("available", "pending", "Not in Jellyfin yet")] }, "movie");
    expect(s.map((x) => x.key)).toEqual(["requested", "added", "search", "download", "import", "available", "watched"]);  // no Bazarr/Lingarr configured
    const now = currentStage(s);
    expect(s[now].key).toBe("download");
    expect(s[now].state).toBe("active");
    expect(stageHint(s[now], names)).toMatch(/Downloading in qBittorrent/);
  });
  it("fills in steps that must have happened and knows when it was watched", () => {
    const s = journeyStages({ apps_considered: apps, steps: [step("requested", "pending", "Not requested"), step("added", "done"),
      step("imported", "done", "On disk"), step("available", "done", "Available in Jellyfin", { watched: true, plays: 2 })] }, "movie");
    const by = Object.fromEntries(s.map((x) => [x.key, x]));
    expect(by.search.state).toBe("done");
    expect(by.search.implied).toBe(true);
    expect(by.requested.state).toBe("pending"); // "not requested" stays an honest answer
    expect(by.watched.state).toBe("done");
    expect(s[currentStage(s)].key).toBe("watched");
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

describe("Media journey page", () => {
  it("shows the route through the stack and what's on its way", () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity, refetchInterval: false } } });
    const radarr = integration("radarr", "Radarr");
    qc.setQueryData(["integrations"], [radarr]);
    const data: JourneysData = {
      days: 21, errors: [],
      stages: [{ key: "requested", label: "Requested" }, { key: "downloading", label: "Downloading" }, { key: "watched", label: "Watched" }],
      items: [{ key: "a", ref: { type: "movie", tmdb: 1, title: "Dune" }, type: "movie", title: "Dune", year: 2021, image: null, stage: "downloading",
        state: "active", detail: "Downloading 40%", ts: null, progress: 40, app: { id: radarr.id, name: "Radarr", type: "radarr" }, href: null,
        reached: ["requested", "downloading"], events: 3 }],
    };
    qc.setQueryData(["journeys"], data);
    render(<QueryClientProvider client={qc}><TooltipProvider><MemoryRouter initialEntries={["/journey"]}><JourneyPage /></MemoryRouter></TooltipProvider></QueryClientProvider>);
    expect(screen.getByRole("heading", { name: "Media journey" })).toBeInTheDocument();
    const steps = screen.getByRole("list", { name: "Journey steps" });
    expect(within(steps).getByText("Search & grab")).toBeInTheDocument();
    const cards = screen.getByRole("list", { name: "Titles on their way" });
    expect(within(cards).getByText("Dune")).toBeInTheDocument();
    expect(within(cards).getByRole("link")).toHaveAttribute("href", "/journey?type=movie&tmdb=1&title=Dune");
  });
});
