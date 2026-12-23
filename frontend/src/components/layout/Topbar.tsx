import { Link } from "react-router-dom";
import { Bell, LogOut, Menu, Moon, RefreshCw, Search, Sun, UserRound } from "lucide-react";
import { useIsFetching } from "@tanstack/react-query";
import { Button } from "../ui/button";
import { Tooltip } from "../ui/tooltip";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from "../ui/dropdown-menu";
import { useTheme } from "@/lib/theme";
import { cn } from "@/lib/utils";

export function Topbar({ username, onOpenPalette, onRefresh, onLogout, onOpenMenu, alertCount, refreshing }: {
  username: string; onOpenPalette: () => void; onRefresh: () => void; onLogout: () => void; onOpenMenu: () => void; alertCount: number; refreshing?: boolean;
}) {
  const { theme, toggle } = useTheme();
  const fetching = useIsFetching() > 0 || !!refreshing;
  const isMac = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform);
  return (
    <header className="sticky top-0 z-30 flex h-14 items-center gap-2 border-b border-border bg-bg/80 px-3 backdrop-blur-md md:px-6">
      <Button variant="ghost" size="icon" className="shrink-0 md:hidden" onClick={onOpenMenu} aria-label="Open navigation"><Menu /></Button>
      <button
        onClick={onOpenPalette}
        className="flex h-9 w-full min-w-0 max-w-md items-center gap-2 rounded-xl border border-border bg-card px-3 text-sm text-faint transition-colors hover:border-border-strong hover:text-muted"
        aria-label="Search and commands"
      >
        <Search className="size-4" />
        <span className="flex-1 truncate text-start"><span className="sm:hidden">Search…</span><span className="hidden sm:inline">Search or run a command…</span></span>
        <kbd className="hidden rounded-md border border-border px-1.5 py-0.5 text-[11px] font-medium sm:inline">{isMac ? "⌘" : "Ctrl"} K</kbd>
      </button>
      <div className="ms-auto flex shrink-0 items-center gap-1">
        <Tooltip content="Notifications">
          <Button variant="ghost" size="icon" asChild>
            <Link to="/notifications" aria-label={`Notifications (${alertCount})`} className="relative">
              <Bell />
              {alertCount > 0 && (
                <span className="absolute end-1 top-1 grid min-w-4 place-items-center rounded-full bg-err px-1 text-[10px] font-semibold leading-4 text-white tabular">{alertCount > 99 ? "99+" : alertCount}</span>
              )}
            </Link>
          </Button>
        </Tooltip>
        <Tooltip content="Refresh">
          <Button variant="ghost" size="icon" onClick={onRefresh} aria-label="Refresh"><RefreshCw className={cn(fetching && "animate-spin")} /></Button>
        </Tooltip>
        <Tooltip content={theme === "dark" ? "Light theme" : "Dark theme"}>
          <Button variant="ghost" size="icon" onClick={toggle} aria-label="Toggle theme">{theme === "dark" ? <Sun /> : <Moon />}</Button>
        </Tooltip>
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="ghost" size="icon" aria-label="User menu"><UserRound /></Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent>
            <DropdownMenuLabel>Signed in as <span className="font-medium text-fg">{username}</span></DropdownMenuLabel>
            <DropdownMenuSeparator />
            <DropdownMenuItem asChild><Link to="/settings/account"><UserRound /> Account & security</Link></DropdownMenuItem>
            <DropdownMenuItem onSelect={onLogout}><LogOut /> Log out</DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
    </header>
  );
}
