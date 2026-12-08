import type { ButtonHTMLAttributes } from "react";
import { X } from "@phosphor-icons/react";
import { cx } from "./cx";

type ChipProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  selected?: boolean;
  /** When set, renders a 12px × that calls this instead of the chip's own click. */
  onRemove?: () => void;
};

/** Pill-shaped filter / tag. Selected chips fill with indigo. */
export function Chip({ selected, onRemove, className, children, ...rest }: ChipProps) {
  return (
    <span
      className={cx(
        "inline-flex h-7 items-center gap-1.5 rounded-full border px-3 text-[0.75rem] font-medium transition-colors duration-150",
        selected
          ? "border-accent bg-accent text-accent-on"
          : "border-border text-muted-foreground hover:text-foreground",
        className,
      )}
    >
      <button type="button" aria-pressed={selected} className="outline-none" {...rest}>
        {children}
      </button>
      {onRemove && (
        <button
          type="button"
          onClick={onRemove}
          aria-label="Remove"
          className="-mr-1 opacity-70 transition-opacity hover:opacity-100"
        >
          <X size={12} />
        </button>
      )}
    </span>
  );
}
