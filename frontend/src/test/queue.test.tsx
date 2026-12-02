import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { TooltipProvider } from "@/components/ui/tooltip";
import { ArrQueueTab, statusOf, type QueueItem } from "@/pages/apps/arr/QueueTab";
import { qk } from "@/lib/queries";
import { integration } from "./fixtures";

const base: QueueItem = { id: 1, release: "Show.S01E01.1080p", media_title: "Show", label: "S01E01", media_id: 1, quality: "WEBDL-1080p", languages: [],
  size: 100, size_left: 50, progress: 50, time_left: "00:10:00", eta: null, status: "downloading", tracked_status: "ok", tracked_state: "downloading",
  attention: false, messages: [], protocol: "torrent", client: "qBittorrent", download_id: "abc", indexer: "x", output_path: null, added: null };

describe("statusOf", () => {
  it("maps tracked states to user-facing status", () => {
    expect(statusOf(base)).toMatchObject({ label: "Downloading", group: "downloading" });
    expect(statusOf({ ...base, tracked_state: "importBlocked", tracked_status: "warning" })).toMatchObject({ label: "Import blocked", tone: "err", group: "attention" });
    expect(statusOf({ ...base, status: "completed", tracked_state: "importPending" })).toMatchObject({ label: "Importing", group: "importing" });
    expect(statusOf({ ...base, status: "delay", tracked_state: "" })).toMatchObject({ label: "Delayed", group: "waiting" });
  });
});

function renderQueue(readOnly: boolean, items: QueueItem[]) {
  const app = integration("sonarr", "Sonarr", { options: { read_only: readOnly } });
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity, refetchInterval: false } } });
  qc.setQueryData(["app", app.id, "queue"], { total: items.length, items });
  qc.setQueryData(qk.integrations, [app]);
  qc.setQueryData(qk.status, {});
  render(<QueryClientProvider client={qc}><TooltipProvider><MemoryRouter><ArrQueueTab app={app} /></MemoryRouter></TooltipProvider></QueryClientProvider>);
}

describe("Queue tab", () => {
  it("counts items per filter and shows write controls", () => {
    renderQueue(false, [base, { ...base, id: 2, media_title: "Other", tracked_state: "importBlocked", tracked_status: "warning", attention: true }]);
    expect(within(screen.getByRole("tab", { name: /Needs attention/ })).getByText("1")).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Select all" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Actions for Show" })).toBeInTheDocument();
  });

  it("hides every write control in read-only mode", () => {
    renderQueue(true, [base]);
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Actions for/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Check downloads/ })).not.toBeInTheDocument();
  });

  it("requires typing the title before removing", async () => {
    const user = userEvent.setup();
    renderQueue(false, [base]);
    await user.click(screen.getByRole("button", { name: "Actions for Show" }));
    await user.click(await screen.findByRole("menuitem", { name: /Remove/ }));
    const confirm = await screen.findByRole("button", { name: "Remove" });
    expect(confirm).toBeDisabled();
    await user.type(screen.getByLabelText("Type Show to confirm"), "Show");
    expect(confirm).toBeEnabled();
  });
});

describe("Queue → Manual Import", () => {
  it("offers Import manually for blocked items", async () => {
    const user = userEvent.setup();
    renderQueue(false, [{ ...base, status: "completed", tracked_state: "importBlocked", tracked_status: "warning", attention: true }]);
    await user.click(screen.getByRole("button", { name: "Actions for Show" }));
    expect(await screen.findByRole("menuitem", { name: /Import manually/ })).toBeInTheDocument();
  });
});
