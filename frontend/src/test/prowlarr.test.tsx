import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { TooltipProvider } from "@/components/ui/tooltip";
import { IndexersTab } from "@/pages/apps/prowlarr/IndexersTab";
import { indexerCounts, successRate, type Indexer } from "@/lib/prowlarr";
import { UpdateBanner } from "@/pages/apps/arr/StatusTab";
import { integration } from "./fixtures";

const ix = (over: Partial<Indexer>): Indexer => ({ id: 1, name: "NZBgeek", enabled: true, protocol: "usenet", privacy: "private", priority: 25, definition: "nzbgeek",
  tags: [], added: null, state: "ok", disabled_till: null, most_recent_failure: null, initial_failure: null,
  today: { queries: 10, grabs: 1, failed: 0, avg_response_ms: 300 }, ...over });

describe("prowlarr helpers", () => {
  it("counts states and success rate", () => {
    expect(indexerCounts([ix({}), ix({ id: 2, state: "failing" }), ix({ id: 3, enabled: false, state: "disabled" })])).toEqual({ all: 3, enabled: 2, failing: 1, disabled: 1 });
    expect(successRate(200, 10)).toBe(95);
    expect(successRate(0, 0)).toBeNull();
  });
});

function renderTab(readOnly: boolean) {
  const app = integration("prowlarr", "Prowlarr", { options: { read_only: readOnly } });
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity, refetchInterval: false } } });
  qc.setQueryData(["app", app.id, "indexers"], { items: [ix({}), ix({ id: 2, name: "1337x", protocol: "torrent", privacy: "public", state: "failing", disabled_till: "2099-01-01T00:00:00Z" })] });
  render(<QueryClientProvider client={qc}><TooltipProvider><MemoryRouter><IndexersTab app={app} /></MemoryRouter></TooltipProvider></QueryClientProvider>);
}

describe("Indexers tab", () => {
  it("shows state, failure explanation, and enable switches", () => {
    renderTab(false);
    expect(screen.getByText("Failing", { selector: "span" })).toBeInTheDocument();
    expect(screen.getByText(/Prowlarr paused it after failures/)).toBeInTheDocument();
    expect(screen.getByRole("switch", { name: "Disable NZBgeek" })).toBeInTheDocument();
  });
  it("read-only hides enable switches but keeps diagnostic tests", () => {
    renderTab(true);
    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Test NZBgeek" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Test all/ })).toBeInTheDocument();
  });
});

describe("Update banner", () => {
  const show = (update: Parameters<typeof UpdateBanner>[0]["update"], readOnly = false) => {
    const app = integration("prowlarr", "Prowlarr", { options: { read_only: readOnly } });
    render(<QueryClientProvider client={new QueryClient()}><UpdateBanner app={app} update={update} current="2.7.0.5723" /></QueryClientProvider>);
  };
  it("offers Install when the app can update itself", () => {
    show({ available: "3.1.0.5799", installed: "2.7.0.5723", can_install: true, blocked_reason: null });
    expect(screen.getByRole("button", { name: "Install" })).toBeInTheDocument();
  });
  it("hides Install in read-only mode", () => {
    show({ available: "3.1.0.5799", installed: "2.7.0.5723", can_install: true, blocked_reason: null }, true);
    expect(screen.queryByRole("button", { name: "Install" })).not.toBeInTheDocument();
  });
  it("explains why a Docker install can't update from here", () => {
    show({ available: "3.1.0.5799", installed: "2.7.0.5723", can_install: false, blocked_reason: "This app runs in Docker: update it by pulling the new image and recreating the container." });
    expect(screen.queryByRole("button", { name: "Install" })).not.toBeInTheDocument();
    expect(screen.getByText(/runs in Docker/)).toBeInTheDocument();
  });
});
