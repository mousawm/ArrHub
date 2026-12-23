import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Loader2, SearchCheck } from "lucide-react";
import { api } from "@/lib/api";
import { appErr, followCommand, isReadOnly, type CommandState } from "@/lib/apps";
import { missingIn, useJourneyLibrary } from "@/lib/journey";
import { useConnectorMap, useIntegrations } from "@/lib/queries";
import type { Integration } from "@/lib/types";
import { AppIcon } from "@/components/AppIcon";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";

const count = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;

/** One button for every Radarr and Sonarr: look for everything that's out, monitored and has no file. */
export function SearchMissing() {
  const qc = useQueryClient();
  const apps = (useIntegrations().data ?? []).filter((a) => a.enabled && (a.type === "radarr" || a.type === "sonarr"));
  const meta = useConnectorMap();
  const movies = useJourneyLibrary("movie");
  const shows = useJourneyLibrary("series");
  const [open, setOpen] = useState(false);
  const [running, setRunning] = useState(false);
  if (!apps.length) return null;

  const rows = apps.map((app) => {
    const lib = (app.type === "radarr" ? movies : shows).data;
    // an error can also be about the app's history: its titles being here means its library did load
    const down = !lib || (lib.errors.some((e) => e.id === app.id) && !lib.items.some((t) => t.copies.some((c) => c.app.id === app.id)));
    const missing = down ? 0 : missingIn(lib, app.id);
    return { app, missing, go: missing > 0 && !isReadOnly(app),
      note: down ? "Didn't answer, so it's left out" : `${missing ? `${count(missing, app.type === "radarr" ? "movie" : "episode")} missing` : "Nothing missing"}${missing && isReadOnly(app) ? ", but read-only" : ""}` };
  });
  const targets = rows.filter((r) => r.go);
  const loading = movies.isLoading || shows.isLoading;

  const search = async (app: Integration) => {
    const label = app.type === "radarr" ? "Search for missing movies" : "Search for missing episodes";
    try {
      await followCommand(app, await api<CommandState>(`/api/apps/${app.id}/actions`, { method: "POST", json: { action: "search_missing" } }), label);
    } catch (e) {
      toast.error(`${app.name} couldn't start the search`, { description: appErr(e) });
    }
    void qc.invalidateQueries({ queryKey: ["app", app.id] });
  };
  const start = async () => {
    setOpen(false);
    setRunning(true);
    await Promise.all(targets.map((r) => search(r.app)));
    setRunning(false);
    void qc.invalidateQueries({ queryKey: ["journeys"] });
    void qc.invalidateQueries({ queryKey: ["journey-library"] });
  };

  return (
    <>
      <Button onClick={() => setOpen(true)} disabled={running || loading || !targets.length} title={!loading && !targets.length ? "Nothing to search for" : undefined}>
        {running ? <Loader2 className="animate-spin" /> : <SearchCheck />} {running ? "Searching…" : "Search all missing"}
      </Button>
      <ConfirmDialog open={open} onOpenChange={setOpen} title="Search for everything missing?" confirmLabel="Search all missing" onConfirm={() => void start()}
        description="Looks for every movie and episode that's monitored, already out and not on disk, and downloads what it finds. With many titles this takes a while and sends a lot of requests to your indexers.">
        <ul className="divide-y divide-border rounded-xl border border-border">
          {rows.map(({ app, note, go }) => (
            <li key={app.id} className="flex items-center gap-3 px-3 py-2 text-sm">
              <AppIcon icon={meta[app.type]?.icon ?? ""} accent={app.accent} size="sm" />
              <span className="min-w-0 flex-1 truncate font-medium">{app.name}</span>
              <span className={go ? "text-muted tabular" : "text-faint tabular"}>{note}</span>
            </li>
          ))}
        </ul>
      </ConfirmDialog>
    </>
  );
}
