import { Command } from "cmdk";
import { useNavigate } from "react-router-dom";
import { Brain, Compass, ExternalLink, FlaskConical, GitCommitHorizontal, House, ImageOff, LoaderCircle, LogOut, Moon, Play, Plus, RefreshCw, RotateCw, Route, Settings, Sun, TriangleAlert } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { toast } from "sonner";
import { timelineHref, useSearch, type SearchItem } from "@/lib/crossapp";
import { appErrorLines } from "@/lib/reasons";
import { api } from "@/lib/api";
import { ARR_ACTIONS, appErr, followCommand, isReadOnly, type CommandState } from "@/lib/apps";
import type { HomeData } from "@/lib/home";
import { useIntegrations } from "@/lib/queries";
import type { Integration } from "@/lib/types";
import { Dialog, DialogContent } from "../ui/dialog";
import { AppIcon } from "../AppIcon";
import { StatusDot } from "../Status";
import type { NavSection } from "@/lib/nav";
import { useTheme } from "@/lib/theme";

export const SETTINGS_SECTIONS = [
  { id: "integrations", label: "Integrations" },
  { id: "home", label: "Home" },
  { id: "notifications", label: "Notifications" },
  { id: "appearance", label: "Appearance" },
  { id: "account", label: "Account & Security" },
  { id: "backup", label: "Backup" },
  { id: "updates", label: "Updates" },
];

function Row({ children, onSelect, value }: { children: ReactNode; onSelect: () => void; value: string }) {
  return (
    <Command.Item value={value} onSelect={onSelect} className="flex cursor-pointer items-center gap-2.5 rounded-lg px-3 py-2 text-sm text-fg data-[selected=true]:bg-fg/[0.07] [&>svg]:size-4 [&>svg]:text-muted">
      {children}
    </Command.Item>
  );
}

