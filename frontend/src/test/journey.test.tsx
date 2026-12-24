import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { Timeline, TimelineStep } from "@/lib/crossapp";
import {
  currentStage, episodeRanges, episodesOut, gapsOf, journeyHref, journeyStages, journeySummary, langState, marksOf, missingSummary, seasonsOf, shelfOf, sameDownload, shownSteps, stageHint, unitOfEpisode, whereLabel,
  type Coverage, type Episode, type JourneysData, type LibraryData, type LibraryTitle,
} from "@/lib/journey";
import { JourneyPage } from "@/pages/JourneyPage";
import { translateOutcome } from "@/pages/journey/Coverage";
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
    expect(stageHint(s[now], names)).toBe("Radarr puts it in your library once qBittorrent has downloaded it.");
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
  it("doesn't call a title downloaded because the media server lists it while Radarr has no file", () => {
    const s = journeyStages({ apps_considered: apps, steps: [step("requested", "done"), step("added", "done", "In Radarr"), step("grabbed", "waiting", "Waiting for a release"),
      step("available", "done", "Available in Jellyfin")] }, "movie");
    const by = Object.fromEntries(s.map((x) => [x.key, x.state]));
    expect([by.search, by.download, by.import]).toEqual(["waiting", "pending", "pending"]);
    expect(s[currentStage(s)].key).toBe("search");
    expect(journeySummary(s)).toEqual({ lead: "Ready to watch", rest: "Search & grab: waiting" });
  });
  it("shows what's queued for a show that has other episodes already, and says a season pack once", () => {
    const pack = [1, 2, 3].map((n) => step("downloading", "waiting", "Queued in download client", { detail: "0%", release: "Pack", app: { id: 1, name: "Sonarr", type: "sonarr" },
      queue: { id: n, media_title: "Show", label: `S01E0${n} · Name`, release: "Pack", download_id: "P", delayed: false } }));
    const client = step("downloading", "waiting", "Queued in qBittorrent", { detail: "0% of 52.7 GB", download_id: "P" });
    const s = journeyStages({ apps_considered: ["sonarr", "qbittorrent", "jellyfin"], steps: [step("added", "done"), step("grabbed", "done"), ...pack, client, step("imported", "done"), step("available", "done")] }, "series");
    const now = s[currentStage(s)];
    expect([now.key, now.state, now.implied]).toEqual(["download", "waiting", false]);
    expect(journeySummary(s, 4)).toEqual({ lead: "Ready to watch", rest: "Download: waiting (3 episodes) · 4 episodes still missing" });
    const shown = shownSteps(now.steps);
    expect(shown.map((x) => x.detail)).toEqual(["3 episodes (S01E01–E03) · 0% of 52.7 GB"]);
    expect(shown[0].group).toHaveLength(3);
    pack[1].state = "failed"; // one that's different speaks for itself
    expect(shownSteps(now.steps).map((x) => x.state)).toEqual(["waiting", "failed"]);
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
  const full = ["sonarr", "seerr", "qbittorrent", "bazarr", "lingarr", "jellyfin"];
  it("says a finished title is ready, not stuck at a translation nobody needs", () => {
    const s = journeyStages({ apps_considered: full, steps: [step("requested", "pending"), step("added", "done"), step("grabbed", "done"), step("imported", "done"),
      step("subtitles", "done"), step("translated", "pending"), step("available", "done")] }, "series");
    expect(s[currentStage(s)].key).toBe("available");
    expect(s.filter((x) => x.optional).map((x) => x.key)).toEqual(["requested", "translate"]);
    expect(journeySummary(s)).toEqual({ lead: "Ready to watch", rest: "" });
    expect(journeySummary(s, 2)).toEqual({ lead: "Ready to watch", rest: "2 episodes still missing" });
  });

  it("still says what's outstanding on a title you can already watch", () => {
    const s = journeyStages({ apps_considered: full, steps: [step("added", "done"), step("imported", "done"), step("subtitles", "waiting"), step("available", "done")] }, "series");
    expect(journeySummary(s)).toEqual({ lead: "Ready to watch", rest: "Subtitles: waiting" });
  });

  it("puts a download that can't be imported at Import, with the way to fix it", () => {
    const s = journeyStages({ apps_considered: ["radarr", "qbittorrent", "jellyfin"], steps: [step("added", "done"), step("grabbed", "done"),
      step("downloading", "failed", "In queue · completed", { href: "/app/2/queue?id=9", manual_import: "/app/2/manual-import?downloadId=ABC" }), step("available", "pending")] }, "movie");
    const now = s[currentStage(s)];
    expect([now.key, now.state]).toEqual(["import", "failed"]);
    expect(s.find((x) => x.key === "download")).toMatchObject({ state: "done", implied: true });
    expect(stageHint(now, names)).toContain("Radarr couldn't import it");
    expect(journeySummary(s)).toEqual({ lead: "Import: needs attention", rest: "3 of 5 steps done" });
  });

  it("ends at the library when there's no media server, not at a translation nobody needs", () => {
    const s = journeyStages({ apps_considered: ["radarr", "bazarr", "lingarr"], steps: [step("added", "done"), step("imported", "done"), step("subtitles", "done"), step("translated", "pending")] }, "movie");
    expect(s[currentStage(s)].key).toBe("subtitles");
    expect(journeySummary(s)).toEqual({ lead: "In your library", rest: "" });
  });

  it("knows which queue items are one download", () => {
    const q = (id: number, download_id: string | null, app = 1) => step("downloading", "failed", "Blocked", { app: { id: app, name: "Sonarr", type: "sonarr" }, queue: { id, media_title: "Show", label: `S01E0${id}`, release: "r", download_id, delayed: false } });
    const all = [q(1, "P"), q(2, "P"), q(3, "X"), q(4, "P", 2), q(5, null), q(6, null)];
    expect(sameDownload(all[1], all).map((x) => x.queue!.id)).toEqual([1, 2]);
    expect(sameDownload(all[4], all)).toEqual([all[4]]);
  });

  it("names where a title is in plain words", () => {
    const at = (stage: string, state: TimelineStep["state"], group: "attention" | "moving" | "finished", progress: number | null = null) => whereLabel({ stage, state, group, progress });
    expect(at("requested", "waiting", "moving")).toBe("Waiting for approval");
    expect(at("approved", "failed", "finished")).toBe("Declined");
    expect(at("grabbed", "waiting", "attention")).toBe("Never imported");
    expect(at("downloading", "active", "moving", 39.6)).toBe("Downloading 40%");
    expect(at("downloading", "failed", "attention")).toBe("Needs attention");
    expect(at("imported", "done", "finished")).toBe("In your library");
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
  it("doesn't call a show complete while episodes nobody is looking for are missing", () => {
    const bleach = title({ have: 50, want: 50, not_monitored: 366 });
    expect(shelfOf(bleach, "series")).toBe("partial");
    expect(episodesOut(bleach.copies[0])).toBe(416);
    expect(shelfOf(title({ have: 0, want: 0, not_monitored: 24 }), "series")).toBe("unmonitored");
    expect(shelfOf(title({ have: 50, want: 50, not_monitored: null }), "series")).toBe("complete"); // couldn't be checked: said elsewhere
    expect(shelfOf(title({ have: 8, want: 10, missing: 2, coming: 2 }), "series")).toBe("coming");
    expect(shelfOf(title({ has_file: false, available: true, coming: 1 }), "movie")).toBe("coming");
  });
  it("marks what a title is missing, and nothing else", () => {
    const labels = (c: Parameters<typeof title>[0], kind: "movie" | "series" = "series") => marksOf(title(c), kind).map((m) => m.label);
    expect(labels({ have: 0, want: 12, missing: 12, not_monitored: 0 })).toEqual(["12 missing"]);
    expect(labels({ have: 11, want: 12, missing: 1 })).toEqual(["1 missing"]);
    expect(labels({ have: 50, want: 50, not_monitored: 366, no_subtitles: { count: 33, languages: ["Arabic", "English"] } })).toEqual(["33 missing subs", "366 not monitored"]);
    expect(labels({ have: 6, want: 6, no_subtitles: { count: 6, languages: ["English"] } })).toEqual(["6 without English subs"]);
    expect(marksOf(title({ no_subtitles: { count: 33, languages: ["Arabic", "English"] }, have: 50, want: 50 }), "series")[0].full).toBe("33 episodes missing Arabic or English subtitles");
    expect(labels({ have: 8, want: 10, missing: 2, coming: 2 })).toEqual([]); // on its way
    expect(labels({ have: 0, want: 12, missing: 12, coming: 1 })).toEqual(["11 missing"]);
    expect(labels({ have: 10, want: 10, not_monitored: 0 })).toEqual([]);
    expect(labels({ has_file: false, available: true }, "movie")).toEqual(["Missing"]);
    expect(labels({ has_file: false, available: false }, "movie")).toEqual([]); // not out yet
    expect(labels({ has_file: false, available: true, coming: 1 }, "movie")).toEqual([]);
    expect(labels({ has_file: false, available: true, monitored: false }, "movie")).toEqual(["Not monitored"]);
    expect(labels({ has_file: true, no_subtitles: { count: 1, languages: ["Arabic"] } }, "movie")).toEqual(["No Arabic subs"]);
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
  qc.setQueryData(["integrations"], [radarr, sonarr, integration("bazarr", "Bazarr", { id: 90 }), integration("lingarr", "Lingarr", { id: 91 })]);
  seed(qc, sonarr);
  render(<QueryClientProvider client={qc}><TooltipProvider><MemoryRouter initialEntries={[path]}><JourneyPage /></MemoryRouter></TooltipProvider></QueryClientProvider>);
  return { qc, radarr, sonarr };
}

const cov = (sonarrId = 1): Coverage => ({
  title: "Severance", errors: [], languages: [{ code: "ar", name: "Arabic" }, { code: "en", name: "English" }],
  bazarr: { id: 90, name: "Bazarr", type: "bazarr" }, lingarr: { id: 91, name: "Lingarr", type: "lingarr", media_id: 7, targets: ["ar"], sources: ["en"] },
  items: {
    "1:1": { bazarr_id: sonarrId, lingarr_id: 70, translations: [], subs: [{ code: "en", name: "English", state: "have", forced: false, hi: false }, { code: "ar", name: "Arabic", state: "embedded", forced: false, hi: false }] },
    "1:2": { bazarr_id: 2, lingarr_id: 71, translations: [], subs: [{ code: "en", name: "English", state: "have", forced: false, hi: false }, { code: "ar", name: "Arabic", state: "missing", forced: false, hi: false }] },
    "2:1": { bazarr_id: 3, lingarr_id: 72, subs: [{ code: "en", name: "English", state: "have", forced: false, hi: false }, { code: "ar", name: "Arabic", state: "missing", forced: false, hi: false }],
      translations: [{ job_id: 9, target: "ar", source: "en", status: "failed", progress: null, error: "Rate limited", updated: null }] },
    "2:2": { bazarr_id: 4, lingarr_id: null, translations: [], subs: [{ code: "en", name: "English", state: "missing", forced: false, hi: false }, { code: "ar", name: "Arabic", state: "missing", forced: false, hi: false }] },
  },
});

describe("coverage helpers", () => {
  it("knows where each language stands per episode", () => {
    const c = cov();
    expect(langState(c.items["1:1"], "ar").state).toBe("embedded");
    expect(langState(c.items["1:2"], "ar").state).toBe("missing");
    expect(langState(c.items["2:1"], "ar").state).toBe("failed");
    expect(langState(undefined, "ar").state).toBe("none");
  });
  it("writes compact episode ranges", () => {
    const u = (season: number, episode: number) => unitOfEpisode({ season, episode, has_file: true });
    expect(episodeRanges([u(1, 3), u(1, 7), u(1, 8), u(1, 9), u(1, 10), u(2, 1)])).toBe("S01E03, E07–E10 · S02E01");
  });
  it("sums up what's missing per language", () => {
    const units = ["1:1", "1:2", "2:1", "2:2"].map((k) => { const [s, e] = k.split(":").map(Number); return unitOfEpisode({ season: s, episode: e, has_file: true }); });
    const g = gapsOf(units, cov()).map((x) => `${x.kind}:${x.lang.code}:${x.units.map((u) => u.label).join(",")}`);
    expect(g).toEqual(["subs:ar:S01E02,S02E02", "translate:ar:S01E02", "failed:ar:S02E01", "subs:en:S02E02"]);
  });
  it("says what Lingarr actually took on", () => {
    const label = (id: number) => ({ 70: "S01E01", 71: "S01E02" }[id] ?? `#${id}`);
    expect(translateOutcome({ ok: true, queued: 1, skipped: { "already translated": [70] } }, "Lingarr", "Arabic", label))
      .toEqual({ ok: true, title: "Lingarr queued a translation into Arabic.", description: "Skipped S01E01: already translated" });
    const none = translateOutcome({ ok: true, queued: 0, skipped: { "no subtitle in a source language": [71] } }, "Lingarr", "Arabic", label);
    expect(none.ok).toBe(false);
    expect(none.title).toBe("Lingarr didn't start a translation into Arabic");
    expect(none.description).toContain("S01E02: no subtitle in a language Lingarr translates from");
    expect(translateOutcome({ ok: true, queued: null }, "Lingarr", "Arabic", label).ok).toBe(true);
  });
});

describe("Media journey page", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("shows the route through the stack and what's on its way", () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity, refetchInterval: false } } });
    const radarr = integration("radarr", "Radarr");
    qc.setQueryData(["integrations"], [radarr]);
    const data: JourneysData = {
      days: 21, errors: [],
      stages: [{ key: "requested", label: "Requested" }, { key: "downloading", label: "Downloading" }, { key: "imported", label: "In library" }],
      items: [{ key: "a", ref: { type: "movie", tmdb: 1, title: "Dune" }, type: "movie", title: "Dune", year: 2021, image: null, stage: "downloading",
        state: "active", detail: "Downloading 40%", ts: null, progress: 40, app: { id: radarr.id, name: "Radarr", type: "radarr" }, href: null,
        reached: ["requested", "downloading"], events: 3, group: "moving" },
        { key: "b", ref: { type: "movie", tmdb: 2, title: "Heat" }, type: "movie", title: "Heat", year: 1995, image: null, stage: "downloading",
          state: "failed", detail: "No files found are eligible for import", ts: null, progress: 100, app: { id: radarr.id, name: "Radarr", type: "radarr" }, href: null,
          reached: ["downloading"], events: 1, group: "attention" },
        ...Array.from({ length: 8 }, (_, n): JourneysData["items"][number] => ({ key: `f${n}`, ref: { type: "movie", tmdb: 10 + n, title: `Done ${n}` }, type: "movie", title: `Done ${n}`,
          year: 2020, image: null, stage: "imported", state: "done", detail: "", ts: null, progress: null, app: { id: radarr.id, name: "Radarr", type: "radarr" }, href: null,
          reached: ["imported"], events: 1, group: "finished" }))],
    };
    qc.setQueryData(["journeys"], data);
    const shelf = (n: number) => ({ type: "series", errors: [], apps: [], stages: [], items: Array.from({ length: n }, (_, i) => ({ key: `k${i}`, ref: { type: "series", title: `k${i}` }, copies: [] })) }) as unknown as LibraryData;
    qc.setQueryData(["journey-library", "movie"], shelf(3));
    qc.setQueryData(["journey-library", "series"], shelf(38));
    render(<QueryClientProvider client={qc}><TooltipProvider><MemoryRouter initialEntries={["/journey"]}><JourneyPage /></MemoryRouter></TooltipProvider></QueryClientProvider>);
    expect(screen.getByRole("heading", { name: "Media journey" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /On their way/ })).toHaveAttribute("aria-selected", "true");
    // both counts show before either tab is opened
    expect(screen.getByRole("tab", { name: /Movies/ })).toHaveTextContent("Movies3");
    expect(screen.getByRole("tab", { name: /Shows/ })).toHaveTextContent("Shows38");
    expect(screen.getByRole("tab", { name: /On their way/ })).toHaveTextContent("On their way2"); // finished ones aren't on their way
    // the explainer is folded away while there are titles to look at
    expect(screen.queryByRole("list", { name: "Journey steps" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /How a title travels/ }));
    const steps = screen.getByRole("list", { name: "Journey steps" });
    expect(within(steps).getByText("Search & grab")).toBeInTheDocument();
    expect(within(steps).queryByText("Watched")).not.toBeInTheDocument();
    expect(screen.getAllByRole("heading", { level: 2 }).slice(0, 3).map((h) => h.textContent)).toEqual(["Needs attention1", "On their way1", "Recently finished8 · last 21 days"]);
    expect(within(screen.getByRole("list", { name: "Needs attention" })).getByText("Heat")).toBeInTheDocument();
    const finished = screen.getByRole("list", { name: "Recently finished" });
    expect(within(finished).getAllByRole("listitem").filter((l) => l.parentElement === finished)).toHaveLength(6);
    fireEvent.click(screen.getByRole("button", { name: "Show more (2 left)" }));
    expect(within(finished).getByText("Done 7")).toBeInTheDocument();
    const cards = screen.getByRole("list", { name: "On their way" });
    expect(within(cards).getByText("Dune")).toBeInTheDocument();
    expect(within(cards).getByRole("link")).toHaveAttribute("href", "/journey?type=movie&tmdb=1&title=Dune");
  });

  it("searches every app that misses something, once you agree", async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity, refetchInterval: false } } });
    const apps = [integration("radarr", "Radarr", { id: 1 }), integration("radarr", "Radarr 4K", { id: 2, options: { read_only: true } }), integration("sonarr", "Sonarr", { id: 3 }), integration("sonarr", "Anime", { id: 4 }), integration("sonarr", "Full", { id: 5 })];
    qc.setQueryData(["integrations"], apps);
    qc.setQueryData(["journeys"], { days: 21, errors: [], stages: [], items: [] });
    const lib = (type: string, errors: number[], ...copies: [id: number, missing: number, monitored?: boolean][]) => ({ type, stages: [], apps: [], errors: errors.map((id) => ({ id })),
      items: copies.map(([id, missing, monitored = true], i) => ({ key: `${i}`, copies: [{ app: { id }, missing, monitored }] })) }) as unknown as LibraryData;
    qc.setQueryData(["journey-library", "movie"], lib("movie", [], [1, 1], [2, 1]));
    qc.setQueryData(["journey-library", "series"], lib("series", [3, 4], [3, 5], [3, 2], [3, 9, false], [5, 0]));
    const calls: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit = {}) => {
      if (init.method === "POST") calls.push(`${url} ${init.body}`);
      else if (!url.includes("/commands/")) return new Response("{}", { status: 500 }); // the refresh afterwards isn't what's tested
      return new Response(JSON.stringify({ id: 7, name: "x", status: "completed", result: null, message: null }), { status: 200 });
    }));
    render(<QueryClientProvider client={qc}><TooltipProvider><MemoryRouter initialEntries={["/journey"]}><JourneyPage /></MemoryRouter></TooltipProvider></QueryClientProvider>);
    fireEvent.click(screen.getByRole("button", { name: "Search all missing" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getAllByRole("listitem").map((l) => l.textContent)).toEqual(["Radarr1 movie missing", "Radarr 4K1 movie missing, but read-only", "Sonarr7 episodes missing", "AnimeDidn't answer, so it's left out", "FullNothing missing"]);
    expect(calls).toEqual([]);
    fireEvent.click(within(dialog).getByRole("button", { name: "Search all missing" }));
    await waitFor(() => expect(calls).toEqual(['/api/apps/1/actions {"action":"search_missing"}', '/api/apps/3/actions {"action":"search_missing"}']));
  });

  it("lists every show with what it has and where it is on its way", async () => {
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
          journey: { stage: "downloading", state: "active", detail: "", progress: 40, ts: null, group: "moving" },
          copies: [{ ...copy, title: "Severance", have: 8, want: 10, missing: 2, percent: 80 }] },
      ],
    };
    qc.setQueryData(["journey-library", "series"], lib);
    qc.setQueryData(["timeline", "/timeline?type=series&tvdb=1&title=Severance"], { ref: {}, errors: [], events: [], steps: [], apps_considered: [],
      meta: { title: "Severance", year: 2022, type: "series", poster: null, links: [] } });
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

    // typing, then picking a filter before the search reaches the address: both stick
    const list = () => within(screen.getByRole("list", { name: "Shows in your library" })); // re-made whenever a filter matched nothing
    const box = screen.getByLabelText("Filter shows");
    fireEvent.change(box, { target: { value: "and" } });
    fireEvent.click(screen.getByRole("button", { name: /^All/ }));
    await new Promise((r) => setTimeout(r, 450));
    expect(screen.getByRole("button", { name: /^All/ })).toHaveAttribute("aria-pressed", "true");
    expect(list().getByText("Andor")).toBeInTheDocument();
    fireEvent.change(box, { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: /On its way/ }));

    // open a title and come back: the filter is still on
    fireEvent.click(list().getByText("Severance"));
    fireEvent.click(await screen.findByRole("link", { name: /All shows/ }));
    expect(screen.getByRole("button", { name: /On its way/ })).toHaveAttribute("aria-pressed", "true");
    expect(list().queryByText("Andor")).not.toBeInTheDocument();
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
    qc.setQueryData(["journey-coverage", "series", sonarr.id, 7], {
      title: "Severance", errors: [], languages: [{ code: "ar", name: "Arabic" }, { code: "en", name: "English" }],
      bazarr: { id: 90, name: "Bazarr", type: "bazarr" }, lingarr: { id: 91, name: "Lingarr", type: "lingarr", media_id: 7, targets: ["ar"], sources: ["en"] },
      items: { "1:1": { bazarr_id: 1, lingarr_id: 70, translations: [], subs: [{ code: "en", name: "English", state: "have", forced: false, hi: false }, { code: "ar", name: "Arabic", state: "missing", forced: false, hi: false }] } },
    } satisfies Coverage);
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

    // what's missing: video, subtitles per language, what Lingarr can translate, what failed
    const gaps = within(lib).getByRole("region", { name: "What's missing" });
    expect(gaps).toHaveTextContent("2 episodes not downloaded · 1 more not aired yet");
    expect(gaps).toHaveTextContent("Arabic subtitles missing on 1 episode");
    expect(gaps).toHaveTextContent("S01E01");
    expect(gaps).toHaveTextContent("Lingarr can translate it into Arabic from English");
    fireEvent.click(within(lib).getByRole("button", { name: /Season 1/ }));
    const e1 = within(within(lib).getByRole("list", { name: "Season 1 episodes" })).getByLabelText("S01E01 subtitles");
    expect(within(e1).getByRole("button", { name: /Arabic: missing\. Options/ })).toBeInTheDocument();
    expect(within(e1).getByLabelText("English: on disk")).toBeInTheDocument();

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
