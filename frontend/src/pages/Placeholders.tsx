import { Link } from "react-router-dom";
import { Plus, Sparkles } from "lucide-react";
import { EmptyState } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";

const COMPOSE = `services:
  recyclarr:
    image: ghcr.io/recyclarr/recyclarr:9
    container_name: recyclarr
    restart: unless-stopped
    ports:
      - "7982:7982"
    environment:
      - TZ=Asia/Amman
      - RECYCLARR_API_KEY=<a random key, 32+ characters>
    volumes:
      - ./config:/config`;

/** Shown under Tools → TRaSH Profiles when Sonarr/Radarr exist but no Recyclarr integration yet (D28). */
export function TrashPage() {
  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold tracking-tight">TRaSH Profiles</h1>
      <EmptyState icon={Sparkles} title="Connect Recyclarr to sync TRaSH Guides"
        action={<Button variant="primary" asChild><Link to="/settings/integrations?add=recyclarr"><Plus /> Add Recyclarr</Link></Button>}>
        ArrHub uses Recyclarr 9 (or newer), running in its own LXC, to apply TRaSH Guides custom formats, scores and quality profiles to Sonarr and Radarr.
        You'll get preview-then-sync, run history, the next scheduled run and failure alerts here.
      </EmptyState>
      <Card className="p-5">
        <h2 className="text-sm font-semibold">Quick setup</h2>
        <ol className="mt-3 list-decimal space-y-2 ps-5 text-sm text-muted">
          <li>Create an LXC for Recyclarr and run the official image (example below). Recyclarr 9 runs as a server on port 7982.</li>
          <li>Put your config in its <code className="rounded bg-fg/10 px-1 font-mono text-xs">configs</code> folder, with each Sonarr/Radarr <code className="rounded bg-fg/10 px-1 font-mono text-xs">base_url</code> and <code className="rounded bg-fg/10 px-1 font-mono text-xs">api_key</code>. Once connected, the Templates tab offers starter configs.</li>
          <li>Add Recyclarr in Settings → Integrations with its LAN IP, port 7982 and the same <code className="rounded bg-fg/10 px-1 font-mono text-xs">RECYCLARR_API_KEY</code>.</li>
        </ol>
        <pre className="mt-4 overflow-auto rounded-xl border border-border bg-bg p-3 font-mono text-xs leading-relaxed" dir="ltr">{COMPOSE}</pre>
      </Card>
    </div>
  );
}
