import type { ReactNode } from "react";
import { Star } from "./Star";
import { cx } from "./cx";

/** Soft indigo pill prefixed with ✦ (attached highlight, status tags). */
export function Badge({
  children,
  onRemove,
  className,
}: {
  children: ReactNode;
  onRemove?: () => void;
  className?: string;
}) {
  return (
    <span
      className={cx(
        "inline-flex max-w-full items-center gap-1.5 rounded-full bg-accent-soft px-2.5 py-0.5 text-[0.71875rem] font-medium text-accent",
        className,
      )}
    >
      <Star size={9} />
      <span className="truncate">{children}</span>
      {onRemove && (
        <button type="button" onClick={onRemove} aria-label="Remove" className="opacity-70 hover:opacity-100">
          ×
        </button>
      )}
    </span>
  );
}
