import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { Timeline } from "@/lib/crossapp";
import { qk } from "@/lib/queries";
import { LibraryContents } from "@/pages/journey/Contents";
import { catalog, integration } from "./fixtures";
import { hold } from "./hold";

const json = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status, headers: { "content-type": "application/json" } });
const ep = (id: number, season: number, episode: number, has_file = true) => ({ id, season, episode, absolute: id, title: `Part ${id}`, has_file, air_date: "2022-01-01T00:00:00Z", monitored: true, aired: true,
  quality: null, size: 2e9, file: has_file ? `Season 0${season}/Quiet Engine - S0${season}E0${episode}.mkv` : null, download: null });
const AR = { code: "ar", name: "Arabic", state: "missing", forced: false, hi: false };
const cover = (id: number, has: string[] = []) => ({ bazarr_id: id, subs: [AR], has, files: has, lingarr_id: null, translations: [] });
const srt = (name: string, text = "x") => new File([text], name, { type: "text/plain" });

function setup(kind: "movie" | "series" = "series", { readOnly = false, answer }: { readOnly?: boolean; answer?: (f: FormData) => Response } = {}) {
  const app = kind === "movie" ? integration("radarr", "Radarr") : integration("sonarr", "Sonarr");
  const baz = { ...integration("bazarr", "Bazarr"), id: 77, options: { read_only: readOnly } };
  const sent: Record<string, string>[] = [];
  const items: Record<string, ReturnType<typeof cover>> = kind === "movie" ? { movie: cover(7) } : { "1:1": cover(1, ["ar", "ar:hi"]), "1:2": cover(2), "2:1": cover(3) };
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (url.endsWith("/subtitles/languages")) return json([{ code: "ar", code3: "ara", name: "Arabic", enabled: true }, { code: "en", code3: "eng", name: "English", enabled: true }, { code: "fr", code3: "fra", name: "French", enabled: false }]);
    if (url.endsWith("/subtitles/upload")) {
      const f = init!.body as FormData, row = Object.fromEntries([...f.entries()].map(([k, v]) => [k, v instanceof File ? v.name : String(v)]));
      const r = answer?.(f);
      if (r) return r;
      sent.push(row);
      for (const [k, it] of Object.entries(items)) if (String(it.bazarr_id) === row.id) items[k] = { ...it, has: [...it.has, row.language], files: [...it.files, row.language] };
      return json({ ok: true, sent: true });
    }
    if (url.includes("coverage")) return json({ title: "Quiet Engine", errors: [], languages: [{ code: "ar", name: "Arabic" }], bazarr: { id: 77, name: "Bazarr", type: "bazarr" }, lingarr: null, items });
    if (url.endsWith("/episodes")) return json([ep(1, 1, 1), ep(2, 1, 2), ep(3, 2, 1), ep(4, 2, 2, false)]);
    if (url.includes("/library/7")) return json({ id: 7, title: "Quiet Engine", monitored: true, has_file: true, available: true, size: 2e9, file_path: "Quiet Engine.mkv" });
    return json({});
  }));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  for (const k of [qk.integrations, qk.catalog]) qc.setQueryDefaults(k, { staleTime: Infinity });
  qc.setQueryData(qk.integrations, [app, baz]); qc.setQueryData(qk.catalog, catalog);
  const t = { ref: { type: kind, tmdb: 5 }, errors: [], events: [], steps: [], apps_considered: [], meta: { title: "Quiet Engine", links: [], arr_items: [{ id: app.id, name: app.name, type: app.type, item_id: 7, monitored: true, has_file: true, missing: 0, size: 1 }] } } as unknown as Timeline;
  render(<QueryClientProvider client={qc}><TooltipProvider><MemoryRouter><LibraryContents t={t} kind={kind} /></MemoryRouter></TooltipProvider></QueryClientProvider>);
  return { sent };
}
const open = async (files: File[]) => {
  await userEvent.click(await screen.findByRole("button", { name: "Upload subtitles" }));
  const box = within(await screen.findByRole("dialog"));
  await waitFor(() => expect(fetch).toHaveBeenCalledWith("/api/apps/77/subtitles/languages", expect.anything()));
  await act(async () => { fireEvent.change(box.getByLabelText("Subtitle files"), { target: { files } }); });
  return box;
};
const list = (box: ReturnType<typeof within>, name: string | RegExp) => within(box.getByRole("list", { name }));

