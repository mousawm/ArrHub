import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactElement } from "react";
import { TooltipProvider } from "@/components/ui/tooltip";
import { AppErrors, Reasons } from "@/components/Reasons";
import { appErrorLines, whyText, type Reason } from "@/lib/reasons";
import { qk } from "@/lib/queries";
import { BODIES } from "@/components/widgets/bodies";
import { ArrQueueTab, type QueueItem } from "@/pages/apps/arr/QueueTab";
import { ArrManualImportTab } from "@/pages/apps/arr/ManualImportTab";
import { HistoryTab } from "@/pages/apps/downloads/HistoryTab";
import { TasksTab } from "@/pages/apps/media/TasksTab";
import { PveTasksTab } from "@/pages/apps/proxmox/TasksTab";
import { integration } from "./fixtures";

const known: Reason = { why: "Sonarr found no video.", fix: "Scan it.", said: "No files found are eligible for import" };
const unknown: Reason = { why: null, fix: null, said: "Something new" };

function show(ui: ReactElement, app: ReturnType<typeof integration>, data: Record<string, unknown>) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity, refetchInterval: false } } });
  for (const [k, v] of Object.entries(data)) qc.setQueryData(["app", app.id, k], v);
  qc.setQueryData(qk.integrations, [app]); qc.setQueryData(qk.status, {});
  return render(<QueryClientProvider client={qc}><TooltipProvider><MemoryRouter>{ui}</MemoryRouter></TooltipProvider></QueryClientProvider>);
}

describe("Reasons", () => {
  it("says why, what to do and what the app said", () => {
    const { container } = render(<Reasons reasons={[known, unknown]} app="Sonarr" />);
    expect(container).toHaveTextContent("Why: Sonarr found no video.What to do: Scan it.Sonarr said: “No files found are eligible for import”Why: Something new");
  });
  it("keeps to the reason where there's little room, and shows nothing without one", () => {
    expect(render(<Reasons reasons={[known]} brief />).container).toHaveTextContent(/^Why: Sonarr found no video\.$/);
    expect(render(<Reasons reasons={[{ why: null, fix: null, said: null }]} />).container).toBeEmptyDOMElement();
    expect(whyText([known, unknown])).toBe("Sonarr found no video. Something new");
  });
  it("names each app that couldn't be asked once, with its reason", () => {
    const err = { id: 1, name: "Bazarr", type: "bazarr", message: "HTTP 401", reasons: [{ why: "The API key was refused.", fix: null, said: "HTTP 401" }] };
    expect(appErrorLines([err, err, { ...err, name: "Seerr", reasons: undefined }])).toEqual([{ name: "Bazarr", text: "The API key was refused." }, { name: "Seerr", text: "HTTP 401" }]);
    render(<AppErrors errors={[err]} what="some titles may be missing." />);
    expect(screen.getByRole("status")).toHaveTextContent("Couldn't check Bazarr; some titles may be missing.Bazarr: The API key was refused.");
  });
});

const item: QueueItem = { id: 1, release: "Show.S01E01.1080p", media_title: "Show", label: "S01E01", media_id: 1, quality: null, languages: [], size: 1, size_left: 0, progress: 100, time_left: null, eta: null,
  status: "completed", tracked_status: "warning", tracked_state: "importPending", attention: true, messages: [known.said!], reasons: [known], protocol: "torrent", client: "qBit", download_id: "D", indexer: null, output_path: null, added: null };

describe("The reason is on the line, without opening anything", () => {
  it("in the queue: the reason first, the rest once opened", async () => {
    const app = integration("sonarr", "Sonarr");
    show(<ArrQueueTab app={app} />, app, { queue: { total: 1, items: [item] } });
    expect(screen.getByText("Sonarr found no video.")).toBeInTheDocument();
    expect(screen.queryByText("Scan it.")).not.toBeInTheDocument();
    await userEvent.click(screen.getByText("Sonarr found no video."));
    expect(screen.getAllByText("Sonarr found no video.")).toHaveLength(1);
    expect(screen.getByText("Scan it.")).toBeInTheDocument();
  });
  it("in manual import", () => {
    const app = integration("sonarr", "Sonarr");
    show(<ArrManualImportTab app={app} />, app, { queue: { total: 1, items: [item] } });
    expect(within(screen.getByText(item.release).closest("li")!).getByText("Sonarr found no video.")).toBeInTheDocument();
  });
  it("for SABnzbd, Jellyfin and Proxmox", () => {
    const sab = integration("qbittorrent", "SAB");
    show(<HistoryTab app={sab} />, sab, { history: { items: [{ id: "a", name: "X", status: "Failed", fail_message: "Repair failed", category: "", size: 1, completed: null, download_time: null, storage: null, action: "", reasons: [{ why: "Parts are damaged.", fix: "Retry.", said: "Repair failed" }] }] } });
    expect(screen.getByText("Parts are damaged.")).toBeInTheDocument();
    const jf = integration("plex", "Jellyfin");
    show(<TasksTab app={jf} />, jf, { tasks: [{ id: "1", name: "Scan", category: null, description: null, state: "idle", progress: null, runnable: true, last: { status: "failed", started: null, ended: null, error: "denied", reasons: [{ why: "It isn't allowed to read the folder.", fix: null, said: "denied" }] } }] });
    expect(screen.getByText("It isn't allowed to read the folder.")).toBeInTheDocument();
    const pve = integration("proxmox", "PVE");
    show(<PveTasksTab app={pve} />, pve, { tasks: [{ upid: "1", node: "pve", type: "vzdump", label: "Backup", id: null, guest: null, user: "root", start: null, end: null, state: "error", status: "job errors", reasons: [{ why: "A guest failed.", fix: null, said: "job errors" }] }] });
    expect(screen.getByText("A guest failed.")).toBeInTheDocument();
  });
  it("on the home page widgets", () => {
    const body = (type: string, summary: Record<string, unknown>) => { const B = BODIES[type]; const app = integration(type, type); show(<B app={app} data={{ summary, history: [] } as never} size="m" />, app, {}); };
    body("sonarr", { queue: { total: 1, attention: 1, attention_items: [{ title: "Show.S01", reasons: [known] }] }, health: [{ type: "error", message: "First" }, { type: "error", message: "Second" }] });
    expect(screen.getByText("Sonarr found no video.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "2 health warnings" })).toHaveAttribute("title", "First\nSecond"); // said in full under Needs attention and on the Status page
    body("prowlarr", { failing: [{ name: "1337x", disabled_till: "2099-01-01T00:00:00Z", reasons: [{ why: "The site blocks it.", fix: null, said: null }] }] });
    expect(screen.getByText("The site blocks it.")).toBeInTheDocument();
    body("bazarr", { throttled: [{ name: "os", status: "TooManyRequests", retry: "1h", reasons: [{ why: "Too many requests.", fix: null, said: null }] }] });
    expect(screen.getByText("Too many requests.")).toBeInTheDocument();
    body("qbittorrent", { errored: 1, problems: [{ name: "Movie", reasons: [{ why: "The disk is full.", fix: null, said: null }] }] });
    expect(screen.getByText("The disk is full.")).toBeInTheDocument();
  });
});
