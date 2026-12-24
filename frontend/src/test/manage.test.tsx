import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { Timeline } from "@/lib/crossapp";
import { qk } from "@/lib/queries";
import { LibraryContents } from "@/pages/journey/Contents";
import type { Managed, ManagedSeason } from "@/pages/journey/Manage";
import { JourneyPage } from "@/pages/JourneyPage";
import { catalog, integration } from "./fixtures";

const season = (n: number, episodes: number, have: number, monitored: number, on = monitored > 0): ManagedSeason => ({ season: n, on, episodes, have, monitored });
const PROFILES = [{ id: 1, name: "HD" }, { id: 2, name: "UHD" }];
const show = (over: Partial<Managed> = {}): Managed => ({ id: 7, title: "Bleach", year: 2004, monitored: true, profile_id: 1, profiles: PROFILES, path: "/tv/Bleach", size: 2e9, network: "TV Tokyo", slug: "bleach",
  season_list: [season(1, 20, 0, 0), season(2, 10, 10, 6), season(3, 12, 12, 12), season(4, 0, 0, 0, true), season(0, 5, 0, 0)], ...over });

/** The app behind it: what's saved is there the next time it's asked for. */
function open(start: Managed | null, { kind = "series" as "movie" | "series", at = "title" as "title" | "posters", readOnly = false, answer = { ok: true, warning: null } as { ok: boolean; warning: string | null } | string } = {}) {
  const app = { ...integration(kind === "movie" ? "radarr" : "sonarr", kind === "movie" ? "Radarr" : "Sonarr"), options: { read_only: readOnly } }, ref = { id: app.id, name: app.name, type: app.type };
  let m = start;
  const sent: { url: string; body: Record<string, unknown> }[] = [];
  const library = () => ({ type: kind, errors: [], unchecked: [], apps: [ref], stages: [], items: kind === "movie" || !m ? [] : [{ key: "b", ref: { type: "series", tvdb: 7, title: m.title }, title: m.title, sort_title: "bleach", year: 2004, image: null, journey: null,
    copies: [{ app: ref, id: 7, title: m.title, year: 2004, monitored: m.monitored, status: "ended", missing: 0, has_file: true, added: null, size: null, have: 22, want: 22, not_monitored: m.season_list.some((s) => s.season > 0 && s.monitored < s.episodes) ? 24 : 0, no_subtitles: null }] }] });
  vi.stubGlobal("fetch", vi.fn(async (u: string, init?: RequestInit) => {
    const url = new URL(u, "http://x").pathname, json = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status, headers: { "content-type": "application/json" } });
    if (init?.method === "POST") {
      const body = JSON.parse(String(init.body)); sent.push({ url, body });
      if (!url.endsWith("/manage")) return json({ id: 5, name: "x", status: "completed" });
      if (typeof answer === "string") return json({ detail: { message: answer, kind: "http" } }, 502);
      if (m && !answer.warning) m = { ...m, profile_id: body.profile_id ?? m.profile_id, monitored: body.monitored ?? m.monitored, season_list: m.season_list.map((s) => { const on = body.seasons?.[s.season]; return on === undefined ? s : { ...s, on, monitored: on ? s.episodes : 0 }; }) };
      return json(answer);
    }
    if (url.endsWith("/manage")) return m ? json(m) : json({ detail: { message: "It's offline", kind: "timeout" } }, 502);
    if (url === "/api/journeys/library") return json(library());
    if (url === "/api/journeys") return json({ days: 21, errors: [], stages: [], items: [] });
    if (url === "/api/timeline") return json({ ref: {}, steps: [], events: [], errors: [], apps_considered: [], meta: { links: [], arr_items: [] } });
    if (url.includes("coverage")) return json({ title: "x", errors: [], languages: [], bazarr: null, lingarr: null, items: {} });
    if (url.endsWith("/library/7")) return json({ id: 7, title: "Heat", monitored: true, has_file: true, available: true, size: 2e9 });
    return json([]);
  }));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, refetchInterval: false } } });
  for (const k of [qk.integrations, qk.catalog, qk.status]) qc.setQueryDefaults(k, { staleTime: Infinity });
  qc.setQueryData(qk.integrations, [app]); qc.setQueryData(qk.catalog, catalog); qc.setQueryData(qk.status, {});
  const title = m?.title ?? "Bleach";
  const t = { ref: { type: kind, tmdb: 5 }, errors: [], events: [], steps: [], apps_considered: [], meta: { title, links: [], arr_items: [{ ...ref, item_id: 7, monitored: true, has_file: true, missing: 0, size: 1 }] } } as unknown as Timeline;
  render(<QueryClientProvider client={qc}><TooltipProvider><MemoryRouter initialEntries={["/journey?tab=shows&show=unmonitored"]}>
    {at === "title" ? <LibraryContents t={t} kind={kind} /> : <JourneyPage />}</MemoryRouter></TooltipProvider></QueryClientProvider>);
  return { app, sent, saves: () => sent.filter((s) => s.url.endsWith("/manage")).map((s) => s.body), user: userEvent.setup({ pointerEventsCheck: 0 }) };
}
type User = ReturnType<typeof userEvent.setup>;
const panel = async (user: User) => { await user.click(await screen.findByRole("button", { name: "Manage" })); const p = await screen.findByRole("dialog", { name: /^Manage / }); await within(p).findByRole("combobox", { name: "Quality profile" }); return within(p); };
const ask = async (user: User, p: ReturnType<typeof within>) => { await user.click(p.getByRole("button", { name: "Save changes" })); return within(await screen.findByRole("alertdialog")); };
const diff = (box: ReturnType<typeof within>) => box.getAllByRole("row").slice(1).map((r: HTMLElement) => within(r).getAllByRole("cell").map((c) => c.textContent));

