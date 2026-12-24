import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { Timeline } from "@/lib/crossapp";
import { qk } from "@/lib/queries";
import { LibraryContents } from "@/pages/journey/Contents";
import type { Release, ReleaseSearch } from "@/pages/journey/Releases";
import type { Replaced } from "@/pages/journey/ReplaceFile";
import { catalog, integration } from "./fixtures";
import { hold } from "./hold";

const rel = (id: number, title: string, over: Partial<Release> = {}): Release => ({ id, title, quality: "WEBDL-1080p", size: 5 * 1024 ** 3, age_hours: 72, indexer: "Lighthouse", protocol: "torrent", seeders: 40, leechers: 2, languages: ["English"], score: 0, formats: [],
  rejected: false, rejections: [], other_title: false, season: null, episodes: [], whole_season: false, sent: false, ...over });
const GOOD = rel(0, "Quiet.Engine.1080p-NORTH", { score: 50, formats: ["Atmos"] });
const BAD = rel(1, "Quiet.Engine.CAM-DOCK", { quality: "CAM", seeders: 0, rejected: true, rejections: ["CAM is not wanted in profile", "Release is blocklisted"] });
const search = (over: Partial<ReleaseSearch> = {}): ReleaseSearch => ({ id: "s1", state: "done", seconds: 9, age: 0, error: null, reasons: [], episodes: [], items: [GOOD, BAD], ...over });

const file = { id: 71, name: "Quiet Engine CAM.mkv", size: 2e9, episodes: [] as string[], release: { name: "Quiet.Engine.CAM-DOCK", indexer: "Lighthouse", others: 0 } as { name: string; indexer: string | null; others: number } | null };
const plan = { key: "k".repeat(16), blocked: null as string | null, recycle_bin: null, monitored: 1, unmonitored: 0, title_monitored: true, coming: false, files: [file], downloads: [] as object[] };
const replaced = (over: Partial<Replaced> = {}) => ({ title: "Quiet Engine", year: 2021, file: file.name, release: file.release!.name, deleted: true, blocked: true, monitored: false, searching: { id: 5, name: "MoviesSearch", status: "queued" }, errors: [], ok: true, ...over });
const ep = (id: number, season: number, episode: number, has_file: boolean) => ({ id, season, episode, title: `Part ${id}`, has_file, air_date: "2022-01-01T00:00:00Z", monitored: true, aired: true, quality: has_file ? "WEBDL-1080p" : null, size: has_file ? 2e9 : null, download: null });

