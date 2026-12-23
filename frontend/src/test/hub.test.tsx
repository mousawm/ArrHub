import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { openFinds, type FoundApp } from "@/lib/connect";
import type { BrainState, Decision, Rule } from "@/lib/brain";
import { flat, parseTitleParam, titleParam, type Title } from "@/lib/discover";
import { BrainPage } from "@/pages/brain/BrainPage";
import { ConnectionsPage } from "@/pages/ConnectionsPage";
import { DiscoverPage } from "@/pages/discover/DiscoverPage";
import { TooltipProvider } from "@/components/ui/tooltip";
import { catalog, integration } from "./fixtures";
import { hold } from "./hold";

type Reply = unknown | ((body: unknown) => unknown);
/** Answers by "METHOD /path" (query string ignored) and records what was sent. */
function server(routes: Record<string, Reply>) {
  const calls: { key: string; url: string; body: unknown }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit = {}) => {
    const key = `${init.method ?? "GET"} ${url.split("?")[0]}`;
    const body = init.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ key, url, body });
    const all: Record<string, Reply> = { "GET /api/integrations": [], "GET /api/integrations/catalog": catalog, "GET /api/catalog": catalog, ...routes };
    const r = key in all ? all[key] : {};
    return new Response(JSON.stringify(typeof r === "function" ? r(body) : r), { status: 200 });
  }));
  return calls;
}
function show(path: string, page: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><TooltipProvider><MemoryRouter initialEntries={[path]}><Routes><Route path={`${path.split("/")[1]}/*`} element={page} /></Routes></MemoryRouter></TooltipProvider></QueryClientProvider>);
}
afterEach(() => vi.unstubAllGlobals());

const app = { id: 1, name: "Radarr", type: "radarr" };
const rule = (id: string, over: Partial<Rule> = {}): Rule => ({ id, label: "Remove finished torrents", summary: "Deletes torrents.", destructive: true, mode: "ask", params: { ratio: 1 }, needs: [], apps: [app], read_only: [], seen: null,
  fields: [{ key: "ratio", label: "Ratio reached", type: "number", unit: "×", min: 0, max: 100, step: 0.1, help: "", default: 1, options: [] }], ...over });
const suggestion = (id: number, over: Partial<Decision> = {}): Decision => ({ id, ts: "2026-01-01T00:00:00", rule: "cleanup", rule_label: "Remove finished torrents", status: "suggested", title: `Movie ${id}`, action: "Remove the torrent and its files",
  reason: "Imported by Radarr.", automatic: false, app, error: null, destructive: true, size: 1024 ** 3, image: null, timeline: null, details: [], ...over });
const brain = (over: Partial<BrainState> = {}): BrainState => ({ enabled: true, protect: { tags: ["keep"], categories: [], trackers: [] }, rules: [rule("cleanup")], at: "2026-01-01T00:00:00", running: false, every_minutes: 15, notes: [],
  totals: { days: 30, actions: 0, by_rule: {}, freed: 0, waiting: 2, failed: 0 }, suggestions: [suggestion(1), suggestion(2)], ...over });

