import { useState } from "react";
import { Link } from "react-router-dom";
import { GitCommitHorizontal, History, Loader2, Plus, RefreshCw, Sparkles, TriangleAlert, Undo2 } from "lucide-react";
import { RULE_ICON, useBrainActions, useBrainLog, type BrainState, type Decision } from "@/lib/brain";
import { timelineHref } from "@/lib/crossapp";
import { appErr } from "@/lib/apps";
import { utc } from "@/lib/home";
import { Reasons } from "@/components/Reasons";
import { EmptyState } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Segmented } from "@/components/ui/segmented";
import { Skeleton } from "@/components/ui/skeleton";
import { cn, formatBytes, timeAgo } from "@/lib/utils";
import { RulePill } from "./BrainPage";

/** Brain → Log: everything it did, and why. */
export function LogTab({ d }: { d: BrainState }) {
  const [rule, setRule] = useState("");
  const [status, setStatus] = useState("");
  const q = useBrainLog(rule, status);
  const items = q.data?.pages.flatMap((p) => p.items) ?? [];
  return (
    <section aria-label="Log" className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <Segmented label="Show" value={status} onChange={setStatus} options={[{ value: "", label: "All" }, { value: "failed", label: "Failed" }, { value: "dismissed", label: "Left alone" }]} />
        <select value={rule} onChange={(e) => setRule(e.target.value)} aria-label="Filter by rule" className="h-8 rounded-xl border border-border bg-card px-2.5 text-sm text-fg">
          <option value="">Every rule</option>{d.rules.map((r) => <option key={r.id} value={r.id}>{r.label}</option>)}<option value="lists">Synced lists</option>
        </select>
      </div>
      {q.isLoading ? <div className="space-y-2">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-14 rounded-2xl" />)}</div>
        : q.isError ? <EmptyState icon={TriangleAlert} title="Couldn't load the log" action={<Button onClick={() => q.refetch()}><RefreshCw /> Retry</Button>}>{appErr(q.error)}</EmptyState>
        : !items.length ? <EmptyState icon={History} title={rule || status ? "Nothing matches" : "Nothing done yet"}>{rule || status ? "Try another filter." : "Everything the Brain does shows up here, with the reason."}</EmptyState>
        : (
          <Card className="px-5 py-1">
            <ul className="divide-y divide-border">{items.map((i) => <LogRow key={i.id} i={i} />)}</ul>
          </Card>
        )}
      {q.hasNextPage && <div className="flex justify-center"><Button size="sm" onClick={() => q.fetchNextPage()} disabled={q.isFetchingNextPage}>{q.isFetchingNextPage ? <Loader2 className="animate-spin" /> : <Plus />} Show more</Button></div>}
    </section>
  );
}

function LogRow({ i }: { i: Decision }) {
  const { restore } = useBrainActions();
  const [open, setOpen] = useState(false);
  const Icon = RULE_ICON[i.rule] ?? Sparkles;
  const tl = timelineHref(i.timeline);
  return (
    <li className="py-3">
      <div className="flex items-start gap-3">
        <Icon aria-hidden className="mt-0.5 size-4 shrink-0 text-muted" />
        <button type="button" onClick={() => setOpen((v) => !v)} aria-expanded={open} className="min-w-0 flex-1 text-start">
          <span className={cn("block text-sm font-medium", !open && "truncate")}>{i.title}</span>
          <span className={cn("block text-xs text-muted", !open && !i.error && "truncate")}>{i.error ? <Reasons reasons={i.reasons ?? [{ why: null, fix: null, said: i.error }]} app={i.app?.name} brief={!open} /> : `${i.action}${i.size ? ` · ${formatBytes(i.size)}` : ""}`}</span>
        </button>
        <RulePill d={i} />
        {tl && <Link to={tl} className="shrink-0 rounded-md p-1 text-faint hover:bg-fg/5 hover:text-fg" aria-label={`Media timeline for ${i.title}`} title="Media timeline"><GitCommitHorizontal className="size-4" /></Link>}
        <time dateTime={utc(i.ts) ?? undefined} title={new Date(utc(i.ts)!).toLocaleString()} className="w-16 shrink-0 text-end text-xs text-faint tabular">{timeAgo(utc(i.ts))}</time>
      </div>
      {open && (
        <div className="ms-7 mt-2 space-y-1 text-xs text-muted">
          <p>{i.rule_label}{i.app ? ` · ${i.app.name}` : ""} · {i.automatic ? "on its own" : "after you said yes"}</p>
          <p>{i.reason}</p>
          {i.details.length > 0 && <ul className="space-y-0.5 text-faint">{i.details.map((x, n) => <li key={n} className="break-all">{x}</li>)}</ul>}
          {i.status === "dismissed" && <Button size="sm" onClick={() => restore.mutate([i.id])} disabled={restore.isPending}><Undo2 /> Suggest it again</Button>}
        </div>
      )}
    </li>
  );
}
