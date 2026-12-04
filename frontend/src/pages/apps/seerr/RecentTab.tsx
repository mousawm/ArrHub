import { AlertOctagon, Sparkles } from "lucide-react";
import { appErr, useApp } from "@/lib/apps";
import type { SeerrRequest } from "@/lib/media";
import type { Integration } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Poster } from "@/components/widgets/primitives";
import { EmptyState } from "@/components/States";
import { timeAgo } from "@/lib/utils";

type Recent = Pick<SeerrRequest, "type" | "tmdb_id" | "title" | "year" | "poster"> & { id: number; added_at: string | null };

export function SeerrRecentTab({ app }: { app: Integration }) {
  const q = useApp<Recent[]>(app.id, "recently-added", { refetchMs: 300_000 });
  if (q.isLoading) return <Skeleton className="h-72 rounded-2xl" />;
  if (q.isError) return <EmptyState icon={AlertOctagon} title="Couldn't load recently added" action={<Button onClick={() => q.refetch()}>Retry</Button>}>{appErr(q.error)}</EmptyState>;
  const items = q.data ?? [];
  if (!items.length) return <EmptyState icon={Sparkles} title="Nothing new yet">Titles appear here once they're available on your media server.</EmptyState>;
  return (
    <Card className="p-5">
      <h2 className="text-sm font-semibold">Recently added</h2>
      <p className="text-xs text-faint">Newly available titles that Seerr knows about.</p>
      <div className="mt-4 grid grid-cols-[repeat(auto-fill,minmax(110px,1fr))] gap-4">
        {items.map((i) => (
          <a key={i.id} href={`${app.native_url}/${i.type === "tv" ? "tv" : "movie"}/${i.tmdb_id}`} target="_blank" rel="noreferrer" className="block rounded-lg hover:opacity-90">
            <Poster src={i.poster ? `/api/integrations/${app.id}/image?path=${encodeURIComponent(i.poster)}` : null} title={i.title ?? `TMDB ${i.tmdb_id}`}
              subtitle={[i.year, i.type === "tv" ? "Series" : "Movie", timeAgo(i.added_at)].filter(Boolean).join(" · ")} />
          </a>
        ))}
      </div>
    </Card>
  );
}
