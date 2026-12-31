import assert from "node:assert/strict";
import { test } from "node:test";
import { ESLint } from "eslint";

// Runs the real config, so a selector that stops matching fails here.
const eslint = new ESLint();

async function brokenRules(code: string) {
  const [result] = await eslint.lintText(code, { filePath: "src/components/Planted.tsx" });
  return result.messages.map((message) => message.ruleId);
}

const jsx = (attribute: string) =>
  `export function Planted({ bp }: { bp: string }) { return <p ${attribute}>{bp}</p>; }\n`;

const violations = {
  "interpolated variant": jsx("className={`${bp}:inline`}"),
  "interpolated value": jsx("className={`w-[${bp}px]`}"),
  "@min on its own container": jsx('className="@container @min-[400px]:px-4"'),
  "@max in a template": jsx("className={`@container @max-md:px-4 ${bp}`}"),
  "named size on its own container": jsx('className="@container @md:px-14"'),
  "numbered size on its own container": jsx('className="@container/main dark:@2xl/main:px-14"'),
  "arbitrary size on its own container": jsx('className="@container @[400px]:px-14"'),
};

for (const [name, code] of Object.entries(violations)) {
  test(`lint rejects: ${name}`, async () => {
    assert.deepEqual(await brokenRules(code), ["no-restricted-syntax"]);
  });
}

test("lint rejects a component over 400 lines", async () => {
  const lines = Array.from({ length: 401 }, (_, i) => `export const v${i} = ${i};`);
  assert.deepEqual(await brokenRules(lines.join("\n")), ["max-lines"]);
});

test("lint allows whole class names and variants on a child", async () => {
  const code = `export function Planted({ on }: { on: boolean }) {
  return <div className="@container/main px-4 md:px-6"><p className={\`text-sm \${on ? "@md:px-14" : "px-2"}\`} /></div>;
}
`;
  assert.deepEqual(await brokenRules(code), []);
});
