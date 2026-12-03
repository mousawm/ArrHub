import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { TooltipProvider } from "@/components/ui/tooltip";
import { AppTabPage } from "@/pages/AppTab";
import { qk } from "@/lib/queries";
import { catalog, integration } from "./fixtures";

function Where() { return <span data-testid="where">{useLocation().pathname}</span>; }

/** Regression: a deep link rendered before the catalog loaded fell into the catch-all and blanked the tab. */
describe("App tab routing", () => {
  it("keeps deep links while the catalog is still loading, and unknown sub-paths redirect absolutely", async () => {
    const app = integration("plex", "Plex", { id: 42 });
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity, refetchInterval: false } } });
    qc.setQueryData(qk.integrations, [app]);
    qc.setQueryData(qk.status, {});
    const ui = (path: string) => (
      <QueryClientProvider client={qc}><TooltipProvider><MemoryRouter initialEntries={[path]}>
        <Routes><Route path="/app/:id/*" element={<><AppTabPage /><Where /></>} /></Routes>
      </MemoryRouter></TooltipProvider></QueryClientProvider>
    );
    // Catalog not loaded yet: must not redirect away from /now-playing.
    const r = render(ui("/app/42/now-playing"));
    expect(screen.getByTestId("where").textContent).toBe("/app/42/now-playing");
    qc.setQueryData(qk.catalog, catalog);
    r.rerender(ui("/app/42/now-playing"));
    expect(await screen.findByRole("link", { name: "Now Playing" })).toBeInTheDocument();
    expect(screen.getByTestId("where").textContent).toBe("/app/42/now-playing");
    r.unmount();
    render(ui("/app/42/does-not-exist"));
    expect(await screen.findByTestId("where")).toHaveTextContent("/app/42/status");
  });
});
