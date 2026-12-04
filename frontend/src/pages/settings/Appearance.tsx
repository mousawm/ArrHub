import { useMemo, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { ArrowDown, ArrowUp, Moon, RotateCcw, Rows3, Rows4, Sun } from "lucide-react";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { api } from "@/lib/api";
import { appErr } from "@/lib/apps";
import { usePref } from "@/lib/home";
import { buildNav } from "@/lib/nav";
import { useCatalog, useIntegrations } from "@/lib/queries";
import { useTheme } from "@/lib/theme";
import type { Integration } from "@/lib/types";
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
      <SidebarOrderCard />
      <AccentCard />
    </div>
  );
}

/** Sidebar section order, saved per user (pref "sidebar"). Apps inside a section follow Settings → Integrations order. */
function SidebarOrderCard() {
  const catalog = useCatalog();
  const integrations = useIntegrations();
  const pref = usePref<{ order: string[] }>("sidebar", { order: [] });
  const sections = useMemo(() => buildNav(catalog.data, integrations.data, pref.value.order ?? []), [catalog.data, integrations.data, pref.value.order]);
  const ids = sections.map((s) => s.id as string);
  const move = (i: number, d: -1 | 1) => {
    const next = [...ids];
    [next[i], next[i + d]] = [next[i + d], next[i]];
    pref.save({ order: next });
    toast.success(`Moved ${sections[i].label} ${d < 0 ? "up" : "down"}`);
  };
  return (
    <Card className="p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold">Sidebar order</h2>
          <p className="mt-1 text-sm text-muted">The order of sections in the sidebar. Apps inside a section follow the order in Integrations.</p>
        </div>
        {(pref.value.order ?? []).length > 0 && <Button size="sm" variant="ghost" onClick={() => { pref.save({ order: [] }); toast.success("Sidebar order reset"); }}><RotateCcw /> Reset</Button>}
      </div>
      <ol className="mt-4 max-w-md divide-y divide-border rounded-xl border border-border" aria-label="Sidebar sections">
        {sections.map((s, i) => (
          <li key={s.id} className="flex items-center gap-2 px-3 py-2 text-sm">
            <span className="w-5 text-xs text-faint">{i + 1}</span>
            <span className="flex-1">{s.label}<span className="ms-2 text-xs text-faint">{s.id === "tools" ? `${s.tools?.length ?? 0} tools` : `${s.items.length} app${s.items.length === 1 ? "" : "s"}`}</span></span>
            <Button size="icon-sm" variant="ghost" aria-label={`Move ${s.label} up`} disabled={i === 0} onClick={() => move(i, -1)}><ArrowUp /></Button>
            <Button size="icon-sm" variant="ghost" aria-label={`Move ${s.label} down`} disabled={i === sections.length - 1} onClick={() => move(i, 1)}><ArrowDown /></Button>
          </li>
        ))}
      </ol>
    </Card>
  );
}

const SWATCHES = ["#22c55e", "#3b82f6", "#a855f7", "#f59e0b", "#ef4444", "#06b6d4", "#ec4899", "#64748b"];

/** Per-app accent overrides (the color beside each app in the sidebar and on its page). */
function AccentCard() {
  const qc = useQueryClient();
  const integrations = useIntegrations();
  const [busy, setBusy] = useState<number | null>(null);
  const patch = useMutation({
    mutationFn: ({ app, color }: { app: Integration; color: string | null }) => { setBusy(app.id); return api<Integration>(`/api/integrations/${app.id}`, { method: "PATCH", json: { accent_color: color } }); },
    onSuccess: (r) => { toast.success(r.accent_color ? `${r.name} accent set to ${r.accent_color}` : `${r.name} uses its default accent`); qc.invalidateQueries({ queryKey: ["integrations"] }); },
    onError: (e) => toast.error("Couldn't change the accent", { description: appErr(e) }),
    onSettled: () => setBusy(null),
  });
  const apps = integrations.data ?? [];
  return (
    <Card className="p-6">
      <h2 className="text-base font-semibold">App accents</h2>
      <p className="mt-1 text-sm text-muted">The color shown next to each app. Status never relies on color: it always has an icon and a label.</p>
      {!apps.length ? <p className="mt-4 text-sm text-faint">Add an integration first.</p> : (
        <ul className="mt-4 divide-y divide-border rounded-xl border border-border" aria-label="App accents">
          {apps.map((a) => (
            <li key={a.id} className="flex flex-wrap items-center gap-3 px-3 py-2 text-sm">
              <span className="size-3 rounded-full ring-1 ring-border" style={{ background: a.accent }} aria-hidden />
              <span className="min-w-32 flex-1">{a.name}<span className="ms-2 text-xs text-faint">{a.accent_color ? "custom" : "default"}</span></span>
              <div className="flex flex-wrap items-center gap-1" role="group" aria-label={`${a.name} accent`}>
                {SWATCHES.map((c) => (
                  <button key={c} type="button" aria-label={`Use ${c}`} aria-pressed={a.accent_color?.toLowerCase() === c} disabled={busy === a.id}
                    onClick={() => patch.mutate({ app: a, color: c })}
                    className={cn("size-6 rounded-full ring-offset-2 ring-offset-card transition", a.accent_color?.toLowerCase() === c ? "ring-2 ring-fg" : "hover:scale-110")} style={{ background: c }} />
                ))}
                <input type="color" aria-label={`Custom color for ${a.name}`} className="ms-1 size-7 cursor-pointer rounded border border-border bg-transparent" value={a.accent_color ?? a.accent}
                  onChange={(e) => patch.mutate({ app: a, color: e.target.value })} disabled={busy === a.id} />
                {a.accent_color && <Button size="sm" variant="ghost" disabled={busy === a.id} onClick={() => patch.mutate({ app: a, color: null })}>Default</Button>}
              </div>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
