import { describe, expect, it } from "vitest";
import { sortSections } from "@/lib/nav";
import { SECRET, providerChanges, show, type Provider } from "@/lib/arrSettings";

describe("sidebar order", () => {
  const secs = [{ id: "media" }, { id: "downloads" }, { id: "system" }, { id: "tools" }];
  it("keeps the default order without a preference", () => {
    expect(sortSections(secs, []).map((s) => s.id)).toEqual(["media", "downloads", "system", "tools"]);
  });
  it("puts listed sections first, unknown ones after in default order", () => {
    expect(sortSections(secs, ["tools", "system", "gone"]).map((s) => s.id)).toEqual(["tools", "system", "media", "downloads"]);
  });
});

describe("arr settings helpers", () => {
  it("shows values the way people read them", () => {
    expect(show(true)).toBe("On");
    expect(show("")).toBe("(empty)");
    expect(show(["a", "b"])).toBe("a, b");
    expect(show(2, [{ value: 2, label: "Smart" }])).toBe("Smart");
  });
  it("diffs only what changed and never reveals secrets", () => {
    const orig: Provider = {
      id: 1, name: "qBit", implementation: "QBittorrent", implementation_name: "qBittorrent", tags: [1],
      props: [{ key: "enable", label: "Enable", type: "bool", value: true }, { key: "priority", label: "Priority", type: "int", value: 1 }],
      fields: [{ name: "host", label: "Host", type: "textbox", value: "10.0.0.5" }, { name: "password", label: "Password", type: "password", value: SECRET, secret: true }],
    };
    const draft = structuredClone(orig);
    draft.props[0].value = false;
    draft.fields[1].value = "hunter2";
    draft.tags = [1, 2];
    const { body, diff } = providerChanges(orig, draft, new Map([[1, "movies"], [2, "4k"]]));
    expect(body).toEqual({ props: { enable: false }, fields: { password: "hunter2" }, tags: [1, 2] });
    expect(diff).toContainEqual({ field: "Enable", from: "On", to: "Off" });
    expect(diff).toContainEqual({ field: "Password", from: "(set)", to: "(changed)" });
    expect(diff).toContainEqual({ field: "Tags", from: "movies", to: "movies, 4k" });
    expect(JSON.stringify(diff)).not.toContain("hunter2");
  });
});
