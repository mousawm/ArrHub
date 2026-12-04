import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { conflictsFor, profileCfs, stripHtml, type Catalog, type CatalogProfile, type TrashOverview } from "@/lib/trashBuiltin";
import { ProfilesTab } from "@/pages/trash/SelectionEditor";

const profile: CatalogProfile = {
  trash_id: "p1", name: "UHD Bluray + WEB", description: "Covers:<br>- WEBDL 2160p", url: null, group: "Standard", score_set: null,
  language: "Original", cutoff: "Bluray-2160p", qualities: ["Bluray-2160p"], quality_size: "movie",
  custom_formats: [{ trash_id: "cf1", name: "DV HDR10+", score: 1600 }],
  groups: [
    { trash_id: "g1", name: "Golden Rule", description: null, default: true, custom_formats: [{ trash_id: "cf2", name: "x265 (HD)", score: -10000, required: false, default: true }] },
    { trash_id: "g2", name: "Repack", description: null, default: true, custom_formats: [{ trash_id: "cf6", name: "Repack", score: 5, required: true, default: false }] },
    { trash_id: "g3", name: "SDR", description: null, default: false, custom_formats: [
      { trash_id: "cf4", name: "SDR", score: -10000, required: false, default: false }, { trash_id: "cf5", name: "SDR (no WEBDL)", score: -10000, required: false, default: false }] },
  ],
};
const cat = { conflicts: [{ cf4: "SDR", cf5: "SDR (no WEBDL)" }] } as unknown as Catalog;

describe("built-in TRaSH helpers", () => {
  it("works out the custom formats a profile choice brings, like the backend", () => {
    const cfs = profileCfs(profile, { trash_id: "p1", name: null, groups: { g1: [], g2: [] }, extra_cfs: [], scores: {} });
    expect([...cfs.keys()]).toEqual(["cf1", "cf6"]); // optional x265 not chosen; required Repack always
    const all = profileCfs(profile, { trash_id: "p1", name: null, groups: { g1: ["cf2"], g3: ["cf4", "cf5"] }, extra_cfs: [], scores: {} });
    expect(all.get("cf2")).toBe("Golden Rule");
    expect(conflictsFor(cat, new Set(all.keys()))).toEqual(["SDR and SDR (no WEBDL) can't be used together"]);
    expect(stripHtml("a<br>b <b>c</b>")).toBe("a\nb c");
  });
});

describe("Profiles tab", () => {
  it("shows each Sonarr/Radarr with what ArrHub manages, in words", () => {
    const d = {
      engine: "builtin", instances: [
        { id: 1, name: "Radarr 4K", service: "radarr", enabled: true, read_only: false, selection: {
          enabled: true, quality_size: "movie", naming: true, delete_unused: true,
          profiles: [{ trash_id: "p1", name: "UHD Bluray + WEB", custom_formats: 24, missing: false }] } },
        { id: 2, name: "Sonarr", service: "sonarr", enabled: true, read_only: true, selection: null },
      ],
    } as unknown as TrashOverview;
    render(<QueryClientProvider client={new QueryClient()}><MemoryRouter><ProfilesTab d={d} /></MemoryRouter></QueryClientProvider>);
    const [radarr, sonarr] = within(screen.getByRole("list", { name: "Instances" })).getAllByRole("listitem");
    expect(within(radarr).getByText("Managed")).toBeInTheDocument();
    expect(within(radarr).getByText(/UHD Bluray \+ WEB/)).toBeInTheDocument();
    expect(within(radarr).getByText("· 24 CFs")).toBeInTheDocument();
    expect(within(radarr).getByRole("link", { name: "Edit TRaSH choices" })).toHaveAttribute("href", "/tools/trash/profiles/1");
    expect(within(sonarr).getByText("Not managed")).toBeInTheDocument();
    expect(within(sonarr).getByText("Read-only")).toBeInTheDocument();
    expect(within(sonarr).getByRole("link", { name: "Choose TRaSH profiles" })).toBeInTheDocument();
  });
});
