import { describe, expect, it } from "vitest";

import { hasZeroNormals } from "../src/components/f7/normals";

describe("normales de los STL", () => {
  it("detecta las `facet normal 0 0 0`, que dejaban la malla negra", () => {
    expect(hasZeroNormals(new Float32Array([0, 0, 1, 0, 0, 0, 1, 0, 0]))).toBe(true);
  });

  it("acepta normales de verdad, también negativas", () => {
    expect(hasZeroNormals(new Float32Array([0, 0, 1, -1, 0, 0, 0, -0.5, 0.5]))).toBe(false);
    expect(hasZeroNormals([])).toBe(false);
  });
});
