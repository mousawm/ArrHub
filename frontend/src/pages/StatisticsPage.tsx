import { Link, useSearchParams } from "react-router-dom";
import { motion } from "framer-motion";
import { BarChart3, HardDrive, User, Users, type LucideIcon } from "lucide-react";
import { useAuth, useIntegrations } from "@/lib/queries";
import { EmptyState } from "@/components/States";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import { EveryoneTab } from "./statistics/Everyone";
import { PersonTab } from "./statistics/Person";
import { LibraryTab } from "./statistics/Library";

type Tab = "everyone" | "person" | "library";
const TABS: { key: Tab; label: string; icon: LucideIcon }[] = [
  { key: "everyone", label: "Everyone", icon: Users }, { key: "person", label: "Per person", icon: User }, { key: "library", label: "Library", icon: HardDrive },
];

/** Tools → Statistics: what is watched, by whom and when, and what the library is made of. */
export function StatisticsPage() {
  const [params, setParams] = useSearchParams();
  const auth = useAuth();
  const apps = useIntegrations();
  const has = (...types: string[]) => (apps.data ?? []).some((i) => i.enabled && types.includes(i.type));
  const players = has("jellyfin", "plex");
  // who watched what is personal, so it's for admins
  const tabs = TABS.filter((t) => t.key !== "person" || (players && auth.data?.user?.is_admin));
  const asked = params.get("tab");
  const tab = tabs.find((t) => t.key === asked)?.key ?? (players ? "everyone" : "library");
  const go = (t: Tab, person?: string) => setParams({ tab: t, ...(person ? { person } : {}) }, { replace: true });

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <header>
        <h1 className="text-2xl font-semibold tracking-tight">Statistics</h1>
        <p className="mt-1 text-sm text-muted">What gets watched, by whom and when, and what your library is made of.</p>
      </header>
      {apps.isLoading || auth.isLoading ? <Skeleton className="h-72 rounded-2xl" /> : !has("jellyfin", "plex", "sonarr", "radarr") ? (
        <EmptyState icon={BarChart3} title="Nothing to count yet">Add Jellyfin or Plex for what gets watched, and Sonarr or Radarr for your library, in <Link className="underline" to="/settings/integrations?add=1">Settings → Integrations</Link>.</EmptyState>
      ) : (
        <>
          <Tabs tabs={tabs} tab={tab} onChange={go} />
          <div role="tabpanel" id={`stats-${tab}`} aria-labelledby={`stats-tab-${tab}`}>
            {tab === "library" ? <LibraryTab /> : tab === "person" ? <PersonTab person={params.get("person")} onPerson={(p) => go("person", p)} />
              : players ? <EveryoneTab onPerson={(p) => go("person", p)} />
              : <EmptyState icon={Users} title="No media servers added">Add Jellyfin or Plex in <Link className="underline" to="/settings/integrations?add=1">Settings → Integrations</Link> to see what gets watched.</EmptyState>}
          </div>
        </>
      )}
    </div>
  );
}

function Tabs({ tabs, tab, onChange }: { tabs: typeof TABS; tab: Tab; onChange: (t: Tab) => void }) {
  const move = (e: React.KeyboardEvent, i: number) => {
    const d = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (!d) return;
    const next = tabs[(i + d + tabs.length) % tabs.length].key;
    onChange(next);
    requestAnimationFrame(() => document.getElementById(`stats-tab-${next}`)?.focus());
  };
  return (
    <div role="tablist" aria-label="Statistics" className="flex gap-1 overflow-x-auto overflow-y-hidden border-b border-border scrollbar-thin">
      {tabs.map((t, i) => {
        const on = t.key === tab;
        return (
          <button key={t.key} id={`stats-tab-${t.key}`} type="button" role="tab" aria-selected={on} aria-controls={`stats-${t.key}`} tabIndex={on ? 0 : -1}
            onClick={() => onChange(t.key)} onKeyDown={(e) => move(e, i)}
            className={cn("relative flex items-center gap-1.5 whitespace-nowrap px-3 pb-2.5 pt-1 text-sm transition-colors", on ? "text-fg" : "text-muted hover:text-fg")}>
            <t.icon className="size-4" />{t.label}
            {on && <motion.span layoutId="stats-tab" className="absolute inset-x-2 bottom-0 h-0.5 rounded-full bg-fg" transition={{ type: "spring", stiffness: 500, damping: 40 }} />}
          </button>
        );
      })}
    </div>
  );
}
