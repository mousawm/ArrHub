import { useQuery } from "@tanstack/react-query";
import { api } from "./api";

// ---- Sonarr/Radarr settings editing (Stage 12, D39): /api/apps/{id}/settings/* ----------------
export const SECRET = "__arrhub_unchanged__";
export type ConfigArea = "mediamanagement" | "naming";
export type ProviderKind = "downloadclient" | "indexer" | "importlist" | "notification";

export interface ConfigField {
  key: string; label: string; type: "bool" | "int" | "float" | "text" | "select" | "format";
  value: unknown; options?: { value: string | number; label: string }[];
}
export interface ProviderProp { key: string; label: string; type: "bool" | "int" | "float" | "text"; value: unknown }
export interface ProviderField {
  name: string; label: string | null; unit?: string | null; helpText?: string | null; helpLink?: string | null; value: unknown;
  type: string; advanced?: boolean; selectOptions?: { value: string | number; name: string; hint?: string }[] | null;
  isFloat?: boolean; secret?: boolean; placeholder?: string | null;
}
export interface Provider {
  id: number | null; name: string | null; implementation: string; implementation_name: string; protocol?: string | null;
  info_link?: string | null; tags: number[]; props: ProviderProp[]; fields: ProviderField[];
}
export interface ProviderList { kind: ProviderKind; items: Provider[]; tags: { id: number; label: string }[] }
export interface RootFolder { id: number; path: string; accessible: boolean; free: number | null; unmapped: number }
export interface ProfileItem { key: string; id: number; name: string; allowed: boolean; qualities: string[] }
export interface QualityProfile {
  id: number; name: string; upgrade_allowed: boolean; cutoff: number; min_format_score: number; cutoff_format_score: number;
  min_upgrade_format_score: number | null; items: ProfileItem[]; scores: Record<string, number>; trash_managed: boolean;
}
export interface ProfilesData { profiles: QualityProfile[]; custom_formats: { id: number; name: string }[] }
export interface Change { field: string; from: unknown; to: unknown; secret?: boolean }

export const PROVIDER_LABEL: Record<ProviderKind, { one: string; many: string }> = {
  downloadclient: { one: "download client", many: "Download clients" },
  indexer: { one: "indexer", many: "Indexers" },
  importlist: { one: "import list", many: "Import lists" },
  notification: { one: "connection", many: "Connections" },
};

export const settingsKey = (iid: number, ...rest: (string | number)[]) => ["app", iid, "settings", ...rest];
export const useConfig = (iid: number, area: ConfigArea) =>
  useQuery({ queryKey: settingsKey(iid, "config", area), queryFn: () => api<{ fields: ConfigField[] }>(`/api/apps/${iid}/settings/config/${area}`), retry: 1 });
export const useProviders = (iid: number, kind: ProviderKind) =>
  useQuery({ queryKey: settingsKey(iid, "providers", kind), queryFn: () => api<ProviderList>(`/api/apps/${iid}/settings/providers/${kind}`), retry: 1 });
export const useProviderSchema = (iid: number, kind: ProviderKind, enabled: boolean) =>
  useQuery({ queryKey: settingsKey(iid, "schema", kind), queryFn: () => api<Provider[]>(`/api/apps/${iid}/settings/providers/${kind}/schema`), enabled, staleTime: 10 * 60_000 });
export const useRootFolders = (iid: number) =>
  useQuery({ queryKey: settingsKey(iid, "roots"), queryFn: () => api<RootFolder[]>(`/api/apps/${iid}/settings/rootfolders`), retry: 1 });
export const useProfiles = (iid: number) =>
  useQuery({ queryKey: settingsKey(iid, "profiles"), queryFn: () => api<ProfilesData>(`/api/apps/${iid}/settings/profiles`), retry: 1 });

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

const same = (a: unknown, b: unknown) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);

/** Changes between the loaded provider and the edited draft, in the API's shape plus a diff for the confirm dialog. */
export function providerChanges(orig: Provider, draft: Provider, tagNames: Map<number, string>) {
  const body: { name?: string; props: Record<string, unknown>; fields: Record<string, unknown>; tags?: number[] } = { props: {}, fields: {} };
  const diff: { field: string; from: string; to: string }[] = [];
  if ((draft.name ?? "") !== (orig.name ?? "")) { body.name = draft.name ?? ""; diff.push({ field: "Name", from: show(orig.name), to: show(draft.name) }); }
  draft.props.forEach((p, i) => {
    if (!same(p.value, orig.props[i]?.value)) { body.props[p.key] = p.value; diff.push({ field: p.label, from: show(orig.props[i]?.value), to: show(p.value) }); }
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
