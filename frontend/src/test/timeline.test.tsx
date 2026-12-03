import { render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { TimelinePage } from "@/pages/TimelinePage";
import { parseRef, timelineHref, type Timeline } from "@/lib/crossapp";

describe("timeline links", () => {
  it("round-trips a media reference through the URL", () => {
    const href = timelineHref({ type: "series", title: "The Bear", tvdb: 403245, year: 2022 })!;
    expect(href).toBe("/timeline?type=series&tvdb=403245&title=The+Bear&year=2022");
    expect(parseRef(new URLSearchParams(href.split("?")[1]))).toEqual({ type: "series", title: "The Bear", tmdb: null, tvdb: 403245, imdb: null, year: 2022 });
    expect(timelineHref({ type: "movie" })).toBeNull();
    expect(parseRef(new URLSearchParams("type=episode&title=x"))).toBeNull();
  });
});

describe("TimelinePage", () => {
  const data: Timeline = {
    ref: { type: "movie", tmdb: 1 }, apps_considered: ["radarr", "seerr", "jellyfin"],
    meta: { title: "Dune", year: 2021, type: "movie", poster: null, links: [{ app: { id: 2, name: "Radarr", type: "radarr" }, href: "/app/2/library?item=4", external: null }] },
    steps: [
      { key: "requested", state: "done", title: "Requested", detail: "by Mona · approved", ts: null, app: { id: 1, name: "Seerr", type: "seerr" }, href: "/app/1/requests", external: null },
      { key: "downloading", state: "active", title: "In queue · downloading", detail: "60%", ts: null, app: { id: 2, name: "Radarr", type: "radarr" }, href: "/app/2/queue?id=7", external: null, progress: 60 },
      { key: "available", state: "unknown", title: "Jellyfin unavailable", detail: "Connection refused", ts: null, app: { id: 3, name: "Jellyfin", type: "jellyfin" }, href: null, external: null },
    ],
    events: [], errors: [{ id: 3, name: "Jellyfin", type: "jellyfin", message: "Connection refused" }],
  };
  it("renders each step with a text state, links and the partial-data warning", () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity, refetchInterval: false } } });
    qc.setQueryData(["timeline", "/timeline?type=movie&tmdb=1"], data);
    render(<QueryClientProvider client={qc}><MemoryRouter initialEntries={["/timeline?type=movie&tmdb=1"]}>
      <Routes><Route path="/timeline" element={<TimelinePage />} /></Routes></MemoryRouter></QueryClientProvider>);
    expect(screen.getByRole("heading", { name: /Dune/ })).toBeInTheDocument();
    const steps = within(screen.getByRole("list", { name: "Timeline steps" })).getAllByRole("listitem");
    expect(steps.map((s) => s.getAttribute("data-state"))).toEqual(["done", "active", "unknown"]);
    expect(within(steps[1]).getByText("In progress")).toBeInTheDocument();
    expect(within(steps[1]).getByRole("progressbar")).toHaveAttribute("aria-valuenow", "60");
    expect(within(steps[1]).getByRole("link", { name: "View in ArrHub" })).toHaveAttribute("href", "/app/2/queue?id=7");
    expect(screen.getByRole("status")).toHaveTextContent("Jellyfin: Connection refused");
  });
});
