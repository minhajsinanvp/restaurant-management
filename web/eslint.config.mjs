// ESLint 9 flat config for the MeelMate web app (Next 15.5 — `next lint` is deprecated).
// Run: npm run lint   (non-interactive; CI fails on errors, warnings are reported).
import nextPlugin from "@next/eslint-plugin-next";
import jsxA11y from "eslint-plugin-jsx-a11y";
import reactPlugin from "eslint-plugin-react";
import reactHooks from "eslint-plugin-react-hooks";
import tseslint from "typescript-eslint";

export default tseslint.config(
  {
    ignores: [
      ".next/**",
      "node_modules/**",
      "out/**",
      "coverage/**",
      "playwright-report/**",
      "test-results/**",
      "next-env.d.ts",
      "public/**",
    ],
  },
  ...tseslint.configs.recommended,
  {
    files: ["**/*.{ts,tsx,mjs,js}"],
    plugins: {
      "@next/next": nextPlugin,
      react: reactPlugin,
      "react-hooks": reactHooks,
      "jsx-a11y": jsxA11y,
    },
    settings: { react: { version: "detect" } },
    rules: {
      ...nextPlugin.configs.recommended.rules,
      ...nextPlugin.configs["core-web-vitals"].rules,

      // Real bugs → error
      "react-hooks/rules-of-hooks": "error",
      "react-hooks/exhaustive-deps": "warn",
      "react/jsx-key": "error",
      "react/no-unknown-property": "error",
      "react/jsx-no-duplicate-props": "error",
      "@typescript-eslint/no-explicit-any": "error",
      "@typescript-eslint/no-unused-vars": [
        "warn",
        { argsIgnorePattern: "^_", varsIgnorePattern: "^_", caughtErrorsIgnorePattern: "^_" },
      ],

      // Accessibility → error (backlog cleared 2026-10-17). jsx-a11y "recommended" set, with:
      //  - label-has-associated-control: a label may nest its control OR point at it (htmlFor).
      //  - no-noninteractive-tabindex: scrollable table regions (role="region" + tabIndex=0)
      //    must be keyboard-scrollable, so "region" is allowed.
      //  - no-noninteractive-element-to-interactive-role: off for now — admin doc cards use
      //    <article role="button" tabIndex={0}> with key handlers; convert them to <button>.
      ...jsxA11y.flatConfigs.recommended.rules,
      "jsx-a11y/label-has-associated-control": ["error", { assert: "either", depth: 3 }],
      "jsx-a11y/no-noninteractive-tabindex": [
        "error",
        { tags: [], roles: ["tabpanel", "region"], allowExpressionValues: true },
      ],
      "jsx-a11y/no-noninteractive-element-to-interactive-role": "off",
    },
  },
  {
    // Tests and tooling config may use looser patterns.
    files: ["**/*.test.{ts,tsx}", "e2e/**", "*.config.{ts,mjs}"],
    rules: { "@typescript-eslint/no-explicit-any": "off" },
  },
);
