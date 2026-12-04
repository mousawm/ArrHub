import { useQuery } from "@tanstack/react-query";
import { api } from "./api";

// ---- App settings editing (Stage 12, D39): /api/apps/{id}/settings/* ----------------------------------
// Sonarr/Radarr/Prowlarr have the full Servarr editor; other apps declare their own menu of forms and lists.
export const SECRET = "__arrhub_unchanged__";
export type ServarrArea = "mediamanagement" | "naming" | "indexer" | "downloadclient" | "importlist" | "metadata" | "host" | "ui";
export type ConfigArea = ServarrArea | (string & {});
export type ProviderKind = "downloadclient" | "indexer" | "importlist" | "notification" | "metadata" | "applications" | "indexerproxy";
export type ResourceKind = "delayprofile" | "releaseprofile" | "remotepathmapping" | "importlistexclusion" | "exclusions" | "appprofile" | "tag" | (string & {});

export interface Option { value: string | number; label: string }
/** text: one line · long: multi-line text · format/path: monospace · list: one value per line · multi: pick several · flags: bit mask */
export type ValueType = "bool" | "int" | "float" | "text" | "select" | "format" | "secret" | "path" | "long" | "list" | "multi" | "flags";
export interface ConfigField {
  key: string; label: string; type: ValueType;
  value: unknown; options?: Option[]; group?: string; risky?: boolean; restart?: boolean; unit?: string; help?: string; min?: number; max?: number;
}
export interface ProviderProp { key: string; label: string; type: "bool" | "int" | "float" | "text" | "select"; value: unknown; options?: Option[] }
export interface ProviderField {
  name: string; label: string | null; unit?: string | null; helpText?: string | null; helpLink?: string | null; value: unknown;
  type: string; advanced?: boolean; selectOptions?: { value: string | number; name: string; hint?: string }[] | null;
  isFloat?: boolean; secret?: boolean; placeholder?: string | null;
}
export interface Provider {
  id: number | null; name: string | null; implementation: string; implementation_name: string; protocol?: string | null;
  info_link?: string | null; tags: number[]; props: ProviderProp[]; fields: ProviderField[];
  template?: string; definition?: string | null; privacy?: string | null; description?: string | null; preset?: string | null;
}
export interface ProviderType {
  template: string; implementation: string; label: string; protocol?: string | null; privacy?: string | null;
  description?: string | null; language?: string | null; presets: string[];
}
export interface ProviderList { kind: ProviderKind; items: Provider[]; tags: { id: number; label: string }[] }
export interface RootFolder { id: number; path: string; accessible: boolean; free: number | null; unmapped: number }
export interface ProfileItem { key: string; id: number; name: string; allowed: boolean; qualities: string[] }
export interface QualityProfile {
  id: number; name: string; upgrade_allowed: boolean; cutoff: number; min_format_score: number; cutoff_format_score: number;
  min_upgrade_format_score: number | null; items: ProfileItem[]; scores: Record<string, number>; trash_managed: boolean;
  language?: number | null;
}
export interface ProfilesData { profiles: QualityProfile[]; custom_formats: { id: number; name: string }[]; languages?: Option[] }
export interface Change { field: string; from: unknown; to: unknown; secret?: boolean; restart?: boolean }

export interface ResourceField {
  key: string; type: ValueType | "tags"; label: string;
  options?: Option[] | null; unit?: string; help?: string; min?: number; max?: number;
  /** set when created; can't be changed afterwards (names that are also ids) */
  fixed?: boolean;
}
export interface ResourceItem {
  id: number | string; title: string; subtitle: string; values: Record<string, unknown>; protected: boolean; in_use: boolean;
  /** choices that depend on this item (e.g. the quality profiles of one Radarr server in Seerr) */
  options?: Record<string, Option[]>;
}
export interface ResourceList {
  res: ResourceKind; one: string; fields: ResourceField[]; items: ResourceItem[]; defaults: Record<string, unknown>; tags: { id: number; label: string }[];
  can_create?: boolean; can_edit?: boolean; can_delete?: boolean;
}
/** A settings page block, as an app declares it (GET /settings/sections). */
export type SectionBlockSpec =
  | { t: "config"; area: string; title: string; intro: string; restart?: boolean }
  | { t: "resource"; res: string; title: string; intro: string };
export interface AppSection { id: string; label: string; group: string; blocks: SectionBlockSpec[] }
export interface SectionsData { sections: AppSection[] | null; restartable: boolean }
export interface QualityDefinition { id: number; quality: string; title: string; min: number | null; preferred: number | null; max: number | null }
export interface CfSpec {
  name: string; implementation: string; implementation_name: string; info_link?: string | null; negate: boolean; required: boolean; fields: ProviderField[];
}
export interface CustomFormat { id: number; name: string; include_when_renaming: boolean; trash_managed: boolean; specifications: CfSpec[] }
export interface CustomFormatsData { formats: CustomFormat[]; schema: CfSpec[] }

