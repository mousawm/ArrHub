export type SectionId = "media" | "indexers" | "requests" | "infrastructure";

export interface FieldSpec {
  key: string;
  label: string;
  type: "text" | "password" | "number" | "select";
  required: boolean;
  secret: boolean;
  placeholder: string;
  help: string;
  where_to_find: string;
  options: string[];
}

export interface Capabilities {
  has_status: boolean;
  has_health: boolean;
  has_queue: boolean;
  has_library: boolean;
  has_settings: boolean;
  has_logs: boolean;
  has_sessions: boolean;
  has_power_actions: boolean;
  has_manual_import: boolean;
  has_requests: boolean;
  has_indexers: boolean;
  has_subtitles: boolean;
  has_translations: boolean;
  has_downloads: boolean;
  has_history: boolean;
  has_stats: boolean;
  has_linked_apps: boolean;
  has_users: boolean;
  has_tasks: boolean;
  has_templates: boolean;
  has_custom_formats: boolean;
  home_widget: boolean;
}

export interface FeatureToggle { key: string; label: string; help: string; default: boolean; danger: boolean }

export interface ConnectorMeta {
  type: string;
  name: string;
  description: string;
  section: SectionId;
  /** "tools": listed under Tools in the sidebar (Recyclarr → TRaSH Profiles), not in its section. */
  nav?: "section" | "tools";
  /** False for API-only apps: no "Open native UI" button. */
  has_web_ui?: boolean;
  default_port: number;
  default_url_base: string;
  default_https: boolean;
  default_verify_tls: boolean;
  accent: string;
  icon: string;
  auth_method: string;
  api_version: string;
  docs_url: string;
  fields: FieldSpec[];
  capabilities: Capabilities;
  feature_toggles: FeatureToggle[];
  notes: string;
}

export interface Catalog {
  sections: { id: SectionId; label: string }[];
  connectors: ConnectorMeta[];
}

export type StatusState = "online" | "error" | "offline" | "disabled" | "pending";
export type ErrorKind = "unreachable" | "timeout" | "tls" | "auth" | "not_found" | "bad_response" | "config" | "unknown";

export interface StatusSnapshot {
  id: number;
  state: StatusState;
  version: string | null;
  latency_ms: number | null;
  error_kind: ErrorKind | null;
  message: string;
  hint: string;
  checked_at: string | null;
  details: Record<string, unknown>;
}

export interface Integration {
  id: number;
  type: string;
  name: string;
  host: string;
  port: number;
  url_base: string;
  use_https: boolean;
  verify_tls: boolean;
  credentials: Record<string, string | { set: boolean }>;
  accent_color: string | null;
  accent: string;
  enabled: boolean;
  sort_order: number;
  poll_interval: number;
  options: Record<string, boolean>;
  proxmox_vmid: string | null;
  section: SectionId;
  native_url: string;
  status: StatusSnapshot;
}

export interface TestResult {
  ok: boolean;
  version: string | null;
  latency_ms: number | null;
  error_kind: ErrorKind | null;
  message: string;
  hint: string;
  details: Record<string, unknown>;
}

export interface AuthState { needs_setup: boolean; user: { id: number; username: string; is_admin?: boolean } | null }