type Answer = ReleaseSearch | number;
/** The app behind it. `starts`: what each new search answers, `polls`: what's said when it's asked how that's going. */
function open(kind: "movie" | "series", { starts = [search()], polls = [], grab = 200, p = plan, out = replaced(), readOnly = false, hasFile = true }:
  { starts?: Answer[]; polls?: Answer[]; grab?: number; p?: object; out?: object; readOnly?: boolean; hasFile?: boolean } = {}) {
  const app = { ...integration(kind === "movie" ? "radarr" : "sonarr", kind === "movie" ? "Radarr" : "Sonarr"), options: { read_only: readOnly } };
  const json = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status, headers: { "content-type": "application/json" } });
  const answer = (a: Answer) => (typeof a === "number" ? json({ detail: { message: "It's offline", kind: "http" } }, a) : json(a));
  const next = (q: Answer[]) => (q.length > 1 ? q.shift()! : q[0]);
  let last: Answer = starts[0];
  const sent: { url: string; body: Record<string, unknown> }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (u: string, init?: RequestInit) => {
    const url = new URL(u, "http://x").pathname;
    if (init?.method === "POST") sent.push({ url, body: JSON.parse(String(init.body)) });
    if (url.endsWith("/releases/grab")) return grab === 200 ? json({ ok: true }) : json({ detail: { message: "Indexer is down", kind: "http" } }, grab);
    if (url.endsWith("/releases")) return answer((last = next(starts)));
    if (url.includes("/releases/")) return answer(polls.length ? next(polls) : last);
    if (url.endsWith("/files/plan")) return json(p);
    if (url.endsWith("/files/replace")) return json(out);
    if (url.includes("coverage")) return json({ title: "Quiet Engine", errors: [], languages: [], bazarr: null, lingarr: null, items: {} });
    if (url.endsWith("/episodes")) return json([ep(1, 1, 1, true), ep(2, 1, 2, true), ep(3, 2, 1, false)]);
    if (url.endsWith("/manage")) return json({ id: 7, title: "Quiet Engine", year: 2021, monitored: true, profile_id: 1, profiles: [{ id: 1, name: "HD" }], path: "/x", size: 2e9, season_list: [], has_file: hasFile, file_quality: "CAM" });
    if (url.includes("/library/7")) return json({ id: 7, title: "Quiet Engine", monitored: true, has_file: hasFile, available: true, size: 2e9 });
    return json({ id: 5, name: "x", status: "completed" });
  }));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  for (const k of [qk.integrations, qk.catalog, qk.status]) qc.setQueryDefaults(k, { staleTime: Infinity });
  qc.setQueryData(qk.integrations, [app]); qc.setQueryData(qk.catalog, catalog); qc.setQueryData(qk.status, {});
  const t = { ref: { type: kind, tmdb: 5 }, errors: [], events: [], steps: [], apps_considered: [], meta: { title: "Quiet Engine", links: [], arr_items: [{ id: app.id, name: app.name, type: app.type, item_id: 7, monitored: true, has_file: hasFile, missing: 0, size: 1 }] } } as unknown as Timeline;
  render(<QueryClientProvider client={qc}><TooltipProvider><MemoryRouter><LibraryContents t={t} kind={kind} /></MemoryRouter></TooltipProvider></QueryClientProvider>);
  const to = (end: string) => sent.filter((s) => s.url.endsWith(end)).map((s) => s.body);
  return { sent, starts: () => to("/releases"), grabs: () => to("/releases/grab"), replaces: () => to("/files/replace"), user: userEvent.setup({ pointerEventsCheck: 0 }) };
}
type User = ReturnType<typeof userEvent.setup>;
type Box = ReturnType<typeof within>;
const press = async (user: User, name: string | RegExp, box: Box | typeof screen = screen) => user.click(await box.findByRole("button", { name }));
const picker = async (name = "Choose a release for Quiet Engine") => within(await screen.findByRole("dialog", { name }));
const question = async () => within(await screen.findByRole("alertdialog"));
const fromMenu = async (user: User, of: string, item: string) => { await press(user, `Actions for ${of}`); await user.click(await screen.findByRole("menuitem", { name: item })); };
const facts = (box: Box, list: string) => within(box.getByRole("list", { name: list })).getAllByRole("listitem").filter((l) => l.querySelector("button")).map((l) => l.textContent);

