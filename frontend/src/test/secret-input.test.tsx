import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { SecretInput } from "@/components/ui/secret-input";

describe("SecretInput", () => {
  it("tells password managers to ignore it and is never a login field when revealed", () => {
    const { rerender } = render(<SecretInput aria-label="API key" value="abc" onChange={() => {}} />);
    const el = screen.getByLabelText("API key");
    for (const a of ["data-1p-ignore", "data-lpignore", "data-bwignore"]) expect(el).toHaveAttribute(a, "true");
    expect(el).toHaveAttribute("autocomplete", "off");
    expect(el).toHaveAttribute("data-secret-masked", "true");
    rerender(<SecretInput aria-label="API key" value="abc" onChange={() => {}} revealed />);
    expect(screen.getByLabelText("API key")).toHaveAttribute("type", "text");
    expect(screen.getByLabelText("API key")).toHaveAttribute("data-secret-masked", "false");
  });
});