export function CommandPalette({ open, onOpenChange, sections, onRefresh, onLogout }: {
  open: boolean; onOpenChange: (o: boolean) => void; sections: NavSection[]; onRefresh: () => void; onLogout: () => void;
}) {
  const navigate = useNavigate();
  const { theme, toggle } = useTheme();
  const run = (fn: () => void) => { onOpenChange(false); fn(); };
  const [input, setInput] = useState("");
  const [term, setTerm] = useState("");
  useEffect(() => { const t = setTimeout(() => setTerm(input), 250); return () => clearTimeout(t); }, [input]);
  useEffect(() => { if (!open) { setInput(""); setTerm(""); } }, [open]);
  const search = useSearch(term);
  const palErr = appErrorLines(search.data?.errors ?? []).map((l) => `${l.name}: ${l.text}`);
  const searching = input.trim().length >= 2 && (search.isFetching || term !== input);
  const openItem = (i: SearchItem) => run(() => {
    const tl = timelineHref(i.timeline);
    if (tl) navigate(tl);
    else if (i.href) navigate(i.href);
    else if (i.external) window.open(i.external, "_blank", "noopener");
  });
  const apps = sections.flatMap((s) => s.items);
  const appActions = usePaletteAppActions(open, navigate);
  const tools = sections.flatMap((s) => s.tools ?? []);
  const groupCls = "px-1 py-1 [&_[cmdk-group-heading]]:px-3 [&_[cmdk-group-heading]]:py-1.5 [&_[cmdk-group-heading]]:text-[11px] [&_[cmdk-group-heading]]:font-medium [&_[cmdk-group-heading]]:uppercase [&_[cmdk-group-heading]]:tracking-wider [&_[cmdk-group-heading]]:text-faint";
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title="Command palette" hideClose className="top-[18%] max-w-xl translate-y-0 overflow-hidden p-0 [&>div:first-child]:sr-only">
        <Command label="Command palette" className="flex flex-col">
          <Command.Input autoFocus value={input} onValueChange={setInput} placeholder="Search media, or jump to an app, setting or action…" className="h-12 w-full border-b border-border bg-transparent px-4 text-[15px] outline-none placeholder:text-faint" />
          <Command.List className="max-h-[50vh] overflow-y-auto p-1 scrollbar-thin">
            {!(input.trim().length >= 2 && search.data?.groups.length) && <Command.Empty className="px-4 py-8 text-center text-sm text-muted">{searching ? "Searching your apps…" : input.trim().length >= 2 ? "Nothing in your apps." : "No results."}</Command.Empty>}
            {input.trim().length >= 2 && term.trim().length >= 2 && search.data?.groups.map((g) => (
              <Command.Group key={g.app.id} heading={`${g.app.name} · media`} className={groupCls} forceMount>
                {g.items.map((i, n) => (
                  <Command.Item key={n} forceMount value={`media ${g.app.id} ${n} ${i.title}`} onSelect={() => openItem(i)}
                    className="flex cursor-pointer items-center gap-2.5 rounded-lg px-3 py-1.5 text-sm text-fg data-[selected=true]:bg-fg/[0.07]">
                    <Thumb src={i.image} />
                    <span className="min-w-0 flex-1"><span className="block truncate">{i.title}</span>{i.subtitle && <span className="block truncate text-xs text-faint">{i.subtitle}</span>}</span>
                    {i.timeline ? <GitCommitHorizontal className="size-4 text-faint" aria-label="Opens the media timeline" /> : i.href ? null : <ExternalLink className="size-3.5 text-faint" aria-label="Opens the app" />}
                  </Command.Item>
                ))}
              </Command.Group>
            ))}
            {input.trim().length >= 2 && (
              <Command.Group heading="Discover" className={groupCls} forceMount>
                <Command.Item forceMount value={`discover ${input}`} onSelect={() => run(() => navigate(`/discover?q=${encodeURIComponent(input.trim())}`))}
                  className="flex cursor-pointer items-center gap-2.5 rounded-lg px-3 py-2 text-sm text-fg data-[selected=true]:bg-fg/[0.07] [&>svg]:size-4 [&>svg]:text-muted">
                  <Compass /> <span className="truncate">Find “{input.trim()}” to request</span>
                </Command.Item>
              </Command.Group>
            )}
            <Command.Group heading="Navigate" className={groupCls}>
              <Row value="Go to Home" onSelect={() => run(() => navigate("/"))}><House /> Go to Home</Row>
              <Row value="Go to Discover search request movies shows trending lists" onSelect={() => run(() => navigate("/discover"))}><Compass /> Go to Discover</Row>
              <Row value="Go to Brain automation cleanup rules suggestions" onSelect={() => run(() => navigate("/brain"))}><Brain /> Go to Brain</Row>
              <Row value="Go to Media journey request download watch" onSelect={() => run(() => navigate("/journey"))}><Route /> Go to Media journey</Row>
              {apps.map((a) => (
                <Row key={a.id} value={`Go to ${a.name} ${a.type}`} onSelect={() => run(() => navigate(a.href))}>
                  <AppIcon icon={a.icon} accent={a.accent} size="sm" /> <span className="flex-1">{a.name}</span> <StatusDot warnings={a.warnings} state={a.state} />
                </Row>
              ))}
              {tools.map((t) => <Row key={t.id} value={`Go to ${t.label}`} onSelect={() => run(() => navigate(t.href))}>{t.label}</Row>)}
            </Command.Group>
            <Command.Group heading="Actions" className={groupCls}>
              <Row value="Add integration" onSelect={() => run(() => navigate("/settings/integrations?add=1"))}><Plus /> Add integration</Row>
              {tools.filter((t) => t.id === "trash").map(() => (
                <Row key="sync-trash" value="Sync TRaSH Recyclarr sync now" onSelect={() => run(() => navigate("/tools/trash/sync?sync=1"))}><RefreshCw /> Sync TRaSH now (preview first)</Row>
              ))}
              {appActions.map((a) => <Row key={a.key} value={a.value} onSelect={() => run(a.run)}>{a.icon} {a.label}</Row>)}
              <Row value="Refresh all data" onSelect={() => run(onRefresh)}><RefreshCw /> Refresh all data</Row>
              <Row value="Toggle theme dark light" onSelect={() => run(toggle)}>{theme === "dark" ? <Sun /> : <Moon />} Switch to {theme === "dark" ? "light" : "dark"} theme</Row>
              <Row value="Log out sign out" onSelect={() => run(onLogout)}><LogOut /> Log out</Row>
            </Command.Group>
            <Command.Group heading="Settings" className={groupCls}>
              {SETTINGS_SECTIONS.map((s) => (
                <Row key={s.id} value={`Settings ${s.label}`} onSelect={() => run(() => navigate(`/settings/${s.id}`))}><Settings /> Settings → {s.label}</Row>
              ))}
            </Command.Group>
          </Command.List>
          <div className="flex items-center justify-between gap-3 border-t border-border px-4 py-2 text-[11px] text-faint">
            <span className="flex min-w-0 items-center gap-1.5">{searching ? <><LoaderCircle className="size-3 animate-spin" /> Searching your apps…</>
              : search.data?.errors.length && input.trim().length >= 2 ? <><TriangleAlert className="size-3 shrink-0 text-warn" /> <span className="min-w-0 break-words">Couldn't search {palErr.join(" · ")}</span></>
              : "Type 2+ letters to search every app's library."}</span>
            <span className="shrink-0"><kbd className="rounded border border-border px-1">↵</kbd> select · <kbd className="rounded border border-border px-1">esc</kbd> close</span>
          </div>
        </Command>
      </DialogContent>
    </Dialog>
  );
}

