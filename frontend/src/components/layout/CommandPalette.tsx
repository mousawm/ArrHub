import { Command } from "cmdk";
import { useNavigate } from "react-router-dom";
import { ExternalLink, GitCommitHorizontal, House, ImageOff, LoaderCircle, LogOut, Moon, Plus, RefreshCw, Settings, Sun, TriangleAlert } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { timelineHref, useSearch, type SearchItem } from "@/lib/crossapp";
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
  const searching = input.trim().length >= 2 && (search.isFetching || term !== input);
  const openItem = (i: SearchItem) => run(() => {
    const tl = timelineHref(i.timeline);
    if (tl) navigate(tl);
    else if (i.href) navigate(i.href);
    else if (i.external) window.open(i.external, "_blank", "noopener");
  });
  const apps = sections.flatMap((s) => s.items);
  const tools = sections.flatMap((s) => s.tools ?? []);
  const groupCls = "px-1 py-1 [&_[cmdk-group-heading]]:px-3 [&_[cmdk-group-heading]]:py-1.5 [&_[cmdk-group-heading]]:text-[11px] [&_[cmdk-group-heading]]:font-medium [&_[cmdk-group-heading]]:uppercase [&_[cmdk-group-heading]]:tracking-wider [&_[cmdk-group-heading]]:text-faint";
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title="Command palette" hideClose className="top-[18%] max-w-xl translate-y-0 overflow-hidden p-0 [&>div:first-child]:sr-only">
        <Command label="Command palette" className="flex flex-col">
          <Command.Input autoFocus value={input} onValueChange={setInput} placeholder="Search media, or jump to an app, setting or action…" className="h-12 w-full border-b border-border bg-transparent px-4 text-[15px] outline-none placeholder:text-faint" />
          <Command.List className="max-h-[50vh] overflow-y-auto p-1 scrollbar-thin">
            {!(input.trim().length >= 2 && search.data?.groups.length) && <Command.Empty className="px-4 py-8 text-center text-sm text-muted">{searching ? "Searching your apps…" : "No results."}</Command.Empty>}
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
            <Command.Group heading="Navigate" className={groupCls}>
              <Row value="Go to Home" onSelect={() => run(() => navigate("/"))}><House /> Go to Home</Row>
              {apps.map((a) => (
                <Row key={a.id} value={`Go to ${a.name} ${a.type}`} onSelect={() => run(() => navigate(a.href))}>
                  <AppIcon icon={a.icon} accent={a.accent} size="sm" /> <span className="flex-1">{a.name}</span> <StatusDot state={a.state} />
                </Row>
              ))}
              {tools.map((t) => <Row key={t.id} value={`Go to ${t.label}`} onSelect={() => run(() => navigate(t.href))}>{t.label}</Row>)}
            </Command.Group>
            <Command.Group heading="Actions" className={groupCls}>
              <Row value="Add integration" onSelect={() => run(() => navigate("/settings/integrations?add=1"))}><Plus /> Add integration</Row>
              {tools.filter((t) => t.id === "trash" && t.href.startsWith("/app/")).map((t) => (
                <Row key="sync-trash" value="Sync TRaSH Recyclarr sync now" onSelect={() => run(() => navigate(`${t.href}/status?sync=1`))}><RefreshCw /> Sync TRaSH now (preview first)</Row>
              ))}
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
          <div className="flex items-center justify-between border-t border-border px-4 py-2 text-[11px] text-faint">
            <span className="flex items-center gap-1.5">{searching ? <><LoaderCircle className="size-3 animate-spin" /> Searching your apps…</>
              : search.data?.errors.length && input.trim().length >= 2 ? <><TriangleAlert className="size-3 text-warn" /> {search.data.errors.map((e) => e.name).join(", ")} didn't answer</>
              : "Type 2+ letters to search every app's library."}</span>
            <span><kbd className="rounded border border-border px-1">↵</kbd> select · <kbd className="rounded border border-border px-1">esc</kbd> close</span>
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
