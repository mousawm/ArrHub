import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { TimelineStep } from "@/lib/crossapp";
import type { Episode, JourneyItem, LibraryCopy, LibraryTitle } from "@/lib/journey";
import { qk } from "@/lib/queries";
import type { Integration } from "@/lib/types";
import { JourneyPage } from "@/pages/JourneyPage";
import { catalog, integration } from "./fixtures";
import { hold, wait } from "./hold";

const sonarr = integration("sonarr", "Sonarr"), radarr = integration("radarr", "Radarr"), seerr = integration("seerr", "Seerr"), qbit = integration("qbittorrent", "qBittorrent"),
  bazarr = integration("bazarr", "Bazarr"), jellyfin = integration("radarr", "Jellyfin", { type: "jellyfin" }); // the fixtures have no media server
const ref = (a: Integration) => ({ id: a.id, name: a.name, type: a.type });
const readOnly = (a: Integration): Integration => ({ ...a, options: { ...a.options, read_only: true } });

const title = (id: number, name: string, copy: Partial<LibraryCopy>, over: Partial<LibraryTitle> = {}): LibraryTitle => ({
  key: `k${id}`, ref: { type: "series", tvdb: id, title: name }, title: name, sort_title: name.toLowerCase(), year: 2004, image: null, journey: null,
  copies: [{ app: ref(sonarr), id, title: name, year: 2004, monitored: true, status: "ended", missing: 0, has_file: true, added: null, size: null, have: 10, want: 10, not_monitored: 0, no_subtitles: null, ...copy }], ...over });
const moving = (over = {}) => ({ stage: "downloading", state: "active" as const, detail: "", progress: 40, ts: null, group: "moving" as const, ...over });
const shows = [
  title(1, "Andor", {}),
  title(2, "Bleach", { have: 50, want: 50, not_monitored: 3, no_subtitles: { count: 2, languages: ["Arabic", "English"] } }),
  title(3, "Lost", { have: 0, want: 2, missing: 2, has_file: false }),
  title(4, "Severance", { have: 8, want: 10, missing: 2, coming: 2 }, { journey: moving() }),
];
const ep = (id: number, season: number, episode: number, over: Partial<Episode> = {}): Episode =>
  ({ id, season, episode, absolute: null, title: `E${episode}`, air_date: "2004-01-01", aired: true, monitored: false, has_file: false, file: null, download: null, ...over }) as Episode;
const EPISODES: Record<number, Episode[]> = {
  2: [ep(20, 0, 1), ep(21, 1, 1), ep(22, 1, 2), ep(23, 2, 1), ep(24, 3, 1, { monitored: true, has_file: true }), ep(25, 3, 2, { monitored: true, has_file: true }), ep(26, 4, 1, { aired: false })],
  3: [ep(31, 1, 1, { monitored: true }), ep(32, 2, 1, { monitored: true })],
};
const sub = (code: string) => ({ code, state: "missing", forced: false, hi: false, embedded: false });
const COVERAGE = { title: "Bleach", errors: [], bazarr: ref(bazarr), lingarr: null, languages: [{ code: "ar", name: "Arabic" }, { code: "en", name: "English" }], items: {
  "3:1": { bazarr_id: 24, subs: [sub("en")], translations: [] }, "3:2": { bazarr_id: 25, subs: [sub("en"), sub("ar")], translations: [] } } };

function Where() { const l = useLocation(); return <output data-testid="where">{l.pathname}{l.search}</output>; }

