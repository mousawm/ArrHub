import { act, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { UpdatesSettings } from "@/pages/settings/Updates";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { UpdateStatus } from "@/lib/updates";

const base: UpdateStatus = {
  current: "1.1.0", dev: false, latest: "1.2.0", update_available: true, release: null, checked_at: null, error: null, repo: "o/r",
  auto_check: true, allow_apply: true, watchtower: { configured: true, host: "watchtower:8080" }, pending: null, last: null,
};
const pending = { from: "1.1.0", to: "1.2.0", started_at: "2026-12-01T10:00:00+00:00", by: "admin" };

describe("an update that never arrives", () => {
  afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

  it("stops waiting when ArrHub gives up, and closing the window makes room for another try", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let status: UpdateStatus = { ...base, pending };
    vi.stubGlobal("fetch", vi.fn(async (u: RequestInfo | URL) => new Response(JSON.stringify(String(u).includes("/api/health") ? { status: "ok", version: "1.1.0" } : status),
      { status: 200, headers: { "content-type": "application/json" } })));
    render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><TooltipProvider><MemoryRouter><UpdatesSettings /></MemoryRouter></TooltipProvider></QueryClientProvider>);
    expect(await screen.findByText("Updating ArrHub to 1.2.0…")).toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(25_000));
    expect(screen.getByText("Updating ArrHub to 1.2.0…")).toBeInTheDocument(); // still on its way

    status = { ...base, last: { from: "1.1.0", to: "1.2.0", ok: false, at: "2026-12-01T10:10:00+00:00", error: "The new version didn't arrive within 10 minutes. Check Watchtower's log." } };
    await act(() => vi.advanceTimersByTimeAsync(11_000));
    expect(screen.getByText("ArrHub hasn't come back on the new version")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    await act(() => vi.advanceTimersByTimeAsync(1_000));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("button", { name: /Update now to 1\.2\.0/ })).toBeEnabled();
    expect(screen.getByText(/didn't arrive within 10 minutes/)).toBeInTheDocument();
  });
});
