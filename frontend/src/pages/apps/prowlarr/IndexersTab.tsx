import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { AlertOctagon, CheckCircle2, CircleOff, FlaskConical, Globe, Loader2, Lock, Plus, Radar, Search, Settings2, ShieldAlert, XCircle } from "lucide-react";
import { api } from "@/lib/api";
import { appErr, isReadOnly, useApp } from "@/lib/apps";
import { indexerCounts, type Indexer, type TestOutcome } from "@/lib/prowlarr";
import type { Integration } from "@/lib/types";
import { Reasons } from "@/components/Reasons";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { Pill, Stat, StatGrid } from "@/components/widgets/primitives";
import { EmptyState } from "@/components/States";
import { cn, formatNumber, timeAgo } from "@/lib/utils";

type Filter = "all" | "enabled" | "failing" | "disabled";
type Sort = "name" | "priority" | "queries" | "response";

export function IndexersTab({ app }: { app: Integration }) {
  const q = useApp<{ items: Indexer[] }>(app.id, "indexers", { refetchMs: 30_000 });
  const qc = useQueryClient();
  const ro = isReadOnly(app);
  const [filter, setFilter] = useState<Filter>("all");
  const [protocol, setProtocol] = useState("all");
  const [sort, setSort] = useState<Sort>("name");
  const [search, setSearch] = useState("");
  const [results, setResults] = useState<Record<number, TestOutcome & { at: number }>>({});
  const [testing, setTesting] = useState<Set<number> | "all" | null>(null);

  const items = q.data?.items ?? [];
  const counts = indexerCounts(items);
  const rows = useMemo(() => {
    const needle = search.trim().toLowerCase();
    const f = items.filter((i) => (filter === "all" || (filter === "enabled" ? i.enabled : filter === "disabled" ? !i.enabled : i.state === "failing"))
      && (protocol === "all" || i.protocol === protocol) && (!needle || `${i.name} ${i.definition ?? ""}`.toLowerCase().includes(needle)));
    const key: Record<Sort, (i: Indexer) => number | string> = {
      name: (i) => i.name.toLowerCase(), priority: (i) => i.priority ?? 99, queries: (i) => -i.today.queries, response: (i) => i.today.avg_response_ms ?? 1e9,
    };
    return f.sort((a, b) => (key[sort](a) < key[sort](b) ? -1 : key[sort](a) > key[sort](b) ? 1 : 0));
  }, [items, filter, protocol, search, sort]);

  const test = useMutation({
    mutationFn: (ids: number[] | null) => api<TestOutcome[]>(`/api/apps/${app.id}/indexers/test`, { method: "POST", json: { ids } }),
    onMutate: (ids) => setTesting(ids ? new Set(ids) : "all"),
    onSuccess: (res, ids) => {
      const at = Date.now();
      setResults((r) => ({ ...r, ...Object.fromEntries(res.map((x) => [x.id, { ...x, at }])) }));
      const bad = res.filter((x) => !x.ok);
      if (!ids) toast[bad.length ? "warning" : "success"](`Tested ${res.length} indexers: ${res.length - bad.length} passed${bad.length ? `, ${bad.length} failed` : ""}`);
      else if (bad.length) toast.error(`Test failed: ${items.find((i) => i.id === ids[0])?.name}`, { description: bad[0].errors[0] });
      else toast.success(`${items.find((i) => i.id === ids[0])?.name} passed`);
    },
    onError: (e) => toast.error("Test couldn't run", { description: appErr(e) }),
    onSettled: () => { setTesting(null); qc.invalidateQueries({ queryKey: ["app", app.id, "indexers"] }); },
  });
  const enable = useMutation({
    mutationFn: (v: { ids: number[]; enabled: boolean; labels: string[] }) => api(`/api/apps/${app.id}/indexers/enable`, { method: "POST", json: v }),
    onSettled: () => qc.invalidateQueries({ queryKey: ["app", app.id, "indexers"] }),
  });
  /** D2: reversible, so instant with Undo. */
  const toggle = (i: Indexer, enabled: boolean) => enable.mutate({ ids: [i.id], enabled, labels: [i.name] }, {
    onSuccess: () => toast.success(`${i.name} ${enabled ? "enabled" : "disabled"}`, {
      description: "Linked apps get the change on the next sync.",
      action: { label: "Undo", onClick: () => enable.mutate({ ids: [i.id], enabled: !enabled, labels: [i.name] }) } }),
    onError: (e) => toast.error("Couldn't update the indexer", { description: appErr(e) }),
  });

  if (q.isLoading) return <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">{Array.from({ length: 6 }, (_, k) => <Skeleton key={k} className="h-44 rounded-2xl" />)}</div>;
  if (q.isError) return <EmptyState icon={AlertOctagon} title="Couldn't load indexers" action={<Button onClick={() => q.refetch()}>Retry</Button>}>{appErr(q.error)}</EmptyState>;

  const today = items.reduce((a, i) => ({ q: a.q + i.today.queries, g: a.g + i.today.grabs }), { q: 0, g: 0 });
  const resp = items.map((i) => i.today.avg_response_ms).filter((x): x is number => !!x);
  const testingAll = testing === "all";

  return (
    <div className="space-y-4">
      <Card className="p-5">
        <StatGrid>
          <Stat label="Enabled" value={`${counts.enabled} / ${counts.all}`} />
          <Stat label="Failing" value={counts.failing} tone={counts.failing ? "err" : "ok"} />
          <Stat label="Queries today" value={formatNumber(today.q)} />
          <Stat label="Grabs today" value={formatNumber(today.g)} hint={resp.length ? `Average response ${Math.round(resp.reduce((s, x) => s + x, 0) / resp.length)} ms` : undefined} />
        </StatGrid>
      </Card>

      <div className="flex flex-wrap items-center gap-2">
        <div role="tablist" aria-label="Indexer filter" className="flex flex-wrap rounded-xl border border-border bg-card p-0.5">
          {([["all", "All"], ["enabled", "Enabled"], ["failing", "Failing"], ["disabled", "Disabled"]] as [Filter, string][]).map(([k, l]) => (
            <button key={k} role="tab" aria-selected={filter === k} onClick={() => setFilter(k)} className={cn("flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm", filter === k ? "bg-fg/[0.08] font-medium" : "text-muted hover:text-fg")}>
              {l}<span className={cn("rounded-full px-1.5 text-[11px] tabular", k === "failing" && counts.failing ? "bg-err/15 text-err" : "bg-fg/[0.06] text-faint")}>{counts[k]}</span>
            </button>
          ))}
        </div>
        <select value={protocol} onChange={(e) => setProtocol(e.target.value)} aria-label="Protocol" className="h-8 rounded-xl border border-border bg-card px-2.5 text-sm">
          <option value="all">All protocols</option><option value="torrent">Torrent</option><option value="usenet">Usenet</option>
        </select>
        <select value={sort} onChange={(e) => setSort(e.target.value as Sort)} aria-label="Sort by" className="h-8 rounded-xl border border-border bg-card px-2.5 text-sm">
          <option value="name">Name</option><option value="priority">Priority</option><option value="queries">Queries today</option><option value="response">Fastest response</option>
        </select>
        <div className="relative w-full max-w-xs">
          <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-faint" />
          <Input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search indexers" aria-label="Search indexers" className="h-8 ps-9" />
        </div>
        <Button size="sm" variant="ghost" className="ms-auto" asChild>
          <Link to={`/app/${app.id}/settings?s=indexer`}>{ro ? <Settings2 /> : <Plus />} {ro ? "Indexer settings" : "Add or edit indexers"}</Link>
        </Button>
        <Button size="sm" variant="primary" onClick={() => test.mutate(null)} disabled={!!testing}>
          {testingAll ? <Loader2 className="animate-spin" /> : <FlaskConical />} Test all
        </Button>
      </div>

      {rows.length === 0 ? (
        <EmptyState icon={Radar} title={items.length ? "No indexers match" : "No indexers yet"}>{items.length ? "Try another filter." : "Add indexers in Prowlarr; they appear here automatically."}</EmptyState>
      ) : (
        <ul className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4" aria-label="Indexers">
          {rows.map((i) => {
            const res = results[i.id];
            const busy = testingAll || (testing instanceof Set && testing.has(i.id));
            return (
              <li key={i.id}>
                <Card className={cn("flex h-full flex-col p-4 transition-colors", i.state === "failing" && "border-err/30", !i.enabled && "opacity-70")}>
                  <div className="flex items-start gap-3">
                    <div className="min-w-0 flex-1">
                      <h3 className="truncate font-semibold tracking-tight">{i.name}</h3>
                      <p className="truncate text-xs text-faint">{i.definition}{i.priority != null ? ` · priority ${i.priority}` : ""}</p>
                    </div>
                    {i.state === "ok" ? <Pill tone="ok"><CheckCircle2 className="size-3" />Healthy</Pill>
                      : i.state === "failing" ? <Pill tone="err"><XCircle className="size-3" />Failing</Pill>
                      : <Pill><CircleOff className="size-3" />Disabled</Pill>}
                  </div>
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    <Pill tone={i.protocol === "usenet" ? "info" : "muted"}>{i.protocol === "usenet" ? "Usenet" : "Torrent"}</Pill>
                    {i.privacy && <Pill>{i.privacy === "public" ? <Globe className="size-3" /> : <Lock className="size-3" />}{i.privacy === "semiPrivate" ? "Semi-private" : i.privacy[0].toUpperCase() + i.privacy.slice(1)}</Pill>}
                  </div>
                  {i.state === "failing" && (
                    <p className="mt-3 flex gap-1.5 rounded-lg border border-err/20 bg-err/[0.06] px-2.5 py-2 text-xs text-muted">
                      <ShieldAlert className="mt-px size-3.5 shrink-0 text-err" />
                      <span className="min-w-0"><Reasons reasons={i.reasons} app={app.name} className="mb-1.5" />Prowlarr paused it after failures{i.initial_failure ? ` (since ${timeAgo(i.initial_failure)})` : ""}. Retries {i.disabled_till ? new Date(i.disabled_till).toLocaleString() : "soon"}.</span>
                    </p>
                  )}
                  <dl className="mt-3 grid grid-cols-3 gap-2 text-sm">
                    <div><dt className="text-[11px] text-faint">Queries today</dt><dd className="font-semibold tabular">{formatNumber(i.today.queries)}</dd></div>
                    <div><dt className="text-[11px] text-faint">Grabs</dt><dd className="font-semibold tabular">{formatNumber(i.today.grabs)}</dd></div>
                    <div><dt className="text-[11px] text-faint">Avg response</dt><dd className="font-semibold tabular">{i.today.avg_response_ms != null ? `${i.today.avg_response_ms} ms` : "–"}</dd></div>
                  </dl>
                  {res && (
                    <div role="status" className={cn("mt-3 rounded-lg px-2.5 py-2 text-xs", res.ok ? "bg-ok/10 text-ok" : "bg-err/[0.08] text-err")}>
                      <p className="flex items-center gap-1.5 font-medium">{res.ok ? <CheckCircle2 className="size-3.5" /> : <XCircle className="size-3.5" />}{res.ok ? "Test passed" : "Test failed"}<span className="ms-auto font-normal text-faint">{timeAgo(new Date(res.at).toISOString())}</span></p>
                      {res.errors.map((e, k) => <p key={k} className="mt-0.5 text-muted">{e}</p>)}
                    </div>
                  )}
                  <div className="mt-auto flex items-center justify-between gap-2 pt-4">
                    <Button size="sm" variant="secondary" onClick={() => test.mutate([i.id])} disabled={busy || !!testing} aria-label={`Test ${i.name}`}>
                      {busy ? <Loader2 className="animate-spin" /> : <FlaskConical />} Test
                    </Button>
                    {!ro && (
                      <label className="flex items-center gap-2 text-xs text-muted">
                        {i.enabled ? "Enabled" : "Disabled"}
                        <Switch checked={i.enabled} onCheckedChange={(v) => toggle(i, v)} disabled={enable.isPending} aria-label={`${i.enabled ? "Disable" : "Enable"} ${i.name}`} />
                      </label>
                    )}
                  </div>
                </Card>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
