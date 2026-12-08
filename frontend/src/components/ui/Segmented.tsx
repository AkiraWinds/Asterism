import { cx } from "./cx";

export type SegmentedOption<T extends string> = { value: T; label: React.ReactNode };

/** Pill toggle between a few options (To read / Read, Constellation / List, Relevance / Quality). */
export function Segmented<T extends string>({
  options,
  value,
  onChange,
  className,
  "aria-label": ariaLabel,
}: {
  options: SegmentedOption<T>[];
  value: T;
  onChange: (value: T) => void;
  className?: string;
  "aria-label"?: string;
}) {
  return (
    <div
      role="tablist"
      aria-label={ariaLabel}
      className={cx("inline-flex rounded-full border border-border p-0.5", className)}
    >
      {options.map((o) => {
        const active = o.value === value;
        return (
          <button
            key={o.value}
            type="button"
            role="tab"
            aria-selected={active}
            onClick={() => onChange(o.value)}
            className={cx(
              "h-7 rounded-full px-3 text-[0.78125rem] font-medium transition-colors duration-150",
              active ? "bg-accent text-accent-on" : "text-muted-foreground hover:text-foreground",
            )}
          >
            {o.label}
          </button>
        );
      })}
    </div>
  );
}
