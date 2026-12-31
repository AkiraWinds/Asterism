import { ReactNode } from "react";

// Wiki body markdown (render_related_section / render_index in
// backend/app/wiki/render.py) links to other wiki pages with a relative
// "./{slug}.md"-style href — meaningful when browsing the raw files on
// disk, but this app renders that same markdown inside a Next.js page, so
// a plain <a> would try to navigate to a route that doesn't exist (404).
// Extracts the slug so callers can intercept the click instead of letting
// the browser navigate — returns null for any other href (e.g. the
// "## Sources" section's /?source={id} deep links, which ARE a real,
// working target and should navigate normally).
function extractRelativeWikiSlug(href?: string): string | null {
  if (!href) return null;
  const match = href.match(/^\.?\/?([\w-]+)\.md$/);
  return match ? match[1] : null;
}

// Shared `a` renderer for ReactMarkdown: relative wiki-page links call
// `onWikiLinkClick` instead of navigating; everything else (the /?source=
// deep links, or any external link) renders as a normal anchor.
export function makeWikiLinkComponents(onWikiLinkClick: (slug: string, term: string) => void) {
  return {
    a: ({ href, children }: { href?: string; children?: ReactNode }) => {
      const slug = extractRelativeWikiSlug(href);
      if (slug) {
        return (
          <a
            href={href}
            onClick={(e) => {
              e.preventDefault();
              onWikiLinkClick(slug, typeof children === "string" ? children : slug);
            }}
            className="cursor-pointer text-accent hover:underline"
          >
            {children}
          </a>
        );
      }
      return (
        <a href={href} className="text-accent hover:underline">
          {children}
        </a>
      );
    },
  };
}
