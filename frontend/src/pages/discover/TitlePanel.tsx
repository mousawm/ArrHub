import { useState } from "react";
import { Link } from "react-router-dom";
import { ExternalLink, GitCommitHorizontal, Loader2, Plus, RefreshCw, SlidersHorizontal, Star, TriangleAlert } from "lucide-react";
import { titleParam, useChoices, useDiscoverState, useRequestTitle, useTitle, type Kind, type TitleDetail } from "@/lib/discover";
import { timelineHref } from "@/lib/crossapp";
import { appErr } from "@/lib/apps";
import { EmptyState } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Chip } from "@/components/ui/chip";
import { Select } from "@/components/ui/select";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { cn, formatBytes } from "@/lib/utils";
import { AppErrors } from "@/components/Reasons";
import { Art, HavePill, KindIcon, useHave } from "./shared";


export function TitlePanel({ r, onClose, onOpen }: { r: { type: Kind; tmdb: number | null; tvdb: number | null } | null; onClose: () => void; onOpen: (param: string) => void }) {
  const q = useTitle(r);
  const t = q.data;
  return (
    <Dialog open={!!r} onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent side="end" title={t ? <>{t.title}{t.year ? <span className="font-normal text-faint"> ({t.year})</span> : null}</> : "Title details"}
        description={t ? [t.type === "series" ? "Show" : "Movie", t.runtime ? `${t.runtime} min` : null, ...t.genres.slice(0, 3)].filter(Boolean).join(" · ") : undefined}>
        {q.isError ? (
          <div className="p-6"><EmptyState icon={TriangleAlert} title="Couldn't load this title" action={<Button onClick={() => q.refetch()}><RefreshCw /> Retry</Button>}>{appErr(q.error)}</EmptyState></div>
        ) : !t ? (
          <div className="space-y-4 p-6"><Skeleton className="h-44 rounded-2xl" /><Skeleton className="h-24 rounded-2xl" /><Skeleton className="h-40 rounded-2xl" /></div>
        ) : <Body key={titleParam(t)} t={t} onOpen={onOpen} />}
      </DialogContent>
    </Dialog>
  );
}

