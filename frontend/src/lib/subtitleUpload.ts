// Which video, and which language, a subtitle file is for. It's read from the file's name, and from its text when the name doesn't say.

export const SUBTITLE_FILES = [".srt", ".ass", ".ssa", ".sub", ".smi", ".txt", ".mpl"]; // what Bazarr takes

export interface UploadLang { code: string; code3?: string | null; name: string; enabled: boolean }
/** An episode or movie a subtitle can go to. `has` and `files` are variants: "ar", "ar:hi" or "ar:forced". */
export interface Video {
  key: string; label: string; title?: string | null; season?: number; episode?: number; absolute?: number | null;
  hasFile: boolean; file: string | null; has: string[]; files: string[];
}
export interface NameInfo { stem: string; lang: string | null; hint: string | null; forced: boolean; hi: boolean; ep: { season: number | null; episode: number } | null }
/** How to read a number without a season: as an episode of that season, or counted through the whole show. */
export type Numbering = number | "absolute" | null;
/** One chosen file. `video` and `lang` are what the person picked, `pick` says which of two files for the same place they prefer. */
export interface SubFile { id: number; name: string; info: NameInfo; textLang: string | null; video?: string; lang?: string; pick?: number }

export type Status = "send" | "season" | "video" | "lang" | "off-disk" | "has" | "twin";
export interface Match { file: SubFile; status: Status; video: Video | null; lang: string | null; byName: boolean; replaces: boolean; twin?: string }

export const baseName = (p: string) => p.split(/[\\/]/).pop() ?? p;
export const extOf = (name: string) => /\.[^.]+$/.exec(name)?.[0].toLowerCase() ?? "";
export const isSubtitle = (name: string) => SUBTITLE_FILES.includes(extOf(name));
const stemOf = (name: string) => baseName(name).replace(/\.[^.]+$/, "");
const plain = (s: string) => s.normalize("NFKC").toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();
export const langOf = (variant: string) => variant.split(":")[0];

// ---- language ---------------------------------------------------------------------------------------------------
/** Codes and names files use that Bazarr's own list doesn't have. */
const ALSO: Record<string, string> = {
  fre: "fr", ger: "de", dut: "nl", chi: "zh", chs: "zh", cht: "zt", gre: "el", per: "fa", cze: "cs", rum: "ro", slo: "sk", ice: "is", alb: "sq", arm: "hy", geo: "ka", mac: "mk", may: "ms", bur: "my", baq: "eu", wel: "cy",
  "pt-br": "pb", "zh-tw": "zt", "zh-hant": "zt", "zh-hk": "zt", "zh-cn": "zh", "zh-hans": "zh", brazilian: "pb", farsi: "fa", "عربي": "ar", "العربية": "ar", "عربى": "ar",
};
/** Codes that are words too: only a language when it's one this library uses. */
const WORDS = new Set(["is", "it", "no", "so", "to", "am", "as", "be", "he", "my", "or", "se", "an", "her", "run", "sun", "est", "tam", "sin", "mon", "war"]);

export function langReader(langs: UploadLang[], used: string[]) {
  const by = new Map<string, string>(), names: [string, string][] = [];
  const known = new Set(langs.map((l) => l.code));
  for (const [k, code] of Object.entries(ALSO)) if (known.has(code)) by.set(k, code);
  for (const l of langs) {
    const name = l.name.toLowerCase();
    for (const k of [l.code, l.code3?.toLowerCase(), name]) if (k) by.set(k, l.code);
    if (name.length > 4) names.push([name, l.code]);
  }
  const read = (raw: string): string | null => {
    const t = raw.toLowerCase();
    if (raw.length <= 3 && /^[A-Z][a-z]+$/.test(raw)) return null; // "It" is a word, "it" and "IT" can be Italian
    const code = by.get(t) ?? (/^[a-z]{2,3}-[a-z]{2,4}$/.test(t) ? by.get(t.split("-")[0]) : undefined) ?? null;
    return code && WORDS.has(t) && !used.includes(code) ? null : code;
  };
  return { read, names };
}
export type LangReader = ReturnType<typeof langReader>;

const LAST = /^(?:(.*?)[\s._\-[\](){}]+)?([\p{L}\p{M}]+(?:-[\p{L}]{2,4})?)[\])}\s]*$/u;
/** Takes ".ar", ".en.sdh" or " [Arabic]" off the end of a name. */
function endOf(stem: string, r: LangReader): Pick<NameInfo, "lang" | "forced" | "hi"> & { rest: string } {
  const out = { lang: null as string | null, forced: false, hi: false, rest: stem };
  for (;;) {
    const m = LAST.exec(out.rest);
    if (!m) return out;
    let before = m[1] ?? "", word = m[2];
    if (word.includes("-") && !r.read(word)) { const cut = word.lastIndexOf("-"); before += (before ? "." : "") + word.slice(0, cut); word = word.slice(cut + 1); }
    const t = word.toLowerCase();
    // ".en.hi" is English for the hard of hearing, ".hi" alone is Hindi
    const flag = t === "forced" ? "forced" : ["sdh", "cc"].includes(t) || (t === "hi" && !out.lang && !!r.read(LAST.exec(before)?.[2] ?? "")) ? "hi" : null;
    if (flag) out[flag] = true;
    else if (!out.lang && r.read(word)) out.lang = r.read(word);
    else return out;
    out.rest = before;
  }
}

