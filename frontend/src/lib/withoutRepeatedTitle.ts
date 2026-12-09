// Chrome above a repeated title (an event or section label, a breadcrumb) is
// short; real prose is not. Anything longer than this stays, so a note whose
// title matches a later section heading never loses its intro.
const MAX_PREAMBLE_CHARS = 200;

const normalize = (s: string) => s.replace(/\s+/g, " ").trim().toLowerCase();

/**
 * The reader already shows the title as the page heading. Extracted pages
 * usually repeat it as a heading, often after a line or two of page chrome.
 * Drop the first heading that matches the title, plus what precedes it when
 * that is short enough to be chrome; otherwise return the content unchanged.
 */
export function withoutRepeatedTitle(content: string, title: string): string {
  for (const m of content.matchAll(/^#{1,6}[ \t]+(.+?)[ \t#]*$/gm)) {
    if (normalize(m[1]) !== normalize(title)) continue;
    const preamble = content.slice(0, m.index);
    return preamble.trim().length <= MAX_PREAMBLE_CHARS ? content.slice(m.index + m[0].length) : content;
  }
  return content;
}
