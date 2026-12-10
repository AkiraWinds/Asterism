import { ArrowUpRight } from "@phosphor-icons/react";

/** "ai.engineer ↗" under the reader title: the captured page, opened in a new tab. */
export function SourceLink({ url }: { url: string }) {
  let label = url;
  try {
    label = new URL(url).hostname.replace(/^www\./, "");
  } catch {
    // Not a parseable URL: show it as-is.
  }
  return (
    <a
      href={url}
      target="_blank"
      rel="noopener noreferrer"
      title={url}
      className="mt-3 inline-flex items-center gap-1 text-[0.8125rem] text-muted-foreground underline decoration-border underline-offset-4 transition-colors hover:text-foreground hover:decoration-current"
    >
      {label}
      <ArrowUpRight size={12} aria-hidden />
      <span className="sr-only"> (opens in new tab)</span>
    </a>
  );
}
