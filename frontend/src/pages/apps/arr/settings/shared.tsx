import { XCircle } from "lucide-react";
import { appErr } from "@/lib/apps";
import { SECRET, type Option, type ProviderField } from "@/lib/arrSettings";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { fieldId, SecretInput } from "@/components/ui/secret-input";
import { Switch } from "@/components/ui/switch";
import { Skeleton } from "@/components/ui/skeleton";
import { EmptyState } from "@/components/States";
import { cn } from "@/lib/utils";

export const selectCls = "h-9 w-full rounded-xl border border-border bg-bg px-3 text-sm disabled:opacity-60";

export function Loading() {
  return <div className="space-y-3"><Skeleton className="h-10 w-1/2 rounded-xl" /><Skeleton className="h-64 w-full rounded-2xl" /></div>;
}

export function LoadError({ error, retry, title = "Couldn't load these settings" }: { error: unknown; retry: () => void; title?: string }) {
  return <EmptyState icon={XCircle} title={title} action={<Button onClick={retry}>Retry</Button>}>{appErr(error)}</EmptyState>;
}

/** A <select> over typed options that hands back the option's own value (number stays number). */
export function OptionSelect({ id, value, options, disabled, onChange, className, label }: {
  id?: string; value: unknown; options: Option[]; disabled?: boolean; onChange: (v: string | number) => void; className?: string; label?: string;
}) {
  const known = options.some((o) => String(o.value) === String(value ?? ""));
  return (
    <select id={id} aria-label={label} className={cn(selectCls, className)} disabled={disabled} value={String(value ?? "")}
      onChange={(e) => { const o = options.find((x) => String(x.value) === e.target.value); onChange(o ? o.value : e.target.value); }}>
      {!known && <option value={String(value ?? "")}>{value === null || value === undefined || value === "" ? "(not set)" : String(value)}</option>}
      {options.map((o) => <option key={String(o.value)} value={String(o.value)}>{o.label}</option>)}
    </select>
  );
}

/** Tag chooser used by providers and lists. */
export function TagPicker({ tags, value, disabled, onChange, legend = "Tags" }: {
  tags: { id: number; label: string }[]; value: number[]; disabled?: boolean; onChange: (v: number[]) => void; legend?: string;
}) {
  if (!tags.length) return null;
  return (
    <fieldset className="text-sm"><legend className="font-medium">{legend}</legend>
      <div className="mt-1 flex flex-wrap gap-2">
        {tags.map((t) => (
          <label key={t.id} className="flex items-center gap-1.5 rounded-lg border border-border px-2 py-1 text-xs">
            <input type="checkbox" className="size-3.5 accent-emerald-600" disabled={disabled} checked={value.includes(t.id)}
              onChange={(e) => onChange(e.target.checked ? [...value, t.id] : value.filter((x) => x !== t.id))} />{t.label}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

/** An input for one field of an app's own schema (download clients, indexers, lists, custom format conditions…). */
export function FieldInput({ f, disabled, onChange, idPrefix = "pf" }: { f: ProviderField; disabled: boolean; onChange: (v: unknown) => void; idPrefix?: string }) {
  const t = f.type.toLowerCase();
  const id = fieldId(idPrefix, f.name);
  if (t === "checkbox") return <Switch id={id} checked={!!f.value} disabled={disabled} onCheckedChange={onChange} />;
  if (f.selectOptions?.length && t !== "tag") {
    const multi = Array.isArray(f.value) || t === "multiselect";
    if (multi) {
      const vals = (Array.isArray(f.value) ? f.value : []) as (string | number)[];
      return (
        <div className="mt-1 flex max-h-48 flex-wrap gap-2 overflow-y-auto scrollbar-thin">
          {f.selectOptions.map((o) => (
            <label key={String(o.value)} className="flex items-center gap-1.5 rounded-lg border border-border px-2 py-1 text-xs">
              <input type="checkbox" className="size-3.5 accent-emerald-600" disabled={disabled} checked={vals.includes(o.value)}
                onChange={(e) => onChange(e.target.checked ? [...vals, o.value] : vals.filter((v) => v !== o.value))} />{o.name}
            </label>
          ))}
        </div>
      );
    }
    return <OptionSelect id={id} className="mt-1" disabled={disabled} value={f.value} options={f.selectOptions.map((o) => ({ value: o.value, label: o.name }))} onChange={onChange} />;
  }
  if (f.secret) {
    const unchanged = f.value === SECRET;
    return <SecretInput id={id} className="mt-1" disabled={disabled} value={unchanged ? "" : String(f.value ?? "")}
      placeholder={unchanged ? "Saved in the app (unchanged)" : ""} onChange={(e) => onChange(e.target.value === "" && unchanged ? SECRET : e.target.value)} />;
  }
  if (Array.isArray(f.value) || t === "tag" || t === "textarea") {
    const v = Array.isArray(f.value) ? (f.value as unknown[]).join(", ") : String(f.value ?? "");
    return <Input id={id} className="mt-1" disabled={disabled} value={v} placeholder={f.placeholder ?? "Comma-separated"}
      onChange={(e) => onChange(Array.isArray(f.value) || t === "tag" ? e.target.value.split(",").map((s) => s.trim()).filter(Boolean) : e.target.value)} />;
  }
  if (t === "number") {
    return <Input id={id} type="number" step={f.isFloat ? "any" : 1} className="mt-1" disabled={disabled} value={f.value === null || f.value === undefined ? "" : String(f.value)}
      onChange={(e) => onChange(e.target.value === "" ? null : f.isFloat ? Number(e.target.value) : Math.trunc(Number(e.target.value)))} />;
  }
  return <Input id={id} className={cn("mt-1", (t === "path" || t === "url") && "font-mono text-xs")} dir={t === "path" || t === "url" ? "ltr" : undefined}
    placeholder={f.placeholder ?? undefined} disabled={disabled} value={String(f.value ?? "")} onChange={(e) => onChange(e.target.value)} />;
}

/** Label + input + help for one schema field. */
export function SchemaField({ f, disabled, onChange, idPrefix = "pf" }: { f: ProviderField; disabled: boolean; onChange: (v: unknown) => void; idPrefix?: string }) {
  const check = f.type.toLowerCase() === "checkbox";
  return (
    <div className={cn("text-sm", (f.type === "textArea" || f.helpText) && "sm:col-span-2")}>
      <label htmlFor={fieldId(idPrefix, f.name)} className="flex items-center justify-between gap-3 font-medium">{f.label ?? f.name}{f.unit && <span className="text-xs font-normal text-faint">{f.unit}</span>}
        {check && <FieldInput f={f} disabled={disabled} onChange={onChange} idPrefix={idPrefix} />}</label>
      {!check && <FieldInput f={f} disabled={disabled} onChange={onChange} idPrefix={idPrefix} />}
      {f.helpText && <p className="mt-1 text-xs text-muted">{f.helpText}</p>}
    </div>
  );
}
