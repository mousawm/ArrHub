import { isSubtitle, langReader, matchFiles, parseEpisode, readName, readStart, shareFiles, textLang, type SubFile, type UploadLang, type Video } from "@/lib/subtitleUpload";

const L = (code: string, code3: string, name: string, enabled = false): UploadLang => ({ code, code3, name, enabled });
const LANGS = [L("ar", "ara", "Arabic", true), L("en", "eng", "English", true), L("fr", "fra", "French"), L("hi", "hin", "Hindi"), L("it", "ita", "Italian"), L("pb", "pob", "Brazilian Portuguese"), L("pt", "por", "Portuguese"), L("zh", "zho", "Chinese Simplified"), L("de", "deu", "German")];
const reader = langReader(LANGS, ["ar", "en"]);
const read = (n: string, title = "Copper Harbor") => readName(n, reader, title);

describe("reading a subtitle's name", () => {
  it.each([
    ["Copper.Harbor.S01E02.1080p.WEB.x264-GRP.ar.srt", "ar", 1, 2], ["Copper Harbor - 1x02 [Arabic].srt", "ar", 1, 2], ["copper_harbor_s1_e2_eng.srt", "en", 1, 2],
    ["Copper Harbor S02 - 05.ass", null, 2, 5], ["Season 1 Episode 12.ara.srt", "ar", 1, 12], ["كوبر الموسم 2 الحلقة ٠٧.srt", null, 2, 7], ["S01E02.pt-BR.srt", "pb", 1, 2], ["S01E02.en-US.srt", "en", 1, 2],
    ["Copper.Harbor.S01E03.fre.srt", "fr", 1, 3], ["Copper Harbor S01E02-ar.srt", "ar", 1, 2], ["S01E02.HDTV.x264-NTb-en.srt", "en", 1, 2],
  ])("%s", (name, lang, season, episode) => { const i = read(name); expect(i.lang).toBe(lang); expect(i.ep).toEqual({ season, episode }); });

  it.each([
    ["Copper Harbor - 07 [1080p][A1B2C3D4].ass", 7], ["[Group] Copper Harbor - 12v2 (BD 1920x1080 x265 10bit).ass", 12], ["07.srt", 7], ["Episode 3.srt", 3], ["Copper Harbor Ep.14.ar.srt", 14], ["E05.srt", 5], ["الحلقة 9.srt", 9],
  ])("%s has no season", (name, episode) => expect(read(name).ep).toEqual({ season: null, episode }));

  it("doesn't take other numbers for an episode", () => {
    expect(parseEpisode("Copper Harbor 2019 1080p x264 5.1")).toBeNull();
    expect(parseEpisode("86 - 04", "86")).toEqual({ season: null, episode: 4 });
    expect(parseEpisode("Area 51 03", "Area 51")).toEqual({ season: null, episode: 3 });
    expect(parseEpisode("Disc 1 Part 2")).toBeNull(); // could be either
  });

  it("knows flags, and words that only look like a language", () => {
    expect(read("S01E02.en.sdh.srt")).toMatchObject({ lang: "en", hi: true });
    expect(read("S01E02.en.hi.srt")).toMatchObject({ lang: "en", hi: true });
    expect(read("S01E02.hi.srt")).toMatchObject({ lang: "hi", hi: false });
    expect(read("S01E02.ar.forced.srt")).toMatchObject({ lang: "ar", forced: true });
    expect(read("S01E02.forced.ar.srt")).toMatchObject({ lang: "ar", forced: true });
    expect(read("S01E02.Just.Do.It.srt").lang).toBeNull();
    expect(read("S01E02.just.do.it.srt").lang).toBeNull(); // nobody here reads Italian
    expect(langReader(LANGS, ["it"]).read("it")).toBe("it");
    expect(read("The.Italian.Job.2003.1080p.srt")).toMatchObject({ lang: null, hint: null });
    expect(read("Movie.2019.FRENCH.1080p.srt")).toMatchObject({ lang: null, hint: "fr" });
    expect(read("Arabic.srt").lang).toBe("ar");
    expect(isSubtitle("a.SRT") && !isSubtitle("a.zip") && !isSubtitle("a.vtt")).toBe(true);
  });
});

describe("reading the language from the text", () => {
  const srt = (t: string) => `1\n00:00:01,000 --> 00:00:02,000\n<i>${t}</i>\n`.repeat(6);
  it("goes by the letters, and only when one language fits", () => {
    expect(textLang(srt("مرحبا كيف حالك اليوم"), ["ar", "en"])).toBe("ar");
    expect(textLang(srt("مرحبا كيف حالك اليوم"), ["ar", "fa"])).toBeNull();
    expect(textLang(srt("مرحبا كيف حالك اليوم"), ["en"])).toBeNull();
    expect(textLang(srt("What is the matter with you and him?"), ["ar", "en"])).toBe("en");
    expect(textLang(srt("Qu'est-ce que tu veux faire avec lui demain matin?"), ["ar", "en"])).toBeNull(); // French isn't English
  });
  it("gives up on text it can't decode", async () => {
    expect(await readStart(new Blob([new Uint8Array([0xe3, 0xd1, 0xcd, 0xc8, 0xc7])]))).toBeNull(); // windows-1256
    expect(await readStart(new Blob(["مرحبا"]))).toBe("مرحبا");
  });
});

