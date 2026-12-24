import { useState } from "react";
import { Link } from "react-router-dom";
import { Users } from "lucide-react";
import { journeyHref } from "@/lib/journey";
import { accuracy, usePerson, useWatching, watchTime, type Period } from "@/lib/stats";
import { EmptyState } from "@/components/States";
import { Stat, StatGrid } from "@/components/widgets/primitives";
import { Card } from "@/components/ui/card";
import { Select } from "@/components/ui/select";
import { cn, formatNumber, timeAgo } from "@/lib/utils";
import { Failed, Loading, NothingWatched, ServerErrors } from "./Everyone";
import { HoursPanel, PeriodSwitch, StreamsPanel, TopTitles, ViewSwitch, WatchTimeChart, type View } from "./parts";

/** The same numbers for one person, and when they were last around. Starts with whoever watches most. */
export function PersonTab({ person, onPerson }: { person: string | null; onPerson: (key: string) => void }) {
  const [period, setPeriod] = useState<Period>("30");
  const [view, setView] = useState<View>("chart");
  const all = useWatching(period);
  const people = all.data?.people ?? [];
  const who = people.find((p) => p.key === person) ?? people[0];
  const q = usePerson(who?.key ?? null, period);
  if (all.isLoading) return <Loading />;
  if (all.isError || !all.data) return <Failed error={all.error} retry={() => all.refetch()} />;
  if (!who) return <div className="space-y-4"><ServerErrors w={all.data} />{all.data.servers.some((s) => s.error) ? null : all.data.servers.some((s) => s.syncing) ? <NothingWatched w={all.data} period={period} /> : <EmptyState icon={Users} title="Nobody here yet">People with an account on your media server show up here.</EmptyState>}</div>;
  const w = q.data, t = w?.totals;
  const lastHref = who.last?.ref ? journeyHref(who.last.ref) : null;
  const note = w && accuracy(w);
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <Select aria-label="Person" value={who.key} onChange={(e) => onPerson(e.target.value)} className="w-full sm:w-56">
          {[...people].sort((a, b) => a.name.localeCompare(b.name)).map((p) => <option key={p.key} value={p.key}>{p.name}{p.server ? ` (${p.server})` : ""}</option>)}
        </Select>
        <PeriodSwitch value={period} onChange={setPeriod} />
        {!!t?.plays && <ViewSwitch value={view} onChange={setView} />}
      </div>
      <ServerErrors w={all.data} />
      {q.isLoading ? <Loading /> : q.isError || !w || !t ? <Failed error={q.error} retry={() => q.refetch()} /> : (
        <div className={cn("space-y-4 transition-opacity", q.isPlaceholderData && "opacity-60")} aria-busy={q.isPlaceholderData}>
          <Card className="p-5">
            <StatGrid>
              <Stat label="Watch time" value={watchTime(t.seconds)} sub={`${formatNumber(t.plays)} ${t.plays === 1 ? "play" : "plays"}`} />
              <Stat label="Movies watched" value={formatNumber(t.movies)} />
              <Stat label="Episodes watched" value={formatNumber(t.episodes)} sub={t.shows ? `from ${formatNumber(t.shows)} ${t.shows === 1 ? "show" : "shows"}` : undefined} />
              <Stat label="Last seen" value={who.last_seen ? timeAgo(who.last_seen) : who.last ? timeAgo(who.last.at) : "–"} hint={who.last_seen ? new Date(who.last_seen).toLocaleString() : undefined} />
            </StatGrid>
            {(who.last || note) && (
              <div className="mt-4 space-y-1 border-t border-border pt-3 text-xs text-faint">
                {who.last && <p>Last watched <span className="text-muted">{lastHref ? <Link to={lastHref} className="hover:underline">{who.last.title}</Link> : who.last.title}{who.last.episode && ` ${who.last.episode}`}</span>, {timeAgo(who.last.at)}</p>}
                {note && <p>{note}</p>}
              </div>
            )}
          </Card>
          {!t.plays ? (t.undated ? null : <NothingWatched w={w} period={period} who={who.name} />) : (
            <>
              <div className="grid gap-4 lg:grid-cols-2">
                <WatchTimeChart w={w} view={view} />
                {w.hours && <HoursPanel hours={w.hours} title={`When ${who.name} watches`} />}
              </div>
              <TopTitles titles={w.titles} />
              <StreamsPanel streams={w.streams} seconds={t.seconds} />
            </>
          )}
        </div>
      )}
    </div>
  );
}
