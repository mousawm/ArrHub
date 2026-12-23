import { NavLink } from "react-router-dom";
import { motion } from "motion/react";
import { cn } from "@/lib/utils";

/** Route-driven horizontal sub-tabs with an animated underline. */
export function RouteTabs({ tabs, layoutId }: { tabs: { to: string; label: string; end?: boolean }[]; layoutId: string }) {
  return (
    <nav className="flex gap-1 overflow-x-auto overflow-y-hidden border-b border-border scrollbar-thin" aria-label="Sections">
      {tabs.map((t) => (
        <NavLink
          key={t.to}
          to={t.to}
          end={t.end}
          className={({ isActive }) =>
            cn("relative whitespace-nowrap px-3 pb-2.5 pt-1 text-sm transition-colors", isActive ? "text-fg" : "text-muted hover:text-fg")
          }
        >
          {({ isActive }) => (
            <>
              {t.label}
              {isActive && (
                <motion.span layoutId={layoutId} className="absolute inset-x-2 bottom-0 h-0.5 rounded-full bg-fg" transition={{ type: "spring", stiffness: 500, damping: 40 }} />
              )}
            </>
          )}
        </NavLink>
      ))}
    </nav>
  );
}
