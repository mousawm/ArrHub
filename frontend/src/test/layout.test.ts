import { resolveLayout } from "@/lib/home";

describe("resolveLayout", () => {
  it("falls back to sidebar order with the default size", () => {
    expect(resolveLayout([3, 1, 2], { order: [], sizes: {}, hidden: [] }, "s")).toEqual([
      { id: 3, size: "s", hidden: false }, { id: 1, size: "s", hidden: false }, { id: 2, size: "s", hidden: false }]);
  });
  it("keeps saved order, appends newly added apps, drops removed ones", () => {
    const r = resolveLayout([1, 2, 4], { order: [2, 3, 1], sizes: { "2": "l" }, hidden: [1] }, "m");
    expect(r).toEqual([{ id: 2, size: "l", hidden: false }, { id: 1, size: "m", hidden: true }, { id: 4, size: "m", hidden: false }]);
  });
});
