import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ArrSettingsTab, settingsSections } from "@/pages/apps/arr/SettingsTab";
import { SECRET, customFormatChanges, perHour, settingsKey, type CustomFormat } from "@/lib/arrSettings";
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