export const PROVIDER_LABEL: Record<ProviderKind, { one: string; many: string; intro?: string }> = {
  downloadclient: { one: "download client", many: "Download clients" },
  indexer: { one: "indexer", many: "Indexers" },
  importlist: { one: "import list", many: "Import lists" },
  notification: { one: "connection", many: "Connections", intro: "Notifications and scripts that run when something happens (grab, import, health issue…)." },
  metadata: { one: "metadata consumer", many: "Metadata", intro: "Extra files (NFO, artwork) written next to your media for players like Kodi, Emby or Plex." },
  applications: { one: "app", many: "Apps", intro: "Apps Prowlarr keeps in sync with your indexers. Full sync also removes and edits indexers in the app." },
  indexerproxy: { one: "indexer proxy", many: "Indexer proxies", intro: "Proxies (FlareSolverr, HTTP, SOCKS) for indexers that need one. Indexers use a proxy when they share a tag with it." },
};

export const settingsKey = (iid: number, ...rest: (string | number)[]) => ["app", iid, "settings", ...rest];
export const useSettingsSections = (iid: number, enabled = true) =>
  useQuery({ queryKey: settingsKey(iid, "sections"), queryFn: () => api<SectionsData>(`/api/apps/${iid}/settings/sections`), enabled, staleTime: Infinity, retry: 1 });
export const useConfig = (iid: number, area: ConfigArea) =>
  useQuery({ queryKey: settingsKey(iid, "config", area), queryFn: () => api<{ fields: ConfigField[] }>(`/api/apps/${iid}/settings/config/${area}`), retry: 1 });
export const useProviders = (iid: number, kind: ProviderKind) =>
  useQuery({ queryKey: settingsKey(iid, "providers", kind), queryFn: () => api<ProviderList>(`/api/apps/${iid}/settings/providers/${kind}`), retry: 1 });
export const useProviderSchema = (iid: number, kind: ProviderKind, enabled: boolean) =>
  useQuery({ queryKey: settingsKey(iid, "schema", kind), queryFn: () => api<ProviderType[]>(`/api/apps/${iid}/settings/providers/${kind}/schema`), enabled, staleTime: 10 * 60_000 });
export const providerTemplate = (iid: number, kind: ProviderKind, key: string, preset?: string | null) =>
  api<Provider>(`/api/apps/${iid}/settings/providers/${kind}/schema/template?${new URLSearchParams({ key, ...(preset ? { preset } : {}) })}`);
export const useRootFolders = (iid: number) =>
  useQuery({ queryKey: settingsKey(iid, "roots"), queryFn: () => api<RootFolder[]>(`/api/apps/${iid}/settings/rootfolders`), retry: 1 });
export const useProfiles = (iid: number) =>
  useQuery({ queryKey: settingsKey(iid, "profiles"), queryFn: () => api<ProfilesData>(`/api/apps/${iid}/settings/profiles`), retry: 1 });
export const useResources = (iid: number, res: ResourceKind) =>
  useQuery({ queryKey: settingsKey(iid, "resources", res), queryFn: () => api<ResourceList>(`/api/apps/${iid}/settings/resources/${res}`), retry: 1 });
export const useQualityDefinitions = (iid: number) =>
  useQuery({ queryKey: settingsKey(iid, "qualitydefinitions"), queryFn: () => api<QualityDefinition[]>(`/api/apps/${iid}/settings/qualitydefinitions`), retry: 1 });
export const useCustomFormats = (iid: number) =>
  useQuery({ queryKey: settingsKey(iid, "customformats"), queryFn: () => api<CustomFormatsData>(`/api/apps/${iid}/settings/customformats`), retry: 1 });

/** A value as people read it in a before/after table. */
export function show(v: unknown, options?: { value: string | number; label?: string; name?: string }[] | null): string {
  if (options) {
    const o = options.find((x) => x.value === v);
    if (o) return String(o.label ?? o.name);
  }
  if (v === null || v === undefined || v === "") return "(empty)";
  if (typeof v === "boolean") return v ? "On" : "Off";
  if (Array.isArray(v)) return v.length ? v.join(", ") : "(none)";
  return String(v);
}

