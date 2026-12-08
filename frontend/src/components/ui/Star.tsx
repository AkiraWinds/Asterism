import { cx } from "./cx";

/** Four-point star: the brand mark and list bullet. Always drawn in the accent colour. */
export function Star({ size = 10, className }: { size?: number; className?: string }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      aria-hidden="true"
      className={cx("shrink-0 fill-current text-accent", className)}
    >
      <path d="M12 0C13 9 15 11 24 12 15 13 13 15 12 24 11 15 9 13 0 12 9 11 11 9 12 0Z" />
    </svg>
  );
}
