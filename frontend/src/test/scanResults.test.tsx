import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { TooltipProvider } from "@/components/ui/tooltip";
import { ArrManualImportTab } from "@/pages/apps/arr/ManualImportTab";
import { ArrQueueTab, type QueueItem } from "@/pages/apps/arr/QueueTab";
import { qk } from "@/lib/queries";
import { integration } from "./fixtures";

const item = (id: number, over: Partial<QueueItem> = {}): QueueItem => ({ id, release: `Show.S01E0${id}.1080p`, media_title: "Show", label: `S01E0${id}`, media_id: 1, quality: "WEBDL-1080p", languages: [],
  size: 100, size_left: 0, progress: 100, time_left: null, eta: null, status: "completed", tracked_status: "warning", tracked_state: "importPending",
  attention: true, messages: [], protocol: "torrent", client: "qBittorrent", download_id: `D${id}`, indexer: "x", output_path: null, added: null, ...over });
const found = (id: string) => ({ items: [{ id: 1, path: `/dl/${id}.mkv`, relative_path: `${id}.mkv`, folder_name: null, size: 5, release_group: null, quality: { quality: { id: 3, name: "WEBDL-1080p" } }, quality_name: "WEBDL-1080p",
  languages: [], download_id: id, indexer_flags: 0, rejections: [], media_id: 1, media_title: "Show", episode_ids: [1], episodes: [{ id: 1, season: 1, episode: 1, title: "One" }] }] });

function open(ui: "import" | "queue", items: QueueItem[], url = "/") {
  const scans: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (u: string) => {
    const x = new URL(u, "http://x"); const json = (b: unknown) => new Response(JSON.stringify(b), { status: 200, headers: { "content-type": "application/json" } });
    if (x.pathname.endsWith("/manual-import")) { const k = x.searchParams.get("download_id") ?? x.searchParams.get("folder")!; scans.push(k); return json(found(k)); }
    if (x.pathname.endsWith("/options")) return json({ qualities: [], languages: [] });
    if (x.pathname.endsWith("/filesystem")) return json({ path: x.searchParams.get("path"), parent: null, directories: [{ name: "tv", path: "/tv" }], shortcuts: [] });
    return json([]);
  }));
  const app = integration("sonarr", "Sonarr");
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity, refetchInterval: false } } });
  qc.setQueryData(["app", app.id, "queue"], { total: items.length, items });
  qc.setQueryData(qk.integrations, [app]); qc.setQueryData(qk.status, {});
  render(<QueryClientProvider client={qc}><TooltipProvider><MemoryRouter initialEntries={[url]}>{ui === "import" ? <ArrManualImportTab app={app} /> : <ArrQueueTab app={app} />}</MemoryRouter></TooltipProvider></QueryClientProvider>);
  return scans;
}
const line = (label: string) => screen.getByText(`Show.${label}.1080p`).closest("li")!;

describe("Scan results open under their line", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("in the list of downloads, one at a time", async () => {
    const user = userEvent.setup(); const scans = open("import", [item(1), item(2)]);
    await user.click(within(line("S01E02")).getByRole("button", { name: "Scan" }));
    expect(await within(line("S01E02")).findByText("D2.mkv")).toBeInTheDocument();
    await user.click(within(line("S01E01")).getByRole("button", { name: "Scan" }));
    expect(await within(line("S01E01")).findByText("D1.mkv")).toBeInTheDocument();
    expect(screen.queryByText("D2.mkv")).not.toBeInTheDocument();
    await user.click(within(line("S01E01")).getByRole("button", { name: "Hide" }));
    expect(screen.queryByText("D1.mkv")).not.toBeInTheDocument();
    expect(scans).toEqual(["D2", "D1"]);
  });

  it("saying that nothing stops the import when nothing does", async () => {
    const user = userEvent.setup(); open("import", [item(1)]);
    await user.click(within(line("S01E01")).getByRole("button", { name: "Scan" }));
    expect(await screen.findByText(/Sonarr can read this file and knows what it is/)).toBeInTheDocument();
  });

  it("once for a season pack, under the line that was clicked", async () => {
    const user = userEvent.setup(); open("import", [item(1, { download_id: "P" }), item(2, { download_id: "P" })]);
    await user.click(within(line("S01E02")).getByRole("button", { name: "Scan" }));
    expect(await within(line("S01E02")).findByText("P.mkv")).toBeInTheDocument();
    expect(screen.getAllByText("P.mkv")).toHaveLength(1);
  });

  it("from a link, also when the download has left the queue", async () => {
    open("import", [item(1)], "/?downloadId=GONE");
    expect(await screen.findByText("GONE.mkv")).toBeInTheDocument();
    expect(within(line("S01E01")).queryByText("GONE.mkv")).not.toBeInTheDocument();
  });

  it("under the folder that was scanned", async () => {
    const user = userEvent.setup(); const scans = open("import", []);
    await user.click(screen.getByRole("tab", { name: /Browse a folder/ }));
    await user.click(await screen.findByRole("button", { name: "tv" }));
    await user.click(screen.getByRole("button", { name: "Scan this folder" }));
    expect(await screen.findByText("/tv.mkv")).toBeInTheDocument();
    expect(scans).toEqual(["/tv"]);
    await user.click(screen.getByRole("button", { name: "Hide results" }));
    expect(screen.queryByText("/tv.mkv")).not.toBeInTheDocument();
  });

  it("in the queue, without leaving it", async () => {
    const user = userEvent.setup(); open("queue", [item(1), item(2)]);
    await user.click(screen.getAllByRole("button", { name: "Actions for Show" })[1]);
    await user.click(await screen.findByRole("menuitem", { name: /Import manually/ }));
    expect(await screen.findByText("D2.mkv")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Hide files" }));
    await waitFor(() => expect(screen.queryByText("D2.mkv")).not.toBeInTheDocument());
    expect(screen.getByRole("button", { name: "Import manually" })).toBeInTheDocument();
  });
});
