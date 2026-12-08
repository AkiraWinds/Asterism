import type { ReactNode } from "react";
import { cx } from "./cx";

/** Small-caps section heading with a hairline under it and an optional right-side action. */
export function SectionLabel({
  children,
  action,
  className,
}: {
  children: ReactNode;
  action?: ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cx(
        "flex items-baseline justify-between border-b border-border pb-1.5",
        className,
      )}
    >
      <span className="sc text-[0.75rem] font-medium text-muted-foreground">{children}</span>
      {action && <span className="text-[0.75rem] font-medium text-accent">{action}</span>}
    </div>
  );
}
