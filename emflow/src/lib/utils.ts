import { clsx } from "clsx";
import { twMerge } from "tailwind-merge"; // <-- usa el nuevo nombre exportado 'twMerge'

/**
 * Utility function for merging Tailwind classes
 */
export function cn(...inputs: Parameters<typeof clsx>) {
  return twMerge(clsx(...inputs));
}

/**
 * Copy a text to the clipboard. The Clipboard API only exists in secure pages
 * (https or localhost): over plain http the text is copied from a hidden
 * textarea instead.
 */
export function copyTextToClipboard(text: string): Promise<void> {
  const fallback = () =>
    new Promise<void>((resolve, reject) => {
      try {
        const ta = document.createElement("textarea");
        ta.value = text;
        ta.setAttribute("readonly", "");
        ta.style.position = "fixed";
        ta.style.top = "0";
        ta.style.left = "0";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.focus();
        ta.select();
        const ok = document.execCommand("copy");
        document.body.removeChild(ta);
        ok ? resolve() : reject(new Error("Copy failed"));
      } catch (e) {
        reject(e);
      }
    });

  if (navigator.clipboard?.writeText && window.isSecureContext) {
    return navigator.clipboard.writeText(text).catch(fallback);
  }
  return fallback();
}
