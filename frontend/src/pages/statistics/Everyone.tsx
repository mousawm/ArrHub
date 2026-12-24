import { useState } from "react";
import { AlertOctagon, Hourglass, Popcorn } from "lucide-react";
import { appErr } from "@/lib/apps";
import { PERIODS, accuracy, share, useWatching, watchTime, type Period, type Person, type Watching } from "@/lib/stats";
import { AppErrors } from "@/components/Reasons";
import { EmptyState } from "@/components/States";
import { Bar, Stat, StatGrid } from "@/components/widgets/primitives";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { cn, formatNumber, timeAgo } from "@/lib/utils";
import { HoursPanel, Panel, PeriodSwitch, StreamsPanel, TopTitles, ViewSwitch, WatchTimeChart, type View } from "./parts";

export const Loading = () => <div className="space-y-4"><Skeleton className="h-24 rounded-2xl" /><div className="grid gap-4 lg:grid-cols-2"><Skeleton className="h-72 rounded-2xl" /><Skeleton className="h-72 rounded-2xl" /></div></div>;
export const Failed = ({ error, retry }: { error: unknown; retry: () => void }) => <EmptyState icon={AlertOctagon} title="Couldn't load statistics" action={<Button onClick={retry}>Retry</Button>}>{appErr(error)}</EmptyState>;

/** Servers whose history couldn't be read, and what that means for the numbers. */
export function ServerErrors({ w }: { w: Watching }) {
  const failed = w.servers.filter((s) => s.error).map((s) => ({ id: s.id, name: s.name, type: s.type, message: s.error! }));
  return <AppErrors errors={failed} what={w.history ? "plays from there may be missing below." : "so there's no watch history to show."} />;
}

/** Why there's nothing to show: still reading, nothing in this period, or nothing at all. */
export function NothingWatched({ w, period, who }: { w: Watching; period: Period; who?: string }) {
  if (w.servers.some((s) => s.syncing && !s.synced)) return <EmptyState icon={Hourglass} title="Reading the watch history">The first time this can take a minute. The numbers appear here by themselves.</EmptyState>;
  if (!w.history && w.servers.some((s) => s.error)) return null;
  const when = PERIODS.find((p) => p.value === period)!.text;
  return (
    <EmptyState icon={Popcorn} title={w.history ? `Nothing watched in ${when}` : "Nothing watched yet"}>
      {w.history ? "Pick a longer time range to see more." : `${who ?? "Everything people watch"} shows up here${who ? " after watching something" : " once something has played"}.`}
    </EmptyState>
  );
}

export function EveryoneTab({ onPerson }: { onPerson: (key: string) => void }) {
  const [period, setPeriod] = useState<Period>("30");
  const [view, setView] = useState<View>("chart");
  const q = useWatching(period);
  if (q.isLoading) return <Loading />;
  if (q.isError || !q.data) return <Failed error={q.error} retry={() => q.refetch()} />;
  const w = q.data, t = w.totals;
  if (!t) return null; // the last media server was just taken out
  const any = t.plays > 0 || t.undated > 0;
  const note = accuracy(w);
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2"><PeriodSwitch value={period} onChange={setPeriod} />{t.plays > 0 && <ViewSwitch value={view} onChange={setView} />}</div>
      <ServerErrors w={w} />
      {!any ? <NothingWatched w={w} period={period} /> : (
        <div className={cn("space-y-4 transition-opacity", q.isPlaceholderData && "opacity-60")} aria-busy={q.isPlaceholderData}>
          <Card className="p-5">
            <StatGrid>
              <Stat label="Watch time" value={watchTime(t.seconds)} sub={`${formatNumber(t.plays)} ${t.plays === 1 ? "play" : "plays"}`} />
              <Stat label="Average per person" value={t.people ? watchTime(t.seconds / t.people) : "–"} sub={`${formatNumber(t.people)} of ${formatNumber(t.accounts)} people watched`} />
              <Stat label="Movies watched" value={formatNumber(t.movies)} />
              <Stat label="Episodes watched" value={formatNumber(t.episodes)} sub={t.shows ? `from ${formatNumber(t.shows)} ${t.shows === 1 ? "show" : "shows"}` : undefined} />
            </StatGrid>
            {note && <p className="mt-4 border-t border-border pt-3 text-xs text-faint">{note}</p>}
          </Card>
          {t.plays > 0 && (
            <>
              <div className="grid gap-4 lg:grid-cols-2">
                <WatchTimeChart w={w} view={view} />
                {w.hours && <HoursPanel hours={w.hours} title="When people watch" />}
              </div>
              <div className={cn("grid items-start gap-4", w.people && "lg:grid-cols-2")}>
                <TopTitles titles={w.titles} />
                {w.people && <PeoplePanel people={w.people} total={t.seconds} onPerson={onPerson} />}
              </div>
              <StreamsPanel streams={w.streams} seconds={t.seconds} />
            </>
          )}
        </div>
      )}
    </div>
  );
}

function PeoplePanel({ people, total, onPerson }: { people: Person[]; total: number; onPerson: (key: string) => void }) {
  const top = people[0]?.seconds || 1;
  return (
    <Panel title="People" subtitle="By watch time. Open someone to see more">
      <ul className="divide-y divide-border">
        {people.map((p) => (
          <li key={p.key} className="py-2">
            <div className="flex items-baseline gap-2">
              <button type="button" onClick={() => onPerson(p.key)} className="min-w-0 flex-1 truncate text-start text-sm font-medium hover:underline">{p.name}{p.server && <span className="font-normal text-faint"> · {p.server}</span>}</button>
              <span className="shrink-0 text-xs tabular text-muted">{p.seconds ? `${watchTime(p.seconds)} · ${share(p.seconds, total)}` : "–"}</span>
            </div>
            <p className="truncate text-xs text-faint">{p.last ? `${p.last.title}${p.last.episode ? ` ${p.last.episode}` : ""}, ${timeAgo(p.last.at)}` : p.last_seen ? `Nothing watched in this period · last seen ${timeAgo(p.last_seen)}` : "Nothing watched in this period"}</p>
            {p.seconds > 0 && <Bar value={(100 * p.seconds) / top} accent="var(--viz-1)" className="mt-1.5" label={p.name} />}
          </li>
        ))}
      </ul>
    </Panel>
  );
}
