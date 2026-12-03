import { NavLink, Navigate, Route, Routes } from "react-router-dom";
import { Construction } from "lucide-react";
import { SETTINGS_SECTIONS } from "@/components/layout/CommandPalette";
import { EmptyState } from "@/components/States";
import { cn } from "@/lib/utils";
import { IntegrationsSettings } from "./Integrations";
import { AccountSettings } from "./Account";
import { AppearanceSettings } from "./Appearance";
import { HomeSettings } from "./HomeSettings";

const LATER: Record<string, { stage: number; text: string }> = {
  trash: { stage: 11, text: "Recyclarr YAML editor, schedule, and which Sonarr/Radarr instances to sync." },
  notifications: { stage: 12, text: "Alert rules (disk, RAM, failing indexers, stuck imports) and Apprise targets." },
  backup: { stage: 12, text: "Export and import all ArrHub settings as an encrypted file." },
};

export function SettingsPage() {
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Settings</h1>
        <p className="mt-1 text-sm text-muted">Everything ArrHub does is configured here. No config files to edit.</p>
      </div>
      <div className="flex flex-col gap-8 lg:flex-row">
        <nav aria-label="Settings sections" className="flex shrink-0 gap-1 overflow-x-auto lg:w-52 lg:flex-col scrollbar-thin">
          {SETTINGS_SECTIONS.map((s) => (
            <NavLink key={s.id} to={`/settings/${s.id}`} className={({ isActive }) => cn("whitespace-nowrap rounded-xl px-3 py-2 text-sm transition-colors", isActive ? "bg-fg/[0.08] font-medium text-fg" : "text-muted hover:bg-fg/[0.05] hover:text-fg")}>
              {s.label}
            </NavLink>
          ))}
        </nav>
        <div className="min-w-0 flex-1">
          <Routes>
            <Route index element={<Navigate to="/settings/integrations" replace />} />
            <Route path="integrations" element={<IntegrationsSettings />} />
            <Route path="account" element={<AccountSettings />} />
            <Route path="appearance" element={<AppearanceSettings />} />
            <Route path="home" element={<HomeSettings />} />
            {Object.entries(LATER).map(([id, v]) => (
              <Route key={id} path={id} element={<EmptyState icon={Construction} title={`${SETTINGS_SECTIONS.find((s) => s.id === id)?.label} settings arrive in Stage ${v.stage}`}>{v.text}</EmptyState>} />
            ))}
            <Route path="*" element={<Navigate to="/settings/integrations" replace />} />
          </Routes>
        </div>
      </div>
    </div>
  );
}
