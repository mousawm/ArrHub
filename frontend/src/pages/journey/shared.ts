import {
  Captions, CircleCheck, CircleDashed, CircleHelp, CirclePause, CircleX, Download, FolderInput, HardDrive, Inbox, Languages, Library, LoaderCircle, Search, Tv,
  type LucideIcon,
} from "lucide-react";
import type { StepState } from "@/lib/crossapp";

export const STATE: Record<StepState, { icon: LucideIcon; label: string; text: string; ring: string; line: string }> = {
  done: { icon: CircleCheck, label: "Done", text: "text-ok", ring: "border-ok/50 bg-ok/10", line: "bg-ok/50" },
  active: { icon: LoaderCircle, label: "In progress", text: "text-sky-500", ring: "border-sky-500/50 bg-sky-500/10", line: "bg-border" },
  waiting: { icon: CirclePause, label: "Waiting", text: "text-amber-500", ring: "border-amber-500/50 bg-amber-500/10", line: "bg-border" },
  failed: { icon: CircleX, label: "Problem", text: "text-err", ring: "border-err/50 bg-err/10", line: "bg-border" },
  pending: { icon: CircleDashed, label: "Not yet", text: "text-faint", ring: "border-border bg-card", line: "bg-border" },
  unknown: { icon: CircleHelp, label: "Unknown", text: "text-warn", ring: "border-warn/50 bg-warn/10", line: "bg-border" },
};

export const STAGE_ICON: Record<string, LucideIcon> = {
  have: HardDrive, requested: Inbox, approved: CircleCheck, added: Library, search: Search, grabbed: Search, download: Download, downloading: Download,
  import: FolderInput, imported: FolderInput, subtitles: Captions, translate: Languages, translated: Languages, available: Tv,
};

export type JourneyTab = "way" | "movies" | "shows";
export const TABS: { key: JourneyTab; label: string }[] = [
  { key: "way", label: "On their way" }, { key: "movies", label: "Movies" }, { key: "shows", label: "Shows" },
];
export const tabOf = (v: string | null): JourneyTab => (v === "movies" || v === "shows" ? v : "way");
