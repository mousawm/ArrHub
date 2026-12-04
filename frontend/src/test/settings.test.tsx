import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ArrSettingsTab, settingsSections } from "@/pages/apps/arr/SettingsTab";
import { SECRET, customFormatChanges, perHour, settingsKey, showValue, type CustomFormat } from "@/lib/arrSettings";
import { TooltipProvider } from "@/components/ui/tooltip";
import { integration } from "./fixtures";

describe("settings menus", () => {
  it("mirror each app's own Settings menu", () => {
    const ids = (t: string) => settingsSections(t).map((s) => s.id);
    expect(ids("prowlarr")).toEqual(["indexer", "indexerproxy", "applications", "downloadclient", "notification", "tag", "host", "ui"]);
    expect(ids("sonarr")).toContain("releaseprofile");
    expect(ids("radarr")).not.toContain("releaseprofile");
    for (const t of ["sonarr", "radarr"]) {
      expect(ids(t)).toEqual(expect.arrayContaining(["mediamanagement", "naming", "rootfolders", "profiles", "delayprofile", "qualitydefinitions",
        "customformats", "indexer", "downloadclient", "importlist", "notification", "metadata", "tag", "host", "ui"]));
    }
    const dl = settingsSections("sonarr").find((s) => s.id === "downloadclient")!;
    expect(dl.blocks.map((b) => b.t)).toEqual(["providers", "config", "resource"]); // clients + completed download handling + remote path mappings
  });
  it("describe quality sizes per hour and custom format edits", () => {
    expect(perHour(100)).toBe("5.9 GB/h");
    expect(perHour(400)).toBe("23 GB/h");
    expect(perHour(null)).toBe("no limit");
    const cf: CustomFormat = { id: 1, name: "x265", include_when_renaming: false, trash_managed: false, specifications: [
      { name: "x265", implementation: "ReleaseTitleSpecification", implementation_name: "Release Title", negate: false, required: false,
        fields: [{ name: "value", label: "Regular expression", type: "textbox", value: "x265" }] }] };
    const d = structuredClone(cf);
    d.specifications[0].required = true;
    d.specifications.push({ ...structuredClone(cf.specifications[0]), name: "HEVC", fields: [{ name: "value", label: "Regular expression", type: "textbox", value: "HEVC" }] });
    const rows = customFormatChanges(cf, d);
    expect(rows).toContainEqual({ field: "Condition: HEVC", from: "(new)", to: "Release Title · Regular expression: HEVC" });
    expect(rows).toContainEqual({ field: "Condition: x265", from: "Release Title · Regular expression: x265", to: "Release Title · required · Regular expression: x265" });
  });
});

function renderTab(section: string, data: [unknown[], unknown][], readOnly = false) {
  const app = integration("prowlarr", "Prowlarr", { options: { read_only: readOnly } });
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity, refetchInterval: false } } });
  for (const [k, v] of data) qc.setQueryData(settingsKey(app.id, ...(k as (string | number)[])), v);
  render(<QueryClientProvider client={qc}><TooltipProvider><MemoryRouter initialEntries={[`/app/${app.id}/settings?s=${section}`]}><ArrSettingsTab app={app} /></MemoryRouter></TooltipProvider></QueryClientProvider>);
  return app;
}

describe("Prowlarr settings tab", () => {
  it("groups General settings, masks secrets and offers a restart", () => {
    renderTab("host", [[["config", "host"], { fields: [
      { key: "port", label: "Port number", type: "int", value: 9696, group: "Host", risky: true, restart: true },
      { key: "password", label: "Password", type: "secret", value: SECRET, group: "Security", risky: true },
      { key: "proxyEnabled", label: "Use a proxy", type: "bool", value: false, group: "Proxy" },
      { key: "logLevel", label: "Log level", type: "select", value: "info", group: "Logging", options: [{ value: "info", label: "Info" }, { value: "debug", label: "Debug" }] },
    ] }]]);
    const nav = screen.getByRole("navigation", { name: "Prowlarr settings" });
    expect(within(nav).getByRole("button", { name: "General" })).toHaveAttribute("aria-current", "page");
    expect(within(nav).getByRole("button", { name: "Indexer proxies" })).toBeInTheDocument();
    for (const g of ["Host", "Security", "Proxy", "Logging"]) expect(screen.getByRole("region", { name: g })).toBeInTheDocument();
    expect(screen.getByPlaceholderText("Saved in the app (unchanged)")).toHaveValue("");
    expect(screen.getByRole("button", { name: /Restart Prowlarr/ })).toBeInTheDocument();
  });
  it("shows apps with their sync level, and nothing editable when read-only", () => {
    renderTab("applications", [
      [["providers", "applications"], { kind: "applications", tags: [], items: [{ id: 2, name: "Sonarr", implementation: "Sonarr", implementation_name: "Sonarr", tags: [], fields: [],
        props: [{ key: "syncLevel", label: "Sync level", type: "select", value: "disabled", options: [{ value: "disabled", label: "Disabled" }, { value: "fullSync", label: "Full sync" }] }] }] }],
      [["resources", "appprofile"], { res: "appprofile", one: "sync profile", fields: [], defaults: {}, tags: [], items: [
        { id: 1, title: "Standard", subtitle: "RSS · Automatic search", values: {}, protected: false, in_use: false }] }],
    ], true);
    const apps = screen.getByRole("list", { name: "Apps" });
    expect(within(apps).getByText("Sonarr")).toBeInTheDocument();
    expect(within(apps).getByText("Disabled")).toBeInTheDocument(); // sync level "disabled" reads as disabled
    expect(screen.getByRole("list", { name: "Sync profiles" })).toHaveTextContent("Standard");
    expect(screen.queryByRole("button", { name: /Add app/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Remove/ })).not.toBeInTheDocument();
  });
});

