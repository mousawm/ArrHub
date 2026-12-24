import { useEffect } from "react";
import { Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { useAuth, qk } from "@/lib/queries";
import { AppShell } from "@/components/layout/AppShell";
import { Skeleton } from "@/components/ui/skeleton";
import { LoginPage, SetupPage } from "@/pages/Auth";
import { HomePage } from "@/pages/Home";
import { AppTabPage } from "@/pages/AppTab";
import { SettingsPage } from "@/pages/settings/SettingsLayout";
import { TrashPage } from "@/pages/trash/TrashPage";
import { NotificationsPage } from "@/pages/Notifications";
import { NowPlayingPage } from "@/pages/NowPlayingPage";
import { StatisticsPage } from "@/pages/StatisticsPage";
import { TimelinePage } from "@/pages/TimelinePage";
import { JourneyPage } from "@/pages/JourneyPage";
import { DiscoverPage } from "@/pages/discover/DiscoverPage";
import { BrainPage } from "@/pages/brain/BrainPage";
import { ConnectionsPage } from "@/pages/ConnectionsPage";

export default function App() {
  const auth = useAuth();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const location = useLocation();

  useEffect(() => {
    const onUnauth = () => { qc.invalidateQueries({ queryKey: qk.auth }); navigate("/login", { replace: true }); };
    window.addEventListener("arrhub:unauthorized", onUnauth);
    return () => window.removeEventListener("arrhub:unauthorized", onUnauth);
  }, [qc, navigate]);

  if (auth.isLoading) {
    return <div className="grid h-full place-items-center"><Skeleton className="size-12 rounded-2xl" /></div>;
  }
  if (auth.isError) {
    return <div className="grid h-full place-items-center p-6 text-center text-sm text-muted">ArrHub's backend isn't responding. Check the container logs, then reload.</div>;
  }
  const { needs_setup, user } = auth.data!;
  if (needs_setup && location.pathname !== "/setup") return <Navigate to="/setup" replace />;
  if (!needs_setup && !user && location.pathname !== "/login") return <Navigate to="/login" replace />;

  return (
    <Routes>
      <Route path="/setup" element={needs_setup ? <SetupPage /> : <Navigate to="/" replace />} />
      <Route path="/login" element={user ? <Navigate to="/" replace /> : <LoginPage />} />
      <Route element={<AppShell username={user?.username ?? ""} />}>
        <Route index element={<HomePage />} />
        <Route path="app/:id/*" element={<AppTabPage />} />
        <Route path="tools/trash/*" element={<TrashPage />} />
        <Route path="tools/now-playing" element={<NowPlayingPage />} />
        <Route path="tools/statistics" element={<StatisticsPage />} />
        <Route path="timeline" element={<TimelinePage />} />
        <Route path="journey" element={<JourneyPage />} />
        <Route path="discover/*" element={<DiscoverPage />} />
        <Route path="brain/*" element={<BrainPage />} />
        <Route path="connections" element={<ConnectionsPage />} />
        <Route path="notifications" element={<NotificationsPage />} />
        <Route path="settings/*" element={<SettingsPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}
