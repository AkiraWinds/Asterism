import type { ButtonHTMLAttributes } from "react";
import { cx } from "./cx";

type Variant = "primary" | "secondary";

const variants: Record<Variant, string> = {
  primary: "bg-accent text-accent-on hover:bg-accent-hover",
  secondary: "border border-border text-foreground hover:bg-muted/50",
};

/** Pill button. Primary = indigo fill (use sparingly); secondary = hairline outline. */
export function Button({
  variant = "secondary",
  className,
  type = "button",
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant }) {
  return (
    <button
      type={type}
      className={cx(
        "inline-flex h-9 items-center justify-center gap-2 rounded-full px-4 text-[0.8125rem] font-medium transition-colors duration-150 disabled:pointer-events-none disabled:opacity-50",
        variants[variant],
        className,
      )}
      {...rest}
    />
  );
}

/** Indigo text button with no box ("Add to library", "Open wiki page →"). */
export function TextAction({
  className,
  type = "button",
  muted,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { muted?: boolean }) {
  return (
    <button
      type={type}
      className={cx(
        "inline-flex items-center gap-1 text-[0.8125rem] font-medium transition-colors duration-150 disabled:opacity-50",
        muted ? "text-muted-foreground hover:text-foreground" : "text-accent hover:text-accent-hover",
        className,
      )}
      {...rest}
    />
  );
}
