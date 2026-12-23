import { useEffect, useMemo, useState } from "react";
import { Outlet, useLocation, useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { motion } from "motion/react";
import { Sidebar } from "./Sidebar";
import { Topbar } from "./Topbar";
import { CommandPalette } from "./CommandPalette";
import { Dialog, DialogContent } from "../ui/dialog";
import { buildNav } from "@/lib/nav";
import { useCatalog, useLiveIntegrations } from "@/lib/queries";
import { api } from "@/lib/api";
import { useAlertCount, usePref, useRefreshAll } from "@/lib/home";
import { cn } from "@/lib/utils";

export function AppShell({ username }: { username: string }) {
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem("arrhub-sidebar") === "collapsed");
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const catalog = useCatalog();
  const integrations = useLiveIntegrations();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const location = useLocation();
  const sidebar = usePref<{ order: string[] }>("sidebar", { order: [] });
  const orderKey = (sidebar.value.order ?? []).join(",");
  const alerts = useAlertCount().data;
  const alertCount = alerts?.count ?? 0;
  const sections = useMemo(() => buildNav(catalog.data, integrations.data, orderKey ? orderKey.split(",") : [], alerts?.apps), [catalog.data, integrations.data, orderKey, alerts?.apps]);

  useEffect(() => localStorage.setItem("arrhub-sidebar", collapsed ? "collapsed" : "expanded"), [collapsed]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((o) => !o);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // Ask the apps again too: the pages mostly show what ArrHub last heard from them
  const refreshAll = useRefreshAll();
  const refresh = () => { void qc.invalidateQueries(); if (!refreshAll.isPending) refreshAll.mutate(); };
  const logout = async () => {
    await api("/api/auth/logout", { method: "POST" }).catch(() => undefined);
    qc.clear();
    navigate("/login", { replace: true });
  };

  return (
    <div className="flex min-h-full">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:start-3 focus:top-3 focus:z-50 focus:rounded-lg focus:bg-elevated focus:px-3 focus:py-2">Skip to content</a>
      <aside className={cn("hidden shrink-0 border-e border-border bg-bg-subtle/60 transition-[width] duration-200 md:block", collapsed ? "w-[68px]" : "w-64")}>
        <div className="sticky top-0 h-screen">
          <Sidebar sections={sections} collapsed={collapsed} onToggle={() => setCollapsed((c) => !c)} />
        </div>
      </aside>
      <Dialog open={mobileOpen} onOpenChange={setMobileOpen}>
        <DialogContent side="start" title="Navigation" className="bg-bg-subtle p-0">
          <Sidebar sections={sections} collapsed={false} mobile onNavigate={() => setMobileOpen(false)} />
        </DialogContent>
      </Dialog>
      <div className="flex min-w-0 flex-1 flex-col">
        <Topbar username={username} onOpenPalette={() => setPaletteOpen(true)} onRefresh={refresh} onLogout={logout} onOpenMenu={() => setMobileOpen(true)} alertCount={alertCount} refreshing={refreshAll.isPending} />
        <main id="main" className="flex-1 px-4 py-6 md:px-8 md:py-8">
            {/* Keyed per page so a new page fades in. No AnimatePresence: its "wait" mode remounted the
                current page when unrelated data (app statuses) refreshed, wiping in-progress state. */}
            <motion.div key={location.pathname.split("/").slice(0, 3).join("/")} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} transition={{ duration: 0.16 }} className="mx-auto max-w-7xl">
              <Outlet />
            </motion.div>
        </main>
      </div>
      <CommandPalette open={paletteOpen} onOpenChange={setPaletteOpen} sections={sections} onRefresh={refresh} onLogout={logout} />
      {integrations.isError && <span className="sr-only">Failed to load integrations</span>}
    </div>
  );
}
