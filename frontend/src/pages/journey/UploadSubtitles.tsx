import { Fragment, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Captions, CircleAlert, CircleCheck, CircleMinus, Film, LoaderCircle, Upload, X, type LucideIcon } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { appErr, useApp } from "@/lib/apps";
import type { Coverage } from "@/lib/journey";
import {
  baseName, isSubtitle, langOf, langReader, matchFiles, readName, readStart, shareFiles, SUBTITLE_FILES, textLang,
  type Match, type Numbering, type SubFile, type UploadLang, type Video,
} from "@/lib/subtitleUpload";
import type { Integration } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Combobox } from "@/components/ui/combobox";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { cn } from "@/lib/utils";
import { Note } from "./DeleteTitle";

type Result = { state: "sending" } | { state: "failed"; error: string } | { state: "skipped" } | { state: "sent"; at: number; video: Video; lang: string; replaced: boolean };
interface Item extends SubFile { blob: File }

const isOver = (r: Result | undefined) => r?.state === "sent" || r?.state === "skipped";
const WAIT_MS = 90_000; // Bazarr saves in the background: how long to look for the subtitle before saying it isn't there
const count = (n: number, one = "subtitle") => `${n} ${one}${n === 1 ? "" : "s"}`;
/** An app that's gone or refuses won't take the next file either. */
const hopeless = (e: unknown) => {
  const d = e instanceof ApiError ? (e.body as { detail?: { kind?: string } } | undefined)?.detail : null;
  return !(e instanceof ApiError) || [401, 403, 409].includes(e.status) || ["unreachable", "auth", "tls"].includes(d?.kind ?? "");
};

