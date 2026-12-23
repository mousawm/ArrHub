import { render, screen } from "@testing-library/react";
import type { TimelineStep } from "@/lib/crossapp";
import { cardSteps, currentStage, downloadLabel, journeyStages, journeySummary, shownSteps, swapOf, whereLabel } from "@/lib/journey";
import { DownloadFiles } from "@/components/DownloadFiles";

const GB = 1024 ** 3;
const up = { have: "WEBDL-1080p", size: 4 * GB, file: "Old.1080p.mkv", new: "Bluray-2160p", new_size: 20 * GB };
const sonarr = { id: 1, name: "Sonarr", type: "sonarr" };
const step = (n: number, over: Partial<TimelineStep> = {}): TimelineStep => ({ key: "downloading", state: "active", title: "In queue", detail: "", ts: null, app: sonarr, href: null, external: null,
  queue: { id: n, media_title: "Show", label: `S01E0${n}`, release: "Show.S01", download_id: "P", delayed: false }, ...over });
const summary = (steps: TimelineStep[]) => journeySummary(journeyStages({ apps_considered: ["sonarr", "jellyfin"], steps: [step(0, { key: "added", state: "done", queue: undefined }),
  step(0, { key: "available", state: "done", queue: undefined }), step(0, { key: "imported", state: "done", queue: undefined }), ...steps] }, "series"));

describe("Upgrades", () => {
  it("shows the file on disk against the new one", () => {
    render(<DownloadFiles step={step(1, { upgrade: up, release: "New.2160p" })} />);
    const said = (label: string) => screen.getByText(label).closest("div")!.textContent;
    expect(said("On disk")).toBe("On diskWEBDL-1080p · 4.0 GBOld.1080p.mkv");
    expect(said("New file")).toBe("New fileBluray-2160p · 20.0 GBNew.2160p");
    expect(swapOf(step(1, { upgrade: { have: null, size: null, new: null, new_size: null } }))).toEqual({ have: "Quality unknown", file: null, next: "Quality unknown" });
    expect(swapOf(step(1))).toBeNull();
  });
  it("only names the release of a first download", () => {
    const { container } = render(<DownloadFiles step={step(1, { release: "New.2160p" })} />);
    expect(container.textContent).toBe("New.2160p");
  });
  it("counts the episodes a season pack replaces", () => {
    const u = { ...up, new_size: null };
    expect(swapOf(shownSteps([step(1, { upgrade: u }), step(2, { upgrade: u }), step(3)])[0])).toEqual({ have: "2 of these 3 episodes · WEBDL-1080p", file: null, next: "Bluray-2160p" });
    expect(swapOf(shownSteps([step(1, { upgrade: u }), step(2, { upgrade: u })])[0])?.have).toBe("All 2 episodes · WEBDL-1080p");
  });
  it("names the new quality on an episode's row", () => {
    expect(downloadLabel({ upgrade: true, to: "Bluray-2160p", progress: 21 })).toBe("Upgrade to Bluray-2160p: downloading 21%");
  });
  it("says it in the one-line answer", () => {
    expect(summary([step(1, { upgrade: up })])).toEqual({ lead: "Ready to watch", rest: "Upgrade: in progress" });
    expect(summary([step(1, { upgrade: up }), step(2)]).rest).toBe("Download: in progress (2 episodes, 1 of them an upgrade)");
    expect(summary([step(1)]).rest).toBe("Download: in progress");
  });
  it("has its own route: the file you have first, then the new one that replaces it", () => {
    const old = (key: string, state: TimelineStep["state"] = "done") => step(0, { key, state, queue: undefined, title: key });
    const steps = [old("requested", "pending"), old("added"), old("imported"), old("subtitles", "waiting"), old("available"), old("grabbed"), step(1, { upgrade: up, state: "waiting" })];
    const apps_considered = ["seerr", "sonarr", "qbittorrent", "bazarr", "jellyfin"];
    const route = journeyStages({ apps_considered, steps }, "series");
    expect(route.map((s) => `${s.label}: ${s.state}`)).toEqual(["On disk: done", "Subtitles: waiting", "New release: done", "Download: waiting", "Replace file: pending"]);
    expect(route[0].steps.map((s) => s.key)).toEqual(["added", "imported", "available"]);
    expect(route[currentStage(route)].key).toBe("download"); // not the subtitles of the file it replaces
    expect(journeySummary(route, 2)).toEqual({ lead: "Ready to watch", rest: "Upgrade: waiting · 2 episodes still missing" });
    const stuck = journeyStages({ apps_considered, steps: [...steps.slice(0, -1), step(1, { upgrade: up, state: "failed", manual_import: "/x" })] }, "series");
    expect(stuck.slice(-2).map((s) => `${s.label}: ${s.state}`)).toEqual(["Download: done", "Replace file: failed"]);
    // some of it is new: that's a normal journey
    expect(journeyStages({ apps_considered, steps: [...steps, step(2)] }, "series").map((s) => s.key)).toContain("requested");
  });
  it("shows that route on the card", () => {
    const stages = ["requested", "approved", "grabbed", "downloading", "imported"].map((key) => ({ key, label: key }));
    const at = (upgrade: boolean, stage = "downloading") => cardSteps({ stage, reached: ["grabbed", stage], upgrade }, stages).map((s) => `${s.label}: ${s.at}`);
    expect(at(true)).toEqual(["On disk: done", "New release grabbed: done", "Download: now", "File replaced: todo"]);
    expect(at(true, "imported").at(-1)).toBe("File replaced: now");
    expect(at(false)).toEqual(["requested: todo", "approved: todo", "grabbed: done", "downloading: now", "imported: todo"]);
  });
  it("says it on the board", () => {
    const at = (stage: string, state: TimelineStep["state"], upgrade: boolean) => whereLabel({ stage, state, group: "moving", progress: 40, upgrade });
    expect([at("grabbed", "done", true), at("downloading", "active", true), at("downloading", "waiting", true), at("downloading", "failed", true), at("imported", "done", true)])
      .toEqual(["Upgrade grabbed", "Upgrade: downloading 40%", "Upgrade: waiting to download", "Upgrade: needs attention", "Upgraded"]);
    expect(at("downloading", "active", false)).toBe("Downloading 40%");
  });
});
