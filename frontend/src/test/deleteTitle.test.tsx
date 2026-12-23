import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { MediaRef } from "@/lib/crossapp";
import { qk } from "@/lib/queries";
import { DeleteTitle } from "@/pages/journey/DeleteTitle";
import { catalog, integration } from "./fixtures";
import { hold } from "./hold";

const radarr = integration("radarr", "Radarr"), qbit = integration("qbittorrent", "qBittorrent");
const jelly = { id: 9, name: "Jellyfin", type: "jellyfin" };
const app = (a: typeof radarr) => ({ id: a.id, name: a.name, type: a.type });
const torrent = { key: "d", what: "download", app: app(qbit), title: "Quiet.Engine.2021-NORTH", detail: "Seeding", size: 2e9, keep: null };
const files = { key: "l", what: "library", app: app(radarr), title: "Files and library entry", detail: "/movies/Quiet Engine (2021)", size: 2e9, keep: null, recycle_bin: null };
const plan = { title: "Quiet Engine", year: 2021, key: "k".repeat(16), blocked: null as string | null, items: [torrent, files] as object[], follows: [{ app: jelly, note: "drops it once the files are gone" }] };

function open(p: object, answer: () => Response = () => json({ ok: true, results: [{ ...torrent, ok: true, error: null }], kept: [] }), r: MediaRef = { type: "movie", tmdb: 5 }) {
  const sent: Record<string, unknown>[] = []; const onDeleted = vi.fn(); let plans = 0;
  vi.stubGlobal("fetch", vi.fn(async (u: string, init?: RequestInit) => {
    if (u.endsWith("/titles/removal")) { plans++; return json(p); }
    sent.push(JSON.parse(String(init!.body)));
    return answer();
  }));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  qc.setQueryData(qk.integrations, [radarr, qbit]); qc.setQueryData(qk.catalog, catalog); qc.setQueryDefaults(qk.integrations, { staleTime: Infinity }); qc.setQueryDefaults(qk.catalog, { staleTime: Infinity });
  render(<QueryClientProvider client={qc}><TooltipProvider><MemoryRouter><DeleteTitle r={r} title="Quiet Engine" onDeleted={onDeleted} /></MemoryRouter></TooltipProvider></QueryClientProvider>);
  return { sent, onDeleted, plans: () => plans };
}
const json = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status, headers: { "content-type": "application/json" } });
const dialog = async () => { await userEvent.click(screen.getByRole("button", { name: "Delete" })); return within(await screen.findByRole("alertdialog")); };

describe("Deleting a title everywhere", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("shows what goes, and deletes exactly that once it's held down", async () => {
    const { sent, onDeleted } = open(plan);
    const box = await dialog();
    expect(within(await box.findByRole("list", { name: "Will be deleted" })).getAllByRole("listitem")).toHaveLength(2);
    expect(box.getByText("/movies/Quiet Engine (2021)")).toBeInTheDocument();
    expect(box.getByText(/can't be undone/)).toBeInTheDocument();
    expect(box.getByText("Jellyfin drops it once the files are gone.")).toBeInTheDocument();
    const go = box.getByRole("button", { name: "Hold to delete everywhere" });
    await userEvent.click(go); // a click isn't enough
    expect(sent).toEqual([]);
    await hold(go);
    await waitFor(() => expect(sent).toEqual([expect.objectContaining({ type: "movie", tmdb: 5, key: plan.key, exclude: true })]));
    const green = await box.findByRole("button", { name: "Deleted" }); // green, then it closes by itself
    expect(green).toHaveClass("bg-ok"); expect(green).toBeDisabled();
    expect(box.queryByRole("button", { name: "Cancel" })).toBeNull();
    expect(onDeleted).not.toHaveBeenCalled();
    await waitFor(() => expect(onDeleted).toHaveBeenCalledTimes(1), { timeout: 3000 });
  });

  it("says why something stays, and why it can't start", async () => {
    open({ ...plan, items: [{ ...torrent, keep: "It holds other titles too." }], blocked: "Radarr is importing a file for it right now." });
    const box = await dialog();
    expect(await box.findByRole("alert")).toHaveTextContent("importing a file");
    expect(within(box.getByRole("list", { name: "Stays" })).getByText("It holds other titles too.")).toBeInTheDocument();
    expect(box.queryByRole("list", { name: "Will be deleted" })).toBeNull();
    expect(box.getByRole("button", { name: "Hold to delete everywhere" })).toBeDisabled();
  });

  it("stays open with the reason and a fresh list when not everything went", async () => {
    const { onDeleted, plans } = open(plan, () => json({ ok: false, results: [{ ...torrent, ok: false, error: "HTTP 500: nope" }], kept: [] }));
    const box = await dialog();
    await box.findByRole("list", { name: "Will be deleted" });
    await hold(box.getByRole("button", { name: "Hold to delete everywhere" }));
    expect(await box.findByRole("alert")).toHaveTextContent("qBittorrent, Quiet.Engine.2021-NORTH: HTTP 500: nope");
    await waitFor(() => expect(plans()).toBe(2));
    expect(box.queryByRole("button", { name: "Deleted" })).toBeNull();
    expect(onDeleted).not.toHaveBeenCalled();
  });

  it("isn't offered for a title that's only known by name", () => {
    open(plan, undefined, { type: "movie", title: "Quiet Engine" });
    expect(screen.queryByRole("button", { name: "Delete" })).toBeNull();
  });
});