describe("The Manage panel", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("shows how a show is set up, and changes nothing before it's saved", async () => {
    const { user, sent } = open(show());
    const p = await panel(user);
    expect(p.getByText(/Sonarr · TV Tokyo · 1.9 GB on disk/)).toBeInTheDocument();
    expect(p.getByRole("combobox", { name: "Quality profile" })).toHaveDisplayValue("HD");
    expect(p.getByRole("switch", { name: "Monitored" })).toBeChecked();
    expect(p.getAllByRole("listitem").map((l) => l.textContent)).toEqual(["Season 10/20 on disk", "Season 210/10 on disk · 4 not monitoredMonitor all", "Season 312/12 on disk", "Season 4No episodes yet", "Specials0/5 on disk"]);
    expect(p.getAllByRole("switch").slice(1).map((s) => s.getAttribute("aria-checked"))).toEqual(["false", "true", "true", "true", "false"]);
    expect(p.getByRole("link", { name: /Open in Sonarr/ })).toHaveAttribute("href", expect.stringContaining("/series/bleach"));
    expect(p.getByRole("button", { name: "Save changes" })).toBeDisabled();
    await user.click(p.getByRole("switch", { name: "Season 1 monitored" }));
    expect(p.getByText("1 change not saved yet")).toBeInTheDocument();
    await user.click(p.getByRole("switch", { name: "Season 1 monitored" })); // back as it was
    expect(p.getByText("No changes")).toBeInTheDocument();
    await user.click(p.getByRole("switch", { name: "Season 2 monitored" })); await user.click(p.getByRole("switch", { name: "Season 2 monitored" })); // still partly monitored
    expect(p.getByText("No changes")).toBeInTheDocument();
    expect(sent).toEqual([]);
  });

  it("lists every change, asks once and sends only those", async () => {
    const { user, saves } = open(show());
    const p = await panel(user);
    await user.selectOptions(p.getByRole("combobox", { name: "Quality profile" }), "UHD");
    await user.click(p.getByRole("switch", { name: "Season 1 monitored" }));
    await user.click(p.getByRole("button", { name: "Monitor all of Season 2" }));
    await user.click(p.getByRole("switch", { name: "Season 4 monitored" }));
    const box = await ask(user, p);
    expect(box.getByText("Save 4 changes to Bleach?")).toBeInTheDocument();
    expect(box.getByText(/doesn't search for older ones by itself/)).toBeInTheDocument();
    expect(diff(box)).toEqual([["Quality profile", "HD", "UHD"], ["Season 1", "Not monitored", "Monitored"], ["Season 2", "Partly: 4 not monitored", "Monitored"], ["Season 4", "Monitored", "Not monitored"]]);
    expect(saves()).toEqual([]);
    await user.click(box.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(p.getByText("No changes")).toBeInTheDocument());
    expect(saves()).toEqual([{ profile_id: 2, seasons: { 1: true, 2: true, 4: false }, label: "Bleach" }]);
    expect(p.getByRole("combobox", { name: "Quality profile" })).toHaveDisplayValue("UHD"); // it stays open, with what's there now
    expect(p.queryByRole("button", { name: /Monitor all/ })).not.toBeInTheDocument();
  });

  it("monitors every season at once, without the specials", async () => {
    const { user } = open(show({ season_list: [season(1, 20, 0, 0), season(2, 20, 0, 0), season(3, 20, 0, 0), season(4, 10, 10, 6), season(5, 12, 12, 12), season(6, 9, 0, 0), season(0, 5, 0, 0)] }));
    const p = await panel(user);
    await user.click(p.getByRole("button", { name: "Monitor every season" }));
    expect(p.queryByRole("button", { name: "Monitor every season" })).not.toBeInTheDocument();
    const box = await ask(user, p);
    expect(box.getByText("Save 5 changes to Bleach?")).toBeInTheDocument();
    expect(diff(box)).toEqual([["Seasons 1–3", "Not monitored", "Monitored"], ["Season 4", "Partly: 4 not monitored", "Monitored"], ["Season 6", "Not monitored", "Monitored"]]); // season 5 is on already
  });

  it("says that seasons don't count while the show isn't monitored", async () => {
    const { user, saves } = open(show());
    const p = await panel(user);
    await user.click(p.getByRole("switch", { name: "Monitored" }));
    expect(p.getByText(/looks for none of them while the show itself isn't monitored/)).toBeInTheDocument();
    const box = await ask(user, p);
    expect(diff(box)).toEqual([["Monitored", "Yes", "No"]]);
    expect(box.getByText(/nothing is searched for/)).toBeInTheDocument();
    await user.click(box.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(saves()).toEqual([{ monitored: false, label: "Bleach" }]));
  });

  it.each([["the app refuses", "Sonarr is unhappy"], ["only a part is saved", { ok: true, warning: "2 episodes couldn't be changed" }]])("keeps the changes when %s", async (_n, answer) => {
    const { user, saves } = open(show(), { answer });
    const p = await panel(user);
    await user.click(p.getByRole("switch", { name: "Season 3 monitored" }));
    await user.click((await ask(user, p)).getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(saves()).toHaveLength(1));
    await waitFor(() => expect(p.getByRole("button", { name: "Save changes" })).toBeEnabled());
    expect(p.getByText("1 change not saved yet")).toBeInTheDocument();
  });

  it("asks before it closes with changes", async () => {
    const { user, sent } = open(show());
    const p = await panel(user);
    await user.click(p.getByRole("switch", { name: "Season 1 monitored" }));
    await user.click(p.getByRole("button", { name: "Close" }));
    const box = within(await screen.findByRole("alertdialog", { name: "Close without saving?" }));
    await user.click(box.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());
    expect(p.getByText("1 change not saved yet")).toBeInTheDocument();
    await user.click(p.getByRole("button", { name: "Discard" }));
    await user.click(p.getByRole("button", { name: "Close" })); // nothing to lose now
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await waitFor(() => expect(screen.getByRole("button", { name: "Manage" })).toHaveFocus());
    expect(sent).toEqual([]);
  });

  it("manages a movie, and searches for it when asked", async () => {
    const { user, app, sent } = open(show({ title: "Heat", network: null, runtime: 170, profile_id: 9, season_list: [] }), { kind: "movie" });
    const p = await panel(user);
    expect(p.getByText(/Radarr · 170 min/)).toBeInTheDocument();
    expect(p.getByRole("combobox", { name: "Quality profile" })).toHaveDisplayValue("Unknown"); // its profile was deleted
    expect(p.queryByText("Seasons to monitor")).not.toBeInTheDocument();
    await user.click(p.getByRole("button", { name: "Search movie" }));
    await user.click(within(await screen.findByRole("alertdialog", { name: "Search movie: Heat?" })).getByRole("button", { name: "Run" }));
    await waitFor(() => expect(sent).toEqual([{ url: `/api/apps/${app.id}/actions`, body: { action: "search", ids: [7] } }]));
  });

  it("says when it can't be loaded", async () => {
    const { user } = open(null);
    await user.click(await screen.findByRole("button", { name: "Manage" }));
    expect(await screen.findByText("Couldn't load this title", {}, { timeout: 4000 })).toBeInTheDocument();
    expect(screen.getByText("It's offline")).toBeInTheDocument();
  });
  it("isn't offered for a read-only app", async () => {
    open(show(), { readOnly: true });
    expect(await screen.findByText("Read-only")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Manage" })).not.toBeInTheDocument();
  });

  it("gives the focus back to the poster it was opened from", async () => {
    const { user } = open(show(), { at: "posters" });
    await user.click(await screen.findByRole("button", { name: "Actions for Bleach" }));
    await user.click(await screen.findByRole("menuitem", { name: "Manage…" }));
    await screen.findByRole("dialog", { name: /^Manage Bleach/ });
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await waitFor(() => expect(screen.getByRole("button", { name: "Actions for Bleach" })).toHaveFocus());
  });

  it("opens from the poster, and stays when saving takes the poster out of the list", async () => {
    const { user, saves } = open(show({ season_list: [season(1, 24, 0, 0), season(2, 22, 22, 22)] }), { at: "posters" });
    await user.click(await screen.findByRole("button", { name: "Actions for Bleach" }));
    await user.click(await screen.findByRole("menuitem", { name: "Manage…" }));
    const p = within(await screen.findByRole("dialog", { name: /^Manage Bleach/ }));
    await user.click(await p.findByRole("switch", { name: "Season 1 monitored" }));
    await user.click((await ask(user, p)).getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(saves()).toEqual([{ seasons: { 1: true }, label: "Bleach" }]));
    await waitFor(() => expect(screen.getByText("No shows match")).toBeInTheDocument());
    expect(p.getByRole("switch", { name: "Season 1 monitored" })).toBeChecked();
    expect(p.getByText("No changes")).toBeInTheDocument();
  });
});
