import { useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { FolderSearch, RefreshCw, Search } from "lucide-react";
import { useArrCommand } from "@/lib/apps";
import { refreshJourney } from "@/lib/journey";
import type { Integration } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";

/** What Sonarr or Radarr can do right now with one title: search for it, refresh it, look at its folder again. */
export function ItemCommands({ app, id, title, lead, children }: { app: Integration; id: number; title: string; lead?: boolean; children?: ReactNode }) {
  const qc = useQueryClient();
  const cmd = useArrCommand(app);
  const isSeries = app.type === "sonarr";
  const commands = [
    { action: "search", label: `Search ${isSeries ? "series" : "movie"}`, help: `Search indexers for ${isSeries ? "all monitored episodes of this series" : "this movie"}.`, Icon: Search },
    { action: "refresh", label: "Refresh & scan", help: "Refresh metadata and rescan the folder on disk.", Icon: RefreshCw },
    { action: "rescan", label: "Rescan disk", help: "Rescan the folder for added or removed files.", Icon: FolderSearch },
  ];
  const [asked, setAsked] = useState<(typeof commands)[number] | null>(null);
  const run = (c: (typeof commands)[number]) => {
    setAsked(null);
    cmd.mutateAsync({ action: c.action, ids: [id], label: `${c.label} (${title})` }).then(() => refreshJourney(qc), () => undefined); // what went wrong is in a toast
  };
  return (
    <>
      <div className="flex flex-wrap gap-2">
        {commands.map((c) => <Button key={c.action} size="sm" variant={lead && c.action === "search" ? "primary" : "secondary"} onClick={() => setAsked(c)}><c.Icon /> {c.label}</Button>)}
        {children}
      </div>
      {asked && (
        <ConfirmDialog open onOpenChange={(o) => !o && setAsked(null)} title={`${asked.label}: ${title}?`} description={asked.help}
          diff={[{ field: "Command", from: "idle", to: "queued" }]} confirmLabel="Run" onConfirm={() => run(asked)} />
      )}
    </>
  );
}
