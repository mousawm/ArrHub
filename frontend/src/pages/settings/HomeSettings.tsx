import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { RotateCcw } from "lucide-react";
import { DEFAULT_HOME_SETTINGS, EMPTY_LAYOUT, STRIP_ITEMS, usePref, type HomeLayout, type HomeSettings as HS, type WidgetSize } from "@/lib/home";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { cn } from "@/lib/utils";

const INTERVALS = [{ v: 15, l: "15 s" }, { v: 30, l: "30 s" }, { v: 60, l: "1 min" }, { v: 120, l: "2 min" }, { v: 0, l: "Off" }];

export function HomeSettings() {
  const pref = usePref<HS>("home_settings", DEFAULT_HOME_SETTINGS);
  const layout = usePref<HomeLayout>("home_layout", EMPTY_LAYOUT);
  const [confirm, setConfirm] = useState(false);
  const s = pref.value;
  const qc = useQueryClient();
  const save = (patch: Partial<HS>) => {
    pref.save({ ...s, ...patch }, { onSuccess: () => { for (const queryKey of [["home"], ["alerts", "count"]]) void qc.invalidateQueries({ queryKey }); } });
    toast.success("Home settings saved");
  };

  return (
    <div className="space-y-6">
      <Card className="p-6">
        <h2 className="text-base font-semibold">Auto-refresh</h2>
        <p className="mt-1 text-sm text-muted">How often Home reloads from ArrHub's cache. Each app is polled on its own interval (set per integration).</p>
        <div className="mt-4 flex flex-wrap gap-2" role="radiogroup" aria-label="Refresh interval">
          {INTERVALS.map((i) => (
            <button key={i.v} role="radio" aria-checked={s.refresh_seconds === i.v} onClick={() => save({ refresh_seconds: i.v })}
              className={cn("rounded-xl border px-3.5 py-1.5 text-sm", s.refresh_seconds === i.v ? "border-fg/40 bg-fg/[0.06] font-medium" : "border-border text-muted hover:text-fg")}>{i.l}</button>
          ))}
        </div>
      </Card>
      <Card className="p-6">
        <h2 className="text-base font-semibold">Default widget size</h2>
        <p className="mt-1 text-sm text-muted">Used for widgets you haven't resized. Large widgets show lists, posters and charts.</p>
        <div className="mt-4 flex gap-2" role="radiogroup" aria-label="Default widget size">
          {([["s", "Small"], ["m", "Medium"], ["l", "Large"]] as [WidgetSize, string][]).map(([v, l]) => (
            <button key={v} role="radio" aria-checked={s.default_size === v} onClick={() => save({ default_size: v })}
              className={cn("rounded-xl border px-3.5 py-1.5 text-sm", s.default_size === v ? "border-fg/40 bg-fg/[0.06] font-medium" : "border-border text-muted hover:text-fg")}>{l}</button>
          ))}
        </div>
      </Card>
      <Card className="p-6">
        <h2 className="text-base font-semibold">Summary strip</h2>
        <p className="mt-1 text-sm text-muted">Items only appear when a relevant app is configured (e.g. Pending requests needs Seerr).</p>
        <div className="mt-4 max-w-md space-y-3">
          {STRIP_ITEMS.map((it) => {
            const on = !s.strip_hidden.includes(it.id);
            return (
              <div key={it.id} className="flex items-center justify-between">
                <Label htmlFor={`strip-${it.id}`}>{it.label}</Label>
                <Switch id={`strip-${it.id}`} checked={on} onCheckedChange={(v) => save({ strip_hidden: v ? s.strip_hidden.filter((x) => x !== it.id) : [...s.strip_hidden, it.id] })} />
              </div>
            );
          })}
        </div>
      </Card>
      <Card className="p-6">
        <h2 className="text-base font-semibold">Needs attention</h2>
        <p className="mt-1 text-sm text-muted">The list at the top of Home and the numbers beside your apps in the sidebar.</p>
        <div className="mt-4 flex max-w-md items-center justify-between gap-4">
          <Label htmlFor="show-unalerted">Include problems whose alert rule is off</Label>
          <Switch id="show-unalerted" checked={s.show_unalerted} onCheckedChange={(v) => save({ show_unalerted: v })} />
        </div>
      </Card>
      <Card className="flex flex-wrap items-center justify-between gap-4 p-6">
        <div>
          <h2 className="text-base font-semibold">Reset layout</h2>
          <p className="mt-1 text-sm text-muted">Restore widget order, sizes and visibility to defaults ({layout.value.order.length ? "you have a custom layout" : "already default"}).</p>
        </div>
        <Button variant="danger-outline" onClick={() => setConfirm(true)} disabled={!layout.value.order.length && !layout.value.hidden.length}><RotateCcw /> Reset layout</Button>
      </Card>
      <ConfirmDialog open={confirm} onOpenChange={setConfirm} title="Reset Home layout?" description="Widgets return to sidebar order at the default size, and hidden widgets become visible."
        confirmLabel="Reset layout" onConfirm={() => { layout.save(EMPTY_LAYOUT); setConfirm(false); toast.success("Layout reset"); }} />
    </div>
  );
}
