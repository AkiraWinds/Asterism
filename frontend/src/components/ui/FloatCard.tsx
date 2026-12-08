import type { HTMLAttributes } from "react";
import { cx } from "./cx";

/** The only boxed surface: for things that float above the page (review card, zoom controls, popovers). */
export function FloatCard({ className, ...rest }: HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cx(
        "rounded-[10px] border border-border bg-card shadow-[var(--shadow-float)]",
        className,
      )}
      {...rest}
    />
  );
}
