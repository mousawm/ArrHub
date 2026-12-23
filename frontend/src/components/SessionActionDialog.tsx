import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { appErr } from "@/lib/apps";
import type { Stream } from "@/lib/media";
import { ConfirmDialog } from "./ui/confirm-dialog";
import { Label } from "./ui/label";

export interface PendingSessionAction { integrationId: number; serverName: string; stream: Stream; action: "stop" | "message" | "terminate" }

/** Stop / terminate / message a playback session. Not reversible, so always confirmed. */
export function SessionActionDialog({ pending, onClose }: { pending: PendingSessionAction | null; onClose: () => void }) {
  const [message, setMessage] = useState("");
  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: (p: PendingSessionAction) => api(`/api/apps/${p.integrationId}/sessions/${encodeURIComponent(p.stream.id)}/action`, {
      method: "POST", json: { action: p.action, message: message.trim() || null, label: `${p.stream.user} · ${p.stream.title}` },
    }),
    onSuccess: (_d, p) => {
      toast.success(p.action === "message" ? `Message sent to ${p.stream.user}` : `Stopped ${p.stream.user}'s stream`, { description: p.stream.title });
      qc.invalidateQueries({ queryKey: ["now-playing"] });
      qc.invalidateQueries({ queryKey: ["app", p.integrationId, "sessions"] });
      setMessage(""); onClose();
    },
    onError: (e) => toast.error("Couldn't complete that", { description: appErr(e) }),
  });
  if (!pending) return null;
  const { stream: s, action } = pending;
  const isMsg = action === "message";
  return (
    <ConfirmDialog open onOpenChange={(o) => { if (!o) { setMessage(""); onClose(); } }} destructive={!isMsg} hold={false} busy={m.isPending}
      title={isMsg ? `Send a message to ${s.user}?` : `Stop ${s.user}'s stream?`}
      description={<>{s.title}{s.subtitle ? ` · ${s.subtitle}` : ""} on {s.device ?? "their device"} ({pending.serverName})</>}
      diff={isMsg ? undefined : [{ field: "Playback", from: s.state, to: "stopped" }]}
      confirmLabel={isMsg ? "Send message" : "Stop stream"} onConfirm={() => { if (!isMsg || message.trim()) m.mutate(pending); }}>
      <div className="space-y-1.5">
        <Label htmlFor="sess-msg">{isMsg ? "Message" : "Message shown to the viewer (optional)"}</Label>
        <textarea id="sess-msg" value={message} onChange={(e) => setMessage(e.target.value)} maxLength={300} rows={3}
          placeholder={isMsg ? "e.g. Server restarting in 5 minutes" : "e.g. Stopping for maintenance, back in 10 minutes"}
          className="w-full rounded-xl border border-border bg-bg-subtle px-3 py-2 text-sm outline-none focus:border-ring" />
        {pending.action === "stop" && <p className="text-xs text-faint">Jellyfin doesn't show a reason when stopping; send a message first if you want to explain.</p>}
      </div>
    </ConfirmDialog>
  );
}
