/** Join class names, skipping falsy values. Tiny local helper so the ui/ primitives need no extra dependency. */
export function cx(...parts: Array<string | false | null | undefined>): string {
  return parts.filter(Boolean).join(" ");
}
