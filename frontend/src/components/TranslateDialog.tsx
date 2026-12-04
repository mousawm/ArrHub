import { useEffect, useState } from "react";
import { Languages } from "lucide-react";
import { useApp } from "@/lib/apps";
import { useTranslate, type Languages as Langs, type TranslateTarget } from "@/lib/subtitles";
import { ConfirmDialog } from "./ui/confirm-dialog";
import { cn } from "@/lib/utils";

/** Pick a target language and queue a Lingarr translation (D27). Lingarr picks the source subtitle itself. */
export function TranslateDialog({ target, done = [], onClose }: { target: TranslateTarget | null; done?: string[]; onClose: () => void }) {
  const langs = useApp<Langs>(target?.integrationId ?? 0, "languages", { enabled: !!target });
  const [lang, setLang] = useState<string>("");
  const m = useTranslate(onClose);
  const targets = langs.data?.target ?? [];
  useEffect(() => {
    if (target && targets.length && !targets.some((t) => t.code === lang)) setLang((targets.find((t) => !done.includes(t.code)) ?? targets[0]).code);
  }, [target, targets, lang, done]);
  if (!target) return null;
  const what = target.mediaType === "Movie" ? "this movie" : target.mediaType === "Show" ? "every episode of this show" : "this item";
  return (
    <ConfirmDialog open onOpenChange={(o) => { if (!o) onClose(); }} busy={m.isPending} title={`Translate ${target.title}?`}
      description={<>Lingarr finds the best existing subtitle for {what}, translates it, and saves the new subtitle next to the video. It uses the translation service set in Lingarr.</>}
      confirmLabel="Start translation" onConfirm={() => { if (lang) m.mutate({ t: target, target: lang }); }}>
      {langs.isLoading ? <p className="text-sm text-faint">Loading Lingarr's languages…</p>
        : langs.isError ? <p className="text-sm text-err">Couldn't load Lingarr's target languages.</p>
        : !targets.length ? <p className="text-sm text-warn">No target languages are set in Lingarr. Add them in Lingarr's settings first.</p>
        : (
          <fieldset>
            <legend className="mb-2 text-sm font-medium">Translate to</legend>
            <div role="radiogroup" aria-label="Target language" className="flex flex-wrap gap-2">
              {targets.map((t) => (
                <button key={t.code} type="button" role="radio" aria-checked={lang === t.code} onClick={() => setLang(t.code)}
                  className={cn("inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-sm", lang === t.code ? "border-fg/40 bg-fg/[0.08] font-medium" : "border-border text-muted hover:text-fg")}>
                  <Languages className="size-3.5" />{t.name}
                  {done.includes(t.code) && <span className="text-xs text-faint">(already translated)</span>}
                </button>
              ))}
            </div>
          </fieldset>
        )}
    </ConfirmDialog>
  );
}
