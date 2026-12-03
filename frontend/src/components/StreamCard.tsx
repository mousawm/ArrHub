import { useState } from "react";
import { Link } from "react-router-dom";
import { ChevronDown, Cpu, Globe, House, ImageOff, MessageSquare, Pause, Play, Square, Loader2 } from "lucide-react";
import { METHOD, clock, mbps, type Stream } from "@/lib/media";
import { Button } from "./ui/button";
import { Card } from "./ui/card";
import { Bar, Pill } from "./widgets/primitives";
import { cn } from "@/lib/utils";

export function StreamCard({ s, integrationId, accent, showServer, canStop, serverType, onAction }: {
  s: Stream; integrationId: number; accent: string; showServer?: boolean; canStop: boolean; serverType: string;
  onAction: (action: "stop" | "message" | "terminate") => void;
}) {
  const [open, setOpen] = useState(false);
  const [imgFailed, setImgFailed] = useState(false);
  const m = METHOD[s.method] ?? METHOD.direct_play;
  const img = s.image && !imgFailed ? `/api/integrations/${integrationId}/image?path=${encodeURIComponent(s.image)}` : null;
  const StateIcon = s.state === "paused" ? Pause : s.state === "buffering" ? Loader2 : Play;
  return (
    <Card className="flex flex-col overflow-hidden">
      <div className="flex gap-4 p-4">
        <div className="aspect-[2/3] w-20 shrink-0 overflow-hidden rounded-lg border border-border bg-bg-subtle">
          {img ? <img src={img} alt="" loading="lazy" onError={() => setImgFailed(true)} className="h-full w-full object-cover" />
            : <div className="grid h-full place-items-center text-faint"><ImageOff className="size-4" /></div>}
        </div>
        <div className="min-w-0 flex-1">
          {showServer && s.server && (
            <Link to={`/app/${s.server.integration_id}/now-playing`} className="mb-1 inline-flex items-center gap-1.5 text-[11px] font-medium text-muted hover:text-fg">
              <span className="size-2 rounded-full" style={{ background: accent }} />{s.server.name}
            </Link>
          )}
          <h3 className="truncate font-semibold tracking-tight" title={s.title}>{s.title}</h3>
          {s.subtitle && <p className="truncate text-xs text-muted">{s.subtitle}</p>}
          <p className="mt-1 flex items-center gap-1.5 truncate text-xs text-faint">
            <StateIcon className={cn("size-3 shrink-0", s.state === "buffering" && "animate-spin")} aria-label={s.state} />
            <span className="truncate">{s.user ?? "Unknown user"} · {s.device ?? s.client ?? "Unknown device"}</span>
          </p>
          <div className="mt-3">
            <Bar value={s.progress} accent={accent} label={`${s.title} progress`} />
            <p className="mt-1 flex justify-between text-[11px] tabular text-faint"><span>{clock(s.position_ms)}</span><span>{clock(s.duration_ms)}</span></p>
          </div>
          <div className="mt-2 flex flex-wrap gap-1.5">
            <Pill tone={m.tone}>{m.label}{s.hw && <><Cpu className="size-3" />HW</>}</Pill>
            {s.quality && <Pill>{s.quality}</Pill>}
            {s.bitrate_kbps ? <Pill>{mbps(s.bitrate_kbps)}</Pill> : null}
            {s.local === false ? <Pill tone="info"><Globe className="size-3" />Remote</Pill> : s.local ? <Pill><House className="size-3" />LAN</Pill> : null}
          </div>
        </div>
      </div>
      <div className="mt-auto flex items-center gap-2 border-t border-border px-4 py-2">
        <button onClick={() => setOpen((o) => !o)} aria-expanded={open} className="flex items-center gap-1 text-xs text-muted hover:text-fg">
          <ChevronDown className={cn("size-3.5 transition-transform", open && "rotate-180")} /> Stream details
        </button>
        {canStop && (
          <div className="ms-auto flex gap-1">
            {serverType === "jellyfin" && <Button size="sm" variant="ghost" onClick={() => onAction("message")} aria-label={`Send message to ${s.user}`}><MessageSquare /> Message</Button>}
            <Button size="sm" variant="danger-outline" onClick={() => onAction(serverType === "plex" ? "terminate" : "stop")} aria-label={`Stop ${s.user}'s stream`}><Square /> Stop</Button>
          </div>
        )}
      </div>
      {open && (
        <dl className="grid grid-cols-2 gap-x-4 gap-y-2 border-t border-border bg-bg-subtle/60 px-4 py-3 text-xs">
          <div><dt className="text-faint">Video</dt><dd>{s.video.source ?? "?"}{s.video.decision === "transcode" ? ` → ${s.video.target ?? "?"}` : " (direct)"}</dd></div>
          <div><dt className="text-faint">Audio</dt><dd>{s.audio.source ?? "?"}{s.audio.decision === "transcode" ? ` → ${s.audio.target ?? "?"}` : " (direct)"}</dd></div>
          <div><dt className="text-faint">Hardware</dt><dd>{s.hw ? s.hw_type ?? "Yes" : "No"}</dd></div>
          <div><dt className="text-faint">Client</dt><dd>{s.client ?? "–"}{s.address ? ` · ${s.address}` : ""}</dd></div>
          {s.reasons.length > 0 && <div className="col-span-2"><dt className="text-faint">Why it's transcoding</dt><dd><ul className="list-disc ps-4">{s.reasons.map((r) => <li key={r}>{r}</li>)}</ul></dd></div>}
        </dl>
      )}
    </Card>
  );
}