function open(path: string, opts: { apps?: Integration[]; steps?: TimelineStep[]; items?: LibraryTitle[]; movies?: LibraryTitle[]; board?: JourneyItem[]; unchecked?: unknown[] } = {}) {
  const sent: { path: string; body: unknown }[] = []; const asked: string[] = [];
  const apps = opts.apps ?? [sonarr, radarr, seerr, qbit, bazarr, jellyfin];
  vi.stubGlobal("fetch", vi.fn(async (u: string, init?: RequestInit) => {
    const x = new URL(u, "http://x"); const json = (b: unknown) => new Response(JSON.stringify(b), { status: 200, headers: { "content-type": "application/json" } });
    if (x.pathname === "/api/titles/removal") return json({ title: "x", year: 2004, key: "k", blocked: null, items: [], follows: [] });
    if (init?.method && init.method !== "GET") {
      sent.push({ path: x.pathname, body: init.body ? JSON.parse(String(init.body)) : null });
      return json(x.pathname.endsWith("/missing") ? { episodes: 1, searching: 1, upcoming: 0, monitored: 1, series_monitored: false, command: null } : { ok: true });
    }
    asked.push(x.pathname);
    if (x.pathname === "/api/timeline") return json({ ref: {}, steps: opts.steps ?? [], events: [], errors: [], apps_considered: [], meta: { title: "x", year: 2004, type: "series", poster: null, links: [], arr_items: [] } });
    if (x.pathname === "/api/journeys/coverage") return json(COVERAGE);
    const eps = /\/library\/(\d+)\/episodes$/.exec(x.pathname);
    if (eps) return json(EPISODES[+eps[1]] ?? []);
    if (x.pathname === "/api/journeys/library") return json(x.searchParams.get("type") === "movie" ? movies : series);
    if (x.pathname === "/api/journeys") return json(board);
    return json([]);
  }));
  const lib = (type: "movie" | "series", items: LibraryTitle[]) => ({ type, errors: [], unchecked: opts.unchecked ?? [], apps: [ref(type === "movie" ? radarr : sonarr)], stages: [], items });
  const series = lib("series", opts.items ?? shows), movies = lib("movie", opts.movies ?? []);
  const board = { days: 21, errors: [], stages: [{ key: "requested", label: "Requested" }, { key: "imported", label: "In library" }], items: opts.board ?? [] };
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, refetchInterval: false, staleTime: Infinity } } });
  qc.setQueryData(qk.integrations, apps); qc.setQueryData(qk.catalog, catalog); qc.setQueryData(qk.status, {});
  qc.setQueryData(["journey-library", "series"], series); qc.setQueryData(["journey-library", "movie"], movies); qc.setQueryData(["journeys"], board);
  render(<QueryClientProvider client={qc}><TooltipProvider><MemoryRouter initialEntries={[path]}><JourneyPage /><Where /></MemoryRouter></TooltipProvider></QueryClientProvider>);
  return { sent, asked, user: userEvent.setup({ pointerEventsCheck: 0 }) };
}
const names = () => within(screen.getByRole("list", { name: /in your library/ })).getAllByRole("link").map((a) => /Andor|Bleach|Lost|Severance/.exec(a.textContent!)![0]);
const card = (name: string) => screen.getByRole("button", { name: `Actions for ${name}` }).closest("li")!;
const rows = async () => within(await screen.findByRole("menu")).getAllByRole("menuitem").map((m) => m.textContent?.trim());

describe("What's missing, on the posters", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("marks each poster and finds the marked ones", async () => {
    const { user } = open("/journey?tab=shows");
    expect(within(card("Lost")).getByRole("button", { name: "Lost: 2 episodes missing. Show what to do" })).toBeInTheDocument();
    expect(within(card("Bleach")).getByRole("button", { name: "Bleach: 3 episodes not on disk and not monitored. Show what to do" })).toHaveTextContent("3 not monitored");
    expect(card("Bleach")).toHaveTextContent("Partly on disk");
    expect(card("Bleach")).toHaveTextContent("50/53 episodes");
    for (const fine of ["Andor", "Severance"]) expect(within(card(fine)).getAllByRole("button")).toHaveLength(1); // only its ⋯
    expect(card("Severance")).toHaveTextContent("On its way");

    const only = async (chip: RegExp, want: string[]) => { await user.click(screen.getByRole("button", { name: chip })); expect(names()).toEqual(want); };
    await only(/^Anything missing 2$/, ["Bleach", "Lost"]);
    await only(/^Missing 1$/, ["Lost"]);
    await only(/^Missing subtitles 1$/, ["Bleach"]);
    await only(/^Not monitored 1$/, ["Bleach"]);
    await only(/^Complete 1$/, ["Andor"]);
    await only(/^All 4$/, ["Andor", "Bleach", "Lost", "Severance"]);
    await user.click(screen.getByRole("radio", { name: "Most missing" }));
    expect(names()).toEqual(["Lost", "Bleach", "Andor", "Severance"]);
  });

  it("says when something couldn't be checked", () => {
    open("/journey?tab=shows", { unchecked: [{ ...ref(bazarr), message: "It's offline", reasons: [] }] });
    expect(screen.getByText(/Couldn't check Bazarr; some posters may not show everything that's missing/)).toBeInTheDocument();
  });
});

