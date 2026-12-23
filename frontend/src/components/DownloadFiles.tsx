import { CircleArrowUp, Download, HardDrive, type LucideIcon } from "lucide-react";
import type { TimelineStep } from "@/lib/crossapp";
import { swapOf } from "@/lib/journey";
import { cn, formatBytes } from "@/lib/utils";

/** What a download brings: its release, or for an upgrade the file that's there now against the one that replaces it. */
export function DownloadFiles({ step }: { step: TimelineStep }) {
  const swap = swapOf(step), first = [step.queue?.quality, step.queue?.size ? formatBytes(step.queue.size) : null].filter(Boolean).join(" · ");
  if (!swap && first) return <dl className="mt-2.5 text-[13px]"><File icon={Download} label="New file" what={first} name={step.release} isNew /></dl>;
  if (!swap) return step.release ? <p className="mt-0.5 break-words text-xs text-faint">{step.release}</p> : null;
  return (
    <dl className="mt-2.5 space-y-2 text-[13px]">
      <File icon={HardDrive} label="On disk" what={swap.have} name={swap.file} />
      <File icon={CircleArrowUp} label="New file" what={swap.next} name={step.release} isNew />
    </dl>
  );
}

function File({ icon: Icon, label, what, name, isNew }: { icon: LucideIcon; label: string; what: string; name?: string | null; isNew?: boolean }) {
  return (
    <div className="flex gap-3">
      <dt className={cn("flex w-20 shrink-0 items-start gap-1.5", isNew ? "text-sky-500" : "text-muted")}><Icon className="mt-0.5 size-3.5 shrink-0" />{label}</dt>
      <dd className="min-w-0">
        <span className="font-medium">{what}</span>
        {name && <span className="block break-words text-xs text-muted">{name}</span>}
      </dd>
    </div>
  );
}
