import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { HOLD_MS } from "@/components/ui/hold-button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { hold, wait } from "./hold";

const dialog = (over: Partial<Parameters<typeof ConfirmDialog>[0]> = {}) => {
  const onConfirm = vi.fn();
  render(<ConfirmDialog open onOpenChange={() => {}} title="Remove it?" confirmLabel="Remove" destructive onConfirm={onConfirm} {...over} />);
  return onConfirm;
};

describe("Hold to confirm", () => {
  it("acts once when held, and not on a click or a short press", async () => {
    const onConfirm = dialog();
    const b = screen.getByRole("button", { name: "Hold to remove" });
    await userEvent.click(b);
    fireEvent.pointerDown(b, { button: 0 });
    await wait(HOLD_MS / 3);
    fireEvent.pointerLeave(b); // slid off
    await wait(HOLD_MS);
    expect(onConfirm).not.toHaveBeenCalled();
    expect(screen.getByRole("status")).toHaveTextContent("Keep it pressed until it fills up.");
    await hold(b);
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });
  it("works by keyboard, and a key that's still down doesn't press what comes next", async () => {
    const onConfirm = dialog();
    const b = screen.getByRole("button", { name: "Hold to remove" });
    fireEvent.keyDown(b, { key: "Enter" });
    fireEvent.keyUp(b, { key: "Enter" });
    await wait(HOLD_MS + 100);
    expect(onConfirm).not.toHaveBeenCalled();
    fireEvent.keyDown(b, { key: "Enter" });
    await wait(HOLD_MS + 150);
    expect(onConfirm).toHaveBeenCalledTimes(1);
    expect(fireEvent.keyDown(document.body, { key: "Enter", repeat: true })).toBe(false); // swallowed
    fireEvent.keyUp(document.body, { key: "Enter" });
    expect(fireEvent.keyDown(document.body, { key: "Enter", repeat: true })).toBe(true);
  });
  it("lets a screen reader, which can only click, confirm with a second click", () => {
    const onConfirm = dialog();
    const b = screen.getByRole("button", { name: "Hold to remove" });
    fireEvent.click(b, { detail: 0 });
    expect(onConfirm).not.toHaveBeenCalled();
    expect(screen.getByRole("status")).toHaveTextContent("Press again to confirm.");
    fireEvent.click(b, { detail: 0 });
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });
  it("can't be held while busy", async () => {
    const onConfirm = dialog({ busy: true });
    await hold(screen.getByRole("button", { name: "Hold to remove" }));
    expect(onConfirm).not.toHaveBeenCalled();
  });
  it("stays a plain click for what doesn't delete anything", async () => {
    const onConfirm = dialog({ hold: false, confirmLabel: "Decline" });
    await userEvent.click(screen.getByRole("button", { name: "Decline" }));
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });
});
