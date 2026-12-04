import { forwardRef, type CSSProperties, type InputHTMLAttributes } from "react";
import { Input } from "./input";

// Browsers that can mask a plain text field with CSS (Chrome, Edge, Safari, recent Firefox).
const CSS_MASK = typeof CSS !== "undefined" && typeof CSS.supports === "function" && CSS.supports("-webkit-text-security", "disc");

/** Attributes that tell common password managers to leave a field alone. */
export const NO_PASSWORD_MANAGER = {
  autoComplete: "off",
  "data-1p-ignore": "true", // 1Password
  "data-lpignore": "true", // LastPass
  "data-bwignore": "true", // Bitwarden
  "data-form-type": "other", // Dashlane
  "data-protonpass-ignore": "true", // Proton Pass
} as const;

/**
 * A DOM id for a form field that never contains login keywords. Password managers (Bitwarden in
 * particular) treat any text field whose id, name or placeholder contains "password" as a password
 * field, so `cred-password` turned the app form into a "login" even though the field isn't
 * type=password. The id is derived from the key so it stays stable and unique; labels are unchanged.
 */
export function fieldId(prefix: string, key: string): string {
  return `${prefix}-${Array.from(key, (c) => c.charCodeAt(0).toString(16).padStart(2, "0")).join("")}`;
}

/**
 * Input for API keys and tokens (not the user's own password). A password-type field makes
 * password managers treat the form as a login and offer to save or update a login on every
 * "Test connection" or save, so where the browser can mask text with CSS this is a plain text
 * field that only looks masked. Older browsers fall back to type="password".
 */
export const SecretInput = forwardRef<HTMLInputElement, Omit<InputHTMLAttributes<HTMLInputElement>, "type"> & { invalid?: boolean; revealed?: boolean }>(
  ({ revealed = false, style, ...props }, ref) => {
    const masked = !revealed;
    return (
      <Input
        ref={ref}
        {...NO_PASSWORD_MANAGER}
        spellCheck={false}
        autoCapitalize="off"
        autoCorrect="off"
        {...props}
        type={masked && !CSS_MASK ? "password" : "text"}
        style={masked && CSS_MASK ? { ...style, WebkitTextSecurity: "disc" } as CSSProperties : style}
        data-secret-masked={masked ? "true" : "false"}
      />
    );
  },
);
SecretInput.displayName = "SecretInput";
