import { useEffect, type KeyboardEvent, type RefObject } from "react";

const FOCUSABLE = "button:not([disabled]), input:not([disabled]), select, textarea, a[href]";

/** WAI-ARIA dialog pattern: Tab/Shift+Tab cycle inside the dialog, Escape calls onEscape,
 *  focus starts on `initial` and returns to whatever had it before when the dialog closes. */
export function useFocusTrap(
  ref: RefObject<HTMLElement | null>,
  initial: RefObject<HTMLElement | null>,
  onEscape: () => void,
): (e: KeyboardEvent<HTMLElement>) => void {
  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null;
    (initial.current ?? ref.current?.querySelector<HTMLElement>(FOCUSABLE))?.focus();
    return () => prev?.focus();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (e) => {
    if (e.key === "Escape") {
      e.preventDefault();
      onEscape();
      return;
    }
    if (e.key !== "Tab" || !ref.current) return;
    const items = ref.current.querySelectorAll<HTMLElement>(FOCUSABLE);
    const first = items[0];
    const last = items[items.length - 1];
    if (!first || !last) return;
    if (e.shiftKey && document.activeElement === first) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault();
      first.focus();
    }
  };
}
