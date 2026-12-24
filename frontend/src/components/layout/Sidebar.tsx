import { NavLink } from "react-router-dom";
import { ArrowUpCircle, BarChart3, Bell, Brain, Cable, ChevronsLeft, ChevronsRight, Compass, House, MonitorPlay, Route, Settings, Sparkles } from "lucide-react";
import { useBrainBrief } from "@/lib/brain";
import { useUpdateStatus } from "@/lib/updates";
import type { NavSection } from "@/lib/nav";
import { AppIcon } from "../AppIcon";
import { StatusDot, needAttention } from "../Status";
import { Tooltip } from "../ui/tooltip";
import { cn } from "@/lib/utils";

function Item({ to, label, collapsed, children, end, onNavigate }: { to: string; label: string; collapsed: boolean; children: React.ReactNode; end?: boolean; onNavigate?: () => void }) {
  const link = (
    <NavLink
      to={to}
      end={end}
      onClick={onNavigate}
      aria-label={collapsed ? label : undefined}
      className={({ isActive }) =>
        cn(
          "group flex h-9 items-center gap-2.5 rounded-xl px-2.5 text-sm transition-colors",
          isActive ? "bg-fg/[0.08] text-fg font-medium" : "text-muted hover:bg-fg/[0.05] hover:text-fg",
          collapsed && "justify-center px-0",
        )
      }
    >
      {children}
    </NavLink>
  );
  return collapsed ? <Tooltip content={label} side="right">{link}</Tooltip> : link;
}

export function Sidebar({ sections, collapsed, onToggle, onNavigate, mobile }: {
  sections: NavSection[]; collapsed: boolean; onToggle?: () => void; onNavigate?: () => void; mobile?: boolean;
}) {
  return (
    <div className="flex h-full flex-col">
      <div className={cn("flex h-14 items-center gap-2.5 px-4", collapsed && "justify-center px-0")}>
        <span className="grid size-8 place-items-center rounded-xl bg-primary text-primary-fg shadow-sm">
          <svg viewBox="0 0 32 32" className="size-5" aria-hidden><path d="M8 22 16 8l8 14" fill="none" stroke="currentColor" strokeWidth="2.8" strokeLinecap="round" strokeLinejoin="round" /><circle cx="16" cy="19" r="2.6" fill="#34d399" /></svg>
        </span>
        {!collapsed && <span className="text-[15px] font-semibold tracking-tight">ArrHub</span>}
      </div>

      <nav aria-label="Main" className="flex-1 space-y-5 overflow-y-auto px-3 py-2 scrollbar-thin">
        <div className="space-y-0.5">
          <Item to="/" end label="Home" collapsed={collapsed} onNavigate={onNavigate}><House className="size-[18px] shrink-0" />{!collapsed && "Home"}</Item>
          <Item to="/discover" label="Discover" collapsed={collapsed} onNavigate={onNavigate}><Compass className="size-[18px] shrink-0" />{!collapsed && "Discover"}</Item>
          <Item to="/journey" label="Media journey" collapsed={collapsed} onNavigate={onNavigate}><Route className="size-[18px] shrink-0" />{!collapsed && "Media journey"}</Item>
          <BrainItem collapsed={collapsed} onNavigate={onNavigate} />
        </div>
        {sections.map((s) => (
          <div key={s.id} className="space-y-0.5" role="group" aria-label={s.label}>
            {!collapsed ? (
              <p className="px-2.5 pb-1 text-[11px] font-medium uppercase tracking-wider text-faint">{s.label}</p>
            ) : (
              <div className="mx-auto mb-1 h-px w-6 bg-border" />
            )}
            {s.items.map((a) => (
              <Item key={a.id} to={a.href} label={`${a.name} (${a.state}${a.warnings ? `, ${needAttention(a.warnings)}` : ""})`} collapsed={collapsed} onNavigate={onNavigate}>
                <span className="relative">
                  <AppIcon icon={a.icon} accent={a.accent} size="sm" />
                  {collapsed && <StatusDot state={a.state} warnings={a.warnings} className="absolute -end-0.5 -top-0.5 ring-2 ring-bg rounded-full" />}
                </span>
                {!collapsed && (
                  <>
                    <span className="min-w-0 flex-1 truncate">{a.name}</span>
                    {a.warnings > 0 && <span aria-hidden className="text-[11px] font-medium text-muted tabular">{a.warnings}</span>}
                    <StatusDot state={a.state} warnings={a.warnings} />
                  </>
                )}
              </Item>
            ))}
            {s.tools?.map((t) => (
              <Item key={t.id} to={t.href} label={t.label} collapsed={collapsed} onNavigate={onNavigate}>
                {t.id === "trash" ? <Sparkles className="size-[18px] shrink-0 text-emerald-500" /> : t.id === "now-playing" ? <MonitorPlay className="size-[18px] shrink-0" /> : t.id === "statistics" ? <BarChart3 className="size-[18px] shrink-0" /> : t.id === "connections" ? <Cable className="size-[18px] shrink-0" /> : <Bell className="size-[18px] shrink-0" />}
                {!collapsed && t.label}
              </Item>
            ))}
          </div>
        ))}
      </nav>

      <div className="space-y-0.5 border-t border-border px-3 py-3">
        <UpdateItem collapsed={collapsed} onNavigate={onNavigate} />
        <Item to="/settings" label="Settings" collapsed={collapsed} onNavigate={onNavigate}><Settings className="size-[18px] shrink-0" />{!collapsed && "Settings"}</Item>
        {!mobile && onToggle && (
          <button
            onClick={onToggle}
            className={cn("flex h-9 w-full items-center gap-2.5 rounded-xl px-2.5 text-sm text-faint hover:bg-fg/[0.05] hover:text-fg", collapsed && "justify-center px-0")}
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          >
            {collapsed ? <ChevronsRight className="size-[18px] rtl:rotate-180" /> : <><ChevronsLeft className="size-[18px] rtl:rotate-180" /> Collapse</>}
          </button>
        )}
      </div>
    </div>
  );
}

/** The Brain, with how many suggestions wait for a decision. */
function BrainItem({ collapsed, onNavigate }: { collapsed: boolean; onNavigate?: () => void }) {
  const n = useBrainBrief().data?.waiting ?? 0;
  return (
    <Item to="/brain" label={n ? `Brain (${n} waiting for you)` : "Brain"} collapsed={collapsed} onNavigate={onNavigate}>
      <Brain className="size-[18px] shrink-0" />
      {!collapsed && <><span className="flex-1">Brain</span>{n > 0 && <span className="rounded-full bg-fg/10 px-1.5 text-[11px] font-medium tabular" aria-label={`${n} waiting for you`}>{n > 99 ? "99+" : n}</span>}</>}
    </Item>
  );
}

/** Shown only when a newer ArrHub release exists (icon + text, never color alone). */
function UpdateItem({ collapsed, onNavigate }: { collapsed: boolean; onNavigate?: () => void }) {
  const q = useUpdateStatus();
  if (!q.data?.update_available) return null;
  const label = `ArrHub ${q.data.latest} available`;
  return (
    <Item to="/settings/updates" label={label} collapsed={collapsed} onNavigate={onNavigate}>
      <ArrowUpCircle className="size-[18px] shrink-0 text-info" />{!collapsed && <span className="truncate">Update: {q.data.latest}</span>}
    </Item>
  );
}
