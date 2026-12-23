/** Why something went wrong, as the backend explains it (app/reasons.py). */
export interface Reason {
  /** Plain words; null when only the app's own message is known. */
  why: string | null;
  /** What to do about it. */
  fix: string | null;
  /** What the app itself said. */
  said: string | null;
}

/** The reasons as text, for a tooltip, a label or a single line. */
export const whyText = (reasons: Reason[] | null | undefined, join = " "): string =>
  (reasons ?? []).map((r) => r.why ?? r.said ?? "").filter(Boolean).join(join);

/** Why an app couldn't be asked: one line per app, however many of its calls failed. */
export function appErrorLines(errors: { name: string; message: string; reasons?: Reason[] }[]): { name: string; text: string }[] {
  const out = new Map<string, string>();
  for (const e of errors) if (!out.has(e.name)) out.set(e.name, whyText(e.reasons) || e.message || "It didn't say why.");
  return [...out].map(([name, text]) => ({ name, text }));
}
