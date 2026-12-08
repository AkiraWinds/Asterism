import type { ReactNode } from "react";

/**
 * Title row directly under the nav on Graph, Radar and Wiki (handoff 4.2):
 * serif title + small-caps meta on the left, that page's tools on the right.
 * Same 32px gutter as the nav. The Workspace has no title row.
 */
export function PageTitleRow({
  title,
  meta,
  children,
}: {
  title: ReactNode;
  meta?: ReactNode;
  /** Right-side tools: search, chips, segmented toggle, buttons. */
  children?: ReactNode;
}) {
  return (
    <div className="flex h-14 shrink-0 items-center gap-5 border-b border-border px-8">
      <div className="flex min-w-0 items-baseline gap-4">
        <h1 className="font-serif text-[1.375rem] font-medium leading-none text-foreground">{title}</h1>
        {meta && <span className="sc truncate text-[0.75rem] text-muted-foreground">{meta}</span>}
      </div>
      <div className="flex-1" />
      {children && <div className="flex items-center gap-3">{children}</div>}
    </div>
  );
}