/** Give Bazarr many subtitle files at once. Each one is matched to its video first, and nothing is sent before it's confirmed. */
export function UploadSubtitlesDialog({ bazarr, cov, kind, itemId, title, videos: all, onClose }: {
  bazarr: Integration; cov: Coverage; kind: "movie" | "series"; itemId: number; title: string; videos: Omit<Video, "has" | "files">[]; onClose: () => void;
}) {
  const qc = useQueryClient();
  const known = useApp<UploadLang[]>(bazarr.id, "subtitles/languages");
  const [items, setItems] = useState<Item[]>([]);
  const [results, setResults] = useState<Record<number, Result>>({});
  const [refused, setRefused] = useState<string[]>([]);
  const [onlyMissing, setOnlyMissing] = useState(true);
  const [numbering, setNumbering] = useState<Numbering>(null);
  const [fallback, setFallback] = useState<string | null>(null);
  const [over, setOver] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [sending, setSending] = useState<{ done: number; of: number } | null>(null);
  const [trouble, setTrouble] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const next = useRef(1), stop = useRef(false);
  useEffect(() => { stop.current = false; return () => { stop.current = true; }; }, []);

  const videos = useMemo<Video[]>(() => shareFiles(all.map((v) => ({ ...v, has: cov.items[v.key]?.has ?? [], files: cov.items[v.key]?.files ?? [] }))), [all, cov]);
  // the languages this title uses first, then the others that are turned on in Bazarr
  const offered = useMemo(() => {
    const own = cov.languages.map((l) => ({ code: l.code.toLowerCase(), name: l.name }));
    return [...own, ...(known.data ?? []).filter((l) => l.enabled && !own.some((o) => o.code === l.code))].map(({ code, name }) => ({ code, name }));
  }, [cov, known.data]);
  const reader = useMemo(() => langReader(known.data?.length ? known.data : offered.map((l) => ({ ...l, enabled: true })), offered.map((l) => l.code)), [known.data, offered]);
  const files = useMemo<Item[]>(() => items.map((f) => ({ ...f, info: readName(f.name, reader, title) })), [items, reader, title]);
  const nameOf = (variant: string) => {
    const [code, flag] = variant.split(":"), l = offered.find((x) => x.code === code) ?? known.data?.find((x) => x.code === code);
    return `${l?.name ?? code}${flag === "hi" ? " (HI)" : flag === "forced" ? " (forced)" : ""}`;
  };

  const add = async (list: File[]) => {
    const good = list.filter((f) => isSubtitle(f.name));
    setRefused(list.filter((f) => !isSubtitle(f.name)).map((f) => f.name));
    const codes = offered.map((l) => l.code);
    const fresh = await Promise.all(good.map(async (blob): Promise<Item> => ({
      id: next.current++, name: blob.name, blob, info: readName(blob.name, reader, title), textLang: await readStart(blob).then((t) => (t ? textLang(t, codes) : null)) })));
    const same = (a: Item, b: Item) => a.name === b.name && a.blob.size === b.blob.size && a.blob.lastModified === b.blob.lastModified;
    setItems((cur) => [...cur, ...fresh.filter((f) => !cur.some((c) => same(c, f)))].sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true })));
  };
  const edit = (id: number, patch: Partial<Item>) => { setItems((cur) => cur.map((f) => (f.id === id ? { ...f, ...patch } : f))); setResults(({ [id]: _old, ...rest }) => rest); };

  const matches = useMemo(() => matchFiles(files.filter((f) => !isOver(results[f.id])), videos, { onlyMissing, numbering, fallback,
    sent: files.flatMap((f) => { const r = results[f.id]; return r?.state === "sent" ? [{ video: r.video, lang: r.lang, name: f.name }] : []; }) }), [files, videos, onlyMissing, numbering, fallback, results]);
  const ask = matches.filter((m) => ["season", "video", "lang"].includes(m.status));
  const go = matches.filter((m) => m.status === "send");
  const left = matches.filter((m) => ["has", "twin", "off-disk"].includes(m.status));
  const replaced = go.filter((m) => m.replaces).length;
  const skippable = matches.filter((m) => m.video && m.lang && m.video.has.includes(m.lang)).length;
  const sent = files.filter((f) => isOver(results[f.id]));

  // look until Bazarr lists what it was given
  const landed = (r: Result | undefined) => r?.state === "sent" && !!cov.items[r.video.key]?.files?.includes(r.lang);
  const [, tick] = useState(0);
  const waiting = Object.values(results).some((r) => r.state === "sent" && !r.replaced && !landed(r) && Date.now() - r.at < WAIT_MS);
  useEffect(() => {
    if (!waiting) return;
    const t = setInterval(() => { tick((n) => n + 1); void qc.invalidateQueries({ queryKey: ["journey-coverage", kind] }); }, 4000);
    return () => clearInterval(t);
  }, [waiting, qc, kind]);

  const send = async () => {
    const batch = go;
    setConfirm(false); setTrouble(null); stop.current = false;
    for (const [i, m] of batch.entries()) {
      if (stop.current) break;
      const f = m.file as Item, v = m.video!, lang = m.lang!, [code, flag] = lang.split(":");
      setSending({ done: i, of: batch.length });
      setResults((r) => ({ ...r, [f.id]: { state: "sending" } }));
      const body = new FormData();
      const say: Record<string, string> = {
        kind: kind === "movie" ? "movie" : "episode", id: String(cov.items[v.key]?.bazarr_id ?? ""), language: code, forced: String(flag === "forced"), hi: String(flag === "hi"),
        video: v.file ? baseName(v.file) : "", only_missing: String(onlyMissing), title: kind === "movie" ? title : `${title} ${v.label}`, ...(kind === "series" ? { series_id: String(itemId) } : {}),
      };
      for (const [k, x] of Object.entries(say)) body.append(k, x);
      body.append("file", f.blob, f.name);
      try {
        if (!cov.items[v.key]?.bazarr_id) throw new ApiError(422, `${bazarr.name} doesn't know this ${kind === "movie" ? "movie" : "episode"} yet. It learns about new files on its next sync`);
        const r = await api<{ sent: boolean }>(`/api/apps/${bazarr.id}/subtitles/upload`, { method: "POST", body });
        setResults((x) => ({ ...x, [f.id]: r.sent ? { state: "sent", at: Date.now(), video: v, lang, replaced: m.replaces } : { state: "skipped" } }));
      } catch (e) {
        setResults((x) => ({ ...x, [f.id]: { state: "failed", error: appErr(e) } }));
        if (hopeless(e)) { setTrouble(`Stopped, because ${bazarr.name} can't take any more right now: ${appErr(e)}`); break; }
      }
    }
    setSending(null);
    for (const k of [["journey-coverage"], ["timeline"], ["activity"], ["app", bazarr.id]]) void qc.invalidateQueries({ queryKey: k });
  };

  const videoOptions = videos.filter((v) => v.hasFile).map((v) => ({ value: v.key, label: `${v.label}${v.title ? ` · ${v.title}` : ""}`, hint: v.has.length ? [...new Set(v.has.map(langOf))].join(" ") : undefined }));
  const seasons = [...new Map(videos.filter((v) => v.season).map((v) => [v.season!, videos.filter((x) => x.season === v.season).length])).entries()];
  const row = (m: Match) => {
    const f = m.file as Item, r = results[f.id];
    return (
      <Row key={f.id} m={m} busy={r?.state === "sending"} disabled={!!sending} movie={kind === "movie"} error={r?.state === "failed" ? r.error : undefined} nameOf={nameOf}
        video={kind === "series" && <Combobox label={`Episode for ${f.name}`} className="w-full sm:w-40" options={videoOptions} value={m.video?.hasFile ? [m.video.key] : []} placeholder="Which episode?"
          invalid={["season", "video", "off-disk"].includes(m.status)} onChange={([v]) => edit(f.id, { video: v })} />}
        lang={<LangSelect label={`Language of ${f.name}`} offered={offered} value={m.lang} nameOf={nameOf} invalid={m.status === "lang"} disabled={!!sending} onChange={(lang) => edit(f.id, { lang: lang ?? undefined })} />}
        onPick={m.status === "twin" && !(onlyMissing && sent.some((x) => x.name === m.twin)) ? () => edit(f.id, { pick: next.current++ }) : undefined}
        onRemove={() => setItems((cur) => cur.filter((x) => x.id !== f.id))} />
    );
  };
  const noSeason = matches.some((m) => m.status === "season") || numbering != null;
  const noLang = matches.some((m) => m.status === "lang") || fallback != null;

  return (
    <Dialog open onOpenChange={(o) => !o && !sending && onClose()}>
      <DialogContent className="max-w-3xl" title={`Upload subtitles for ${title}`} hideClose={!!sending}
        description={kind === "movie" ? `Pick the files, in as many languages as you like. ${bazarr.name} saves them next to the movie.` : `Pick the files of an episode, a season or the whole show. Each one is matched to its episode, and ${bazarr.name} saves it next to the video.`}
        onDragOver={(e) => { e.preventDefault(); if (!sending) setOver(true); }} onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node)) setOver(false); }}
        onDrop={(e) => { e.preventDefault(); setOver(false); if (!sending) void add([...e.dataTransfer.files]); }}>
        <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-6 py-4 scrollbar-thin">
          <div className={cn("flex shrink-0 flex-wrap items-center justify-center gap-x-3 gap-y-2 rounded-xl border border-dashed text-sm text-muted transition-colors", over ? "border-fg/40 bg-fg/[0.06]" : "border-border-strong", files.length ? "px-3 py-2.5" : "flex-col px-4 py-10 text-center")}>
            {!files.length && <Captions className="size-6 text-faint" />}
            <Button size="sm" onClick={() => input.current?.click()} disabled={!!sending}><Upload /> {files.length ? "Add more files" : "Choose subtitle files"}</Button>
            <span>or drop them here{!files.length && <span className="block text-xs text-faint">{SUBTITLE_FILES.join(", ")}</span>}</span>
            <input ref={input} type="file" multiple hidden accept={SUBTITLE_FILES.join(",")} aria-label="Subtitle files" onChange={(e) => { void add([...(e.target.files ?? [])]); e.target.value = ""; }} />
          </div>
          {refused.length > 0 && <Note>{refused.slice(0, 3).join(", ")}{refused.length > 3 ? ` and ${refused.length - 3} more` : ""} left out: {bazarr.name} only takes text subtitles ({SUBTITLE_FILES.join(", ")}). Unpack archives first.</Note>}
          {trouble && <Note>{trouble}</Note>}

          {files.length > 0 && (
            <div className="shrink-0 divide-y divide-border rounded-xl border border-border">
              <Option id="up-missing" title="Only send what's missing" text={onlyMissing
                ? (skippable ? `Leaves out ${count(skippable)}, because the ${kind === "movie" ? "movie" : "episode"} already has that language.` : `Never touches a subtitle that's already there.`)
                : "Sends every file. A subtitle that's already there in the same language is replaced."}>
                <Switch id="up-missing" checked={onlyMissing} disabled={!!sending} onCheckedChange={setOnlyMissing} />
              </Option>
              {noSeason && (
                <Option id="up-season" title="Files without a season" text="Their names only have an episode number.">
                  <Select id="up-season" className="w-56" value={numbering ?? ""} disabled={!!sending} onChange={(e) => setNumbering(e.target.value === "absolute" ? "absolute" : e.target.value ? +e.target.value : null)}>
                    <option value="">Which season?</option>
                    {seasons.map(([s, n]) => <option key={s} value={s}>Season {s} ({count(n, "episode")})</option>)}
                    {videos.some((v) => v.absolute) && <option value="absolute">Counted through the whole show</option>}
                  </Select>
                </Option>
              )}
              {noLang && (
                <Option id="up-lang" title="Files without a language" text="Neither the name nor the text says which one.">
                  <LangSelect id="up-lang" label="Files without a language" className="w-56" offered={offered} value={fallback} nameOf={nameOf} disabled={!!sending} onChange={setFallback} />
                </Option>
              )}
            </div>
          )}

          <Group title="Needs your choice" n={ask.length}>{ask.map(row)}</Group>
          <Group title={sending ? "Sending" : "Will be sent"} n={go.length}>{go.map(row)}</Group>
          <Group title="Left out" n={left.length}>{left.map(row)}</Group>
          <Group title={`Given to ${bazarr.name}`} n={sent.length}>
            {sent.map((f) => {
              const r = results[f.id], ok = landed(r), late = r?.state === "sent" && Date.now() - r.at >= WAIT_MS;
              const what = r?.state === "sent" ? `${kind === "movie" ? "" : `${r.video.label} · `}${nameOf(r.lang)}` : "";
              return r?.state === "skipped" ? <Line key={f.id} icon={CircleMinus} name={f.name} text={`Not sent: there's one by now`} />
                : r?.state === "sent" && r.replaced ? <Line key={f.id} icon={CircleCheck} tone="ok" name={f.name} text={`${what} · sent, replaces the old one`} />
                : ok ? <Line key={f.id} icon={CircleCheck} tone="ok" name={f.name} text={`${what} · added`} />
                : late ? <Line key={f.id} icon={CircleAlert} tone="warn" name={f.name} text={`${what} · sent, but ${bazarr.name} doesn't list it yet. If it stays away, its log says why.`} />
                : <Line key={f.id} icon={LoaderCircle} spin name={f.name} text={`${what} · sent, ${bazarr.name} is adding it…`} />;
            })}
          </Group>
        </div>
        <div className="flex flex-wrap items-center justify-end gap-3 border-t border-border px-6 py-4">
          <p className="me-auto text-sm text-muted" role="status">
            {sending ? `Sending ${sending.done + 1} of ${sending.of}…` : ask.length > 0 ? `${ask.length} ${ask.length === 1 ? "needs" : "need"} your choice first, or ${ask.length === 1 ? "it stays" : "they stay"} behind` : ""}
          </p>
          {sending ? <Button variant="ghost" onClick={() => { stop.current = true; }}>Stop after this one</Button> : <Button variant="ghost" onClick={onClose}>{sent.length ? "Close" : "Cancel"}</Button>}
          {(go.length > 0 || !sent.length) && (
            <Button variant="primary" disabled={!go.length || !!sending} onClick={() => (replaced ? setConfirm(true) : void send())}>
              {sending ? <LoaderCircle className="animate-spin" /> : <Upload />} {sending ? "Sending…" : go.length ? `Send ${count(go.length)}` : "Send"}
            </Button>
          )}
        </div>
        {confirm && (
          <ConfirmDialog open onOpenChange={setConfirm} destructive title={`Replace ${count(replaced)}?`} confirmLabel={`Replace ${replaced === 1 ? "it" : "them"}`} onConfirm={() => void send()}
            description={`${replaced === go.length ? (replaced === 1 ? "The file takes" : "All of these take") : `${replaced} of the ${go.length} files ${replaced === 1 ? "takes" : "take"}`} the place of a subtitle that's there now. The old ${replaced === 1 ? "one is" : "ones are"} gone after that.`} />
        )}
      </DialogContent>
    </Dialog>
  );
}