describe("Brain", () => {
  it("asks before it deletes anything", async () => {
    const calls = server({ "GET /api/brain": brain(), "POST /api/brain/approve": { done: 2, failed: 0, gone: 0 } });
    show("/brain", <BrainPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Remove all 2" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent("Removes 2.0 GB of downloads");
    expect(calls.some((c) => c.key.includes("approve"))).toBe(false);
    await hold(within(dialog).getByRole("button", { name: "Hold to remove all 2" }));
    await waitFor(() => expect(calls.find((c) => c.key.includes("approve"))?.body).toEqual({ ids: [1, 2] }));
  });
  it("does harmless suggestions right away", async () => {
    const calls = server({ "GET /api/brain": brain({ suggestions: [suggestion(5, { rule: "search", destructive: false, title: "Dune" })] }), "POST /api/brain/approve": { done: 1, failed: 0, gone: 0 } });
    show("/brain", <BrainPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Search: Dune" }));
    await waitFor(() => expect(calls.find((c) => c.key.includes("approve"))?.body).toEqual({ ids: [5] }));
  });
  it("confirms before a rule that deletes becomes automatic", async () => {
    const calls = server({ "GET /api/brain": brain() });
    show("/brain", <BrainPage />);
    fireEvent.click(within(await screen.findByRole("radiogroup", { name: "Remove finished torrents" })).getByRole("radio", { name: "Automatic" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(calls.some((c) => c.key.startsWith("PUT"))).toBe(false);
    fireEvent.click(within(dialog).getByRole("button", { name: "Turn on automatic" }));
    await waitFor(() => expect(calls.find((c) => c.key === "PUT /api/brain/rules/cleanup")?.body).toEqual({ mode: "auto" }));
  });
  it("won't save a number that's out of range", async () => {
    const calls = server({ "GET /api/brain": brain() });
    show("/brain", <BrainPage />);
    fireEvent.click(await screen.findByRole("button", { name: /Settings for/ }));
    fireEvent.change(screen.getByLabelText("Ratio reached"), { target: { value: "500" } });
    expect(screen.getByRole("alert")).toHaveTextContent("from 0 to 100");
    fireEvent.submit(screen.getByLabelText("Ratio reached").closest("form")!);
    expect(calls.some((c) => c.key.startsWith("PUT"))).toBe(false);
  });
});

const title = (over: Partial<Title> = {}): Title => ({ type: "movie", title: "Arrival", tmdb: 329865, tvdb: null, imdb: null, date: null, year: 2016, overview: "Words", rating: 8, poster: null, backdrop: null, genres: [], status: null, ...over });
const target = { via: "direct", app, problem: null };
const state = (over = {}) => ({ provider: "tmdb", charts: [{ id: "trending", label: "Trending this week" }], targets: { movie: target, series: target }, keys: { tmdb: true, trakt: false }, genres: { movie: [], series: [] },
  settings: { via: "auto", movie: {}, series: {} }, ...over });
const page = (items: Title[]) => ({ items, page: 1, pages: 1, errors: [] });

describe("Discover", () => {
  it("requests with one click and remembers it, and doesn't offer what you have", async () => {
    const calls = server({ "GET /api/discover/state": state(), "GET /api/discover/chart/trending": page([title(), title({ tmdb: 2, title: "Dune", status: { state: "available", app, item_id: 1, progress: null } })]),
      "POST /api/discover/request": { via: "direct", app, state: "requested", message: "Added to Radarr" } });
    show("/discover", <DiscoverPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Request Arrival" }));
    expect(screen.queryByRole("button", { name: "Request Dune" })).not.toBeInTheDocument();
    expect(await screen.findByText("Requested")).toBeInTheDocument();
    expect(calls.find((c) => c.key.includes("request"))?.body).toMatchObject({ type: "movie", tmdb: 329865 });
    expect(screen.queryByRole("button", { name: "Request Arrival" })).not.toBeInTheDocument();
  });
  it("works without a key: search stays, and it says how to get the rest", async () => {
    server({ "GET /api/discover/state": state({ provider: null, charts: [] }) });
    show("/discover", <DiscoverPage />);
    expect(await screen.findByText("See what's trending")).toBeInTheDocument();
    expect(screen.getByLabelText("Search any movie or show")).toBeInTheDocument();
  });
  it("keeps the open title in the address", () => {
    expect(parseTitleParam(titleParam(title()))).toEqual({ type: "movie", tmdb: 329865, tvdb: null });
    expect(parseTitleParam(titleParam(title({ type: "series", tmdb: null, tvdb: 81189 })))).toEqual({ type: "series", tmdb: null, tvdb: 81189 });
    expect(parseTitleParam("movie-1/../x")).toBeNull();
  });
  it("shows a title once, even when two pages list it", () => {
    expect(flat([page([title()]), page([title(), title({ tmdb: 5 })])])).toHaveLength(2);
  });
  it("only adds a list after a preview", async () => {
    const calls = server({ "GET /api/lists": { lists: [], keys: { tmdb: true, trakt: true }, provider: "tmdb", targets: { movie: target, series: target }, suggestions: [{ source: "tmdb:movies_popular", label: "Popular movies", from: "TMDB" }] },
      "POST /api/lists/preview": { name: "Popular movies", kind: "tmdb_chart", value: "x", items: [{ ...title(), verdict: "next", note: null }], counts: { next: 1, later: 0, have: 0, handled: 0, skip: 0 }, errors: [] } });
    show("/discover/lists", <DiscoverPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Add list" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("button", { name: "Add list" })).toBeDisabled();
    fireEvent.click(within(dialog).getByRole("button", { name: "Popular movies" }));
    fireEvent.click(await within(dialog).findByRole("button", { name: "Add and request 1" }));
    await waitFor(() => expect(calls.find((c) => c.key === "POST /api/lists")?.body).toMatchObject({ source: "tmdb:movies_popular", limit: 10 }));
  });
  const list = (over = {}) => ({ id: "ab", kind: "trakt_list", value: "mona/best", name: "Best sci-fi", mode: "manual", enabled: true, needs: "trakt", last: null, next: null, syncing: false, handled: {}, media: "both", limit: 10, every_hours: 12, min_rating: 0, min_year: null, ...over });
  const listState = (lists: unknown[]) => ({ lists, keys: { tmdb: true, trakt: true }, provider: "tmdb", targets: { movie: target, series: target }, suggestions: [{ source: "tmdb-chart:movies_popular", label: "Popular movies", from: "TMDB" }] });
  it("adds a list to pick from, opens it, and requests only what you click", async () => {
    let added: unknown[] = [];
    const calls = server({ "GET /api/lists": () => listState(added), "GET /api/discover/state": state(),
      "POST /api/lists/preview": { name: "Popular movies", kind: "tmdb_chart", value: "x", items: [{ ...title(), verdict: "next", note: null }], counts: { next: 1, later: 0, have: 0, handled: 0, skip: 0 }, errors: [] },
      "POST /api/lists": () => { added = [list()]; return added[0]; },
      "GET /api/lists/ab/titles": { ...page([title(), title({ tmdb: 2, title: "Dune", status: { state: "available", app, item_id: 1, progress: null } })]), total: 2 },
      "POST /api/discover/request": { via: "direct", app, state: "requested", message: "Added to Radarr" } });
    show("/discover/lists", <DiscoverPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Add list" }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Popular movies" }));
    await within(dialog).findByRole("button", { name: "Add and request 1" });
    fireEvent.click(within(dialog).getByRole("radio", { name: "I'll pick" }));
    expect(within(dialog).queryByLabelText("New titles per sync")).not.toBeInTheDocument();
    expect(within(dialog).queryByText("Requested first")).not.toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Add list" }));
    fireEvent.click(await screen.findByRole("button", { name: "Request Arrival" }));
    expect(calls.find((c) => c.key === "POST /api/lists")?.body).toMatchObject({ mode: "manual" });
    expect(screen.getByRole("heading", { name: "Best sci-fi" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Request Dune" })).not.toBeInTheDocument();
    await waitFor(() => expect(calls.filter((c) => c.key === "POST /api/discover/request").map((c) => c.body)).toEqual([expect.objectContaining({ tmdb: 329865 })]));
  });
  it("offers picking on a manual list, and syncing on an automatic one", async () => {
    server({ "GET /api/lists": listState([list(), list({ id: "cd", name: "Popular", mode: "auto" })]) });
    show("/discover/lists", <DiscoverPage />);
    expect(await screen.findByRole("button", { name: "Pick titles from Best sci-fi" })).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Sync now" })).toHaveLength(1);
    expect(screen.getAllByRole("switch").map((x) => x.getAttribute("aria-label"))).toEqual(["Pause Popular"]);
  });
  it("isn't blocked by a number whose field is hidden", async () => {
    const calls = server({ "GET /api/lists": listState([list({ mode: "auto" })]) });
    show("/discover/lists", <DiscoverPage />);
    fireEvent.click(await screen.findByRole("button", { name: /^Best sci-fi/ }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText("New titles per sync"), { target: { value: "" } });
    expect(within(dialog).getByRole("button", { name: "Save" })).toBeDisabled();
    fireEvent.click(within(dialog).getByRole("radio", { name: "I'll pick" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.find((c) => c.key === "PUT /api/lists/ab")?.body).toMatchObject({ mode: "manual", limit: 10 }));
  });
  it("asks for the key a list needs", async () => {
    server({ "GET /api/lists": { ...listState([list()]), keys: { tmdb: true, trakt: false } }, "GET /api/discover/state": state() });
    show("/discover/lists/ab", <DiscoverPage />);
    expect(await screen.findByLabelText("Trakt Client ID")).toBeInTheDocument();
  });
  it("says so when a list no longer exists", async () => {
    server({ "GET /api/lists": listState([]), "GET /api/discover/state": state() });
    show("/discover/lists/gone", <DiscoverPage />);
    expect(await screen.findByText("This list is gone")).toBeInTheDocument();
  });
});

describe("Connections", () => {
  const f = (over: Partial<FoundApp> = {}): FoundApp => ({ type: "radarr", name: "Radarr", host: "10.0.0.5", port: 7878, https: false, path: "", username: "", source: null, ready: false, sure: true, ...over });
  it("drops apps that were added, and uses a key another app turns out to have", () => {
    const bazarr = { id: 9, name: "Bazarr", type: "bazarr" };
    const found = [f(), f({ type: "sonarr", name: "Sonarr", port: 8989 })];
    const learned = [f({ host: "radarr", ready: true, source: bazarr })];
    expect(openFinds(found, learned, [{ type: "sonarr", host: "10.0.0.5", port: 8989 }])).toEqual([f({ ready: true, source: bazarr })]);
    expect(openFinds([], learned, [])).toEqual(learned);
  });
  it("shows what isn't connected and changes nothing before you agree", async () => {
    const link = { id: "1>2:indexers", kind: "indexers", from: { id: 1, name: "Prowlarr", type: "prowlarr" }, to: { id: 2, name: "Radarr", type: "radarr" }, state: "missing", title: "x", detail: "Radarr doesn't get its indexers", fix: "Add Radarr to Prowlarr", blocked: null };
    const calls = server({ "GET /api/integrations": [integration("radarr", "Radarr")], "GET /api/connect": { links: [link], errors: [], learned: [], targets: [], apps: 2, missing: [] }, "POST /api/connect/fix": { results: [{ id: link.id, ok: true, title: "Done", message: "" }] } });
    show("/connections", <ConnectionsPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Add Radarr to Prowlarr" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(calls.some((c) => c.key.startsWith("POST"))).toBe(false);
    fireEvent.click(within(dialog).getByRole("button", { name: "Connect" }));
    await waitFor(() => expect(calls.find((c) => c.key.includes("fix"))?.body).toEqual({ ids: [link.id] }));
  });
});
