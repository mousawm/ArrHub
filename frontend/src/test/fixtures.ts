import type { Catalog, ConnectorMeta, Integration } from "@/lib/types";

const caps = { has_status: true, has_health: false, has_queue: false, has_library: false, has_settings: false, has_logs: false, has_sessions: false, has_power_actions: false, has_manual_import: false, has_requests: false, has_indexers: false, has_subtitles: false, has_translations: false, has_downloads: false, has_history: false, has_stats: false, has_linked_apps: false, has_users: false, has_tasks: false, has_templates: false, has_custom_formats: false, home_widget: true };

function meta(type: string, name: string, section: ConnectorMeta["section"], extra: Partial<ConnectorMeta["capabilities"]> = {}): ConnectorMeta {
  return { type, name, description: `${name} app`, section, default_port: 1, default_url_base: "", default_https: false, default_verify_tls: true, accent: "#0ea5e9", icon: "tv", auth_method: "key", api_version: "v3", docs_url: "", fields: [], capabilities: { ...caps, ...extra }, feature_toggles: [], notes: "" };
}

export const catalog: Catalog = {
  sections: [
    { id: "media", label: "Media Management" },
    { id: "indexers", label: "Indexers & Downloads" },
    { id: "requests", label: "Requests & Playback" },
    { id: "infrastructure", label: "Infrastructure" },
  ],
  connectors: [
    meta("sonarr", "Sonarr", "media", { has_queue: true, has_library: true }),
    meta("radarr", "Radarr", "media"),
    meta("qbittorrent", "qBittorrent", "indexers"),
    meta("prowlarr", "Prowlarr", "indexers", { has_indexers: true, has_stats: true, has_linked_apps: true, has_logs: true }),
    meta("plex", "Plex", "requests", { has_sessions: true }),
    meta("seerr", "Seerr", "requests", { has_requests: true, has_users: true }),
    meta("proxmox", "Proxmox VE", "infrastructure"),
    meta("bazarr", "Bazarr", "media", { has_subtitles: true, has_history: true, has_tasks: true, has_logs: true }),
    meta("lingarr", "Lingarr", "media", { has_translations: true, has_library: true, has_stats: true, has_tasks: true, has_logs: true }),
    { ...meta("recyclarr", "Recyclarr", "media", { has_history: true, has_templates: true, has_custom_formats: true }), nav: "tools", has_web_ui: false },
  ],
};

let nextId = 1;
export function integration(type: string, name: string, over: Partial<Integration> = {}): Integration {
  const id = over.id ?? nextId++;
  const section = catalog.connectors.find((c) => c.type === type)!.section;
  return {
    id, type, name, host: "192.168.1.10", port: 1, url_base: "", use_https: false, verify_tls: true, credentials: {}, accent_color: null, accent: "#0ea5e9",
    enabled: true, sort_order: id, poll_interval: 30, options: {}, proxmox_vmid: null, section, native_url: "http://192.168.1.10:1",
    status: { id, state: "online", version: "1.0", latency_ms: 12, error_kind: null, message: "", hint: "", checked_at: new Date().toISOString(), details: {} },
    ...over,
  };
}