function Option({ id, title, text, children }: { id: string; title: string; text: string; children: ReactNode }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 p-3">
      <div className="min-w-0 flex-1 basis-56"><Label htmlFor={id}>{title}</Label><p className="text-xs text-faint">{text}</p></div>
      {children}
    </div>
  );
}

function Group({ title, n, children }: { title: string; n: number; children: ReactNode }) {
  if (!n) return null;
  return (
    <section className="shrink-0">
      <h3 className="mb-1.5 text-xs font-medium text-faint">{title} · {n}</h3>
      <ul className="divide-y divide-border rounded-xl border border-border" aria-label={title}>{children}</ul>
    </section>
  );
}

/** Release names have no spaces: let them break after a dot instead of in the middle of a word. */
export const FileName = ({ name }: { name: string }) => <>{name.split(/(?<=[._])/).map((p, i) => <Fragment key={i}>{p}<wbr /></Fragment>)}</>;

const TONE = { ok: "text-ok", warn: "text-warn", err: "text-err", muted: "text-faint" };

function Line({ icon: Icon, tone = "muted", spin, name, text }: { icon: LucideIcon; tone?: keyof typeof TONE; spin?: boolean; name: string; text: string }) {
  return (
    <li className="flex items-start gap-3 px-3 py-2 text-sm">
      <Icon className={cn("mt-0.5 size-4 shrink-0", TONE[tone], spin && "animate-spin")} />
      <div className="min-w-0 flex-1"><p className="[overflow-wrap:anywhere]"><FileName name={name} /></p><p className={cn("text-xs", tone === "warn" ? "text-warn" : "text-muted")}>{text}</p></div>
    </li>
  );
}

