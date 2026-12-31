import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

const eslintConfig = defineConfig([
  ...nextVitals,
  ...nextTs,
  {
    files: ["src/**/*.{ts,tsx}"],
    rules: {
      "no-restricted-syntax": [
        "error",
        {
          // `${BREAKPOINT}:inline` or `w-[${width}px]`
          selector:
            "JSXAttribute[name.name=/[cC]lassName$/] TemplateLiteral > TemplateElement[value.raw=/^:|[a-z0-9]-\\[?$/]",
          message:
            "Tailwind only generates classes it can read as whole literal tokens. Write out each full class name and choose between them.",
        },
        {
          selector:
            ":matches(Literal[value=/@container/][value=/@(min-|max-|\\[|(\\dx[sl]|x[sl]|sm|md|lg)\\b)/], TemplateElement[value.raw=/@container/][value.raw=/@(min-|max-|\\[|(\\dx[sl]|x[sl]|sm|md|lg)\\b)/])",
          message:
            "A container variant (@md:, @min-…, @max-…) queries an ancestor, never the element that declares @container. Move it to a child.",
        },
      ],
    },
  },
  {
    files: ["src/**/*.tsx"],
    rules: {
      "max-lines": ["error", { max: 400, skipBlankLines: true, skipComments: true }],
    },
  },
  // Override default ignores of eslint-config-next.
  globalIgnores([
    // Default ignores of eslint-config-next:
    ".next/**",
    "out/**",
    "build/**",
    "next-env.d.ts",
  ]),
]);

export default eslintConfig;
