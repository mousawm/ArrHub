import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { TimelineStep } from "@/lib/crossapp";
import { qk } from "@/lib/queries";
import type { Integration } from "@/lib/types";
import { JourneyPage } from "@/pages/JourneyPage";
import { catalog, integration } from "./fixtures";

const sonarr = integration("sonarr", "Sonarr"), radarr = integration("radarr", "Radarr"), seerr = integration("seerr", "Seerr"), qbit = integration("qbittorrent", "qBittorrent"), lingarr = integration("lingarr", "Lingarr");
const ref = (a: Integration) => ({ id: a.id, name: a.name, type: a.type });
const step = (key: string, state: TimelineStep["state"], a: Integration, extra: Partial<TimelineStep> = {}): TimelineStep =>
  ({ key, state, title: key, detail: "", ts: null, app: ref(a), href: `/app/${a.id}/queue`, external: "http://elsewhere", ...extra });
const queued = (id: number, over = {}) => ({ id, media_title: "Show", label: `S01E0${id}`, release: `Show.S01.${id}`, download_id: "P", delayed: false, ...over });

function Where() { const l = useLocation(); return <output data-testid="where">{l.pathname}</output>; }

function open(type: "movie" | "series", steps: TimelineStep[], opts: { apps?: Integration[]; inLibrary?: boolean } = {}) {
  const sent: { path: string; body: unknown }[] = []; let timelines = 0;
  const arr = type === "movie" ? radarr : sonarr;
  const apps = opts.apps ?? [sonarr, radarr, seerr, qbit, lingarr];
  vi.stubGlobal("fetch", vi.fn(async (u: string, init?: RequestInit) => {
    const x = new URL(u, "http://x"); const json = (b: unknown) => new Response(JSON.stringify(b), { status: 200, headers: { "content-type": "application/json" } });
    if (init?.method && init.method !== "GET") { sent.push({ path: x.pathname, body: init.body ? JSON.parse(String(init.body)) : null }); return json({ ok: true }); }
    if (x.pathname === "/api/timeline") {
      timelines++;
      return json({ ref: { type, tmdb: 5, title: "Show" }, steps, events: [], errors: [], apps_considered: apps.map((a) => a.type),
        meta: { title: "Show", year: 2024, type, poster: null, links: [], arr_items: opts.inLibrary === false ? [] : [{ ...ref(arr), item_id: 1, monitored: true, has_file: false, missing: 1, size: 0 }] } });
    }
    if (x.pathname.endsWith("/manual-import")) return json({ items: [{ id: 1, path: "/dl/a.mkv", relative_path: `${x.searchParams.get("download_id")}.mkv`, folder_name: null, size: 5, release_group: null, quality: null, quality_name: null, languages: [], download_id: "P", indexer_flags: 0, rejections: [], media_id: 1, media_title: "Show", episode_ids: [1], episodes: [] }] });
    if (x.pathname.endsWith("/options")) return json({ qualities: [], languages: [] });
    if (x.pathname === "/api/journeys/coverage") return json({ title: "x", errors: [], languages: [], bazarr: null, lingarr: null, items: {} });
    if (x.pathname.endsWith("/library/1")) return json({ id: 1, title: "Show", monitored: true, has_file: false, available: true });
    if (x.pathname === "/api/discover/title") return json({ type, title: "Show", tmdb: 5, tvdb: null, imdb: null, date: null, year: 2024, overview: "", rating: null, poster: null, backdrop: null, genres: [], status: null,
      tagline: null, runtime: null, release_status: null, trailer: null, networks: [], cast: [], seasons: [], similar: [], timeline: null, errors: [] });
    if (x.pathname === "/api/discover/state") return json({ provider: "tmdb", charts: [], targets: { movie: { via: "seerr", app: ref(seerr), problem: null }, series: { via: "seerr", app: ref(seerr), problem: null } } });
    return json([]);
  }));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, refetchInterval: false, staleTime: Infinity } } });
  qc.setQueryData(qk.integrations, apps); qc.setQueryData(qk.catalog, catalog); qc.setQueryData(qk.status, {});
  render(<QueryClientProvider client={qc}><TooltipProvider><MemoryRouter initialEntries={[`/journey?type=${type}&tmdb=5&title=Show`]}><JourneyPage /><Where /></MemoryRouter></TooltipProvider></QueryClientProvider>);
  return { sent, timelines: () => timelines };
}
const stayed = () => expect(screen.getByTestId("where")).toHaveTextContent("/journey");

