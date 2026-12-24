import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { buildNav } from "@/lib/nav";
import { accuracy, busiest, share, timeTicks, watchTime, type LibraryStats, type Person, type StatsServer, type Watching } from "@/lib/stats";
import type { Integration } from "@/lib/types";
import { StatisticsPage } from "@/pages/StatisticsPage";
import { catalog, integration } from "./fixtures";

const server = (over: Partial<StatsServer> = {}): StatsServer => ({ id: 1, name: "Jellyfin", type: "jellyfin", recording_since: "2026-03-10T12:00:00Z", synced: "2026-03-18T12:00:00Z", syncing: false, error: null, keeps: "last", ...over });
const person = (over: Partial<Person> = {}): Person => ({ key: "1:u1", name: "Ann", server: null, last_seen: "2026-03-18T12:00:00Z", seconds: 7200, plays: 2, movies: 1, episodes: 1, last: { title: "Harbour Lights", episode: "S01E01 · Pilot", at: "2026-03-18T12:00:00Z", ref: { type: "series", tvdb: 22 } }, ...over });
const hours = () => { const h = Array.from({ length: 7 }, () => Array(24).fill(0) as number[]); h[2][20] = 7200; h[4][21] = 1800; return h; };
const watching = (over: Partial<Watching> = {}): Watching => ({
  days: 30, history: true, first: "2026-03-01T12:00:00Z", servers: [server()],
  totals: { seconds: 9000, timed_seconds: 3000, plays: 3, movies: 1, episodes: 2, shows: 1, kinds: { movie: 6000, episode: 3000, other: 0 }, undated: 0, people: 2, accounts: 3 },
  over_time: { unit: "day", points: [{ date: "2026-03-17", movie: 6000, episode: 0, other: 0 }, { date: "2026-03-18", movie: 0, episode: 3000, other: 0 }] },
  hours: hours(), streams: { plays: 1, seconds: 3000, methods: [{ key: "transcode", plays: 1, seconds: 3000 }], apps: [{ key: "Web", plays: 1, seconds: 3000 }], devices: [{ key: "Laptop", plays: 1, seconds: 3000 }] },
  titles: [{ key: "movie:paper moons:2020", title: "Paper Moons", year: 2020, kind: "movie", image: null, ref: { type: "movie", tmdb: 11 }, seconds: 6000, episodes: null, viewers: 1, people: ["Ann"] }],
  people: [person(), person({ key: "1:u2", name: "Ben", seconds: 1800, last: null })], ...over,
});
const library = (over: Partial<LibraryStats> = {}): LibraryStats => {
  const sonarr = { id: 5, name: "Sonarr", type: "sonarr" }, jf = { id: 1, name: "Jellyfin", type: "jellyfin" };
  return {
    apps: [sonarr], players: [jf], bazarr: false, seerr: false, errors: [], subtitles: null, requests: null,
    disk: { movies: null, shows: 4, episodes: 120, size: 1024 ** 4, folders: [{ folder: "/tv", app: sonarr, titles: 4, size: 1024 ** 4 }] },
    added: [{ date: "2026-03-01", movies: null, shows: 2 }], downloads: [{ date: "2026-03-01", movies: null, episodes: 9 }],
    unwatched: { count: 1, size: 1024 ** 3, titles: 4, not_on_server: 1, items: [{ key: "5:1", title: "Glass Orchard", year: 2022, kind: "series", size: 1024 ** 3, added: null, image: null, app: sonarr, ref: { type: "series", tvdb: 9 } }] },
    ...over,
  };
};

function show(path: string, opts: { apps?: Integration[]; admin?: boolean; w?: Partial<Watching>; lib?: Partial<LibraryStats> } = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity, refetchInterval: false } } });
  qc.setQueryData(["auth"], { needs_setup: false, user: { id: 1, username: "admin", is_admin: opts.admin ?? true } });
  qc.setQueryData(["integrations"], opts.apps ?? [integration("plex", "Plex")]);
  qc.setQueryData(["stats", "watching", "30"], watching(opts.w));
  qc.setQueryData(["stats", "person", "1:u1", "30"], watching({ people: undefined }));
  qc.setQueryData(["stats", "person", "1:u2", "30"], watching({ people: undefined, titles: [] }));
  qc.setQueryData(["stats", "library"], library(opts.lib));
  qc.setQueryData(["stats", "quality"], { qualities: [{ label: "1080p", movies: null, episodes: 90, size: 5 }, { label: "720p", movies: null, episodes: 30, size: 5 }], errors: [] });
  return render(<QueryClientProvider client={qc}><MemoryRouter initialEntries={[path]}><StatisticsPage /></MemoryRouter></QueryClientProvider>);
}
/** A number tile, by its label. */
const tile = (label: string) => screen.getByText(label, { selector: "dt" }).parentElement!;

