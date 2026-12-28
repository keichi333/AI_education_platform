import { readFileSync } from "node:fs";
import { expect, it } from "vitest";

it("keeps the studio's surfaces flat, including hover and focus states", () => {
  const css = readFileSync(new URL("../../app/globals.css", import.meta.url), "utf8");
  expect(css).not.toMatch(/(?:linear|radial)-gradient\s*\(/i);
});
