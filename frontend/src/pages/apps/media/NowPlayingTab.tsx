import { useState } from "react";
import { Link } from "react-router-dom";
import { AlertOctagon, MonitorPlay, ShieldAlert } from "lucide-react";
import { appErr, isReadOnly, useApp } from "@/lib/apps";
import { summarizeStreams, type Stream } from "@/lib/media";
import type { Integration } from "@/lib/types";
import { StreamCard } from "@/components/StreamCard";
import { SessionActionDialog, type PendingSessionAction } from "@/components/SessionActionDialog";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Stat, StatGrid } from "@/components/widgets/primitives";
import { EmptyState } from "@/components/States";
import { mbps } from "@/lib/media";

export const STOP_TOGGLE: Record<string, string> = { jellyfin: "allow_stop_playback", plex: "allow_terminate_session" };

export function StreamSummary({ streams }: { streams: Stream[] }) {
  const t = summarizeStreams(streams);
  return (
    <Card className="p-5">
      <StatGrid>
        <Stat label="Streams" value={t.total} />
        <Stat label="Transcoding" value={t.transcode} tone={t.transcode ? "warn" : undefined} />
        <Stat label="Remote viewers" value={t.remote} />
        <Stat label="Reported bandwidth" value={mbps(t.kbps)} hint="Sum of bitrates the servers report. Jellyfin only reports it for transcoded streams, so direct play may not be counted." />
      </StatGrid>
    </Card>
  );
}

export function NowPlayingTab({ app }: { app: Integration }) {
  const q = useApp<Stream[]>(app.id, "sessions", { refetchMs: 5000 });
  const [pending, setPending] = useState<PendingSessionAction | null>(null);
  const canStop = !!app.options?.[STOP_TOGGLE[app.type]] && !isReadOnly(app);
  if (q.isLoading) return <div className="grid gap-4 md:grid-cols-2"><Skeleton className="h-44 rounded-2xl" /><Skeleton className="h-44 rounded-2xl" /></div>;
  if (q.isError) return <EmptyState icon={AlertOctagon} title="Couldn't load sessions" action={<Button onClick={() => q.refetch()}>Retry</Button>}>{appErr(q.error)}</EmptyState>;
  const streams = q.data ?? [];
  return (
    <div className="space-y-4">
      <StreamSummary streams={streams} />
      {!canStop && streams.length > 0 && !isReadOnly(app) && (
        <p className="flex items-center gap-2 text-xs text-faint"><ShieldAlert className="size-3.5" /> Stopping streams is off for {app.name}. <Link className="underline underline-offset-2 hover:text-fg" to={`/settings/integrations?edit=${app.id}`}>Turn it on in Settings</Link>.</p>
      )}
      {streams.length === 0 ? (
        <EmptyState icon={MonitorPlay} title="Nobody is watching">Active streams on {app.name} show up here within a few seconds.</EmptyState>
      ) : (
        <div className="grid items-start gap-4 md:grid-cols-2 2xl:grid-cols-3">
          {streams.map((s) => <StreamCard key={s.id} s={s} integrationId={app.id} accent={app.accent} canStop={canStop} serverType={app.type}
            onAction={(action) => setPending({ integrationId: app.id, serverName: app.name, stream: s, action })} />)}
        </div>
      )}
      <SessionActionDialog pending={pending} onClose={() => setPending(null)} />
    </div>
  );
}
