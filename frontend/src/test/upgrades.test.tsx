import { render, screen } from "@testing-library/react";
import type { TimelineStep } from "@/lib/crossapp";
import { journeyStages, journeySummary, shownSteps, upgradeText, whereLabel } from "@/lib/journey";
import { UpgradeNote } from "@/components/UpgradeNote";

const GB = 1024 ** 3;
const up = { have: "WEBDL-1080p", size: 4 * GB, new: "Bluray-2160p", new_size: 20 * GB };
const sonarr = { id: 1, name: "Sonarr", type: "sonarr" };
const step = (n: number, over: Partial<TimelineStep> = {}): TimelineStep => ({ key: "downloading", state: "active", title: "In queue", detail: "", ts: null, app: sonarr, href: null, external: null,
  queue: { id: n, media_title: "Show", label: `S01E0${n}`, release: "Show.S01", download_id: "P", delayed: false }, ...over });
const summary = (steps: TimelineStep[]) => journeySummary(journeyStages({ apps_considered: ["sonarr", "jellyfin"], steps: [step(0, { key: "added", state: "done", queue: undefined }),
  step(0, { key: "available", state: "done", queue: undefined }), step(0, { key: "imported", state: "done", queue: undefined }), ...steps] }, "series"));

describe("Upgrades", () => {
  it("names the file it replaces and what comes in its place", () => {
    render(<UpgradeNote step={step(1, { upgrade: up })} />);
    expect(screen.getByText("You already have it in WEBDL-1080p · 4.0 GB. This is Bluray-2160p · 20.0 GB, and replaces it once it's imported.")).toBeInTheDocument();
    expect(upgradeText(step(1, { upgrade: { have: null, size: null, new: null, new_size: null } }))).toBe("You already have it. The new file replaces it once it's imported.");
    expect(upgradeText(step(1))).toBe("");
  });
  it("counts the episodes a season pack replaces", () => {
    const u = { ...up, new_size: null };
    expect(upgradeText(shownSteps([step(1, { upgrade: u }), step(2, { upgrade: u }), step(3)])[0])).toBe("You already have 2 of these 3 episodes in WEBDL-1080p. This is Bluray-2160p, and replaces them once it's imported.");
    expect(upgradeText(shownSteps([step(1, { upgrade: u }), step(2, { upgrade: u })])[0])).toMatch(/^You already have all 2 episodes/);
  });
  it("says it in the one-line answer", () => {
    expect(summary([step(1, { upgrade: up })])).toEqual({ lead: "Ready to watch", rest: "Upgrade: in progress" });
    expect(summary([step(1, { upgrade: up }), step(2)]).rest).toBe("Download: in progress (2 episodes, 1 of them an upgrade)");
    expect(summary([step(1)]).rest).toBe("Download: in progress");
  });
  it("says it on the board", () => {
    const at = (stage: string, state: TimelineStep["state"], upgrade: boolean) => whereLabel({ stage, state, group: "moving", progress: 40, upgrade });
    expect([at("grabbed", "done", true), at("downloading", "active", true), at("downloading", "waiting", true), at("downloading", "failed", true), at("imported", "done", true)])
      .toEqual(["Upgrade grabbed", "Upgrading 40%", "Upgrade waiting", "Upgrade needs attention", "Upgraded"]);
    expect(at("downloading", "active", false)).toBe("Downloading 40%");
  });
});