function Thumb({ src }: { src: string | null }) {
  const [failed, setFailed] = useState(false);
  return (
    <span className="grid h-9 w-6 shrink-0 place-items-center overflow-hidden rounded border border-border bg-bg-subtle text-faint">
      {src && !failed ? <img src={src} alt="" loading="lazy" onError={() => setFailed(true)} className="h-full w-full object-cover" /> : <ImageOff className="size-3" />}
    </span>
  );
}

/** Quick, low-impact app actions (D: Stage 12). Heavy ones (search all missing, refresh all) stay on the app page behind its confirmation. */
const QUICK = new Set(["rss_sync", "check_downloads", "sync_apps", "check_health"]);

function usePaletteAppActions(open: boolean, navigate: (to: string) => void) {
  const ints = useIntegrations();
  const home = useQuery({ queryKey: ["home"], queryFn: () => api<HomeData>("/api/home"), enabled: open, staleTime: 30_000 });
  const all = (ints.data ?? []).filter((i) => i.enabled);
  const out: { key: string; value: string; label: string; icon: ReactNode; run: () => void }[] = [];
  const runCmd = async (app: Integration, action: string, label: string) => {
    try {
      const cmd = await api<CommandState>(`/api/apps/${app.id}/actions`, { method: "POST", json: { action } });
      await followCommand(app, cmd, label);
    } catch (e) { toast.error(`${label} failed`, { description: appErr(e) }); }
  };
  for (const app of all) {
    if (isReadOnly(app)) continue;
    for (const a of ARR_ACTIONS[app.type] ?? []) {
      if (!QUICK.has(a.id)) continue;
      out.push({ key: `${app.id}-${a.id}`, value: `${a.label}: ${app.name} ${app.type}`, label: `${a.label}: ${app.name}`, icon: <Play />, run: () => void runCmd(app, a.id, a.label) });
    }
  }
  for (const app of all.filter((i) => i.type === "prowlarr")) {
    out.push({ key: `${app.id}-test`, value: `Test all indexers: ${app.name} prowlarr`, label: `Test all indexers: ${app.name}`, icon: <FlaskConical />, run: () => {
      const t = toast.loading(`Testing every indexer in ${app.name}…`);
      api<{ id: number; ok: boolean; errors: string[] }[]>(`/api/apps/${app.id}/indexers/test`, { method: "POST", json: { ids: null } })
        .then((r) => {
          const bad = r.filter((x) => !x.ok);
          if (bad.length) toast.error(`${bad.length} of ${r.length} indexers failed`, { id: t, description: bad[0].errors[0] ?? undefined, action: { label: "Open", onClick: () => navigate(`/app/${app.id}/indexers`) } });
          else toast.success(`All ${r.length} indexers passed`, { id: t });
        })
        .catch((e) => toast.error("Indexer test couldn't run", { id: t, description: appErr(e) }));
    } });
  }
  const proxmox = new Map(all.filter((i) => i.type === "proxmox").map((p) => [p.id, p]));
  for (const app of all) {
    const lxc = home.data?.widgets[String(app.id)]?.lxc;
    const px = lxc?.proxmox_id != null ? proxmox.get(lxc.proxmox_id) : undefined;
    if (!lxc || !px || !px.options.allow_power_actions || px.options.read_only || lxc.status !== "running") continue;
    const kind = lxc.type === "lxc" ? "LXC" : "VM";
    out.push({ key: `${app.id}-restart`, value: `Restart ${kind}: ${app.name} ${lxc.vmid}`, label: `Restart ${kind}: ${app.name} (${lxc.vmid})`, icon: <RotateCw />,
      run: () => navigate(`/app/${app.id}?restart=1`) });
  }
  return out;
}
