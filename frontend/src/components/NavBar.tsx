"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { MagnifyingGlass, Minus, Plus } from "@phosphor-icons/react";
import { FONT_SCALE_LEVELS, useFontScale } from "@/components/FontScaleProvider";
import { Star, UnderlineInput, cx } from "@/components/ui";

// Persistent top nav (Editorial paper redesign, handoff 4.1). Brand, section
// links with the active one underlined in indigo on the bottom hairline,
// search, and the global font-size control (A-/A+), stepping through
// FONT_SCALE_LEVELS via FontScaleProvider. See
// docs/superpowers/specs/2026-08-21-ui-font-scale-design.md.
//
// Text sizes are in rem, not px, so the font-scale control keeps scaling them.

const SECTIONS = [
  { href: "/", label: "Library", match: (p: string) => p === "/" },
  { href: "/radar", label: "Radar", match: (p: string) => p.startsWith("/radar") },
  { href: "/graph", label: "Graph", match: (p: string) => p.startsWith("/graph") },
  { href: "/wiki", label: "Wiki", match: (p: string) => p.startsWith("/wiki") },
];

export function NavBar() {
  const pathname = usePathname() ?? "/";
  const { fontScale, setFontScale } = useFontScale();

  // fontScale won't exactly match a level right after the initial fetch
  // resolves to a value outside the 5 stops (e.g. a hand-edited
  // config.json) — fall back to the nearest step so the buttons always
  // have somewhere sane to move from.
  const exactIndex = FONT_SCALE_LEVELS.indexOf(fontScale);
  const index =
    exactIndex !== -1
      ? exactIndex
      : FONT_SCALE_LEVELS.reduce(
          (closest, level, i) =>
            Math.abs(level - fontScale) < Math.abs(FONT_SCALE_LEVELS[closest] - fontScale) ? i : closest,
          0
        );

  function step(delta: number) {
    const nextIndex = Math.min(Math.max(index + delta, 0), FONT_SCALE_LEVELS.length - 1);
    setFontScale(FONT_SCALE_LEVELS[nextIndex]);
  }

  return (
    <header className="flex h-16 shrink-0 items-stretch gap-10 border-b border-border bg-background px-8">
      <Link href="/" className="flex items-center gap-2 text-foreground">
        <Star size={20} />
        <span className="font-serif text-[1.25rem] font-medium tracking-tight">Asterism</span>
      </Link>

      <nav aria-label="Sections" className="flex items-stretch gap-7 text-[0.84375rem] font-medium">
        {SECTIONS.map((s) => {
          const active = s.match(pathname);
          return (
            <Link
              key={s.href}
              href={s.href}
              aria-current={active ? "page" : undefined}
              className={cx(
                // -mb-px puts the 2px underline on top of the header's bottom hairline.
                "-mb-px flex items-center border-b-2 transition-colors duration-150",
                active
                  ? "border-accent text-foreground"
                  : "border-transparent text-muted-foreground hover:text-foreground"
              )}
            >
              {s.label}
            </Link>
          );
        })}
      </nav>

      <div className="flex-1" />

      <div className="flex items-center gap-4">
        {/* TODO(redesign): global search is visual-only for now (handoff section 9, "Open"). */}
        <UnderlineInput
          type="search"
          placeholder="Search…"
          aria-label="Search"
          icon={<MagnifyingGlass size={14} />}
          wrapperClassName="w-60"
        />
        <div className="flex items-center gap-1 border-l border-border pl-4">
          <button
            type="button"
            onClick={() => step(-1)}
            disabled={index === 0}
            aria-label="Decrease font size"
            className="rounded p-1 text-muted-foreground transition-colors hover:text-foreground disabled:opacity-30"
          >
            <Minus size={14} />
          </button>
          <button
            type="button"
            onClick={() => step(1)}
            disabled={index === FONT_SCALE_LEVELS.length - 1}
            aria-label="Increase font size"
            className="rounded p-1 text-muted-foreground transition-colors hover:text-foreground disabled:opacity-30"
          >
            <Plus size={14} />
          </button>
        </div>
      </div>
    </header>
  );
}
