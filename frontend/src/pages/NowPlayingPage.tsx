import { useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, MonitorPlay } from "lucide-react";
import { api } from "@/lib/api";
import type { NowPlayingData } from "@/lib/media";
import { useConnectorMap } from "@/lib/queries";
import { StreamCard } from "@/components/StreamCard";
import { SessionActionDialog, type PendingSessionAction } from "@/components/SessionActionDialog";
import { Skeleton } from "@/components/ui/skeleton";
import { EmptyState } from "@/components/States";
import { StreamSummary } from "./apps/media/NowPlayingTab";
import { cn } from "@/lib/utils";

/** Everything playing on every Jellyfin and Plex server, in one place. */
export function NowPlayingPage() {
  const q = useQuery({ queryKey: ["now-playing"], queryFn: () => api<NowPlayingData>("/api/now-playing"), refetchInterval: 5000 });
  const meta = useConnectorMap();
  const [server, setServer] = useState<number | "all">("all");
  const [pending, setPending] = useState<PendingSessionAction | null>(null);
  const data = q.data;
  const streams = (data?.streams ?? []).filter((s) => server === "all" || s.server?.integration_id === server);
  const accent = (id?: number) => {
    const srv = data?.servers.find((x) => x.integration_id === id);
    return srv?.accent ?? meta[srv?.type ?? ""]?.accent ?? "#a855f7";
  };
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Now Playing</h1>
        <p className="mt-1 text-sm text-muted">Live streams across all your media servers.</p>
      </div>
      {q.isLoading ? <Skeleton className="h-64 rounded-2xl" /> : !data?.servers.length ? (
        <EmptyState icon={MonitorPlay} title="No media servers added">Add Jellyfin or Plex in <Link className="underline" to="/settings/integrations?add=1">Settings → Integrations</Link> to see who's watching.</EmptyState>
      ) : (
        <>
          <div role="tablist" aria-label="Server" className="flex w-fit flex-wrap rounded-xl border border-border bg-card p-0.5">
            {[{ id: "all" as const, name: "All servers", count: data.streams.length }, ...data.servers.map((s) => ({ id: s.integration_id, name: s.name, count: s.count }))].map((s) => (
              <button key={String(s.id)} role="tab" aria-selected={server === s.id} onClick={() => setServer(s.id)}
                className={cn("flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm", server === s.id ? "bg-fg/[0.08] font-medium" : "text-muted hover:text-fg")}>
                {s.id !== "all" && <span className="size-2 rounded-full" style={{ background: accent(s.id) }} />}{s.name}
                <span className="rounded-full bg-fg/[0.06] px-1.5 text-[11px] tabular text-faint">{s.count}</span>
              </button>
            ))}
          </div>
          {data.servers.filter((s) => s.error).map((s) => (
            <p key={s.integration_id} role="alert" className="flex items-center gap-2 rounded-xl border border-warn/30 bg-warn/[0.06] px-3 py-2 text-sm">
              <AlertTriangle className="size-4 text-warn" /> {s.name}: {s.error} <Link className="ms-auto text-xs underline" to={`/app/${s.integration_id}/status`}>Details</Link>
            </p>
          ))}
          <StreamSummary streams={streams} />
          {streams.length === 0 ? <EmptyState icon={MonitorPlay} title="Nobody is watching">Streams appear here within a few seconds of starting.</EmptyState> : (
            <div className="grid items-start gap-4 md:grid-cols-2 2xl:grid-cols-3">
              {streams.map((s) => (
                <StreamCard key={`${s.server?.integration_id}-${s.id}`} s={s} integrationId={s.server!.integration_id} accent={accent(s.server?.integration_id)} showServer
                  canStop={!!s.server?.can_stop} serverType={s.server!.type}
                  onAction={(action) => setPending({ integrationId: s.server!.integration_id, serverName: s.server!.name, stream: s, action })} />
              ))}
            </div>
          )}
        </>
      )}
      <SessionActionDialog pending={pending} onClose={() => setPending(null)} />
    </div>
  );
}
