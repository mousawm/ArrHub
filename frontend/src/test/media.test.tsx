import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { TooltipProvider } from "@/components/ui/tooltip";
import { StreamCard } from "@/components/StreamCard";
import { RequestsTab } from "@/pages/apps/seerr/RequestsTab";
import { buildNav } from "@/lib/nav";
import { clock, mbps, seasonsLabel, summarizeStreams, type Stream } from "@/lib/media";
import { catalog, integration } from "./fixtures";

const stream = (over: Partial<Stream> = {}): Stream => ({ id: "s1", user: "Sara", device: "iPad", client: "Jellyfin iOS", title: "The Bear", subtitle: "S04E02 · Bolognese",
  kind: "episode", image: null, progress: 25, position_ms: 600_000, duration_ms: 2_400_000, state: "playing", paused: false, method: "transcode", transcode: true,
  video: { source: "hevc", target: "h264", decision: "transcode" }, audio: { source: "eac3", target: "aac", decision: "transcode" },
  reasons: ["Video codec not supported"], hw: true, hw_type: "vaapi", quality: "1080p", bitrate_kbps: 8000, local: false, address: "8.8.8.8", ...over });

describe("media helpers", () => {
  it("formats and summarizes", () => {
    expect(clock(3_725_000)).toBe("1:02:05");
    expect(clock(65_000)).toBe("1:05");
    expect(mbps(8000)).toBe("8.0 Mb/s");
    expect(seasonsLabel([1, 2, 3])).toBe("Seasons 1–3");
    expect(seasonsLabel([1, 3])).toBe("Seasons 1, 3");
    expect(summarizeStreams([stream(), stream({ id: "2", transcode: false, local: true, bitrate_kbps: 2000 })])).toEqual({ total: 2, transcode: 1, remote: 1, kbps: 10000 });
  });
  it("adds the Now Playing tool only when a media server is enabled", () => {
    const tools = (apps: ReturnType<typeof integration>[]) => buildNav(catalog, apps).at(-1)!.tools!.map((t) => t.id);
    expect(tools([integration("sonarr", "S")])).not.toContain("now-playing");
    expect(tools([integration("plex", "P")])).toContain("now-playing");
    expect(tools([integration("plex", "P", { enabled: false })])).not.toContain("now-playing");
  });
});

function wrap(ui: React.ReactNode, qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity, refetchInterval: false } } })) {
  return { qc, ...render(<QueryClientProvider client={qc}><TooltipProvider><MemoryRouter>{ui}</MemoryRouter></TooltipProvider></QueryClientProvider>) };
}

describe("StreamCard", () => {
  it("shows method, hardware, remote and stop controls only when allowed", () => {
    const { rerender, qc } = wrap(<StreamCard s={stream()} integrationId={1} accent="#a855f7" canStop={false} serverType="jellyfin" onAction={() => {}} />);
    expect(screen.getByText(/^Transcode/)).toHaveTextContent("TranscodeHW");
    expect(screen.getByText("Remote")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Stop Sara/ })).not.toBeInTheDocument();
    rerender(<QueryClientProvider client={qc}><TooltipProvider><MemoryRouter><StreamCard s={stream()} integrationId={1} accent="#a855f7" canStop serverType="jellyfin" onAction={() => {}} /></MemoryRouter></TooltipProvider></QueryClientProvider>);
    expect(screen.getByRole("button", { name: /Stop Sara/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Send message to Sara/ })).toBeInTheDocument();
  });
});

describe("Seerr requests", () => {
  const page = { items: [{ id: 7, type: "movie", is4k: false, status: "pending", media_status: "pending", requested_by: "Lina", modified_by: null, created_at: new Date().toISOString(),
    updated_at: null, seasons: [], tmdb_id: 1, tvdb_id: null, title: "Conclave", year: 2024, poster: null }], page: 1, pages: 1, total: 1, counts: { pending: 1, total: 9 } };
  it("offers approve/decline unless read-only", () => {
    for (const ro of [false, true]) {
      const app = integration("seerr", "Seerr", { options: { read_only: ro } });
      const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity, refetchInterval: false } } });
      qc.setQueryData(["app", app.id, "requests", "pending", 1], page);
      const { unmount } = wrap(<RequestsTab app={app} />, qc);
      expect(screen.getByText("Conclave")).toBeInTheDocument();
      expect(!!screen.queryByRole("button", { name: "Approve Conclave" })).toBe(!ro);
      unmount();
    }
  });
});