const SCRIPTS: [RegExp, string[]][] = [
  [/\p{Script=Arabic}/gu, ["ar", "fa", "ur", "ps", "ug"]], [/\p{Script=Hebrew}/gu, ["he", "yi"]], [/\p{Script=Cyrillic}/gu, ["ru", "uk", "bg", "sr", "mk", "be", "kk", "mn"]],
  [/\p{Script=Greek}/gu, ["el"]], [/\p{Script=Hangul}/gu, ["ko"]], [/[\p{Script=Hiragana}\p{Script=Katakana}]/gu, ["ja"]], [/\p{Script=Han}/gu, ["zh", "zt"]],
  [/\p{Script=Thai}/gu, ["th"]], [/\p{Script=Devanagari}/gu, ["hi", "mr", "ne"]], [/\p{Script=Bengali}/gu, ["bn"]], [/\p{Script=Tamil}/gu, ["ta"]], [/\p{Script=Telugu}/gu, ["te"]],
];
const ENGLISH = /\b(?:the|you|and|is|that|what)\b/gi;
/** The language of a subtitle's text, when its letters leave only one of the languages to choose from. English is told by its words. */
export function textLang(text: string, offered: string[]): string | null {
  const words = text.replace(/<[^>]*>|\{[^}]*\}/g, " ").replace(/^.*-->.*$/gm, " ");
  const latin = words.match(/\p{Script=Latin}/gu)?.length ?? 0;
  const [n, codes] = SCRIPTS.map(([re, c]) => [words.match(re)?.length ?? 0, c] as const).reduce((a, b) => (b[0] > a[0] ? b : a));
  if (n >= 20 && n > latin / 2) { // names and tags are often in Latin letters
    const fit = offered.filter((c) => codes.includes(c));
    return fit.length === 1 ? fit[0] : null;
  }
  return latin >= 60 && offered.includes("en") && (words.match(ENGLISH)?.length ?? 0) / words.split(/\s+/).length > 0.06 ? "en" : null;
}

/** The start of a file as text, or null when it's in an old encoding that can't be told apart. */
export async function readStart(f: Blob): Promise<string | null> {
  try {
    const b = new Uint8Array(await f.slice(0, 48_000).arrayBuffer());
    const utf16 = b[0] === 0xff && b[1] === 0xfe ? "utf-16le" : b[0] === 0xfe && b[1] === 0xff ? "utf-16be" : null;
    return new TextDecoder(utf16 ?? "utf-8", { fatal: true }).decode(b, { stream: true });
  } catch { return null; }
}

