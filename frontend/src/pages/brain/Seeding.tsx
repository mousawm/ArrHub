import { useState } from "react";
import { Link } from "react-router-dom";
import { CircleCheck, CircleHelp, HardDriveUpload, Import, RefreshCw, ShieldCheck, Sprout, TriangleAlert, type LucideIcon } from "lucide-react";
import { useSeeding, type BrainState, type SeedState } from "@/lib/brain";
import { timelineHref } from "@/lib/crossapp";
import { appErr } from "@/lib/apps";
import { utc } from "@/lib/home";
import { EmptyState } from "@/components/States";
import { Bar, Pill } from "@/components/widgets/primitives";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Chip } from "@/components/ui/chip";
import { Skeleton } from "@/components/ui/skeleton";
import { formatBytes, timeAgo } from "@/lib/utils";

const STATE: Record<SeedState, { label: string; tone: "ok" | "info" | "warn" | "muted"; icon: LucideIcon }> = {
  ready: { label: "Can go", tone: "ok", icon: CircleCheck }, seeding: { label: "Still seeding", tone: "info", icon: HardDriveUpload }, importing: { label: "Importing", tone: "info", icon: Import },
  protected: { label: "Protected", tone: "muted", icon: ShieldCheck }, not_imported: { label: "Not imported", tone: "warn", icon: TriangleAlert }, unknown: { label: "Can't tell", tone: "warn", icon: CircleHelp },
};
const ORDER: SeedState[] = ["ready", "seeding", "importing", "not_imported", "unknown", "protected"];

/** Brain → Seeding: every finished torrent, and why it's still there. */
export function SeedingTab({ d }: { d: BrainState }) {
  const q = useSeeding();
  const [only, setOnly] = useState<SeedState | "">("");
  const rule = d.rules.find((r) => r.id === "cleanup");
  if (q.isLoading) return <div className="space-y-2">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-16 rounded-2xl" />)}</div>;
  if (q.isError || !q.data) return <EmptyState icon={TriangleAlert} title="Couldn't load the torrents" action={<Button onClick={() => q.refetch()}><RefreshCw /> Retry</Button>}>{appErr(q.error)}</EmptyState>;
  if (rule?.needs.length) return <EmptyState icon={Sprout} title="Connect qBittorrent and Sonarr or Radarr" action={<Button variant="primary" asChild><Link to="/connections">Connect your apps</Link></Button>}>This page then shows every finished torrent and why it's still there.</EmptyState>;
  if (rule?.mode === "off" || !d.enabled) return <EmptyState icon={Sprout} title="Cleanup is off" action={<Button asChild><Link to="/brain">Open the rules</Link></Button>}>Set “Remove finished torrents” to “Ask me” or “Automatic” to follow your torrents here.</EmptyState>;
  const items = [...q.data.items].sort((a, b) => ORDER.indexOf(a.state) - ORDER.indexOf(b.state) || b.progress - a.progress);
  const shown = only ? items.filter((i) => i.state === only) : items;
  const chips = ORDER.filter((s) => items.some((i) => i.state === s));
  if (!items.length) return <EmptyState icon={Sprout} title="No finished torrents">{q.data.at ? "Once something finishes downloading, you can follow it here until it's removed." : "The first check runs within a minute or two."}</EmptyState>;
  return (
    <section aria-label="Finished torrents" className="space-y-3">
      <div className="flex flex-wrap items-center gap-1.5">
        {["" as const, ...chips].map((s) => (
          <Chip key={s} on={only === s} onClick={() => setOnly(s)}>
            {s ? STATE[s].label : "All"} <span className="tabular text-faint">{s ? items.filter((i) => i.state === s).length : items.length}</span></Chip>
        ))}
        {q.data.at && <span className="ms-auto text-xs text-faint">Checked {timeAgo(utc(q.data.at))}</span>}
      </div>
      <Card className="px-5 py-1">
        <ul className="divide-y divide-border">
          {shown.map((i) => {
            const st = STATE[i.state];
            const tl = timelineHref(i.timeline);
            return (
              <li key={`${i.client_id}-${i.id}`} className="flex flex-wrap items-center gap-x-4 gap-y-2 py-3">
                <div className="min-w-0 flex-1 basis-full sm:basis-64">
                  <p className="truncate text-sm font-medium">{i.title ? (tl ? <Link to={tl} className="hover:underline">{i.title}</Link> : i.title) : i.name}</p>
                  {i.title && <p className="truncate font-mono text-xs text-faint" title={i.name}>{i.name}</p>}
                  <p className="mt-0.5 text-xs text-muted">{i.why}</p>
                </div>
                {i.state === "seeding" && <div className="w-28"><Bar value={i.progress} accent="#0ea5e9" label={`${i.title ?? i.name}: ${i.progress}% of the seeding goal`} /><p className="mt-1 text-end text-[11px] text-faint tabular">{i.progress}%</p></div>}
                <span className="text-xs sm:w-20 sm:text-end text-muted tabular">{formatBytes(i.size)}</span>
                <span className="sm:w-28 sm:text-end"><Pill tone={st.tone}><st.icon className="size-3" />{st.label}</Pill></span>
              </li>
            );
          })}
        </ul>
      </Card>
    </section>
  );
}