/** A field value as people read it, for any value type. */
export function showValue(type: string, v: unknown, options?: Option[] | null): string {
  if (type === "secret") return v ? "(set)" : "(empty)";
  if (type === "flags") {
    const n = Number(v ?? 0);
    const on = (options ?? []).filter((o) => (n & Number(o.value)) !== 0).map((o) => o.label);
    return on.length ? on.join(", ") : "(none)";
  }
  if (type === "multi" && Array.isArray(v)) return v.length ? v.map((x) => options?.find((o) => o.value === x)?.label ?? String(x)).join(", ") : "(none)";
  if (type === "long" && typeof v === "string" && v.length > 120) return `${v.slice(0, 120)}…`;
  return show(v, options);
}

const same = (a: unknown, b: unknown) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);

/** Changes between the loaded provider and the edited draft, in the API's shape plus a diff for the confirm dialog. */
export function providerChanges(orig: Provider, draft: Provider, tagNames: Map<number, string>) {
  const body: { name?: string; props: Record<string, unknown>; fields: Record<string, unknown>; tags?: number[] } = { props: {}, fields: {} };
  const diff: { field: string; from: string; to: string }[] = [];
  if ((draft.name ?? "") !== (orig.name ?? "")) { body.name = draft.name ?? ""; diff.push({ field: "Name", from: show(orig.name), to: show(draft.name) }); }
  draft.props.forEach((p, i) => {
    if (!same(p.value, orig.props[i]?.value)) { body.props[p.key] = p.value; diff.push({ field: p.label, from: show(orig.props[i]?.value, p.options), to: show(p.value, p.options) }); }
  });
  draft.fields.forEach((f, i) => {
    const o = orig.fields[i];
    if (same(f.value, o?.value)) return;
    body.fields[f.name] = f.value;
    diff.push(f.secret ? { field: f.label ?? f.name, from: o?.value ? "(set)" : "(empty)", to: f.value ? "(changed)" : "(empty)" }
      : { field: f.label ?? f.name, from: show(o?.value, f.selectOptions), to: show(f.value, f.selectOptions) });
  });
  if (!same([...draft.tags].sort(), [...orig.tags].sort())) {
    body.tags = draft.tags;
    const n = (ids: number[]) => ids.map((t) => tagNames.get(t) ?? t).join(", ") || "(none)";
    diff.push({ field: "Tags", from: n(orig.tags), to: n(draft.tags) });
  }
  return { body, diff };
}

export const fmtBytes = (n: number | null | undefined) => {
  if (n === null || n === undefined) return "–";
  const u = ["B", "KB", "MB", "GB", "TB", "PB"];
  let i = 0, v = n;
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
  return `${v.toFixed(v >= 100 || i === 0 ? 0 : 1)} ${u[i]}`;
};

/** Quality sizes are MB per minute of runtime; this is the same limit as GB per hour, for people who think in file sizes. */
export const perHour = (mbPerMin: number | null | undefined) =>
  mbPerMin === null || mbPerMin === undefined ? "no limit" : `${((mbPerMin * 60) / 1024).toFixed(mbPerMin * 60 >= 10240 ? 0 : 1)} GB/h`;

/** Before/after rows for a custom format edit (conditions are compared by name). */
export function customFormatChanges(orig: CustomFormat | null, d: { name: string; include_when_renaming: boolean; specifications: CfSpec[] }) {
  const rows: { field: string; from: string; to: string }[] = [];
  if (!orig || orig.name !== d.name) rows.push({ field: "Name", from: show(orig?.name), to: show(d.name) });
  if ((orig?.include_when_renaming ?? false) !== d.include_when_renaming) rows.push({ field: "Include in {Custom Formats} renaming", from: show(orig?.include_when_renaming ?? false), to: show(d.include_when_renaming) });
  const sig = (s: CfSpec) => JSON.stringify([s.implementation, s.negate, s.required, s.fields.map((f) => [f.name, f.value])]);
  const desc = (s: CfSpec) => [s.implementation_name, s.negate && "negated", s.required && "required",
    ...s.fields.filter((f) => f.value !== null && f.value !== "" && !(Array.isArray(f.value) && !f.value.length)).map((f) => `${f.label ?? f.name}: ${show(f.value, f.selectOptions)}`)].filter(Boolean).join(" · ");
  const before = new Map((orig?.specifications ?? []).map((s) => [s.name, s]));
  const after = new Map(d.specifications.map((s) => [s.name, s]));
  for (const [n, s] of before) if (!after.has(n)) rows.push({ field: `Condition: ${n}`, from: desc(s), to: "(removed)" });
  for (const [n, s] of after) {
    const o = before.get(n);
    if (!o) rows.push({ field: `Condition: ${n}`, from: "(new)", to: desc(s) });
    else if (sig(o) !== sig(s)) rows.push({ field: `Condition: ${n}`, from: desc(o), to: desc(s) });
  }
  return rows;
}
