import js from "@eslint/js";
import reactHooks from "eslint-plugin-react-hooks";
import globals from "globals";
import tseslint from "typescript-eslint";

const MONEY =
  "Money and quantities stay decimal strings. Format them with src/lib/money.ts; " +
  "only src/lib/chart.ts may turn one into a number, to plot it.";

export default tseslint.config(
  { ignores: ["dist", "src/api/schema.d.ts", "playwright-report", "test-results"] },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  {
    files: ["**/*.{ts,tsx}"],
    languageOptions: { globals: { ...globals.browser, ...globals.node } },
    plugins: { "react-hooks": reactHooks },
    rules: {
      "react-hooks/rules-of-hooks": "error",
      "react-hooks/exhaustive-deps": "warn",
    },
  },
  {
    files: ["src/**/*.{ts,tsx}"],
    ignores: ["src/lib/chart.ts"],
    rules: {
      "no-restricted-globals": ["error", { name: "parseFloat", message: MONEY }],
      "no-restricted-syntax": [
        "error",
        { selector: "CallExpression[callee.name='Number']", message: MONEY },
        {
          selector: "MemberExpression[object.name='Number'][property.name='parseFloat']",
          message: MONEY,
        },
        { selector: "UnaryExpression[operator='+']", message: MONEY },
      ],
    },
  },
);
