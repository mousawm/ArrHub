import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { AlertOctagon, FileText } from "lucide-react";
import { api } from "@/lib/api";
import { appErr, useApp } from "@/lib/apps";
import type { Integration } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { EmptyState } from "@/components/States";
import { cn, formatBytes, timeAgo } from "@/lib/utils";

interface LogFile { name: string; modified: string | null; size: number | null }

export function ServerLogsTab({ app }: { app: Integration }) {
  const files = useApp<LogFile[]>(app.id, "server-logs");
  const [name, setName] = useState<string | null>(null);
  const [filter, setFilter] = useState("");
  useEffect(() => { if (!name && files.data?.length) setName(files.data[0].name); }, [files.data, name]);
  const log = useQuery({ queryKey: ["app", app.id, "server-log", name], enabled: !!name, refetchInterval: 15_000,
    queryFn: () => api<{ name: string; lines: string[]; truncated: boolean; total_lines: number }>(`/api/apps/${app.id}/server-logs/${encodeURIComponent(name!)}`) });
  if (files.isLoading) return <Skeleton className="h-96 rounded-2xl" />;
  if (files.isError) return <EmptyState icon={AlertOctagon} title="Couldn't list log files" action={<Button onClick={() => files.refetch()}>Retry</Button>}>{appErr(files.error)}</EmptyState>;
  const lines = (log.data?.lines ?? []).filter((l) => !filter || l.toLowerCase().includes(filter.toLowerCase()));
  return (
    <div className="grid gap-4 lg:grid-cols-[16rem_1fr]">
      <Card className="max-h-[70vh] overflow-y-auto p-2 scrollbar-thin">
        <ul aria-label="Log files">
          {(files.data ?? []).map((f) => (
            <li key={f.name}>
              <button onClick={() => setName(f.name)} aria-current={name === f.name}
                className={cn("flex w-full items-start gap-2 rounded-lg px-2.5 py-2 text-start text-sm", name === f.name ? "bg-fg/[0.08]" : "hover:bg-fg/[0.04]")}>
                <FileText className="mt-0.5 size-4 shrink-0 text-faint" />
                <span className="min-w-0"><span className="block truncate font-medium">{f.name}</span><span className="text-[11px] text-faint">{f.modified ? timeAgo(f.modified) : ""} · {formatBytes(f.size)}</span></span>
              </button>
            </li>
          ))}
        </ul>
      </Card>
      <Card className="flex min-w-0 flex-col overflow-hidden">
        <div className="flex items-center gap-2 border-b border-border px-4 py-2">
          <span className="truncate font-mono text-xs text-muted">{name}</span>
          {log.data?.truncated && <span className="text-[11px] text-faint">last 400 of {log.data.total_lines} lines</span>}
          <Input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Filter lines" aria-label="Filter log lines" className="ms-auto h-8 max-w-56" />
        </div>
        {log.isLoading ? <Skeleton className="m-4 h-80" /> : (
          <pre className="max-h-[65vh] overflow-auto bg-bg-subtle p-4 font-mono text-[11.5px] leading-relaxed scrollbar-thin" aria-label="Log content">
            {lines.map((l, i) => <div key={i} className={cn(/\[(ERR|FTL)\]|error/i.test(l) ? "text-err" : /\[WRN\]|warn/i.test(l) ? "text-warn" : "text-muted")}>{l}</div>)}
          </pre>
        )}
      </Card>
    </div>
  );
}
