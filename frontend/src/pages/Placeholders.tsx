import { Bell, Sparkles } from "lucide-react";
import { EmptyState } from "@/components/States";

export function NotificationsPage() {
  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold tracking-tight">Notifications</h1>
      <EmptyState icon={Bell} title="Notifications Center arrives in Stage 2">
        It will aggregate health warnings, failed downloads, stuck imports, indexer failures and Proxmox alerts from every configured app. For now, the bell counts apps that are offline or erroring.
      </EmptyState>
    </div>
  );
}

export function TrashPage() {
  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold tracking-tight">TRaSH Profiles</h1>
      <EmptyState icon={Sparkles} title="Recyclarr sync arrives in Stage 11">
        Preview and sync TRaSH Guides quality profiles and custom formats to your Sonarr and Radarr instances, with live output and run history.
      </EmptyState>
    </div>
  );
}