function why(m: Match, movie: boolean, nameOf: (v: string) => string): string {
  const ep = m.file.info.ep;
  switch (m.status) {
    case "season": return `Episode ${ep?.episode}, but of which season?`;
    case "video": return ep && !m.file.video ? `The name says ${ep.season == null ? "" : `season ${ep.season}, `}episode ${ep.episode}, and the show has no such episode` : "The name doesn't say which episode it's for";
    case "lang": return "Which language is it?";
    case "off-disk": return `${m.video?.label} isn't on disk`;
    case "has": return `${movie ? "The movie" : m.video?.label} already has ${nameOf(langOf(m.lang!))}`;
    case "twin": return `${m.twin} is for the same video and language`;
    default: return m.replaces ? `Replaces the ${nameOf(m.lang!)} subtitle that's there` : "";
  }
}

/** One file, the video it goes to, and its language, both of which can be corrected. */
function Row({ m, movie, video, lang, busy, disabled, error, nameOf, onPick, onRemove }: {
  m: Match; movie: boolean; video: ReactNode; lang: ReactNode; busy: boolean; disabled: boolean; error?: string; nameOf: (v: string) => string; onPick?: () => void; onRemove: () => void;
}) {
  const note = why(m, movie, nameOf), warn = ["season", "video", "lang"].includes(m.status) || (m.status === "send" && m.replaces);
  const goes = m.status === "send" || m.status === "lang";
  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-2 px-3 py-2 text-sm">
      <div className="min-w-0 flex-1 basis-56">
        <p className={cn("[overflow-wrap:anywhere]", ["has", "twin", "off-disk"].includes(m.status) && "text-muted")}><FileName name={m.file.name} /></p>
        {goes && m.video?.file && <p className="mt-0.5 flex items-start gap-1.5 text-xs text-muted"><Film className="mt-px size-3.5 shrink-0" aria-label="Goes with" /><span className="[overflow-wrap:anywhere]"><FileName name={baseName(m.video.file)} /></span></p>}
        {note && <p className={cn("mt-0.5 text-xs", warn ? "text-warn" : "text-faint")}>{note}{onPick && <> · <button type="button" className="text-fg underline underline-offset-2" disabled={disabled} onClick={onPick}>Use this one instead</button></>}</p>}
        {error && <p role="alert" className="mt-0.5 text-xs text-err">Not sent: {error}</p>}
      </div>
      <div className={cn("flex w-full items-center gap-2 sm:w-auto", disabled && "pointer-events-none opacity-60")}>
        {video}
        {lang}
        {busy ? <span className="grid size-8 shrink-0 place-items-center"><LoaderCircle className="size-4 animate-spin text-muted" aria-label="Sending" /></span>
          : <Button size="icon-sm" variant="ghost" className="shrink-0" onClick={onRemove} disabled={disabled} aria-label={`Leave out ${m.file.name}`}><X /></Button>}
      </div>
    </li>
  );
}

