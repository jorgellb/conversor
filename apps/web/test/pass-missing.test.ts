import { beforeEach, describe, expect, it, vi } from "vitest";

// passMissing: lo que miran el escáner y el copiador de texto antes de mandar el PDF a ocr-pdf, que va con el pase.
let required = true;
let token: string | null = "t";
let active = false;
vi.mock("../src/lib/api-client", () => ({
  api: vi.fn(async (path: string) => (path.endsWith("/config") ? { required } : { active, expires_at: null })),
}));
vi.mock("../src/lib/identity", () => ({ userToken: vi.fn(async () => token) }));

async function passMissing() {
  vi.resetModules();
  return (await import("../src/lib/billing")).passMissing();
}

describe("passMissing", () => {
  beforeEach(() => {
    required = true;
    token = "t";
    active = false;
  });

  it("falta el pase si se cobra y no hay uno activo (o no hay sesión)", async () => {
    expect(await passMissing()).toBe(true);
    token = null;
    expect(await passMissing()).toBe(true);
  });

  it("no falta con el pase activo ni donde no se cobra", async () => {
    active = true;
    expect(await passMissing()).toBe(false);
    active = false;
    required = false;
    expect(await passMissing()).toBe(false);
  });
});
