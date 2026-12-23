import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { ArrowLeft, ListX, Pencil, RefreshCw, TriangleAlert } from "lucide-react";
import { missingKey, parseTitleParam, useDiscoverState, useLists, useListTitles, type DiscoverState, type ListsState, type SyncedList } from "@/lib/discover";
import { appErr } from "@/lib/apps";
import { EmptyState } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Grid } from "./Browse";
import { filtersText, ListForm } from "./Lists";
import { KeyForm } from "./Settings";
import { TitlePanel } from "./TitlePanel";

/** Discover → Lists → one list: everything on it, to request by hand. */
export function ListPage() {
  const { id } = useParams();
  const lists = useLists();
  const st = useDiscoverState();
  const l = lists.data?.lists.find((x) => x.id === id);
  const failed = lists.isError && !l ? lists : st.isError && !st.data ? st : null;
  if (failed) return <EmptyState icon={TriangleAlert} title="Couldn't load this list" action={<Button onClick={() => { void lists.refetch(); void st.refetch(); }}><RefreshCw /> Retry</Button>}>{appErr(failed.error)}</EmptyState>;
  if (!lists.data || !st.data) return <div className="space-y-4"><Skeleton className="h-8 w-64 rounded-xl" /><Skeleton className="h-80 rounded-2xl" /></div>;
  if (!l) return <EmptyState icon={ListX} title="This list is gone" action={<Button asChild><Link to="/discover/lists">All lists</Link></Button>}>It was removed from ArrHub.</EmptyState>;
  return <Titles l={l} d={lists.data} s={st.data} />;
}

function Titles({ l, d, s }: { l: SyncedList; d: ListsState; s: DiscoverState }) {
  const [params, setParams] = useSearchParams();
  const [edit, setEdit] = useState(false);
  const q = useListTitles(l.id);
  const open = (param: string) => setParams((p) => { p.set("title", param); return p; });
  const close = () => setParams((p) => { p.delete("title"); return p; });
  const key = missingKey(l, d);
  const total = q.data?.pages[0]?.total;
  return (
    <section className="space-y-4" aria-labelledby="list">
      <div className="flex items-center gap-2">
        <Button size="icon-sm" variant="ghost" asChild><Link to="/discover/lists" aria-label="Back to Lists"><ArrowLeft className="rtl:rotate-180" /></Link></Button>
        <div className="min-w-0 flex-1">
          <h2 id="list" className="truncate text-base font-semibold">{l.name}</h2>
          <p className="text-xs text-muted">{total != null ? `${total} title${total === 1 ? "" : "s"} · ` : ""}{l.mode === "manual" ? "You choose what to request" : l.enabled ? "New titles are also requested automatically" : "Automatic requests are paused"}{filtersText(l)}</p>
        </div>
        <Button size="sm" variant="secondary" onClick={() => setEdit(true)}><Pencil /> Edit</Button>
      </div>
      {key ? <Card className="max-w-lg p-5"><KeyForm name={key} /></Card> : <Grid q={q} s={s} open={open} empty="The list is empty, or its filters leave everything out." />}
      <TitlePanel r={parseTitleParam(params.get("title"))} onClose={close} onOpen={open} />
      {edit && <ListForm d={d} existing={l} onClose={() => setEdit(false)} />}
    </section>
  );
}