describe("Choosing a release", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("lists what the app finds, and sends the one that's picked after one question", async () => {
    const { user, starts, grabs } = open("movie");
    await press(user, "Choose a release");
    const box = await picker();
    await box.findByText("Radarr would take these · 1");
    expect(starts()).toEqual([{ again: false }]);
    expect(facts(box, "Radarr would take these")[0]).toMatch(/Quiet\.Engine\.1080p-NORTH.*WEBDL-1080p.*5\.0 GB · 3d old · Lighthouse · 40 seeders · English · score \+50 \(Atmos\)/);
    await press(user, "Download Quiet.Engine.1080p-NORTH", box);
    const ask = await question();
    expect(ask.getByText("Download this release for Quiet Engine?")).toBeInTheDocument();
    expect(ask.getByText(/It then replaces the file you have/)).toBeInTheDocument();
    expect(grabs()).toEqual([]);
    await press(user, "Download", ask);
    await waitFor(() => expect(grabs()).toEqual([{ search: "s1", release: 0, label: "Quiet Engine" }]));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("marks what the app would skip with its reasons, and asks before it's downloaded anyway", async () => {
    const { user, grabs } = open("movie");
    await press(user, "Choose a release");
    const box = await picker();
    await box.findByText("Radarr would skip these · 1");
    expect(within(box.getByRole("list", { name: "Why it would be skipped" })).getAllByRole("listitem").map((l) => l.textContent)).toEqual(BAD.rejections);
    await press(user, "Download Quiet.Engine.CAM-DOCK anyway", box);
    const ask = await question();
    expect(ask.getByText("Radarr would skip this release. Download it anyway?")).toBeInTheDocument();
    expect(ask.getByText("CAM is not wanted in profile")).toBeInTheDocument();
    expect(ask.getByText(/only replaces the file you have if it sees this as an upgrade/)).toBeInTheDocument();
    expect(ask.queryByText(/It then replaces/)).toBeNull();
    await press(user, "Cancel", ask);
    expect(grabs()).toEqual([]);
    await press(user, "Download Quiet.Engine.CAM-DOCK anyway", box);
    await press(user, "Download anyway", await question());
    await waitFor(() => expect(grabs()).toEqual([{ search: "s1", release: 1, label: "Quiet Engine" }]));
  });

  it("warns when the app reads it as another title", async () => {
    const { user } = open("movie", { starts: [search({ items: [rel(4, "Loud.Engine.1080p", { rejected: true, rejections: ["Wrong movie"], other_title: true })] })] });
    await press(user, "Choose a release");
    const box = await picker();
    expect(await box.findByText(/wouldn't take any of these by itself/)).toBeInTheDocument();
    await press(user, "Download Loud.Engine.1080p anyway", box);
    const ask = await question();
    expect(ask.getByText(/reads this as another movie than Quiet Engine/)).toBeInTheDocument();
    expect(ask.queryByText(/imports it/)).toBeNull();
  });

  it("shows that it's searching until the results are in", async () => {
    const { user } = open("movie", { starts: [search({ state: "searching", seconds: 65, age: null, items: [] })], polls: [search()] });
    await press(user, "Choose a release");
    const box = await picker();
    expect(await box.findByRole("status")).toHaveTextContent("Searching your indexers");
    expect(await box.findByText("1:05")).toBeInTheDocument(); // it was going already
    expect(await box.findByText("Radarr would take these · 1", {}, { timeout: 4000 })).toBeInTheDocument();
  });

  it.each([
    ["they're half an hour old", "These results are too old", { starts: [search({ state: "expired", items: [] }), search({ id: "s2" })] }],
    ["ArrHub restarted meanwhile", "The search was cut off", { starts: [search({ state: "searching", items: [] }), search({ id: "s2" })], polls: [404, search({ id: "s2" })] }],
  ])("offers a new search when %s", async (_n, title, how) => {
    const { user, starts } = open("movie", how);
    await press(user, "Choose a release");
    const box = await picker();
    expect(await box.findByText(title, {}, { timeout: 4000 })).toBeInTheDocument();
    expect(box.queryByText(/Nothing was downloaded\./)).toBeNull();
    await press(user, "Search again", box);
    expect(await box.findByText("Radarr would take these · 1")).toBeInTheDocument();
    expect(starts()).toEqual([{ again: false }, { again: true }]);
  });

  it("says nothing was downloaded when the app forgot the release that was picked", async () => {
    const { user, grabs } = open("movie", { grab: 410 });
    await press(user, "Choose a release");
    const box = await picker();
    await press(user, "Download Quiet.Engine.1080p-NORTH", box);
    await press(user, "Download", await question());
    expect(await box.findByText("These results are too old")).toBeInTheDocument();
    expect(box.getByText(/Nothing was downloaded\./)).toBeInTheDocument();
    expect(grabs()).toHaveLength(1);
  });

  it("keeps the list when it couldn't be sent", async () => {
    const { user, grabs } = open("movie", { grab: 502 });
    await press(user, "Choose a release");
    const box = await picker();
    await press(user, "Download Quiet.Engine.1080p-NORTH", box);
    await press(user, "Download", await question());
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(grabs()).toHaveLength(1);
    expect(box.getByRole("button", { name: "Download Quiet.Engine.1080p-NORTH" })).toBeInTheDocument();
  });

  it("says when nothing is found, and why a search didn't work", async () => {
    const { user } = open("movie", { starts: [search({ items: [] }), search({ id: "s2", state: "failed", items: [], error: "HTTP 429", reasons: [{ why: "Your indexers want fewer searches", fix: null, said: "HTTP 429" }] }), 502] });
    await press(user, "Choose a release");
    const box = await picker();
    expect(await box.findByText("Nothing found")).toBeInTheDocument();
    await press(user, "Search again", box);
    expect(await box.findByText("The search didn't work")).toBeInTheDocument();
    expect(box.getByText("Your indexers want fewer searches")).toBeInTheDocument();
    await press(user, "Search again", box);
    expect(await box.findByText("Couldn't start the search")).toBeInTheDocument();
    expect(box.getByText("It's offline")).toBeInTheDocument();
  });

  it("searches for a season or an episode, and says what a release holds", async () => {
    const pack = rel(0, "Quiet.Engine.S01", { season: 1, episodes: [1, 2], whole_season: true }), part = rel(1, "Quiet.Engine.S01E02", { season: 1, episodes: [2] });
    const { user, starts } = open("series", { starts: [search({ items: [pack, part] }), search({ items: [part] })] });
    await fromMenu(user, "Quiet Engine season 1", "Choose a release…");
    let box = await picker("Choose a release for Quiet Engine season 1");
    expect(await box.findByText("Whole season 1")).toBeInTheDocument();
    expect(box.getByText("S01E02")).toBeInTheDocument();
    await press(user, "Download Quiet.Engine.S01", box);
    expect((await question()).getByText(/It then replaces the 2 files you have/)).toBeInTheDocument();
    await user.keyboard("{Escape}{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await waitFor(() => expect(screen.getByRole("button", { name: "Actions for Quiet Engine season 1" })).toHaveFocus());
    await press(user, /^Season 1/);
    await fromMenu(user, "Quiet Engine S01E02", "Choose a release…");
    box = await picker("Choose a release for Quiet Engine S01E02");
    await box.findByText("Sonarr would take these · 1");
    expect(box.queryByText("S01E02")).toBeNull(); // the title says it already
    expect(starts()).toEqual([{ season: 1, again: false }, { episode_id: 2, again: false }]);
  });

  it("asks for one episode of a season the app would go through one by one, and searches for that", async () => {
    const parts = [1, 2, 3, 4].map((n) => ({ id: n, season: 1, episode: n, title: n === 3 ? null : `Part ${n}`, has_file: n < 3 }));
    const { user, starts, grabs } = open("series", { starts: [search({ id: "", state: "one_by_one", items: [], episodes: parts }), search()] });
    await fromMenu(user, "Quiet Engine season 1", "Choose a release…");
    let box = await picker("Choose a release for Quiet Engine season 1");
    expect(await box.findByText("Pick one episode to search for")).toBeInTheDocument();
    expect(box.getByText(/Sonarr would search for all 4 episodes of this season one after another/)).toBeInTheDocument();
    expect(within(box.getByRole("combobox", { name: "Episode" })).getAllByRole("option").map((o) => o.textContent)).toEqual(["E01 · Part 1", "E02 · Part 2", "E03", "E04 · Part 4"]);
    await user.selectOptions(box.getByRole("combobox", { name: "Episode" }), "E02 · Part 2");
    expect(starts()).toHaveLength(1);
    await press(user, "Search", box);
    box = await picker("Choose a release for Quiet Engine S01E02");
    await press(user, "Download Quiet.Engine.1080p-NORTH", box);
    const ask = await question();
    expect(ask.getByText(/It then replaces the file you have/)).toBeInTheDocument();
    await press(user, "Download", ask);
    await waitFor(() => expect(grabs()).toEqual([{ search: "s1", release: 0, label: "Quiet Engine S01E02" }]));
    expect(starts()).toEqual([{ season: 1, again: false }, { episode_id: 2, again: false }]);
  });

  it("waits for its turn while the app is busy with another search, and only while it's open", async () => {
    const waiting = search({ id: "", state: "waiting", age: null, items: [] });
    const { user, starts } = open("movie", { starts: [waiting, waiting, search()] });
    await press(user, "Choose a release");
    const box = await picker();
    expect(await box.findByRole("status")).toHaveTextContent("Radarr is still busy with another search");
    expect(await box.findByText("Radarr would take these · 1", {}, { timeout: 8000 })).toBeInTheDocument();
    expect(starts()).toHaveLength(3);
    await new Promise((r) => setTimeout(r, 2500));
    expect(starts()).toHaveLength(3); // it has its results: nothing more is asked for
  }, 15_000);

  it("filters and sorts a long list", async () => {
    const many = Array.from({ length: 10 }, (_, i) => rel(i, `Quiet.Engine.R${i}`, { seeders: i, indexer: i % 2 ? "Lighthouse" : "Breakwater" }));
    const { user } = open("movie", { starts: [search({ items: many })] });
    await press(user, "Choose a release");
    const box = await picker(), names = () => facts(box, "Radarr would take these").map((x) => x!.match(/R\d/)![0]);
    await user.selectOptions(await box.findByRole("combobox", { name: "Sort by" }), "Most seeders");
    await user.type(box.getByRole("textbox", { name: "Filter releases" }), "light");
    expect(names()).toEqual(["R9", "R7", "R5", "R3", "R1"]);
    await user.type(box.getByRole("textbox", { name: "Filter releases" }), "x");
    expect(box.getByText(/No release matches/)).toBeInTheDocument();
  });
});

describe("Replacing a bad file", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("names the file and the release, and needs to be held down", async () => {
    const { user, replaces } = open("movie");
    await press(user, "Replace a bad file");
    const box = await question();
    expect(await box.findByText("Radarr deletes this file, blocks the release it came from and searches for another one. This can't be undone.")).toBeInTheDocument();
    expect(box.getByRole("listitem")).toHaveTextContent("Quiet Engine CAM.mkv");
    expect(box.getByText("Won't be downloaded again").parentElement).toHaveTextContent("Quiet.Engine.CAM-DOCKfrom Lighthouse");
    await press(user, "Hold to replace the file", box);
    expect(replaces()).toEqual([]);
    await hold(box.getByRole("button", { name: "Hold to replace the file" }));
    await waitFor(() => expect(replaces()).toEqual([{ key: plan.key, block: true, label: "Quiet Engine" }]));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull(), { timeout: 3000 });
  });

  it("says it before anything is deleted when the release isn't known", async () => {
    const { user, replaces } = open("movie", { p: { ...plan, files: [{ ...file, release: null }] }, out: replaced({ release: null, blocked: false }) });
    await press(user, "Replace a bad file");
    const box = await question();
    expect(await box.findByText(/Radarr has no record of which release this file came from, so nothing can be blocked/)).toBeInTheDocument();
    expect(box.queryByText("Won't be downloaded again")).toBeNull();
    expect(box.queryByRole("button", { name: "Hold to replace the file" })).toBeNull();
    await hold(box.getByRole("button", { name: "Hold to delete and search" }));
    await waitFor(() => expect(replaces()).toEqual([{ key: plan.key, block: false, label: "Quiet Engine" }]));
  });

  it("offers it for one episode with a file, and says what else came with it", async () => {
    const { user, sent } = open("series", { p: { ...plan, unmonitored: 1, title_monitored: false, files: [{ ...file, episodes: ["S01E02"], release: { ...file.release!, others: 7 } }] } });
    await press(user, "Actions for Quiet Engine season 1");
    expect((await screen.findAllByRole("menuitem")).map((m) => m.textContent?.trim())).toEqual(["Choose a release…"]);
    await user.keyboard("{Escape}");
    await press(user, /^Season 2/);
    await press(user, "Actions for Quiet Engine S02E01");
    expect(await screen.findAllByRole("menuitem")).toHaveLength(1); // no file to replace
    await user.keyboard("{Escape}");
    await press(user, /^Season 1/);
    await fromMenu(user, "Quiet Engine S01E02", "Replace a bad file…");
    const box = await question();
    expect(await box.findByText("It also brought 7 other episodes. Those files stay.")).toBeInTheDocument();
    expect(box.getByText(/This episode isn't monitored\. That's turned on\. The show itself isn't monitored, so Sonarr searches now but doesn't keep looking after that\./)).toBeInTheDocument();
    expect(sent.at(-1)).toMatchObject({ url: expect.stringMatching(/\/library\/7\/files\/plan$/), body: { episode_ids: [2] } });
  });

  it("says what didn't work once the file is gone, and leads to picking one by hand", async () => {
    const { user, starts } = open("movie", { out: replaced({ ok: false, blocked: false, searching: null, errors: [{ step: "block", error: "Radarr didn't put it on its blocklist" }] }) });
    await press(user, "Replace a bad file");
    await hold(await (await question()).findByRole("button", { name: "Hold to replace the file" }));
    const box = within(await screen.findByRole("alertdialog", { name: "The file of Quiet Engine is deleted, but not everything worked" }));
    expect(box.getByText(/Quiet\.Engine\.CAM-DOCK couldn't be blocked, so no search was started.*blocklist\.$/)).toBeInTheDocument();
    await press(user, "Choose a release", box);
    await press(user, "Download Quiet.Engine.1080p-NORTH", await picker());
    expect((await question()).queryByText(/It then replaces/)).toBeNull(); // there's no file any more
    expect(starts()).toHaveLength(1);
  });

  it("stays open when the file couldn't be deleted", async () => {
    const { user } = open("movie", { out: replaced({ ok: false, deleted: false, blocked: false, searching: null, errors: [{ step: "delete", error: "Access denied" }] }) });
    await press(user, "Replace a bad file");
    await hold(await (await question()).findByRole("button", { name: "Hold to replace the file" }));
    expect(await screen.findByText(/The file couldn't be deleted, so nothing else was done: Access denied/)).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Hold to replace the file" })).toBeEnabled();
  });
});

describe("Where both are offered", () => {
  afterEach(() => vi.unstubAllGlobals());
  const manage = async (user: User) => { await press(user, "Manage"); const p = within(await screen.findByRole("dialog", { name: /^Manage / })); await p.findByRole("heading", { name: "Release" }); return p; };

  it("nothing is offered for a read-only app, and no replacing without a file", async () => {
    open("movie", { readOnly: true });
    expect(await screen.findByText("Read-only")).toBeInTheDocument();
    for (const name of ["Choose a release", "Replace a bad file"]) expect(screen.queryByRole("button", { name })).toBeNull();
  });
  it("shows no menus in a read-only show", async () => {
    const { user } = open("series", { readOnly: true });
    await press(user, /^Season 1/);
    expect(screen.queryByRole("button", { name: /^Actions for/ })).toBeNull();
  });
  it("offers only a release for a movie without a file", async () => {
    const { user } = open("movie", { hasFile: false });
    expect(await screen.findByRole("button", { name: "Choose a release" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Replace a bad file" })).toBeNull();
    const p = await manage(user);
    expect(p.getByText("No file yet")).toBeInTheDocument();
    expect(p.getByRole("button", { name: "Replace a bad file" })).toBeDisabled();
  });

  it("opens both for a movie from the Manage panel", async () => {
    const { user } = open("movie");
    const p = await manage(user);
    expect(p.getByText("CAM · 1.9 GB")).toBeInTheDocument();
    await press(user, "Choose a release", p);
    await (await picker()).findByText("Radarr would take these · 1");
    await user.keyboard("{Escape}");
    await waitFor(() => expect(p.getByRole("button", { name: "Choose a release" })).toHaveFocus());
    await press(user, "Replace a bad file", p);
    expect(await (await question()).findByText("Won't be downloaded again")).toBeInTheDocument();
  });

  it("asks which season or episode for a show in the Manage panel", async () => {
    const { user, starts, sent } = open("series");
    const p = await manage(user);
    expect(await p.findByText("Pick a season, or one episode in it.")).toBeInTheDocument();
    for (const name of ["Choose a release", "Replace a bad file"]) expect(p.getByRole("button", { name })).toBeDisabled();
    await waitFor(() => expect(p.getByRole("combobox", { name: "Season" })).toBeEnabled());
    await user.selectOptions(p.getByRole("combobox", { name: "Season" }), "Season 1");
    expect(p.getByText("2 of 2 episodes on disk. To replace a file, pick its episode.")).toBeInTheDocument();
    expect(p.getByRole("button", { name: "Replace a bad file" })).toBeDisabled();
    await press(user, "Choose a release", p);
    await picker("Choose a release for Quiet Engine season 1");
    await waitFor(() => expect(starts()).toEqual([{ season: 1, again: false }]));
    await user.keyboard("{Escape}");
    await user.selectOptions(p.getByRole("combobox", { name: "Episode" }), "E02 · Part 2");
    await press(user, "Replace a bad file", p);
    expect((await question()).getByText("Replace the file of Quiet Engine S01E02?")).toBeInTheDocument();
    await waitFor(() => expect(sent.at(-1)?.body).toEqual({ episode_ids: [2] }));
  });
});
