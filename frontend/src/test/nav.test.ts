import { buildNav } from "@/lib/nav";
import { catalog, integration } from "./fixtures";

describe("buildNav", () => {
  it("shows only Tools (Notifications) when nothing is configured", () => {
    const nav = buildNav(catalog, []);
    expect(nav.map((s) => s.id)).toEqual(["tools"]);
    expect(nav[0].tools!.map((t) => t.id)).toEqual(["notifications"]);
  });

  it("creates sections only for configured apps, in catalog order", () => {
    const nav = buildNav(catalog, [integration("proxmox", "PVE"), integration("sonarr", "Sonarr")]);
    expect(nav.map((s) => s.id)).toEqual(["media", "infrastructure", "tools"]);
  });

  it("hides disabled integrations and drops empty sections", () => {
    const nav = buildNav(catalog, [integration("plex", "Plex", { enabled: false }), integration("radarr", "Radarr")]);
    expect(nav.map((s) => s.id)).toEqual(["media", "tools"]);
  });

  it("supports multiple instances with custom names, ordered by sort_order", () => {
    const nav = buildNav(catalog, [
      integration("sonarr", "Sonarr 4K", { sort_order: 2 }),
      integration("sonarr", "Sonarr", { sort_order: 1 }),
    ]);
    expect(nav[0].items.map((i) => i.name)).toEqual(["Sonarr", "Sonarr 4K"]);
  });

  it("shows TRaSH Profiles only when Sonarr or Radarr is enabled", () => {
    expect(buildNav(catalog, [integration("plex", "Plex")]).at(-1)!.tools!.some((t) => t.id === "trash")).toBe(false);
    expect(buildNav(catalog, [integration("radarr", "Radarr")]).at(-1)!.tools!.some((t) => t.id === "trash")).toBe(true);
    expect(buildNav(catalog, [integration("radarr", "Radarr", { enabled: false })]).at(-1)!.tools!.some((t) => t.id === "trash")).toBe(false);
  });
  it("links TRaSH Profiles to the TRaSH page and keeps Recyclarr out of its section", () => {
    const nav = buildNav(catalog, [integration("radarr", "Radarr"), integration("recyclarr", "Recyclarr", { id: 42 })]);
    expect(nav.at(-1)!.tools!.find((t) => t.id === "trash")!.href).toBe("/tools/trash"); // one page for both engines (D33)
    expect(nav.flatMap((s) => s.items).some((i) => i.type === "recyclarr")).toBe(false);
    expect(buildNav(catalog, [integration("recyclarr", "Recyclarr", { id: 42 })]).at(-1)!.tools!.some((t) => t.id === "trash")).toBe(true);
  });

  it("keeps unreachable apps visible with their error state", () => {
    const bad = integration("qbittorrent", "qBit", { status: { id: 99, state: "offline", version: null, latency_ms: null, error_kind: "unreachable", message: "x", hint: "", checked_at: null, details: {} } });
    const nav = buildNav(catalog, [bad]);
    expect(nav[0].items[0]).toMatchObject({ name: "qBit", state: "offline" });
  });
});
