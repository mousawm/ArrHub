import { cn } from "@/lib/utils";

export function Skeleton({ className }: { className?: string }) {
  return (
    <div
      aria-hidden
      className={cn(
        "rounded-lg bg-[linear-gradient(90deg,var(--bg-subtle)_0%,var(--card-hover)_40%,var(--bg-subtle)_80%)] bg-[length:200%_100%] animate-shimmer",
        className,
      )}
    />
  );
}
