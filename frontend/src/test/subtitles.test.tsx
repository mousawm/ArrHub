import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { TooltipProvider } from "@/components/ui/tooltip";
import { WantedTab } from "@/pages/apps/bazarr/BazarrTabs";
import { TranslationJobsTab } from "@/pages/apps/lingarr/LingarrTabs";
import { TranslateDialog } from "@/components/TranslateDialog";
import type { JobPage, WantedPage } from "@/lib/subtitles";
import { integration } from "./fixtures";

function wrap(ui: React.ReactNode, data: Record<string, unknown> = {}, id = 7) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity, refetchInterval: false } } });
  for (const [op, v] of Object.entries(data)) qc.setQueryData(["app", id, op], v);
  return render(<QueryClientProvider client={qc}><TooltipProvider><MemoryRouter>{ui}</MemoryRouter></TooltipProvider></QueryClientProvider>);
}

const wanted = (n: number): WantedPage => ({
  total: n, start: 0, length: 50, jobs: [{ id: 1, name: "Searching subtitles", status: "running", message: null, progress: 40 }],
  items: n ? [{ kind: "episode", id: 70, series_id: 7, title: "Severance", episode: "2x03", episode_title: "Who Is Alive?", tags: [], scene: null,
    missing: [{ code: "ar", name: "Arabic", forced: false, hi: false }, { code: "en", name: "English", forced: false, hi: true }] }] : [],
});
const W = { "wanted?kind=episodes&start=0&length=50": wanted(1), "wanted?kind=movies&start=0&length=50": wanted(0) };

describe("Bazarr Wanted", () => {
  it("one search button per missing language, with HI shown as text, plus job progress", () => {
    wrap(<WantedTab app={integration("bazarr", "Bazarr", { id: 7 })} />, W);
    const list = screen.getByRole("list", { name: "Wanted episodes" });
    expect(within(list).getByRole("button", { name: "Search Arabic subtitles for Severance 2x03" })).toBeInTheDocument();
    expect(within(list).getByRole("button", { name: "Search English (HI) subtitles for Severance 2x03" })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /Episodes\s*1/ })).toBeChecked();
    expect(screen.getByRole("status")).toHaveTextContent("Searching subtitles");
    expect(screen.getByRole("button", { name: "Search all episodes" })).toBeEnabled();
  });
  it("read-only: languages shown, no search controls", () => {
    wrap(<WantedTab app={integration("bazarr", "Bazarr", { id: 7, options: { read_only: true } })} />, W);
    expect(screen.queryByRole("button", { name: /Search/ })).not.toBeInTheDocument();
    expect(screen.getByText("English (HI)")).toBeInTheDocument();
  });
});

const jobs: JobPage = {
  total: 3, page: 1, page_size: 50, items: [
    { id: 11, title: "Dune", source: "en", target: "ar", media_type: "Movie", media_id: 4, status: "in_progress", created: null, updated: null, completed: null, error: null, progress: 42 },
    { id: 10, title: "Dune", source: "en", target: "fr", media_type: "Movie", media_id: 4, status: "failed", created: null, updated: null, completed: null, error: "Rate limited", reasons: [{ why: null, fix: null, said: "Rate limited" }], progress: null },
    { id: 9, title: "Severance - S02E03 - Who Is Alive?", source: "en", target: "ar", media_type: "Episode", media_id: 70, status: "completed", created: null, updated: null, completed: "2024-01-01T00:00:00Z", error: null, progress: null },
  ],
};

describe("Lingarr translations", () => {
  it("status is shown as text and actions depend on status", () => {
    wrap(<TranslationJobsTab app={integration("lingarr", "Lingarr", { id: 7 })} />, { "jobs?page=1&page_size=50": jobs });
    const rows = within(screen.getByRole("list", { name: "Translations" })).getAllByRole("listitem");
    expect(within(rows[0]).getByText("Translating")).toBeInTheDocument();
    expect(within(rows[0]).getByText("42%")).toBeInTheDocument();
    expect(within(rows[0]).getByRole("button", { name: "Cancel Dune" })).toBeInTheDocument();
    expect(within(rows[0]).queryByRole("button", { name: "Remove Dune" })).not.toBeInTheDocument();
    expect(within(rows[1]).getByText("Rate limited")).toBeInTheDocument();
    expect(within(rows[1]).getByRole("button", { name: "Resume Dune" })).toBeInTheDocument();
    expect(within(rows[2]).getByText("Completed")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /Failed\s*1/ })).toBeInTheDocument();
  });
  it("read-only hides job actions", () => {
    wrap(<TranslationJobsTab app={integration("lingarr", "Lingarr", { id: 7, options: { read_only: true } })} />, { "jobs?page=1&page_size=50": jobs });
    expect(screen.queryByRole("button", { name: /Cancel|Resume|Retry|Remove/ })).not.toBeInTheDocument();
  });
});

describe("TranslateDialog", () => {
  it("offers Lingarr's target languages and marks ones already translated", () => {
    wrap(<TranslateDialog target={{ integrationId: 7, mediaType: "Movie", mediaId: 4, title: "Dune" }} done={["fr"]} onClose={() => {}} />,
      { languages: { source: [{ code: "en", name: "English" }], target: [{ code: "fr", name: "French" }, { code: "ar", name: "Arabic" }] } });
    const dlg = screen.getByRole("alertdialog");
    expect(within(dlg).getByRole("radio", { name: /French.*already translated/ })).not.toBeChecked();
    expect(within(dlg).getByRole("radio", { name: "Arabic" })).toBeChecked();
    expect(within(dlg).getByRole("button", { name: "Start translation" })).toBeEnabled();
  });
  it("explains when Lingarr has no target languages", () => {
    wrap(<TranslateDialog target={{ integrationId: 7, mediaType: "Show", mediaId: 2, title: "Severance" }} onClose={() => {}} />,
      { languages: { source: [], target: [] } });
    expect(screen.getByText(/No target languages are set in Lingarr/)).toBeInTheDocument();
  });
});
