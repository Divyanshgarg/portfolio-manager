// @vitest-environment node
import { ESLint } from "eslint";
import { describe, expect, it } from "vitest";

const eslint = new ESLint({ cwd: process.cwd() });

async function ruleIds(code: string, filePath: string): Promise<(string | null)[]> {
  const [result] = await eslint.lintText(code, { filePath });
  return result.messages.map((m) => m.ruleId);
}

describe("the money rule", () => {
  it.each([
    ["parseFloat", "export const x = parseFloat('1.5');", "no-restricted-globals"],
    ["Number()", "export const x = Number('1.5');", "no-restricted-syntax"],
    ["Number.parseFloat", "export const x = Number.parseFloat('1.5');", "no-restricted-syntax"],
    ["unary plus", "const s = '1.5'; export const x = +s;", "no-restricted-syntax"],
  ])("rejects %s in src/", async (_name, code, rule) => {
    expect(await ruleIds(code, "src/pages/Example.ts")).toContain(rule);
  });

  it.each([
    ["a .tsx component", "src/components/Example.tsx"],
    ["src/lib/money.ts, which is not exempt", "src/lib/money.ts"],
  ])("rejects Number() in %s", async (_name, filePath) => {
    expect(await ruleIds("export const x = Number('1.5');", filePath)).toContain("no-restricted-syntax");
  });

  it("allows conversion in src/lib/chart.ts", async () => {
    expect(await ruleIds("export const x = Number('1.5');", "src/lib/chart.ts")).toEqual([]);
  });

  it("allows conversion in tests", async () => {
    expect(await ruleIds("export const x = Number('1.5');", "tests/example.test.ts")).toEqual([]);
  });
});

describe("design tokens", () => {
  // Task 11 turns this on once every page is migrated off raw palette classes.
  it.todo("src/**/*.tsx uses no raw /\\b(slate|sky|emerald|rose)-\\d{2,3}\\b/ colour classes");
});
