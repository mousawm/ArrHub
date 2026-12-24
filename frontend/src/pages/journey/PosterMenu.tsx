import { createContext, Fragment, useContext, useEffect, useRef, useState, type MouseEvent, type ReactNode, type SyntheticEvent, type TouchEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Ban, Captions, Check, Eye, EyeOff, ListChecks, MoreHorizontal, Pause, Play, Search, SlidersHorizontal, Trash2, Tv, Upload, X } from "lucide-react";
import { isReadOnly } from "@/lib/apps";
import { useTimeline, type MediaRef, type TimelineStep } from "@/lib/crossapp";
import { marksOf, refreshJourney, type JourneyItem, type LibraryTitle } from "@/lib/journey";
import { useIntegrations } from "@/lib/queries";
import type { Integration } from "@/lib/types";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { MonitorDialog } from "@/pages/apps/arr/MonitorDialog";
import { QueueRemoveDialog } from "@/pages/apps/arr/QueueRemove";
import { RequestDecision } from "@/pages/apps/seerr/RequestDecision";
import { DeleteDialog } from "./DeleteTitle";
import { GetEpisodesDialog, GetMovieDialog, useGetMissing, type Kind } from "./GetMissing";
import { ManagePanel } from "./Manage";
import { usePause } from "./StepActions";
import { FindSubtitlesDialog, UploadSubtitlesFor } from "./TitleSubtitles";

const HOLD_MS = 500, MOVED_PX = 10;

/** Opens a poster's menu with a right click, or by holding a finger on it. `on` goes on the element around the poster. */
export function usePosterMenu() {
  const [open, setOpen] = useState(false);
  const hold = useRef<{ timer: ReturnType<typeof setTimeout>; x: number; y: number } | null>(null);
  const held = useRef(false);
  const cancel = () => { if (hold.current) clearTimeout(hold.current.timer); hold.current = null; };
  useEffect(() => cancel, []);
  // what happens in the menu and its windows reaches the poster too: they're its children for React, but not on the page
  const own = (e: SyntheticEvent) => e.currentTarget.contains(e.target as Node);
  return {
    open, setOpen,
    on: {
      onContextMenu: (e: MouseEvent) => { if (!own(e)) return; e.preventDefault(); cancel(); setOpen(true); },
      onPointerDown: () => { held.current = false; },
      onTouchStart: (e: TouchEvent) => {
        cancel();
        if (!own(e) || e.touches.length > 1) return;
        const { clientX: x, clientY: y } = e.touches[0];
        hold.current = { x, y, timer: setTimeout(() => { hold.current = null; held.current = true; setOpen(true); }, HOLD_MS) };
      },
      onTouchMove: (e: TouchEvent) => { // scrolling, not holding
        const h = hold.current, p = e.touches[0];
        if (h && p && Math.hypot(p.clientX - h.x, p.clientY - h.y) > MOVED_PX) cancel();
      },
      onTouchEnd: cancel, onTouchCancel: cancel,
      onClickCapture: (e: MouseEvent) => { if (!held.current || !own(e)) return; held.current = false; e.preventDefault(); e.stopPropagation(); }, // letting go isn't a tap
    },
  };
}
/** For the element `on` is on: a phone shows its own menu for links otherwise, or starts selecting text. */
export const HOLDABLE = "[-webkit-touch-callout:none] pointer-coarse:select-none";

interface About {
  kind: Kind; r: MediaRef; title: string; year: number | null;
  /** Its place in the library, if it has one. */
  t?: LibraryTitle;
  /** What's happening to it now. */
  way?: Pick<JourneyItem, "stage"> | null;
}

const Show = createContext<(d: ReactNode) => void>(() => undefined);
/** Around the posters. What their menus open lives here, not with the poster: that can leave the list, by a filter, while its window is open. */
export function MenuWindows({ children }: { children: ReactNode }) {
  const [dialog, setDialog] = useState<ReactNode>(null);
  return <Show.Provider value={setDialog}>{children}{dialog}</Show.Provider>;
}

