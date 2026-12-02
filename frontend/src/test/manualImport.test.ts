import { epLabel, rowErrors, targetLabel, toPayload, toRows, type ScanItem } from "@/lib/manualImport";

const base: ScanItem = { id: 1, path: "/dl/a.mkv", relative_path: "a.mkv", folder_name: "A", size: 1, release_group: "GRP",
  quality: { quality: { id: 3, name: "WEBDL-1080p" } }, quality_name: "WEBDL-1080p", languages: [{ id: 1, name: "English" }], download_id: "H", indexer_flags: 0,
  rejections: [], media_id: 7, media_title: "Show", season: 1, episode_ids: [70], episodes: [{ id: 70, season: 1, episode: 2, title: "Two" }] };

describe("manual import logic", () => {
  it("pre-selects only fully matched files without permanent rejections", () => {
    const rows = toRows([base, { ...base, media_id: null }, { ...base, rejections: [{ reason: "Sample", type: "permanent" }] }, { ...base, episode_ids: [] }]);
    expect(rows.map((r) => r.selected)).toEqual([true, false, false, false]);
  });
  it("validates mappings per app type", () => {
    const [r] = toRows([base]);
    expect(rowErrors(r, true)).toEqual([]);
    expect(rowErrors({ ...r, episode_ids: [] }, true)).toEqual(["Choose episode(s)"]);
    expect(rowErrors({ ...r, media_id: null, quality: null }, false)).toEqual(["Choose a movie", "Choose a quality"]);
  });
  it("labels targets and builds the payload", () => {
    const [r] = toRows([base]);
    expect(epLabel([{ id: 1, season: 1, episode: 3, title: "" }, { id: 2, season: 1, episode: 4, title: "" }])).toBe("S01E03–E04");
    expect(targetLabel(r, true)).toBe("Show S01E02 · Two");
    expect(toPayload(r, true)).toMatchObject({ path: "/dl/a.mkv", media_id: 7, episode_ids: [70], download_id: "H", label: "Show S01E02 · Two" });
    expect(toPayload({ ...r, media_year: 2021 }, false).episode_ids).toEqual([]);
  });
});