describe("settings of other apps", () => {
  function renderApp(type: string, name: string, section: string, data: [unknown[], unknown][], readOnly = false) {
    const app = integration(type, name, { options: { read_only: readOnly } });
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity, refetchInterval: false } } });
    for (const [k, v] of data) qc.setQueryData(settingsKey(app.id, ...(k as (string | number)[])), v);
    render(<QueryClientProvider client={qc}><TooltipProvider><MemoryRouter initialEntries={[`/app/${app.id}/settings?s=${section}`]}><ArrSettingsTab app={app} /></MemoryRouter></TooltipProvider></QueryClientProvider>);
    return app;
  }
  const seerrMenu = { restartable: false, sections: [
    { id: "users", label: "Users", group: "Settings", blocks: [{ t: "config", area: "users", title: "Users", intro: "How people sign in." }] },
    { id: "radarr", label: "Radarr", group: "Services", blocks: [{ t: "resource", res: "radarr", title: "Radarr servers", intro: "" }] },
    { id: "jobs", label: "Jobs", group: "Settings", blocks: [{ t: "resource", res: "jobs", title: "Jobs", intro: "" }] },
  ] };

  it("builds the menu the app declares and edits permission flags and lists", () => {
    renderApp("seerr", "Seerr", "users", [[["sections"], seerrMenu], [["config", "users"], { fields: [
      { key: "defaultPermissions", label: "Default permissions", type: "flags", value: 32 | 128, group: "Defaults",
        options: [{ value: 32, label: "Request" }, { value: 128, label: "Auto-approve" }, { value: 16, label: "Manage requests" }] },
      { key: "allowed", label: "Allowed hosts", type: "list", value: ["a.example", "b.example"], group: "Defaults" },
      { key: "localLogin", label: "Enable local sign-in", type: "bool", value: true, group: "Sign-in" },
    ] }]]);
    const nav = screen.getByRole("navigation", { name: "Seerr settings" });
    expect(within(nav).getByRole("button", { name: "Users" })).toHaveAttribute("aria-current", "page");
    expect(within(nav).getByRole("button", { name: "Radarr" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Users" })).toBeInTheDocument();
    const perms = screen.getByRole("group", { name: "Default permissions" });
    expect(within(perms).getByRole("checkbox", { name: "Request" })).toBeChecked();
    expect(within(perms).getByRole("checkbox", { name: "Manage requests" })).not.toBeChecked();
    expect(screen.getByRole("textbox", { name: "Allowed hosts" })).toHaveValue("a.example\nb.example");
    expect(screen.queryByRole("button", { name: /Restart/ })).not.toBeInTheDocument(); // Seerr can't be restarted through its API
  });

  it("lists items with per-item choices and respects what can't be added or removed", () => {
    renderApp("seerr", "Seerr", "jobs", [[["sections"], seerrMenu], [["resources", "jobs"], {
      res: "jobs", one: "job", fields: [{ key: "cronSchedule", type: "text", label: "Schedule (cron)" }], defaults: {}, tags: [],
      can_create: false, can_delete: false, items: [{ id: "plex-sync", title: "Plex sync", subtitle: "every 5 minutes", values: { cronSchedule: "0 */5 * * * *" }, protected: false, in_use: false }],
    }]]);
    const list = screen.getByRole("list", { name: "Jobs" });
    expect(within(list).getByText("Plex sync")).toBeInTheDocument();
    expect(within(list).getByRole("button", { name: /Edit/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Add job/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Remove/ })).not.toBeInTheDocument();
  });

  it("shows values the way people read them", () => {
    const opts = [{ value: 2, label: "Pending" }, { value: 8, label: "Available" }];
    expect(showValue("flags", 10, opts)).toBe("Pending, Available");
    expect(showValue("flags", 0, opts)).toBe("(none)");
    expect(showValue("multi", ["en", "ar"], [{ value: "en", label: "English" }, { value: "ar", label: "Arabic" }])).toBe("English, Arabic");
    expect(showValue("secret", SECRET)).toBe("(set)");
  });
});
