import { Monitor, Moon, Rows3, Rows4, Sun } from "lucide-react";
import { Card } from "@/components/ui/card";
import { useTheme } from "@/lib/theme";
import { cn } from "@/lib/utils";

function Choice({ active, onClick, icon: Icon, label }: { active: boolean; onClick: () => void; icon: typeof Sun; label: string }) {
  return (
    <button onClick={onClick} aria-pressed={active} className={cn("flex flex-1 flex-col items-center gap-2 rounded-xl border p-4 text-sm transition-all", active ? "border-fg/40 bg-fg/[0.06] font-medium" : "border-border text-muted hover:border-border-strong hover:text-fg")}>
      <Icon className="size-5" /> {label}
    </button>
  );
}

export function AppearanceSettings() {
  const { theme, setTheme, density, setDensity } = useTheme();
  return (
    <div className="space-y-6">
      <Card className="p-6">
        <h2 className="text-base font-semibold">Theme</h2>
        <div className="mt-4 flex max-w-md gap-3">
          <Choice active={theme === "dark"} onClick={() => setTheme("dark")} icon={Moon} label="Dark" />
          <Choice active={theme === "light"} onClick={() => setTheme("light")} icon={Sun} label="Light" />
        </div>
      </Card>
      <Card className="p-6">
        <h2 className="text-base font-semibold">Density</h2>
        <div className="mt-4 flex max-w-md gap-3">
          <Choice active={density === "comfortable"} onClick={() => setDensity("comfortable")} icon={Rows3} label="Comfortable" />
          <Choice active={density === "compact"} onClick={() => setDensity("compact")} icon={Rows4} label="Compact" />
        </div>
      </Card>
      <Card className="flex items-start gap-3 p-6 text-sm text-muted">
        <Monitor className="mt-0.5 size-4 shrink-0" />
        Per-app accent colors are set on each integration. Sidebar section order arrives in Stage 12.
      </Card>
    </div>
  );
}
