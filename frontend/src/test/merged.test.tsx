import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { TimelineStep } from "@/lib/crossapp";
import { journeyStages, shownSteps, stageHint } from "@/lib/journey";
import { StepActions } from "@/pages/journey/StepActions";
import { QueueRemoveDialog } from "@/pages/apps/arr/QueueRemove";
import { groupLogs } from "@/pages/apps/arr/StatusTab";
import { DownloadFiles } from "@/components/DownloadFiles";
import { formatProgress } from "@/lib/utils";
import { TooltipProvider } from "@/components/ui/tooltip";
import { integration } from "./fixtures";

const radarr = { id: 1, name: "Radarr", type: "radarr" }, qbit = { id: 2, name: "qBittorrent", type: "qbittorrent" };
const base: TimelineStep = { key: "downloading", state: "active", title: "Downloading", detail: "20%", ts: null, app: radarr, href: null, external: null };
const arr = (over: Partial<TimelineStep> = {}): TimelineStep => ({ ...base, progress: 20, release: "Dune.2160p",
  queue: { id: 9, media_title: "Dune", label: "", release: "Dune.2160p", download_id: "D", delayed: false }, ...over });
const client = (over: Partial<TimelineStep> = {}): TimelineStep => ({ ...base, title: "Downloading in qBittorrent", detail: "21% of 20.0 GB · 5.0 MB/s", app: qbit, progress: 21, release: "Dune 2160p",
  download_id: "D", download: { id: "D", name: "Dune", paused: false }, ...over });

describe("one download, one step", () => {
  it("merges what Radarr and the client say about it, led by the client", () => {
    const [x, ...rest] = shownSteps([arr(), client()]);
    expect(rest).toEqual([]);
    expect([x.title, x.detail, x.progress, x.release, x.app?.name, x.via?.app?.name]).toEqual(["Downloading in qBittorrent", "21% of 20.0 GB · 5.0 MB/s", 21, "Dune.2160p", "Radarr", "qBittorrent"]);
    expect(shownSteps([client(), arr()])).toHaveLength(1); // whichever comes first
  });
  it("keeps a stalled client's state and both reasons, each once", () => {
    const why = { why: "No seeders", fix: "Wait", said: null };
    const [x] = shownSteps([arr({ reasons: [why, { why: "Low disk", fix: "Free space", said: null }] }), client({ state: "waiting", reasons: [why] })]);
    expect([x.state, x.reasons?.map((r) => r.why)]).toEqual(["waiting", ["Low disk", "No seeders"]]);
  });
  it.each([
    ["Radarr has a problem with it", arr({ state: "failed", title: "Needs attention" }), client(), "Needs attention", "failed"],
    ["it's being imported", arr({ title: "Importing", importing: true }), client({ state: "done", title: "Seeding in qBittorrent" }), "Importing", "active"],
  ])("is led by Radarr when %s", (_, a, c, title, state) => {
    const [x] = shownSteps([a, c]);
    expect([x.title, x.state]).toEqual([title, state]);
    expect(x.detail).toBe(`${c.title} · ${c.detail}`);
  });
  it("puts the whole step at the client's state", () => {
    const at = (c: TimelineStep) => journeyStages({ apps_considered: ["radarr", "qbittorrent"], steps: [arr(), c] }, "movie").find((s) => s.key === "download")!.state;
    expect([at(client()), at(client({ state: "waiting", title: "Stalled in qBittorrent" }))]).toEqual(["active", "waiting"]);
  });
  it.each([true, false])("keeps them together while it waits to be imported (upgrade: %s)", (up) => {
    const mine = arr({ state: "waiting", title: "Downloaded · waiting to import", importing: true, manual_import: "/x", upgrade: up ? { have: "HDTV-720p", size: 1, new: "WEBDL-1080p", new_size: 2 } : null });
    const s = journeyStages({ apps_considered: ["radarr", "qbittorrent"], steps: [mine, client({ state: "waiting", title: "Queued (seed) in qBittorrent" })] }, "movie");
    const at = Object.fromEntries(s.map((x) => [x.key, x]));
    expect([at.download.state, at.download.steps.length, at.import.state]).toEqual(["done", 0, "waiting"]);
    expect(shownSteps(at.import.steps).map((x) => [x.title, x.via?.app?.name])).toEqual([["Downloaded · waiting to import", "qBittorrent"]]);
    if (up) expect(at.have.steps).toEqual([]);
  });
  it("doesn't promise the old file is still there while the new one is copied over it", () => {
    const names = { arr: "Radarr", seerr: "", client: "qBittorrent", bazarr: "", lingarr: "", media: "" }, upgrade = { have: "HDTV-720p", size: 1, new: "WEBDL-1080p", new_size: 2 };
    const says = (over: Partial<TimelineStep>) => stageHint(journeyStages({ apps_considered: ["radarr"], steps: [arr({ upgrade, ...over })] }, "movie").find((s) => s.key === "download")!, names);
    expect(says({})).toMatch(/^The file you have stays/);
    expect(says({ importing: true, title: "Importing" })).toMatch(/may not play until this is done/);
  });
  it("tells two copies of a movie apart, and names the stuck one as stuck", () => {
    const q = (id: string, release: string): TimelineStep["queue"] => ({ id: id === "A" ? 1 : 2, media_title: "Dune", label: "", release, download_id: id, delayed: false, quality: "WEBDL-1080p", size: 3 * 1024 ** 3 });
    const steps = [arr({ release: "Dune-A", queue: q("A", "Dune-A") }), arr({ state: "waiting", title: "Queued in download client", release: "Dune-B", queue: q("B", "Dune-B") }),
      client({ download_id: "A", release: "Dune-A" }), client({ download_id: "B", release: "Dune-B", state: "waiting", title: "Stuck at 99.9% in qBittorrent" })];
    const shown = shownSteps(steps);
    expect(shown.map((x) => [x.release, x.title])).toEqual([["Dune-A", "Downloading in qBittorrent"], ["Dune-B", "Stuck at 99.9% in qBittorrent"]]);
    render(<DownloadFiles step={shown[1]} />);
    expect(screen.getByText("New file").closest("dl")).toHaveTextContent("New fileWEBDL-1080p · 3.0 GBDune-B");
  });
  it.each([[42.4, "42%"], [99.4, "99%"], [99.5, "99.5%"], [99.9, "99.9%"], [99.96, "99.9%"], [100, "100%"]])("shows %s as %s", (p, says) => expect(formatProgress(p)).toBe(says));
  it("leaves other downloads, and a client that isn't connected, alone", () => {
    expect(shownSteps([arr(), client({ download_id: "OTHER" })])).toHaveLength(2);
    expect(shownSteps([arr()])[0].via).toBeUndefined();
    expect(shownSteps([client()])[0].title).toBe("Downloading in qBittorrent");
  });
  it("names the client's release when it's a different one", () => {
    expect(shownSteps([arr(), client({ release: "Dune.Collection" })])[0].release).toBe("Dune.2160p · Dune.Collection");
  });
});

