import { test } from "node:test";
import assert from "node:assert/strict";
import { withoutRepeatedTitle } from "./withoutRepeatedTitle.ts";

const title = "Voice Agents Can Just Do Things";

test("drops a title heading on the first line", () => {
  assert.equal(withoutRepeatedTitle(`# ${title}\n\nBody.`, title).trim(), "Body.");
});

test("drops short chrome above the title, even when the chrome is a heading", () => {
  const content = `### [Tech](https://example.com/tech/)\n\nAI Engineer World's Fair 2026\n\n# ${title}\n\nBody.`;
  assert.equal(withoutRepeatedTitle(content, title).trim(), "Body.");
});

test("keeps long prose above a heading that matches the title", () => {
  const intro = "An intro paragraph that is real content, not page chrome. ".repeat(5);
  const content = `${intro}\n\n## Installation\n\nRun pip install.`;
  assert.equal(withoutRepeatedTitle(content, "Installation"), content);
});

test("leaves content without a matching heading alone", () => {
  const content = "# Something else\n\nBody.";
  assert.equal(withoutRepeatedTitle(content, title), content);
});