describe("Uploading subtitles from the journey", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("matches every file, leaves out what's there already, and sends the rest", async () => {
    const { sent } = setup();
    const box = await open([srt("Quiet.Engine.S01E01.ar.srt"), srt("Quiet.Engine.S01E02.ar.srt"), srt("Quiet.Engine.S01E02.other.ar.srt"), srt("Quiet.Engine.S02E01.ar.srt"), srt("Quiet.Engine.S02E02.ar.srt"), srt("subs.zip")]);
    expect(await box.findByText(/subs\.zip left out/)).toBeInTheDocument();
    expect(list(box, "Will be sent").getAllByRole("listitem")).toHaveLength(2);
    expect(list(box, "Will be sent").getByText("Quiet Engine - S01E02.mkv")).toBeInTheDocument();
    expect(list(box, "Left out").getByText("S01E01 already has Arabic")).toBeInTheDocument();
    expect(list(box, "Left out").getByText("S02E02 isn't on disk")).toBeInTheDocument();
    await userEvent.click(box.getByRole("button", { name: "Send 2 subtitles" }));
    await waitFor(() => expect(sent).toHaveLength(2));
    expect(sent[0]).toEqual({ kind: "episode", id: "2", series_id: "7", language: "ar", forced: "false", hi: "false", only_missing: "true", video: "Quiet Engine - S01E02.mkv", title: "Quiet Engine S01E02", file: "Quiet.Engine.S01E02.ar.srt" });
    expect(await box.findByText("S01E02 · Arabic · added")).toBeInTheDocument(); // Bazarr lists it
    expect(box.queryByRole("button", { name: /^Send/ })).toBeNull(); // the other file for S01E02 doesn't take its place
    await userEvent.click(box.getAllByRole("button", { name: "Close" })[0]);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("replaces only when it's told to, and after it's confirmed", async () => {
    const { sent } = setup();
    const box = await open([srt("S01E01.ar.srt"), srt("S01E02.ar.srt")]);
    await userEvent.click(await box.findByRole("switch", { name: "Only send what's missing" }));
    expect(box.getByText("Replaces the Arabic subtitle that's there")).toBeInTheDocument();
    await userEvent.click(box.getByRole("button", { name: "Send 2 subtitles" }));
    const sure = within(await screen.findByRole("alertdialog"));
    expect(sure.getByText("Replace 1 subtitle?")).toBeInTheDocument(); expect(sent).toHaveLength(0);
    await hold(sure.getByRole("button", { name: "Hold to replace it" }));
    await waitFor(() => expect(sent.map((s) => s.only_missing)).toEqual(["false", "false"]));
  });

  it("asks for the season and the language once, for all files that don't say", async () => {
    setup();
    const box = await open([srt("01.srt"), srt("02.srt")]);
    expect((await box.findByRole("list", { name: "Needs your choice" })).children).toHaveLength(2);
    expect(box.getByRole("button", { name: "Send" })).toBeDisabled();
    await userEvent.selectOptions(box.getByRole("combobox", { name: "Files without a season" }), "Counted through the whole show");
    await userEvent.selectOptions(box.getByRole("combobox", { name: "Files without a language" }), "English");
    expect(list(box, "Will be sent").getByText("Quiet Engine - S01E01.mkv")).toBeInTheDocument();
    expect(box.getByRole("button", { name: "Send 2 subtitles" })).toBeEnabled();
    await userEvent.selectOptions(box.getByRole("combobox", { name: "Language of 01.srt" }), "Arabic");
    expect(list(box, "Left out").getByText("S01E01 already has Arabic")).toBeInTheDocument();
  });

  it("keeps going after one file is refused, but not when Bazarr is gone", async () => {
    const no = (message: string, kind: string, status: number) => json({ detail: { message, kind } }, status);
    setup("series", { answer: (f) => (f.get("id") === "2" ? no("Bazarr has another video", "validation", 422) : no("Connection failed", "unreachable", 502)) });
    const box = await open([srt("S01E02.ar.srt"), srt("S02E01.ar.srt"), srt("S02E01.en.srt")]);
    await userEvent.click(await box.findByRole("button", { name: "Send 3 subtitles" }));
    expect(await box.findByText(/Stopped, because Bazarr can't take any more right now: Connection failed/)).toBeInTheDocument();
    expect(box.getByText("Not sent: Bazarr has another video")).toBeInTheDocument();
    expect(vi.mocked(fetch).mock.calls.filter(([u]) => String(u).endsWith("/upload"))).toHaveLength(2);
    expect(box.getByRole("button", { name: "Send 3 subtitles" })).toBeEnabled(); // they're all still here to try again
  });

  it("takes a movie's subtitles in several languages, and reads the language from the text", async () => {
    const { sent } = setup("movie");
    const box = await open([srt("one.srt", "مرحبا كيف حالك اليوم يا صديقي العزيز"), srt("two.en.srt")]);
    await userEvent.click(await box.findByRole("button", { name: "Send 2 subtitles" }));
    await waitFor(() => expect(sent.map((s) => [s.kind, s.id, s.language, s.video])).toEqual([["movie", "7", "ar", "Quiet Engine.mkv"], ["movie", "7", "en", "Quiet Engine.mkv"]]));
  });

  it("isn't offered when Bazarr is read-only", async () => {
    setup("series", { readOnly: true });
    await screen.findByText(/subtitles missing/);
    expect(screen.queryByRole("button", { name: "Upload subtitles" })).toBeNull();
  });
});