function LangSelect({ id, label, offered, value, nameOf, invalid, disabled, className, onChange }: {
  id?: string; label: string; offered: { code: string; name: string }[]; value: string | null; nameOf: (v: string) => string; invalid?: boolean; disabled?: boolean; className?: string; onChange: (v: string | null) => void;
}) {
  const kinds = [["", offered], ["For the hard of hearing", offered.map((l) => ({ ...l, code: `${l.code}:hi` }))], ["Forced (foreign parts only)", offered.map((l) => ({ ...l, code: `${l.code}:forced` }))]] as const;
  const listed = !value || offered.some((l) => l.code === langOf(value));
  return (
    <Select id={id} aria-label={id ? undefined : label} aria-invalid={invalid || undefined} disabled={disabled} value={value ?? ""} onChange={(e) => onChange(e.target.value || null)}
      className={cn("h-8 w-full rounded-lg px-2 text-[13px] sm:w-32", !value && "text-faint", invalid && "border-err/60", className)}>
      <option value="">Language?</option>
      {!listed && <option value={value}>{nameOf(value)}</option>}
      {kinds.map(([group, ls]) => (group ? <optgroup key={group} label={group}>{ls.map((l) => <option key={l.code} value={l.code}>{nameOf(l.code)}</option>)}</optgroup> : ls.map((l) => <option key={l.code} value={l.code}>{l.name}</option>)))}
    </Select>
  );
}
