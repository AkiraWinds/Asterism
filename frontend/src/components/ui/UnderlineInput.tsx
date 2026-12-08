import { forwardRef, type InputHTMLAttributes, type ReactNode } from "react";
import { cx } from "./cx";

type Props = InputHTMLAttributes<HTMLInputElement> & {
  /** Leading 14px icon, e.g. <Plus size={14} /> or <MagnifyingGlass size={14} />. */
  icon?: ReactNode;
  wrapperClassName?: string;
};

/** Boxless input: just a bottom hairline that turns indigo on focus. */
export const UnderlineInput = forwardRef<HTMLInputElement, Props>(function UnderlineInput(
  { icon, className, wrapperClassName, ...rest },
  ref,
) {
  return (
    <label
      className={cx(
        "flex h-9 items-center gap-2 border-b border-border text-muted-foreground transition-colors duration-150 focus-within:border-accent",
        wrapperClassName,
      )}
    >
      {icon && <span className="flex shrink-0">{icon}</span>}
      <input
        ref={ref}
        className={cx(
          "min-w-0 flex-1 bg-transparent text-[0.8125rem] text-foreground outline-none placeholder:text-muted-foreground",
          className,
        )}
        {...rest}
      />
    </label>
  );
});
