import { useState } from "react";
import { ChevronDown, Play, Zap } from "lucide-react";
import { ARR_ACTIONS, useArrCommand } from "@/lib/apps";
import type { Integration } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";

export function ArrActionsMenu({ app }: { app: Integration }) {
  const actions = ARR_ACTIONS[app.type] ?? [];
  const cmd = useArrCommand(app);
  const [pending, setPending] = useState<(typeof actions)[number] | null>(null);
  if (!actions.length) return null;
  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild><Button variant="secondary" size="sm"><Zap /> Actions <ChevronDown className="opacity-60" /></Button></DropdownMenuTrigger>
        <DropdownMenuContent className="w-60">
          {actions.map((a, i) => (
            <div key={a.id}>
              {i === 3 && actions.length > 3 && <DropdownMenuSeparator />}
              <DropdownMenuItem onSelect={() => setPending(a)}><Play /> {a.label}</DropdownMenuItem>
            </div>
          ))}
        </DropdownMenuContent>
      </DropdownMenu>
      {pending && (
        <ConfirmDialog open onOpenChange={(o) => !o && setPending(null)} title={`${pending.label} on ${app.name}?`}
          description={pending.help} confirmLabel={`Run ${pending.label}`}
          diff={[{ field: "Command", from: "idle", to: "queued" }]}
          onConfirm={() => { cmd.mutate({ action: pending.id, label: pending.label }); setPending(null); }} />
      )}
    </>
  );
}