/** The ⋯ button on a poster: what the title is missing and how to get it, then everything else that can be done with it. */
export function PosterMenu({ open, onOpenChange, className, ...about }: About & { open: boolean; onOpenChange: (o: boolean) => void; className?: string }) {
  const setDialog = useContext(Show);
  const button = useRef<HTMLButtonElement>(null);
  const close = () => { setDialog(null); setTimeout(() => button.current?.focus({ preventScroll: true })); }; // back to where it was opened, once the window has let go of the focus
  return (
    <DropdownMenu open={open} onOpenChange={onOpenChange}>
      <DropdownMenuTrigger asChild>
        <button ref={button} type="button" aria-label={`Actions for ${about.title}`} className={className}><MoreHorizontal className="size-4" /></button>
      </DropdownMenuTrigger>
      {/* on a Mac the right button is still down when the menu opens: letting it go over an item isn't choosing it */}
      <DropdownMenuContent className="w-64" onPointerUpCapture={(e) => { if (e.button === 2) e.stopPropagation(); }}>
        <Items {...about} show={(d) => setDialog(d(close))} />
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/** Only there while the menu is open: that's when its downloads, requests and media server are looked up. */
function Items({ kind, r, title, year, t, way, show }: About & { show: (d: (close: () => void) => ReactNode) => void }) {
  const qc = useQueryClient();
  const apps = (useIntegrations().data ?? []).filter((i) => i.enabled);
  const q = useTimeline(r);
  const steps = q.data?.steps ?? [], wait = q.isLoading;
  const writable = (id: number | undefined) => apps.find((i) => i.id === id && !isReadOnly(i));
  const done = () => refreshJourney(qc);

  const c = t?.copies[0], app = apps.find((i) => i.id === c?.app.id), arr = writable(c?.app.id);
  const onDisk = !!c && (c.has_file || (c.have ?? 0) > 0);
  const bazarr = apps.find((i) => i.type === "bazarr" && !isReadOnly(i));
  const media = apps.find((i) => i.type === "jellyfin" || i.type === "plex");

  const fixes: ReactNode[] = [];
  for (const m of t ? marksOf(t, kind) : []) {
    const about = { itemId: c!.id, title };
    if (m.kind === "subs" && app && bazarr) {
      const l = c!.no_subtitles!.languages;
      fixes.push(<DropdownMenuItem key="subs" onSelect={() => show((close) => <FindSubtitlesDialog app={app} kind={kind} {...about} onClose={close} />)}>
        <Captions /> Find {l.length === 1 ? `${l[0]} ` : ""}subtitles{kind === "series" ? ` (${m.count})` : ""}…</DropdownMenuItem>);
    }
    if (m.kind === "files" && arr) {
      fixes.push(kind === "movie" ? <SearchNow key="files" app={arr} {...about} />
        : <DropdownMenuItem key="files" onSelect={() => show((close) => <GetEpisodesDialog app={arr} {...about} monitored={!!c!.monitored} off={false} onClose={close} />)}><Search /> Get missing ({m.count})…</DropdownMenuItem>);
    }
    if (m.kind === "off" && arr) {
      fixes.push(kind === "movie" ? <DropdownMenuItem key="off" onSelect={() => show((close) => <GetMovieDialog app={arr} {...about} released onClose={close} />)}><Search /> Monitor and search…</DropdownMenuItem>
        : <DropdownMenuItem key="off" onSelect={() => show((close) => <GetEpisodesDialog app={arr} {...about} monitored={!!c!.monitored} off onClose={close} />)}><ListChecks /> Choose seasons to get…</DropdownMenuItem>);
    }
  }

  const acts: ReactNode[] = [];
  if (media && onDisk) {
    const seen = steps.filter((s) => s.key === "available"), at = seen.find((s) => s.external);
    acts.push(at ? <DropdownMenuItem key="watch" asChild><a href={at.external!} target="_blank" rel="noreferrer"><Tv /> Watch in {at.app?.name ?? media.name}</a></DropdownMenuItem>
      : <DropdownMenuItem key="watch" disabled><Tv /> {wait ? `Watch in ${media.name}` : q.isError || seen.some((s) => s.state === "unknown") ? `${media.name} didn't answer` : `Not in ${media.name} yet`}</DropdownMenuItem>);
  }
  if (app && bazarr && onDisk) {
    acts.push(<DropdownMenuItem key="upload" onSelect={() => show((close) => <UploadSubtitlesFor app={app} itemId={c.id} kind={kind} title={title} onClose={close} />)}><Upload /> Upload subtitles…</DropdownMenuItem>);
  }

  const downloading = way?.stage === "grabbed" || way?.stage === "downloading", asked = way?.stage === "requested";
  if (wait && downloading) { // as many rows as there will be, so nothing moves under the pointer
    acts.push(<DropdownMenuItem key="pause" disabled><Pause /> Pause download</DropdownMenuItem>, <DropdownMenuItem key="block" disabled><Ban /> Blocklist & search again…</DropdownMenuItem>,
      <DropdownMenuItem key="remove" disabled><X /> Remove download…</DropdownMenuItem>);
  }
  if (wait && asked) acts.push(<DropdownMenuItem key="approve" disabled><Check /> Approve…</DropdownMenuItem>, <DropdownMenuItem key="decline" disabled><X /> Decline…</DropdownMenuItem>);
  if (q.isError && (downloading || asked)) acts.push(<DropdownMenuLabel key="error">Couldn't look up {asked ? "its request" : "its download"}</DropdownMenuLabel>);
  for (const [a, xs] of perApp(steps.filter((s) => s.request_id), writable)) {
    const items = xs.map((s) => ({ id: s.request_id!, title, year }));
    const decide = (action: "approve" | "decline") => show((close) => <RequestDecision app={a} action={action} items={items} onClose={close} onDone={done} />);
    acts.push(<DropdownMenuItem key={`approve-${a.id}`} onSelect={() => decide("approve")}><Check /> Approve…</DropdownMenuItem>,
      <DropdownMenuItem key={`decline-${a.id}`} onSelect={() => decide("decline")}><X /> Decline…</DropdownMenuItem>);
  }
  for (const [a, xs] of perApp(steps.filter((s) => s.download), writable)) acts.push(<PauseItem key={`pause-${a.id}`} app={a} downloads={xs.map((s) => s.download!)} />);
  for (const [a, xs] of perApp(steps.filter((s) => s.queue), writable)) {
    const items = xs.map((s) => s.queue!), n = new Set(items.map((i) => i.download_id ?? i.id)).size;
    const remove = (blocklist: boolean) => show((close) => <QueueRemoveDialog app={a} items={items} blocklist={blocklist} onClose={close} onDone={done} />);
    acts.push(<DropdownMenuItem key={`block-${a.id}`} onSelect={() => remove(true)}><Ban /> Blocklist & search again…</DropdownMenuItem>,
      <DropdownMenuItem key={`remove-${a.id}`} onSelect={() => remove(false)}><X /> Remove {n > 1 ? `${n} downloads` : "download"}…</DropdownMenuItem>);
  }
  if (arr && c) {
    const where = t!.copies.length > 1 ? ` in ${arr.name}` : "";
    acts.push(<DropdownMenuItem key="manage" onSelect={() => show((close) => <ManagePanel app={arr} itemId={c.id} title={title} onClose={close} />)}><SlidersHorizontal /> Manage{where}…</DropdownMenuItem>);
    acts.push(<DropdownMenuItem key="monitor" onSelect={() => show((close) => <MonitorDialog app={arr} item={{ id: c.id, title, monitored: !!c.monitored }} onClose={close} />)}>
      {c.monitored ? <><EyeOff /> Stop monitoring</> : <><Eye /> Monitor</>}{where}…</DropdownMenuItem>);
  }

  const groups: ReactNode[][] = [
    fixes.length ? [<DropdownMenuLabel key="missing">Missing</DropdownMenuLabel>, ...fixes] : [], acts,
    // a name alone could be another title's. It waits when nothing else can be picked yet, so that a menu opened with the keyboard doesn't start on it
    r.tmdb || r.tvdb || r.imdb ? [<DropdownMenuItem key="delete" disabled={wait && !c} className="text-err [&_svg]:text-err" onSelect={() => show((close) => <DeleteDialog r={r} title={title} onClose={close} />)}><Trash2 /> Delete…</DropdownMenuItem>] : [],
  ].filter((g) => g.length);
  if (!groups.length) return <DropdownMenuLabel>Nothing to do here</DropdownMenuLabel>;
  return groups.map((g, i) => <Fragment key={i}>{i > 0 && <DropdownMenuSeparator />}{g}</Fragment>);
}

/** Steps by the app they can be acted on in; the ones of an app that's read-only are left out. */
function perApp(steps: TimelineStep[], writable: (id: number | undefined) => Integration | undefined): [Integration, TimelineStep[]][] {
  const out = new Map<Integration, TimelineStep[]>();
  for (const s of steps) {
    const a = writable(s.app?.id);
    if (a) out.set(a, [...(out.get(a) ?? []), s]);
  }
  return [...out];
}

function SearchNow({ app, itemId, title }: { app: Integration; itemId: number; title: string }) {
  const ask = useGetMissing(app, itemId, "movie");
  return <DropdownMenuItem onSelect={() => ask.mutate({ label: title })}><Search /> Search for it now</DropdownMenuItem>;
}

function PauseItem({ app, downloads }: { app: Integration; downloads: NonNullable<TimelineStep["download"]>[] }) {
  const going = downloads.filter((d) => !d.paused), act = usePause(app, going.length ? going : downloads);
  const what = (going.length || downloads.length) === 1 ? "download" : `${going.length || downloads.length} downloads`;
  return <DropdownMenuItem onSelect={() => act.mutate(going.length ? "pause" : "resume")}>{going.length ? <Pause /> : <Play />} {going.length ? "Pause" : "Resume"} {what}</DropdownMenuItem>;
}
