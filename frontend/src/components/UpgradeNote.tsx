import { CircleArrowUp } from "lucide-react";
import type { TimelineStep } from "@/lib/crossapp";
import { upgradeText } from "@/lib/journey";

/** Under a download: that it's an upgrade, the file it replaces and what comes in its place. */
export function UpgradeNote({ step }: { step: TimelineStep }) {
  const text = upgradeText(step);
  if (!text) return null;
  return (
    <p className="mt-1.5 flex items-start gap-1.5 text-[13px]">
      <CircleArrowUp className="mt-0.5 size-3.5 shrink-0 text-sky-500" />
      <span><span className="font-medium">Upgrade.</span> <span className="text-muted">{text}</span></span>
    </p>
  );
}
