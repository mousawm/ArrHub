import { Sparkles } from "lucide-react";
import { EmptyState } from "@/components/States";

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
