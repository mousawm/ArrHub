import { TriangleAlert } from "lucide-react";
import { appErrorLines, type Reason } from "@/lib/reasons";
import type { AppError } from "@/lib/crossapp";
import { cn } from "@/lib/utils";

/**
 * Why there's a problem, what to do about it, and the app's own words. Only spans, so it can sit inside a button or a paragraph.
 * `brief` leaves out what to do and what the app said, for places with little room.
 */
export function Reasons({ reasons, app, tone = "err", brief, className }: {
  reasons: Reason[] | null | undefined; app?: string; tone?: "err" | "warn" | "muted"; brief?: boolean; className?: string;
}) {
  const list = (reasons ?? []).filter((r) => r.why || r.said);
  if (!list.length) return null;
  return (
    <span className={cn("block space-y-1.5 text-xs", className)}>
      {list.map((r, k) => (
        <span key={k} className="block break-words">
          <span className={cn("block", { err: "text-err", warn: "text-warn", muted: "text-muted" }[tone])}><span className="font-medium">Why: </span>{r.why ?? r.said}</span>
          {!brief && r.fix && <span className="mt-0.5 block text-muted"><span className="font-medium">What to do: </span>{r.fix}</span>}
          {!brief && r.why && r.said && <span className="mt-0.5 block text-faint">{app ?? "The app"} said: “{r.said}”</span>}
        </span>
      ))}
    </span>
  );
}

/** Some apps couldn't be asked: which ones, why, and what that means for what's shown. */
export function AppErrors({ errors, what, className }: { errors: AppError[] | null | undefined; what: string; className?: string }) {
  if (!errors?.length) return null;
  const lines = appErrorLines(errors);
  return (
    <div role="status" className={cn("flex items-start gap-2 rounded-xl border border-warn/30 bg-warn/5 px-3 py-2 text-xs", className)}>
      <TriangleAlert className="mt-0.5 size-3.5 shrink-0 text-warn" />
      <div className="min-w-0">
        <p>Couldn't check {lines.map((l) => l.name).join(", ")}; {what}</p>
        <ul className="mt-0.5 text-muted">{lines.map((l) => <li key={l.name} className="break-words">{l.name}: {l.text}</li>)}</ul>
      </div>
    </div>
  );
}