function Body({ t, onOpen }: { t: TitleDetail; onOpen: (param: string) => void }) {
  const have = useHave(t);
  const target = useDiscoverState().data?.targets[t.type];
  const req = useRequestTitle();
  const [seasons, setSeasons] = useState<number[]>([]);
  const [options, setOptions] = useState(false);
  const direct = target?.via === "direct";
  const choices = useChoices(direct && options);
  const [appId, setAppId] = useState<number | null>(null);
  const [profile, setProfile] = useState("");
  const [root, setRoot] = useState("");
  const apps = (choices.data?.apps ?? []).filter((a) => a.kind === t.type);
  const app = apps.find((a) => a.id === (appId ?? target?.app?.id)) ?? apps[0];
  const follow = timelineHref(t.timeline);
  const pickSeason = (n: number) => setSeasons((s) => (s.includes(n) ? s.filter((x) => x !== n) : [...s, n]));
  const submit = () => req.mutate({ t, o: { seasons: seasons.length ? seasons : null, app: appId, profile_id: profile ? Number(profile) : null, root: root || null } });
  return (
    <>
      <div className="flex-1 space-y-6 overflow-y-auto px-6 py-5 scrollbar-thin">
        <div className="relative overflow-hidden rounded-2xl border border-border bg-bg-subtle">
          {t.backdrop && <div className="aspect-video"><Art src={t.backdrop} type={t.type} /></div>}
          <div className={cn("flex gap-4 p-4", t.backdrop && "absolute inset-x-0 bottom-0 items-end bg-gradient-to-t from-black/85 via-black/50 to-transparent pt-16 text-white")}>
            <div className="aspect-[2/3] w-20 shrink-0 overflow-hidden rounded-lg border border-border bg-bg-subtle"><Art src={t.poster} type={t.type} /></div>
            <div className="min-w-0 flex-1 space-y-1.5">
              <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
                {t.rating ? <span className="flex items-center gap-1 font-medium tabular"><Star aria-hidden className="size-4 text-warn" />{t.rating.toFixed(1)}<span className="sr-only"> out of 10</span></span> : null}
                {t.networks[0] && <span className="truncate opacity-90">{t.networks[0]}</span>}
              </p>
              {t.tagline && <p className="line-clamp-2 text-sm italic opacity-90">{t.tagline}</p>}
            </div>
          </div>
        </div>

        {(have || follow || t.trailer) && (
          <div className="flex flex-wrap items-center gap-2">
            {have && <><HavePill s={have} />{have.app && <span className="text-xs text-muted">{have.app.name}</span>}</>}
            {have && follow && <Button size="sm" variant="secondary" asChild><Link to={follow}><GitCommitHorizontal /> Follow it</Link></Button>}
            {t.trailer && <Button size="sm" variant="ghost" asChild><a href={t.trailer} target="_blank" rel="noreferrer"><ExternalLink /> Watch the trailer</a></Button>}
          </div>
        )}
        <AppErrors errors={t.errors} what="it may already be there." />
        <p className="text-sm leading-relaxed text-muted">{t.overview || "No description available."}</p>

        {!have && t.type === "series" && t.seasons.length > 1 && (
          <fieldset>
            <legend className="text-sm font-semibold">Seasons</legend>
            <div className="mt-2 flex flex-wrap gap-1.5">
              <Chip on={!seasons.length} onClick={() => setSeasons([])}>All seasons</Chip>
              {t.seasons.map((s) => (
                <Chip key={s.season} on={seasons.includes(s.season)} onClick={() => pickSeason(s.season)}>
                  Season {s.season}{s.episodes ? <span className="tabular text-faint"> · {s.episodes} ep</span> : null}
                </Chip>
              ))}
            </div>
          </fieldset>
        )}

        {!have && direct && !target.problem && (
          <div>
            <button type="button" onClick={() => setOptions((v) => !v)} aria-expanded={options} className="flex items-center gap-1.5 text-xs text-muted hover:text-fg"><SlidersHorizontal className="size-3.5" /> Quality and folder</button>
            {options && (choices.isLoading ? <Skeleton className="mt-3 h-24 rounded-xl" /> : choices.isError || !app ? <p className="mt-2 text-xs text-err">{choices.isError ? appErr(choices.error) : "Couldn't load the choices."}</p> : (
              <div className="mt-3 grid gap-3 sm:grid-cols-2">
                {apps.length > 1 && (
                  <div className="space-y-1.5 sm:col-span-2"><Label htmlFor="req-app">Send to</Label>
                    <Select id="req-app" value={app.id} onChange={(e) => { setAppId(Number(e.target.value)); setProfile(""); setRoot(""); }}>{apps.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</Select></div>
                )}
                <div className="space-y-1.5"><Label htmlFor="req-profile">Quality profile</Label>
                  <Select id="req-profile" value={profile} onChange={(e) => setProfile(e.target.value)}>
                    <option value="">Default</option>{app.profiles.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</Select></div>
                <div className="space-y-1.5"><Label htmlFor="req-root">Folder</Label>
                  <Select id="req-root" value={root} onChange={(e) => setRoot(e.target.value)}>
                    <option value="">Default</option>{app.root_folders.map((f) => <option key={f.path} value={f.path}>{f.path}{f.free != null ? ` (${formatBytes(f.free, 0)} free)` : ""}</option>)}</Select></div>
              </div>
            ))}
          </div>
        )}

        {t.cast.length > 0 && (
          <section aria-labelledby="cast">
            <h3 id="cast" className="text-sm font-semibold">Cast</h3>
            <ul className="mt-2 flex gap-3 overflow-x-auto pb-1 scrollbar-thin">
              {t.cast.map((c, i) => (
                <li key={i} className="w-20 shrink-0 text-center">
                  <span className="mx-auto grid size-14 place-items-center overflow-hidden rounded-full border border-border bg-bg-subtle text-xs text-faint">
                    {c.image ? <img src={c.image} alt="" loading="lazy" className="h-full w-full object-cover" /> : c.name.split(" ").map((w) => w[0]).slice(0, 2).join("")}
                  </span>
                  <p className="mt-1.5 line-clamp-2 text-xs font-medium">{c.name}</p>
                  {c.character && <p className="line-clamp-1 text-[11px] text-faint">{c.character}</p>}
                </li>
              ))}
            </ul>
          </section>
        )}

        {t.similar.length > 0 && (
          <section aria-labelledby="similar">
            <h3 id="similar" className="text-sm font-semibold">You might also like</h3>
            <ul className="mt-2 grid grid-cols-3 gap-2 sm:grid-cols-4">
              {t.similar.slice(0, 8).map((s) => (
                <li key={titleParam(s)}>
                  <button type="button" onClick={() => onOpen(titleParam(s))} className="w-full text-start">
                    <span className="block aspect-[2/3] overflow-hidden rounded-lg border border-border bg-bg-subtle"><Art src={s.poster} type={s.type} /></span>
                    <span className="mt-1 flex items-center gap-1 text-xs"><KindIcon type={s.type} className="size-3 shrink-0 text-faint" /><span className="truncate font-medium">{s.title}</span></span>
                  </button>
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>
      {!have && (
        <div className="flex items-center justify-end gap-3 border-t border-border px-6 py-4">
          <p className="min-w-0 flex-1 text-xs text-muted">{target?.problem ?? (target?.app ? `Goes to ${target.app.name}.` : "")}</p>
          <Button variant="primary" onClick={submit} disabled={req.isPending || !target || !!target.problem}>
            {req.isPending ? <Loader2 className="animate-spin" /> : <Plus />} {seasons.length ? `Request ${seasons.length} season${seasons.length === 1 ? "" : "s"}` : "Request"}
          </Button>
        </div>
      )}
    </>
  );
}