const V = (season: number, episode: number, more: Partial<Video> = {}): Video => {
  const c = `S${String(season).padStart(2, "0")}E${String(episode).padStart(2, "0")}`;
  return { key: `${season}:${episode}`, label: c, season, episode, hasFile: true, file: `Season ${season}/Copper Harbor - ${c} WEBDL-1080p-GRP.mkv`, has: [], files: [], ...more };
};
let id = 0;
const F = (name: string, more: Partial<SubFile> = {}): SubFile => ({ id: ++id, name, info: read(name), textLang: null, ...more });
const opts = { onlyMissing: true, numbering: null, fallback: null } as const;

describe("matching files to videos", () => {
  const two = [V(1, 1, { has: ["ar", "ar:hi"], files: ["ar"], absolute: 1 }), V(1, 2, { absolute: 2 }), V(2, 1, { absolute: 3 }), V(2, 2, { hasFile: false, file: null, absolute: 4 })];

  it("only sends what's missing, unless it's told to replace", () => {
    const fs = [F("S01E01.ar.srt"), F("S01E02.ar.srt"), F("S02E02.ar.srt"), F("S03E09.ar.srt"), F("readme.txt")];
    expect(matchFiles(fs, two, opts).map((m) => m.status)).toEqual(["has", "send", "off-disk", "video", "video"]);
    const all = matchFiles(fs, two, { ...opts, onlyMissing: false });
    expect(all[0]).toMatchObject({ status: "send", replaces: true }); expect(all[1]).toMatchObject({ status: "send", replaces: false });
  });

  it("asks once for the season, or counts through the show", () => {
    const f = [F("Copper Harbor - 03.ar.ass")];
    expect(matchFiles(f, two, opts)[0].status).toBe("season");
    expect(matchFiles(f, two, { ...opts, numbering: "absolute" })[0].video?.key).toBe("2:1");
    expect(matchFiles([F("01.ar.srt")], two, { ...opts, numbering: 2 })[0].video?.key).toBe("2:1");
    expect(matchFiles([F("02.ar.srt")], [V(1, 1), V(1, 2), V(0, 2)], opts)[0].video?.key).toBe("1:2"); // one season: no question
  });

  it("goes by the video's own name first", () => {
    const m = matchFiles([F("Pilot (extended).ar.srt")], [V(1, 1), V(1, 2, { file: "Season 1/Pilot (extended).mkv" })], opts)[0];
    expect(m).toMatchObject({ status: "send", byName: true }); expect(m.video?.key).toBe("1:2");
  });

  it("sends one file per video and language: the one made for that release, or the one picked", () => {
    const other = F("Copper.Harbor.S01E02.BluRay.720p-XYZ.ar.srt"), fits = F("Copper.Harbor.S01E02.WEBDL.1080p-GRP.ar.srt"), en = F("Copper.Harbor.S01E02.en.srt");
    expect(matchFiles([other, fits, en], two, opts).map((m) => m.status)).toEqual(["twin", "send", "send"]);
    expect(matchFiles([{ ...other, pick: 1 }, fits], two, opts).map((m) => m.status)).toEqual(["send", "twin"]);
    // two episodes in one file: there's room for one subtitle
    const both = [V(1, 1, { file: "a.mkv" }), V(1, 2, { file: "a.mkv" })];
    expect(matchFiles([F("S01E01.ar.srt"), F("S01E02.ar.srt")], both, opts).map((m) => m.status)).toEqual(["send", "twin"]);
    // a normal one and one for the hard of hearing: one is enough when only filling gaps
    const hi = [F("S01E02.ar.sdh.srt"), F("S01E02.ar.srt")];
    expect(matchFiles(hi, two, opts).map((m) => m.status)).toEqual(["twin", "send"]);
    expect(matchFiles(hi, two, { ...opts, onlyMissing: false }).map((m) => m.status)).toEqual(["send", "send"]);
  });

  it("doesn't send a second file over the one that was just sent", () => {
    const again = [F("Copper.Harbor.S01E02.BluRay.ar.srt"), F("Copper.Harbor.S01E02.en.srt")], sent = [{ video: two[1], lang: "ar", name: "first.srt" }];
    const m = matchFiles(again, two, { ...opts, sent });
    expect(m[0]).toMatchObject({ status: "twin", twin: "first.srt" }); expect(m[1].status).toBe("send");
    expect(matchFiles([{ ...again[0], pick: 1 }], two, { ...opts, onlyMissing: false, sent })[0].status).toBe("send"); // unless it's asked for
    const pair = shareFiles([V(1, 1, { file: "a.mkv", has: ["ar"], files: ["ar"] }), V(1, 2, { file: "a.mkv" }), V(1, 3)]);
    expect(pair.map((v) => v.has)).toEqual([["ar"], ["ar"], []]);
    expect(matchFiles([F("S01E02.ar.srt")], pair, opts)[0].status).toBe("has");
  });

  it("asks for a language it can't tell", () => {
    expect(matchFiles([F("S01E02.srt")], two, opts)[0].status).toBe("lang");
    expect(matchFiles([F("S01E02.srt")], two, { ...opts, fallback: "ar" })[0]).toMatchObject({ status: "send", lang: "ar" });
    expect(matchFiles([F("S01E02.srt", { textLang: "en" })], two, { ...opts, fallback: "ar" })[0].lang).toBe("en");
    expect(matchFiles([F("Anything at all.ar.srt")], [{ key: "movie", label: "Paper Lanterns", hasFile: true, file: "Paper Lanterns.mkv", has: [], files: [] }], opts)[0].status).toBe("send");
  });
});