describe("statistics helpers", () => {
  it("writes watch time in hours, never days", () => {
    expect([0, 30, 2520, 153420, 920820].map(watchTime)).toEqual(["0m", "under 1m", "42m", "42h 37m", "255h 47m"]);
  });
  it("never rounds a small share down to nothing", () => {
    expect([share(1, 500), share(499, 500), share(1, 4), share(0, 4), share(0, 0)]).toEqual(["under 1%", "over 99%", "25%", "0%", "–"]);
  });
  it("marks the axis in round steps that always reach the top", () => {
    expect(timeTicks(11_800)).toEqual([0, 3600, 7200, 10_800, 14_400]);
    expect(timeTicks(0)).toEqual([0, 300]);
    for (const max of [59, 4000, 250_000, 9_000_000]) { const t = timeTicks(max); expect(t.at(-1)!).toBeGreaterThanOrEqual(max); expect(t.length).toBeLessThanOrEqual(5); }
  });
  it("finds the busiest day and hour", () => {
    expect(busiest(hours())).toEqual({ day: 2, hour: 20 });
    expect(busiest(hours().map((d) => d.map(() => 0)))).toBeNull();
  });
  it("says when watch time is an estimate, and nothing when ArrHub timed it all", () => {
    expect(accuracy(watching())).toMatch(/ArrHub has timed what plays since .*2026.*Jellyfin only keeps the last time/);
    const t = watching().totals;
    expect(accuracy(watching({ totals: { ...t, timed_seconds: t.seconds } }))).toBeNull();
    expect(accuracy(watching({ totals: { ...t, timed_seconds: t.seconds, undated: 12 } }))).toMatch(/^12 titles and episodes were marked/);
    expect(accuracy(watching({ servers: [server({ keeps: "all", name: "Plex" })] }))).not.toMatch(/only keeps/);
  });
  it("is in Tools once there is something to count", () => {
    const tools = (i: Integration[]) => buildNav(catalog, i).at(-1)!.tools!.map((t) => t.id);
    expect(tools([integration("radarr", "Radarr")])).toContain("statistics");
    expect(tools([integration("proxmox", "PVE")])).not.toContain("statistics");
  });
});

describe("Statistics page", () => {
  it("shows everyone's numbers, and opens a person", () => {
    show("/tools/statistics");
    expect(tile("Watch time")).toHaveTextContent("2h 30m3 plays");
    expect(tile("Average per person")).toHaveTextContent("1h 15m2 of 3 people watched");
    expect(screen.getByText("Movies 67%")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Paper Moons" })).toHaveAttribute("href", "/journey?type=movie&tmdb=11");
    expect(screen.getByText(/Transcoding/)).toBeInTheDocument();
    expect(screen.getByText(/from the 50m ArrHub saw playing/)).toBeInTheDocument();
    expect(within(screen.getByRole("table", { name: "When people watch" })).getAllByText("2h 0m")).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Ben" }));
    expect(screen.getByRole("tab", { name: "Per person" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("combobox", { name: "Person" })).toHaveValue("1:u2");
  });
  it("has the chart as a table", () => {
    show("/tools/statistics");
    fireEvent.click(screen.getByRole("radio", { name: "Table" }));
    expect(within(screen.getByRole("table", { name: "Watch time per day" })).getAllByRole("row")).toHaveLength(3);
  });
  it("keeps who watched what from people who aren't admins", () => {
    show("/tools/statistics?tab=person&person=1:u1", { admin: false, w: { people: undefined, titles: [{ ...watching().titles[0], people: null }] } });
    expect(screen.queryByRole("tab", { name: "Per person" })).not.toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Everyone" })).toHaveAttribute("aria-selected", "true");
    expect(screen.queryByText(/Ann/)).not.toBeInTheDocument();
  });
  const none = { ...watching().totals, seconds: 0, timed_seconds: 0, plays: 0, movies: 0, episodes: 0, shows: 0 };
  it("tells an empty period, a first read and a server that fails apart", () => {
    const a = show("/tools/statistics", { w: { totals: none } });
    expect(screen.getByText("Nothing watched in the last 30 days")).toBeInTheDocument();
    a.unmount();
    const b = show("/tools/statistics", { w: { totals: none, history: false, servers: [server({ synced: null, syncing: true })] } });
    expect(screen.getByText("Reading the watch history")).toBeInTheDocument();
    b.unmount();
    show("/tools/statistics", { w: { totals: none, history: false, servers: [server({ synced: null, error: "Wrong API key" })] } });
    expect(screen.getByText(/Couldn't check Jellyfin; so there's no watch history to show/)).toBeInTheDocument();
    expect(screen.getByText("Jellyfin: Wrong API key")).toBeInTheDocument();
    expect(screen.queryByText("Watch time")).not.toBeInTheDocument();
  });
  it("says so when devices and transcoding aren't known yet", () => {
    show("/tools/statistics", { w: { streams: null } });
    expect(screen.getByText(/Not known yet/)).toBeInTheDocument();
  });
  it("shows the library, and a dash for what isn't known", () => {
    show("/tools/statistics?tab=library", { apps: [integration("plex", "Plex"), integration("sonarr", "Sonarr")] });
    expect(tile("Movies")).toHaveTextContent("Movies–");
    expect(tile("Episodes")).toHaveTextContent("120from 4 shows");
    expect(screen.getByText("Glass Orchard")).toBeInTheDocument();
    expect(screen.getByText(/1 title on disk isn't in Jellyfin, so it's left out/)).toBeInTheDocument();
    expect(screen.getByText("75%")).toBeInTheDocument();
    expect(screen.getByText(/To see if requests get watched, add Seerr/)).toBeInTheDocument();
    expect(screen.queryByText("Without subtitles")).not.toBeInTheDocument();
  });
  it("doesn't guess what nobody watched when the media server can't be asked", () => {
    show("/tools/statistics?tab=library", { lib: { unwatched: null, errors: [{ id: 1, name: "Jellyfin", type: "jellyfin", message: "Timed out" }] } });
    expect(screen.getByText(/Not known right now/)).toBeInTheDocument();
    expect(screen.getByText("Jellyfin: Timed out")).toBeInTheDocument();
  });
  it("opens on the library without a media server, and points to the settings with nothing at all", () => {
    const a = show("/tools/statistics", { apps: [integration("radarr", "Radarr")] });
    expect(screen.getByRole("tab", { name: "Library" })).toHaveAttribute("aria-selected", "true");
    a.unmount();
    show("/tools/statistics", { apps: [] });
    expect(screen.getByText("Nothing to count yet")).toBeInTheDocument();
  });
});
