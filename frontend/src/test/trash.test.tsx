import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { TooltipProvider } from "@/components/ui/tooltip";
import { ChangesView, SyncHistoryTab, TrashOverviewTab } from "@/pages/apps/recyclarr/RecyclarrTabs";
import { describeCron, scopeLabel, type JobList, type JobResults, type RecyclarrStatus } from "@/lib/trash";
import { integration } from "./fixtures";

function wrap(ui: React.ReactNode, data: Record<string, unknown> = {}, id = 9) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity, refetchInterval: false } } });
  for (const [op, v] of Object.entries(data)) qc.setQueryData(["app", id, op], v);
  return render(<QueryClientProvider client={qc}><TooltipProvider><MemoryRouter>{ui}</MemoryRouter></TooltipProvider></QueryClientProvider>);
}

const results: JobResults = {
  id: "j", available: true, status: "succeeded", total: 3, instances: [{
    name: "radarr-4k", service: "radarr", status: "succeeded", failure: null, failure_text: null, fault: null, outcomes: [],
    counts: { create: 1, update: 1, delete: 1 }, total: 3,
    sections: [
      { key: "customFormats", label: "Custom formats", status: "succeeded", blocked_by: null, outcomes: [], unchanged: 4, changes: [
        { action: "create", name: "DV HDR10+", details: [] }, { action: "delete", name: "Old CF", details: [] }] },
      { key: "qualityProfiles", label: "Quality profiles", status: "succeeded", blocked_by: null, unchanged: 0,
        outcomes: [{ severity: "warning", message: "Score below minimum", blocking: false, subject: "UHD" }],
        changes: [{ action: "update", name: "UHD", details: [{ field: "Score: DV HDR10+", from: null, to: 1600 }] }] },
      { key: "mediaManagement", label: "Media management", status: "blocked", blocked_by: "quality profiles", outcomes: [], unchanged: 0, changes: [] },
    ],
  }],
};

describe("TRaSH results", () => {
  it("shows each change with a text label, before → after, outcomes and blocked steps", () => {
    wrap(<ChangesView results={results} preview />);
    const sec = screen.getByRole("region", { name: "radarr-4k changes" });
    expect(within(sec).getByText("Would apply: 1 new · 1 changed · 1 removed")).toBeInTheDocument();
    expect(within(sec).getByText("New")).toBeInTheDocument();
    expect(within(sec).getByText("Removed")).toBeInTheDocument();
    expect(within(sec).getByText("Score: DV HDR10+")).toBeInTheDocument();
    expect(within(sec).getByText("1600")).toBeInTheDocument();
    expect(within(sec).getByText(/Score below minimum/)).toBeInTheDocument();
    expect(within(sec).getByText("Skipped: quality profiles had errors")).toBeInTheDocument();
    expect(within(sec).getByText("4 unchanged")).toBeInTheDocument();
  });
  it("explains a failed instance in plain words", () => {
    wrap(<ChangesView preview={false} results={{ ...results, instances: [{ ...results.instances[0], status: "failed", failure: "serviceUnauthenticated",
      failure_text: "Sonarr/Radarr rejected the API key in Recyclarr's config", sections: [], total: 0, counts: { create: 0, update: 0, delete: 0 } }] }} />);
    expect(screen.getByText("Sonarr/Radarr rejected the API key in Recyclarr's config")).toBeInTheDocument();
    expect(screen.getByText("Failed")).toBeInTheDocument();
  });
});

const status: RecyclarrStatus = {
  schedule: { enabled: true, cron: "0 4 * * *", time_zone: "Asia/Amman", previous: null, next: "2099-01-01T04:00:00Z" },
  diagnostics: [{ id: "d", code: "x", severity: "warning", message: "replace_existing_custom_formats is deprecated" }],
  last_sync: null, active: null, notices: [],
};

describe("TRaSH overview", () => {
  it("offers Preview and Sync now, shows the schedule in words and config problems", () => {
    wrap(<TrashOverviewTab app={integration("recyclarr", "Recyclarr", { id: 9 })} />, { status, instances: [{ name: "radarr-4k", service: "radarr" }] });
    expect(screen.getByRole("button", { name: /Preview changes/ })).toBeEnabled();
    expect(screen.getByRole("button", { name: /Sync now/ })).toBeEnabled();
    expect(screen.getByText("Daily at 04:00")).toBeInTheDocument();
    expect(screen.getByText("replace_existing_custom_formats is deprecated")).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Instance" })).toHaveTextContent("radarr-4k (Radarr)");
  });
  it("read-only: preview allowed, no Sync now", () => {
    wrap(<TrashOverviewTab app={integration("recyclarr", "Recyclarr", { id: 9, options: { read_only: true } })} />, { status, instances: [] });
    expect(screen.getByRole("button", { name: /Preview changes/ })).toBeEnabled();
    expect(screen.queryByRole("button", { name: /Sync now/ })).not.toBeInTheDocument();
  });
});

describe("TRaSH history", () => {
  it("lists runs with kind, trigger and status as text; filters problems", async () => {
    const base = { service: null, progress: [], created: "2026-12-01T00:00:00Z", started: "2026-12-01T00:00:00Z", finished: "2026-12-01T00:00:42Z",
      scheduled_for: null, skipped_because: null, active: false, instances: ["radarr-4k"] };
    const jobs: JobList = { active: null, items: [
      { ...base, id: "a", status: "partial", trigger: "scheduled", preview: false },
      { ...base, id: "b", status: "succeeded", trigger: "manual", preview: true },
    ] };
    wrap(<SyncHistoryTab app={integration("recyclarr", "Recyclarr", { id: 9 })} />, { "sync-jobs?limit=50": jobs });
    const rows = within(screen.getByRole("list", { name: "Sync runs" })).getAllByRole("listitem");
    expect(within(rows[0]).getByText("Sync")).toBeInTheDocument();
    expect(within(rows[0]).getByText("Partly applied")).toBeInTheDocument();
    expect(within(rows[0]).getByText(/Scheduled/)).toBeInTheDocument();
    expect(within(rows[0]).getByText(/took 42s/)).toBeInTheDocument();
    expect(within(rows[1]).getByText("Preview")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("radio", { name: /Problems/ }));
    expect(within(screen.getByRole("list", { name: "Sync runs" })).getAllByRole("listitem")).toHaveLength(1);
  });
});

describe("helpers", () => {
  it("describes common cron shapes", () => {
    expect(describeCron("0 0 * * *")).toBe("Daily at 00:00");
    expect(describeCron("30 4 * * 1")).toBe("Every Monday at 04:30");
    expect(describeCron("0 */6 * * *")).toBe("Every 6 hours");
    expect(describeCron("0 0 1 * *")).toBe("0 0 1 * *");
    expect(scopeLabel({})).toBe("all instances");
    expect(scopeLabel({ service: "sonarr" })).toBe("all Sonarr instances");
    expect(scopeLabel({ instances: ["radarr-4k"] })).toBe("radarr-4k");
  });
});
