// Página abierta de una versión anterior (D-305): se reconoce el fallo de carga en cada navegador y no hay bucle.
import { describe, expect, it } from "vitest";

import { isStaleBuild, mayAutoReload } from "../src/lib/stale-build";

describe("versión nueva de la web (D-305)", () => {
  it.each([
    { name: "ChunkLoadError", message: "Loading chunk 4821 failed." },
    {
      name: "Error",
      message: "Loading chunk static/chunks/0f3a.js failed. (error: https://x/_next/static/chunks/0f3a.js)",
    },
    { name: "Error", message: "Loading CSS chunk 77 failed." },
    { name: "TypeError", message: "Failed to fetch dynamically imported module: https://x/_next/static/chunks/a.js" },
    { name: "TypeError", message: "Importing a module script failed." },
    { name: "TypeError", message: "error loading dynamically imported module: https://x/a.js" },
  ])("reconoce «$message»", (error) => {
    expect(isStaleBuild(error)).toBe(true);
  });

  it("no confunde otros fallos", () => {
    expect(isStaleBuild(new TypeError("Cannot read properties of undefined (reading 'map')"))).toBe(false);
    expect(isStaleBuild(new Error("Failed to fetch"))).toBe(false);
    expect(isStaleBuild({})).toBe(false);
  });

  it("recarga sola como mucho una vez por minuto", () => {
    const now = 1_700_000_000_000;
    expect(mayAutoReload(null, now)).toBe(true);
    expect(mayAutoReload(String(now - 5_000), now)).toBe(false);
    expect(mayAutoReload(String(now - 61_000), now)).toBe(true);
    expect(mayAutoReload("basura", now)).toBe(true);
    expect(mayAutoReload(String(now + 3_600_000), now)).toBe(true);
  });
});