describe("Acting on a title without leaving its journey", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("imports a blocked season pack under its line, and blocks it as one download", async () => {
    const user = userEvent.setup();
    const { sent, timelines } = open("series", [step("added", "done", sonarr), ...[1, 2].map((id) => step("downloading", "failed", sonarr, { manual_import: "/x", queue: queued(id) }))]);
    await user.click(await screen.findByRole("button", { name: "Import by hand" })); // one button for the pack
    expect(await screen.findByText("P.mkv")).toBeInTheDocument();
    expect(screen.getByText(/2 episodes \(S01E01–E02\)/)).toBeInTheDocument(); // said once, not per episode
    await user.click(screen.getByRole("button", { name: "Hide files" }));
    expect(screen.queryByText("P.mkv")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Blocklist & search again/ }));
    const box = await screen.findByRole("alertdialog");
    await user.type(within(box).getByRole("textbox"), "remove 2");
    const before = timelines();
    await user.click(within(box).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(sent).toEqual([{ path: `/api/apps/${sonarr.id}/queue/remove`, body: expect.objectContaining({ ids: [1, 2], blocklist: true, skip_redownload: false }) }]));
    await waitFor(() => expect(timelines()).toBeGreaterThan(before));
    stayed();
  });

  it("approves a request", async () => {
    const user = userEvent.setup(); const { sent } = open("movie", [step("requested", "waiting", seerr, { request_id: 7 })], { inLibrary: false });
    await user.click(await screen.findByRole("button", { name: "Approve" }));
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(sent).toEqual([{ path: `/api/apps/${seerr.id}/requests/action`, body: { action: "approve", ids: [7], labels: ["Show"] } }]));
    stayed();
  });

  it("resumes a paused download and retries a failed translation", async () => {
    const user = userEvent.setup();
    const { sent } = open("movie", [step("added", "done", radarr), step("downloading", "waiting", qbit, { download: { id: "abc", name: "Rel", paused: true } }), step("translated", "failed", lingarr, { failed_jobs: [{ id: 3, target: "Arabic" }] })]);
    await user.click(await screen.findByRole("button", { name: "Resume" }));
    await waitFor(() => expect(sent[0]).toMatchObject({ path: `/api/apps/${qbit.id}/downloads/action`, body: { action: "resume", ids: ["abc"] } }));
    await user.click(within(screen.getByRole("list", { name: "Journey" })).getByRole("button", { name: /Translat/ }));
    await user.click(await screen.findByRole("button", { name: "Retry Arabic" }));
    await waitFor(() => expect(sent[1].path).toBe(`/api/apps/${lingarr.id}/jobs/3/retry`));
    stayed();
  });

  it("requests a title nothing tracks yet", async () => {
    const user = userEvent.setup(); const { sent } = open("movie", [step("grabbed", "pending", radarr)], { inLibrary: false });
    await user.click(await screen.findByRole("button", { name: "Request it" }));
    await user.click(await within(await screen.findByRole("dialog")).findByRole("button", { name: "Request" }));
    await waitFor(() => expect(sent[0]).toMatchObject({ path: "/api/discover/request", body: { type: "movie", tmdb: 5 } }));
    stayed();
  });

  it("offers nothing on a read-only app, and no step links to a server's page", async () => {
    open("movie", [step("added", "done", radarr), step("downloading", "failed", radarr, { manual_import: "/x", queue: queued(1) })], { apps: [{ ...radarr, options: { read_only: true } } as Integration] });
    expect(await screen.findByText("Show", { selector: "h2" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Import by hand|Remove|Blocklist/ })).not.toBeInTheDocument();
    expect(screen.queryAllByRole("link").map((a) => a.getAttribute("href")).filter((h) => /^\/app\/|elsewhere/.test(h ?? ""))).toEqual([]);
  });
});
