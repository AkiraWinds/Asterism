import type { ReactNode } from "react";
import { Star } from "./Star";
import { cx } from "./cx";

/**
 * Hairline-separated list item: ✦ bullet, serif title, sans meta line.
 * Selected rows get weight 500 and a 2px indigo bar flush to the column's left edge
 * (the bar sits in negative space, so give the column `relative` + left padding).
 */
export function ListRow({
  title,
  meta,
  selected,
  onClick,
  trailing,
  bullet = true,
  className,
}: {
  title: ReactNode;
  meta?: ReactNode;
  selected?: boolean;
  onClick?: () => void;
  /** Right-side slot, e.g. a delete × shown on hover (`opacity-0 group-hover:opacity-100`). */
  trailing?: ReactNode;
  bullet?: boolean;
  className?: string;
}) {
  const Comp = onClick ? "button" : "div";
  return (
    <div className={cx("group relative flex gap-2 border-b border-border py-3.5", className)}>
      {selected && (
        <span aria-hidden className="absolute -left-8 top-0 bottom-0 w-0.5 bg-accent" />
      )}
      {bullet && <Star size={10} className="mt-[7px]" />}
      <Comp
        {...(onClick ? { type: "button" as const, onClick, "aria-current": selected || undefined } : {})}
        className="min-w-0 flex-1 text-left"
      >
        <div
          className={cx(
            "font-serif text-[1.03125rem] leading-[1.35] text-foreground",
            selected ? "font-medium" : "font-normal",
          )}
        >
          {title}
        </div>
        {meta && <div className="mt-1 text-[0.75rem] text-muted-foreground">{meta}</div>}
      </Comp>
      {trailing && <div className="flex shrink-0 items-start pt-0.5">{trailing}</div>}
    </div>
  );
}