describe("what can be done about it", () => {
  const show = (over: { arrRo?: boolean; clientRo?: boolean } = {}) => {
    const steps = [arr(), client()];
    render(<QueryClientProvider client={new QueryClient()}><TooltipProvider><MemoryRouter>
      <StepActions step={shownSteps(steps)[0]} steps={steps} title="Dune" year={2021} app={integration("radarr", "Radarr", { id: 1, options: { read_only: !!over.arrRo } })}
        client={integration("qbittorrent", "qBittorrent", { id: 2, options: { read_only: !!over.clientRo } })} />
    </MemoryRouter></TooltipProvider></QueryClientProvider>);
    return screen.queryAllByRole("button").map((b) => b.textContent?.trim());
  };
  it("offers both apps' actions in one row", () => expect(show()).toEqual(expect.arrayContaining([expect.stringMatching(/Pause/), expect.stringMatching(/Blocklist/), expect.stringMatching(/Remove/)])));
  it("leaves out those of a read-only app", () => {
    expect(show({ clientRo: true }).join()).not.toMatch(/Pause/);
  });
  it("still pauses when only Radarr is read-only", () => expect(show({ arrRo: true })).toEqual([expect.stringMatching(/Pause/)]));
});

describe("removing a season pack", () => {
  it("names its release once", () => {
    const items = [1, 2, 3].map((n) => ({ id: n, media_title: "Show", label: `S01E0${n}`, release: "Show.S01" }));
    render(<QueryClientProvider client={new QueryClient()}><QueueRemoveDialog app={integration("sonarr", "Sonarr")} items={[...items, { id: 4, media_title: "Dune", label: "", release: "Dune.2160p" }]} onClose={() => {}} /></QueryClientProvider>);
    expect(screen.getAllByRole("listitem").map((l) => l.textContent)).toEqual(["• 3 × Show.S01", "• Dune.2160p"]);
  });
});

describe("groupLogs", () => {
  it("puts lines that only differ in numbers together, newest first, and keeps them all", () => {
    const l = (message: string, level = "warn") => ({ time: "2026-01-01T00:00:00Z", level, logger: "X", message, exception: "" });
    const got = groupLogs([l("Retry in 30 s"), l("Other"), l("Retry in 60 s"), l("Other", "error")]);
    expect(got.map((g) => g.map((x) => x.message))).toEqual([["Retry in 30 s", "Retry in 60 s"], ["Other"], ["Other"]]);
  });
});
