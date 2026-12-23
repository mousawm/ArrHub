import { Navigate, Route, Routes } from "react-router-dom";
import { RouteTabs } from "@/components/ui/tabs";
import { Browse } from "./Browse";
import { ListPage } from "./ListPage";
import { ListsTab } from "./Lists";
import { DiscoverSettingsTab } from "./Settings";

/** Discover (D42, D43): find something to watch, request it, and follow lists that request for you or that you pick from. */
export function DiscoverPage() {
  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Discover</h1>
        <p className="mt-1 text-sm text-muted">Find something to watch and get it with one click. ArrHub shows what you already have.</p>
      </div>
      <RouteTabs layoutId="tabs-discover" tabs={[{ to: "/discover", label: "Browse", end: true }, { to: "/discover/lists", label: "Lists" }, { to: "/discover/settings", label: "Settings" }]} />
      <Routes>
        <Route index element={<Browse />} />
        <Route path="lists" element={<ListsTab />} />
        <Route path="lists/:id" element={<ListPage />} />
        <Route path="settings" element={<DiscoverSettingsTab />} />
        <Route path="*" element={<Navigate to="/discover" replace />} />
      </Routes>
    </div>
  );
}