// ---- episode ----------------------------------------------------------------------------------------------------
const digits = (s: string) => s.replace(/[٠-٩]/g, (d) => String(d.charCodeAt(0) - 0x660)).replace(/[۰-۹]/g, (d) => String(d.charCodeAt(0) - 0x6f0));
const BOTH = [
  /(?<![a-z0-9])s(\d{1,3})[ ._-]*e(?:p(?:isode)?)?[ ._-]*(\d{1,4})/i,
  /(?<![a-z0-9.])(\d{1,2})x(\d{1,3})(?![a-z0-9])/i,
  /season[ ._-]*(\d{1,3})(?!\d).*?(?<![a-z])(?:episode|ep|e)[ ._-]*(\d{1,4})/i,
  /(?<![a-z0-9])s(\d{1,2})[ ._-]+(\d{1,3})(?![\dpi])/i,
  /الموسم[ ._-]*(\d{1,3})(?!\d).*?الحلقة[ ._-]*(\d{1,4})/,
];
const ONE = /(?:(?<![a-z])(?:episode|ep|e)|الحلقة|حلقة|#)[ ._-]*(\d{1,4})(?!\d)/i;
const NOISE = /\[[0-9a-f]{8}\]|\b\d{3,4}[pi]\b|\b\d{3,4}x\d{3,4}\b|\b[xh][ .]?26[45]\b|\b(?:8|10|12)[ -]?bits?\b|\b(?:dd|ddp|aac|ac3|dts)?[257]\.[01]\b|\b(?:19|20)\d{2}\b/gi;

export function parseEpisode(name: string, title = ""): NameInfo["ep"] {
  const s = digits(name);
  for (const re of BOTH) { const m = re.exec(s); if (m) return { season: +m[1], episode: +m[2] }; }
  const one = ONE.exec(s);
  if (one) return { season: null, episode: +one[1] };
  // only a number: "Show - 07 [1080p]", "07"
  let rest = s.replace(NOISE, " ").replace(/_/g, " ");
  const t = plain(title);
  if (t && plain(rest).startsWith(t)) rest = plain(rest).slice(t.length); // the show's own name can have a number in it
  const dash = /[-–][ ._]*(\d{1,4})(?:v\d)?(?![\p{L}\d])/u.exec(rest);
  if (dash) return { season: null, episode: +dash[1] };
  const all = [...rest.matchAll(/(?<![\p{L}\d])(\d{1,4})(?:v\d)?(?![\p{L}\d])/gu)];
  return all.length === 1 ? { season: null, episode: +all[0][1] } : null;
}

export function readName(name: string, r: LangReader, title = ""): NameInfo {
  const { rest, ...end } = endOf(stemOf(name), r);
  // a language further in can be the audio's ("2019.FRENCH.1080p"), so it only counts when nothing else tells
  const mark = BOTH[0].exec(rest) ?? /(?:19|20)\d{2}/.exec(rest);
  const after = mark ? ` ${plain(rest.slice(mark.index))} ` : "";
  return { stem: rest || stemOf(name), ...end, hint: r.names.find(([n]) => after.includes(` ${n} `))?.[1] ?? null, ep: parseEpisode(rest, title) };
}

// ---- putting them together ----------------------------------------------------------------------------------------
const alike = (a: string, b: string) => { const A = new Set(plain(a).split(" ")); return plain(b).split(" ").filter((w) => A.has(w)).length; };

function videoFor(f: SubFile, videos: Video[], numbering: Numbering): { video: Video | null; byName: boolean; why?: Status } {
  if (f.video) return { video: videos.find((v) => v.key === f.video) ?? null, byName: false };
  if (videos.length === 1 && videos[0].episode == null) return { video: videos[0], byName: false }; // a movie
  const stem = plain(f.info.stem);
  const named = videos.find((v) => v.hasFile && v.file && plain(stemOf(v.file)) === stem);
  if (named) return { video: named, byName: true };
  const ep = f.info.ep;
  if (!ep) return { video: null, byName: false, why: "video" };
  const seasons = [...new Set(videos.map((v) => v.season).filter((s): s is number => !!s))];
  const season = ep.season ?? (seasons.length === 1 ? seasons[0] : numbering);
  if (season == null) return { video: null, byName: false, why: "season" };
  const video = videos.find((v) => (season === "absolute" ? !!v.season && v.absolute === ep.episode : v.season === season && v.episode === ep.episode)) ?? null;
  return { video, byName: false, why: video ? undefined : "video" };
}

/** Two episodes can be in one file, and then there's one subtitle for both: what one of them has, the other has too. */
export function shareFiles(videos: Video[]): Video[] {
  const by = new Map<string, Video[]>();
  for (const v of videos) if (v.file) by.set(v.file, [...(by.get(v.file) ?? []), v]);
  const all = (v: Video, k: "has" | "files") => [...new Set((by.get(v.file ?? "") ?? [v]).flatMap((x) => x[k]))];
  return videos.map((v) => ((by.get(v.file ?? "")?.length ?? 0) > 1 ? { ...v, has: all(v, "has"), files: all(v, "files") } : v));
}

/** What was sent already, so another file for the same place isn't sent over it. */
export interface Sent { video: Video; lang: string; name: string }

/** Where every file goes, and which ones stay behind and why. Of several files for one place only the best one is sent. */
export function matchFiles(files: SubFile[], videos: Video[], o: { onlyMissing: boolean; numbering: Numbering; fallback: string | null; sent?: Sent[] }): Match[] {
  const out = files.map((file): Match => {
    const { video, byName, why } = videoFor(file, videos, o.numbering);
    const code = file.info.lang ?? file.textLang ?? file.info.hint;
    const lang = file.lang ?? (code ? code + (file.info.forced ? ":forced" : file.info.hi ? ":hi" : "") : o.fallback);
    const m: Match = { file, video, lang, byName, status: "send", replaces: false };
    if (why || !video) m.status = why ?? "video";
    else if (!video.hasFile) m.status = "off-disk";
    else if (!lang) m.status = "lang";
    else if (o.onlyMissing && video.has.includes(lang)) m.status = "has";
    else m.replaces = video.files.includes(lang);
    return m;
  });
  const best = new Map<string, Match>();
  const place = (m: { video: Video | null; lang: string | null }) => `${m.video!.file ?? m.video!.key}|${o.onlyMissing ? m.lang!.replace(/:hi$/, "") : m.lang}`;
  const taken = new Map((o.sent ?? []).map((s) => [place(s), s.name]));
  for (const m of out) if (m.status === "send" && !m.file.pick && taken.has(place(m))) { m.status = "twin"; m.twin = taken.get(place(m)); }
  const score = (m: Match) => [m.file.pick ?? 0, m.byName ? 1 : 0, alike(baseName(m.video!.file ?? ""), m.file.info.stem), m.lang!.endsWith(":hi") ? 0 : 1];
  const beats = (a: Match, b: Match) => { const x = score(a), y = score(b), i = x.findIndex((n, k) => n !== y[k]); return i >= 0 && x[i] > y[i]; };
  for (const m of out) if (m.status === "send") { const k = place(m), b = best.get(k); if (!b || beats(m, b)) best.set(k, m); }
  for (const m of out) if (m.status === "send") { const b = best.get(place(m))!; if (b !== m) { m.status = "twin"; m.twin = b.file.name; } }
  return out;
}
