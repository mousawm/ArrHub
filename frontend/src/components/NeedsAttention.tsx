import { useRef, useState } from "react";
import { flushSync } from "react-dom";
import { Link } from "react-router-dom";
import { ArrowRight, ExternalLink } from "lucide-react";
import { utc, type AttentionItem } from "@/lib/home";
import { useConnectorMap, useIntegrations } from "@/lib/queries";
import { SeverityIcon } from "@/pages/Notifications";
import { AppIcon } from "./AppIcon";
import { Button } from "./ui/button";
import { Card } from "./ui/card";
import { timeAgo } from "@/lib/utils";

const FIRST = 5;

/** Everything that's wrong now, each problem once, with where to fix it. Renders nothing when all is well. */
export function NeedsAttention({ items }: { items: AttentionItem[] }) {
  const [all, setAll] = useState(false);
  const list = useRef<HTMLUListElement>(null);
  const showAll = () => {
    flushSync(() => setAll(true));
    list.current?.children[FIRST]?.querySelector("a")?.focus(); // the button is gone: go on at the first new row
  };
  if (!items.length) return null;
  const shown = all ? items : items.slice(0, FIRST);
  const quiet = items.filter((i) => i.unalerted).length;
  return (
    <Card className="p-5">
      <div className="mb-1 flex items-center justify-between gap-3">
        <h2 className="text-sm font-semibold">Needs attention <span className="font-normal text-faint tabular">{items.length}</span></h2>
        <Link to="/notifications" className="flex items-center gap-1 text-xs text-muted hover:text-fg">Notifications Center <ArrowRight className="size-3.5 rtl:rotate-180" /></Link>
      </div>
      <ul ref={list} className="divide-y divide-border" aria-label="Needs attention">{shown.map((i) => <Problem key={i.key} i={i} />)}</ul>
      {items.length > shown.length && (
        <div className="mt-2 flex justify-center"><Button variant="secondary" size="sm" onClick={showAll}>Show more ({items.length - shown.length} left)</Button></div>
      )}
      {quiet > 0 && (
        <p className="mt-3 text-xs text-faint">
          {quiet === items.length ? (quiet === 1 ? "This doesn't send an alert, because its alert rule is off." : "These don't send alerts, because their alert rules are off.")
            : `${quiet} of these ${quiet === 1 ? "doesn't send an alert, because its alert rule is" : "don't send alerts, because their alert rules are"} off.`}{" "}
          <Link to="/settings/notifications" className="underline underline-offset-2 hover:text-fg">Alert rules</Link>
        </p>
      )}
    </Card>
  );
}

function Problem({ i }: { i: AttentionItem }) {
  const meta = useConnectorMap();
  const accents = Object.fromEntries((useIntegrations().data ?? []).map((x) => [x.id, x.accent]));
  const { label, href } = i.action;
  const name = `${label}: ${i.title}`; // several rows have the same button
  return (
    <li className="flex flex-wrap items-start gap-3 py-2.5 sm:flex-nowrap sm:items-center">
      <SeverityIcon severity={i.severity} />
      <div className="min-w-0 flex-1 basis-[calc(100%-2.5rem)] sm:basis-0">
        <p className="break-words text-sm font-medium">{i.title}</p>
        {i.detail && <p className="line-clamp-3 whitespace-pre-line break-words text-xs text-muted">{i.detail}</p>}
        <p className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-faint">
          {i.apps.map((a) => (
            <Link key={a.id} to={`/app/${a.id}`} className="inline-flex items-center gap-1.5 hover:text-fg hover:underline"><AppIcon icon={meta[a.type]?.icon ?? ""} accent={accents[a.id] ?? ""} size="xs" />{a.name}</Link>
          ))}
          {i.since && <time dateTime={utc(i.since)!}>{timeAgo(utc(i.since))}</time>}
        </p>
      </div>
      <Button size="sm" asChild className="ms-10 sm:ms-0">
        {href.startsWith("/") ? <Link to={href} aria-label={name}>{label}</Link> : <a href={href} target="_blank" rel="noreferrer" aria-label={`${name} (opens in a new tab)`}>{label} <ExternalLink /></a>}
      </Button>
    </li>
  );
}
