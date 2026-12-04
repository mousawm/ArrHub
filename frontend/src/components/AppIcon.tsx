import {
  Boxes, Captions, Clapperboard, Inbox, Languages, Magnet, Newspaper, PlayCircle, Radar, Server, Tv, TvMinimal,
  type LucideIcon,
} from "lucide-react";
import { cn } from "@/lib/utils";

const ICONS: Record<string, LucideIcon> = {
  tv: Tv, clapperboard: Clapperboard, radar: Radar, captions: Captions, languages: Languages, inbox: Inbox,
  "play-circle": PlayCircle, "tv-2": TvMinimal, magnet: Magnet, newspaper: Newspaper, server: Server,
};

export function iconFor(name: string): LucideIcon {
  return ICONS[name] ?? Boxes;
}

/** Accent-tinted app tile. Uses an icon rather than trademarked logos. */
export function AppIcon({ icon, accent, size = "md", className }: { icon: string; accent: string; size?: "xs" | "sm" | "md" | "lg"; className?: string }) {
  const Icon = iconFor(icon);
  const dims = { xs: "size-4 rounded [&_svg]:size-2.5", sm: "size-6 rounded-md [&_svg]:size-3.5", md: "size-9 rounded-xl [&_svg]:size-[18px]", lg: "size-12 rounded-2xl [&_svg]:size-6" }[size];
  return (
    <span
      aria-hidden
      className={cn("inline-grid shrink-0 place-items-center border", dims, className)}
      style={{ color: accent, background: `color-mix(in oklab, ${accent} 14%, transparent)`, borderColor: `color-mix(in oklab, ${accent} 28%, transparent)` }}
    >
      <Icon />
    </span>
  );
}
