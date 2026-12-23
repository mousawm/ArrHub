import { act, fireEvent } from "@testing-library/react";
import { HOLD_MS } from "@/components/ui/hold-button";

export const wait = (ms: number) => act(() => new Promise<void>((r) => setTimeout(r, ms)));

/** Press a "Hold to…" button until it acts. */
export async function hold(button: HTMLElement) {
  fireEvent.pointerDown(button, { button: 0 });
  await wait(HOLD_MS + 150);
  fireEvent.pointerUp(button);
}