describe("The poster menu", () => {
  afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

  it("opens from the button, a mark, a right click and a held finger, and never by a plain tap", async () => {
    const { user, asked } = open("/journey?tab=shows");
    expect(asked).not.toContain("/api/timeline"); // nothing is looked up before it's needed
    const gone = () => waitFor(() => expect(screen.queryByRole("menu")).not.toBeInTheDocument());
    await user.click(screen.getByRole("button", { name: "Actions for Andor" }));
    expect(await rows()).toEqual(["Not in Jellyfin yet", "Upload subtitles…", "Manage…", "Stop monitoring…", "Delete…"]); // it's missing nothing
    await user.keyboard("{Escape}"); await gone();

    await user.click(within(card("Lost")).getByRole("button", { name: /2 episodes missing/ }));
    expect((await rows())[0]).toBe("Get missing (2)…");
    await user.keyboard("{Escape}"); await gone();

    const link = within(card("Bleach")).getByRole("link");
    expect(fireEvent.contextMenu(link)).toBe(false); // the browser's own menu stays away
    expect((await rows()).slice(0, 2)).toEqual(["Find subtitles (2)…", "Choose seasons to get…"]);
    await user.keyboard("{Escape}"); await gone();

    const finger = { touches: [{ clientX: 50, clientY: 50 }] };
    fireEvent.touchStart(link, finger);
    fireEvent.touchMove(link, { touches: [{ clientX: 50, clientY: 90 }] }); // scrolling past it
    await wait(600);
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    fireEvent.touchStart(link, finger);
    await wait(600);
    expect(screen.getByRole("menu")).toBeInTheDocument();
    fireEvent.touchEnd(link); fireEvent.click(link); // letting go
    expect(screen.getByTestId("where")).toHaveTextContent("/journey?tab=shows");
    await user.keyboard("{Escape}"); await gone();
    fireEvent.pointerDown(link); fireEvent.click(link);
    expect(screen.getByTestId("where")).toHaveTextContent("tvdb=2");
  });

  it("asks only for the seasons that are picked", async () => {
    const { user, sent } = open("/journey?tab=shows");
    await user.click(screen.getByRole("button", { name: "Actions for Bleach" }));
    await user.click(await screen.findByRole("menuitem", { name: /Choose seasons/ }));
    const box = await screen.findByRole("alertdialog", { name: "Which seasons of Bleach do you want?" });
    const seasons = await within(box).findAllByRole("checkbox");
    expect(seasons.map((c) => c.closest("label")!.textContent)).toEqual(["All seasons3 episodes", "Season 12 episodes", "Season 21 episode"]); // no specials, nothing that isn't out
    expect(within(box).getByRole("button", { name: "Get them" })).toBeDisabled();
    fireEvent.contextMenu(seasons[1]); // a right click in the window isn't one on the poster
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    await user.click(seasons[1]);
    await user.click(within(box).getByRole("button", { name: "Get 2 episodes" }));
    await waitFor(() => expect(sent).toEqual([{ path: `/api/apps/${sonarr.id}/library/2/missing`, body: { label: "Bleach season 1", episode_ids: [21, 22], season: 1 } }]));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());
  });

  it("gets every missing episode", async () => {
    const { user, sent } = open("/journey?tab=shows");
    await user.click(screen.getByRole("button", { name: "Actions for Lost" }));
    await user.click(await screen.findByRole("menuitem", { name: "Get missing (2)…" }));
    await user.click(await screen.findByRole("button", { name: "Get 2 episodes" }));
    await waitFor(() => expect(sent).toEqual([{ path: `/api/apps/${sonarr.id}/library/3/missing`, body: { label: "2 episodes of Lost", episode_ids: [31, 32] } }]));
  });

  it("searches subtitles in the languages that are picked", async () => {
    const { user, sent } = open("/journey?tab=shows");
    await user.click(screen.getByRole("button", { name: "Actions for Bleach" }));
    await user.click(await screen.findByRole("menuitem", { name: "Find subtitles (2)…" }));
    const box = await screen.findByRole("alertdialog", { name: "Find subtitles for Bleach?" });
    await user.click(await within(box).findByRole("checkbox", { name: /Arabic/ }));
    await user.click(within(box).getByRole("button", { name: "Search" }));
    await waitFor(() => expect(sent).toHaveLength(2));
    expect(sent.map((s) => [s.path, (s.body as { id: number }).id, (s.body as { language: string }).language])).toEqual([[`/api/apps/${bazarr.id}/subtitles/search`, 24, "en"], [`/api/apps/${bazarr.id}/subtitles/search`, 25, "en"]]);
    await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());
  });

  it("pauses, blocks and removes what's downloading, and links to the media server", async () => {
    const steps = [1, 2].map((id): TimelineStep => ({ key: "downloading", state: "active", title: "", detail: "", ts: null, app: ref(sonarr), href: null, external: null,
      queue: { id, media_title: "Severance", label: `S02E0${id}`, release: "Severance.S02", download_id: "P", delayed: false } }));
    steps.push({ key: "downloading", state: "active", title: "", detail: "", ts: null, app: ref(qbit), href: null, external: null, download: { id: "P", name: "Severance.S02", paused: false } },
      { key: "available", state: "done", title: "", detail: "", ts: null, app: ref(jellyfin), href: null, external: "http://jelly/item" });
    const { user, sent } = open("/journey?tab=shows", { steps });
    const act_ = async (name: string) => { await user.click(screen.getByRole("button", { name: "Actions for Severance" })); await user.click(await screen.findByRole("menuitem", { name })); };
    await user.click(screen.getByRole("button", { name: "Actions for Severance" }));
    expect(await screen.findByRole("menuitem", { name: "Watch in Jellyfin" })).toHaveAttribute("href", "http://jelly/item");
    await user.click(screen.getByRole("menuitem", { name: "Pause download" }));
    await waitFor(() => expect(sent).toEqual([{ path: `/api/apps/${qbit.id}/downloads/action`, body: { action: "pause", ids: ["P"], delete_files: false, labels: ["Severance.S02"] } }]));
    await act_("Blocklist & search again…");
    await hold(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Hold to remove" }));
    await waitFor(() => expect(sent[1]).toEqual({ path: `/api/apps/${sonarr.id}/queue/remove`, body: expect.objectContaining({ ids: [1, 2], blocklist: true }) }));
  });

  it("stops monitoring and opens the delete window, after asking", async () => {
    const { user, sent } = open("/journey?tab=shows");
    await user.click(screen.getByRole("button", { name: "Actions for Andor" }));
    await user.click(await screen.findByRole("menuitem", { name: "Stop monitoring…" }));
    expect(sent).toEqual([]);
    await user.click(within(await screen.findByRole("alertdialog", { name: "Stop monitoring Andor?" })).getByRole("button", { name: "Unmonitor" }));
    await waitFor(() => expect(sent).toEqual([{ path: `/api/apps/${sonarr.id}/library/monitor`, body: { ids: [1], monitored: false, labels: ["Andor"] } }]));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());
    await user.click(screen.getByRole("button", { name: "Actions for Andor" }));
    await user.click(await screen.findByRole("menuitem", { name: "Delete…" }));
    expect(await screen.findByRole("alertdialog", { name: 'Delete "Andor" everywhere?' })).toBeInTheDocument();
  });

  it("offers nothing that a read-only app would refuse", async () => {
    const { user } = open("/journey?tab=shows", { apps: [readOnly(sonarr), readOnly(bazarr)] });
    await user.click(screen.getByRole("button", { name: "Actions for Bleach" }));
    expect(await rows()).toEqual(["Delete…"]);
  });

  it("searches for a missing movie, and asks before it monitors one", async () => {
    const film = (id: number, name: string, monitored: boolean) => title(id, name, { app: ref(radarr), monitored, has_file: false, available: true, have: undefined, want: undefined }, { ref: { type: "movie", tmdb: id, title: name } });
    const { user, sent } = open("/journey?tab=movies", { movies: [film(7, "Heat", true), film(8, "Ronin", false)] });
    await user.click(screen.getByRole("button", { name: "Actions for Heat" }));
    await user.click(await screen.findByRole("menuitem", { name: "Search for it now" }));
    await waitFor(() => expect(sent).toEqual([{ path: `/api/apps/${radarr.id}/library/7/missing`, body: { label: "Heat" } }]));
    await user.click(screen.getByRole("button", { name: "Actions for Ronin" }));
    await user.click(await screen.findByRole("menuitem", { name: "Monitor and search…" }));
    await user.click(within(await screen.findByRole("alertdialog", { name: "Ask Radarr for Ronin?" })).getByRole("button", { name: "Monitor and search" }));
    await waitFor(() => expect(sent[1]).toEqual({ path: `/api/apps/${radarr.id}/library/8/missing`, body: { label: "Ronin" } }));
  });

  it("approves a request from the board", async () => {
    const board = [{ key: "r", ref: { type: "movie" as const, tmdb: 5, title: "Dune" }, type: "movie" as const, title: "Dune", year: 2021, image: null, stage: "requested", state: "waiting" as const, detail: "",
      ts: null, progress: null, app: ref(seerr), href: null, reached: ["requested"], events: 1, group: "moving" as const }];
    const { user, sent } = open("/journey", { board, steps: [{ key: "requested", state: "waiting", title: "", detail: "", ts: null, app: ref(seerr), href: null, external: null, request_id: 9 }] });
    await user.click(screen.getByRole("button", { name: "Actions for Dune" }));
    await waitFor(async () => expect(await rows()).toEqual(["Approve…", "Decline…", "Delete…"]));
    await act(async () => {});
    await user.click(await screen.findByRole("menuitem", { name: "Approve…" }));
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(sent).toEqual([{ path: `/api/apps/${seerr.id}/requests/action`, body: { action: "approve", ids: [9], labels: ["Dune"] } }]));
  });
});
