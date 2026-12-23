import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { Timeline } from "@/lib/crossapp";
import { qk } from "@/lib/queries";
import { LibraryContents } from "@/pages/journey/Contents";
import { catalog, integration } from "./fixtures";
import { hold } from "./hold";

const json = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status, headers: { "content-type": "application/json" } });
const file = { id: 71, name: "Season 1/S01E01.mkv", size: 2e9, episodes: ["S01E01"] };
const plan = { key: "k".repeat(16), blocked: null as string | null, recycle_bin: null, monitored: 1, coming: false, files: [file], downloads: [] as object[] };
const done = { ok: true, deleted: [file.name], unmonitored: 1, failed: [] as object[] };
const ep = (id: number, season: number, episode: number, has_file: boolean) => ({ id, season, episode, title: `Part ${id}`, has_file, air_date: "2022-01-01T00:00:00Z", monitored: true, aired: true, quality: has_file ? "WEBDL-1080p" : null, size: has_file ? 2e9 : null, file: null, download: null });

function open(kind: "movie" | "series", { p = plan, out = done, readOnly = false, hasFile = true }: { p?: object; out?: object; readOnly?: boolean; hasFile?: boolean } = {}) {
  const app = { ...integration(kind === "movie" ? "radarr" : "sonarr", kind === "movie" ? "Radarr" : "Sonarr"), options: { read_only: readOnly } };
  const sent: { url: string; body: Record<string, unknown> }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method === "POST") sent.push({ url, body: JSON.parse(String(init.body)) });
    if (url.endsWith("/files/plan")) return json(p);
    if (url.endsWith("/files/delete")) return json(out);
    if (url.includes("coverage")) return json({ title: "Quiet Engine", errors: [], languages: [], bazarr: null, lingarr: null, items: {} });
    if (url.endsWith("/episodes")) return json([ep(1, 1, 1, true), ep(2, 1, 2, true), ep(3, 2, 1, false)]);
    if (url.includes("/library/7")) return json({ id: 7, title: "Quiet Engine", monitored: true, has_file: hasFile, available: true, size: 2e9 });
    return json({});
  }));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  for (const k of [qk.integrations, qk.catalog]) qc.setQueryDefaults(k, { staleTime: Infinity });
  qc.setQueryData(qk.integrations, [app]); qc.setQueryData(qk.catalog, catalog);
  const t = { ref: { type: kind, tmdb: 5 }, errors: [], events: [], steps: [], apps_considered: [], meta: { title: "Quiet Engine", links: [], arr_items: [{ id: app.id, name: app.name, type: app.type, item_id: 7, monitored: true, has_file: true, missing: 0, size: 1 }] } } as unknown as Timeline;
  render(<QueryClientProvider client={qc}><TooltipProvider><MemoryRouter><LibraryContents t={t} kind={kind} /></MemoryRouter></TooltipProvider></QueryClientProvider>);
  return { sent, deletes: () => sent.filter((s) => s.url.endsWith("/files/delete")) };
}
const dialog = async (button: string) => { await userEvent.click(await screen.findByRole("button", { name: button })); return within(await screen.findByRole("alertdialog")); };

describe("Deleting only files", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("deletes a movie's file once it's held down, and says the movie stays", async () => {
    const { deletes } = open("movie", { p: { ...plan, downloads: [{ app: { id: 6, name: "qBittorrent", type: "qbittorrent" }, title: "Quiet.Engine-NORTH" }] } });
    const box = await dialog("Delete file");
    expect(await box.findByRole("listitem")).toHaveTextContent("S01E01.mkv");
    expect(box.getByText("Quiet Engine stays in Radarr. This can't be undone.")).toBeInTheDocument();
    expect(box.getByText(/"Quiet.Engine-NORTH" stays in qBittorrent.*disk space may not be freed/)).toBeInTheDocument();
    await userEvent.click(box.getByRole("button", { name: "Hold to delete the file" }));
    expect(deletes()).toEqual([]);
    await hold(box.getByRole("button", { name: "Hold to delete the file" }));
    await waitFor(() => expect(deletes()[0]?.body).toEqual({ key: plan.key, unmonitor: true, label: "Quiet Engine" }));
    const green = await box.findByRole("button", { name: "Deleted" }); // green, then it closes by itself
    expect(green).toHaveClass("bg-ok"); expect(green).toBeDisabled();
    expect(box.queryByRole("button", { name: "Cancel" })).toBeNull();
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull(), { timeout: 3000 });
  });

  it("deletes one episode, a season or every file, and only offers it where there is one", async () => {
    const { sent, deletes } = open("series");
    let box = await dialog("Delete the files of season 1");
    await box.findByRole("listitem");
    expect(sent.at(-1)!.body).toEqual({ episode_ids: [1, 2] });
    await userEvent.click(box.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("button", { name: "Delete the files of season 2" })).toBeNull();
    box = await dialog("Delete all files");
    await box.findByRole("listitem");
    expect(sent.at(-1)!.body).toEqual({});
    await userEvent.click(box.getByRole("button", { name: "Cancel" }));
    await userEvent.click(screen.getByRole("button", { name: /^Season 1/ }));
    box = await dialog("Delete the file of Quiet Engine S01E02");
    expect((await box.findByRole("list", { name: "Will be deleted" })).className).toContain("overflow-y-auto"); // the list scrolls by itself, the switch stays in view
    await userEvent.click(await box.findByRole("switch", { name: "Keep Sonarr from downloading it again" }));
    await hold(box.getByRole("button", { name: "Hold to delete the file" }));
    await waitFor(() => expect(deletes()[0]?.body).toEqual({ episode_ids: [2], key: plan.key, unmonitor: false, label: "Quiet Engine S01E02" }));
  });

  it("stays open and names what couldn't be deleted", async () => {
    open("movie", { out: { ok: false, deleted: [], unmonitored: 0, failed: [{ name: "Quiet Engine.mkv", error: "HTTP 500: Access denied" }] } });
    const box = await dialog("Delete file");
    await box.findByRole("listitem");
    await hold(box.getByRole("button", { name: "Hold to delete the file" }));
    expect(await box.findByRole("alert")).toHaveTextContent("Quiet Engine.mkv: HTTP 500: Access denied");
    expect(box.queryByRole("button", { name: "Deleted" })).toBeNull();
  });

  it("says why it can't start", async () => {
    open("movie", { p: { ...plan, blocked: "Radarr is importing a file for it right now. Wait until that's done." } });
    const box = await dialog("Delete file");
    expect(await box.findByRole("alert")).toHaveTextContent("importing a file");
    expect(box.getByRole("button", { name: "Hold to delete the file" })).toBeDisabled();
  });

  it("isn't offered without a file or for a read-only app", async () => {
    open("movie", { hasFile: false });
    await screen.findByText("Missing: no file yet");
    expect(screen.queryByRole("button", { name: "Delete file" })).toBeNull();
    open("series", { readOnly: true });
    await screen.findByText("Season 1");
    expect(screen.queryByRole("button", { name: /^Delete/ })).toBeNull();
  });
});
