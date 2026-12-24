import type { Catalog, Integration, SectionId } from "./types";

export interface NavApp { id: number; name: string; type: string; icon: string; accent: string; href: string; state: Integration["status"]["state"]; /** Problems it has while it's online. */ warnings: number }
export interface NavSection { id: SectionId | "tools"; label: string; items: NavApp[]; tools?: { id: string; label: string; href: string }[] }

/**
 * Build the sidebar purely from saved integrations + the connector catalog.
 * Disabled integrations and empty sections are omitted. TRaSH appears when Recyclarr (and then
 * links to it) or a Sonarr/Radarr instance is configured and enabled (then it explains the setup).
 */
export function buildNav(catalog: Catalog | undefined, integrations: Integration[] | undefined, order: string[] = [], problems: Record<string, number> = {}): NavSection[] {
  if (!catalog) return [];
  const meta = Object.fromEntries(catalog.connectors.map((c) => [c.type, c]));
  const enabled = (integrations ?? []).filter((i) => i.enabled && meta[i.type]).sort((a, b) => a.sort_order - b.sort_order || a.id - b.id);
  const sections: NavSection[] = catalog.sections
    .map((s) => ({
      id: s.id,
      label: s.label,
      items: enabled
        .filter((i) => meta[i.type].section === s.id && meta[i.type].nav !== "tools")
        .map((i) => ({ id: i.id, name: i.name, type: i.type, icon: meta[i.type].icon, accent: i.accent, href: `/app/${i.id}`, state: i.status.state, warnings: i.status.state === "online" ? problems[i.id] ?? 0 : 0 })),
    }))
    .filter((s) => s.items.length > 0);

  const tools: NonNullable<NavSection["tools"]> = [];
  if (enabled.some((i) => i.type === "jellyfin" || i.type === "plex")) tools.push({ id: "now-playing", label: "Now Playing", href: "/tools/now-playing" });
  if (enabled.some((i) => ["jellyfin", "plex", "sonarr", "radarr"].includes(i.type))) tools.push({ id: "statistics", label: "Statistics", href: "/tools/statistics" });
  // One TRaSH page for both engines (D32/D33); it links to the Recyclarr app when that engine is selected.
  if (enabled.some((i) => ["sonarr", "radarr", "recyclarr"].includes(i.type))) tools.push({ id: "trash", label: "TRaSH Profiles", href: "/tools/trash" });
  tools.push({ id: "connections", label: "Connections", href: "/connections" });
  tools.push({ id: "notifications", label: "Notifications", href: "/notifications" });
  sections.push({ id: "tools", label: "Tools", items: [], tools });
  return sortSections(sections, order);
}

/** Apply the user's section order (Settings → Appearance). Sections not in the list keep their default place after it. */
export function sortSections<T extends { id: string }>(sections: T[], order: string[]): T[] {
  if (!order.length) return sections;
  const rank = (id: string) => { const i = order.indexOf(id); return i === -1 ? order.length : i; };
  return sections.map((s, i) => ({ s, i })).sort((a, b) => rank(a.s.id) - rank(b.s.id) || a.i - b.i).map((x) => x.s);
}
