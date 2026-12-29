import { readFileSync, readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { join } from "node:path";
import { expect, it } from "vitest";

it("keeps studio and sandbox surfaces flat and cool, including inline styles", () => {
  const src = fileURLToPath(new URL("../../", import.meta.url));
  for (const file of readdirSync(src, { recursive: true, encoding: "utf8" })) {
    if (file.includes("__tests__") || !/\.(css|tsx?|svg)$/.test(file)) continue;
    const content = readFileSync(join(src, file), "utf8");
    expect(content, file).not.toMatch(/(?:linear|radial)-gradient\s*\(|#(?:f5f4ef|efece5|faf9f6)/i);
  }
});
