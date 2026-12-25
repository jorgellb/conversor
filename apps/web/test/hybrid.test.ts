// Herramientas híbridas que pasan del límite del navegador (D-349): se repiten en el servidor si allí caben, con la API
// simulada (la misma tarea que crea ToolRunner, con el pase y los límites del plan que aplica el servidor).
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../src/lib/runtime", () => ({
  getConfig: async () => ({ apiUrl: "http://api.test", uploadUrl: "http://up.test" }),
}));
vi.mock("../src/lib/identity", () => ({ renewedToken: vi.fn(async (t: string) => t) }));

const { runHybrid, runsInBrowser, serverCanTake, SERVER_PIXELS } = await import("../src/lib/hybrid");
const { runServerJob } = await import("../src/lib/server-job");
const { ClientToolError } = await import("../src/lib/client-runner");
const { ApiError } = await import("../src/lib/api-client");

const HYBRID = { where: "hybrid" as const, inputs: ["pdf"] };

describe("qué rechazo del navegador puede hacer el servidor", () => {
  it("sin memoria en el worker, o el worker caído, sí", () => {
    expect(serverCanTake(HYBRID, "LIMIT_EXCEEDED", "browser_memory")).toBe(true);
    expect(serverCanTake(HYBRID, "INTERNAL", "worker")).toBe(true);
  });

  it("«una sola imagen» de más de 50 MP la hace el servidor hasta sus 100 MP", () => {
    expect(SERVER_PIXELS.stack_pixels).toBe(100_000_000);
    expect(serverCanTake(HYBRID, "LIMIT_EXCEEDED", "stack_pixels:80>50")).toBe(true);
    expect(serverCanTake(HYBRID, "LIMIT_EXCEEDED", "stack_pixels:100>50")).toBe(true);
    expect(serverCanTake(HYBRID, "LIMIT_EXCEEDED", "stack_pixels:101>50")).toBe(false);
  });

  it("la tira que no cabe en el lienzo la hace el servidor, menos en WEBP, que no puede ser más alta", () => {
    expect(serverCanTake(HYBRID, "LIMIT_EXCEEDED", "stack_side:40000>32767")).toBe(true);
    expect(serverCanTake(HYBRID, "LIMIT_EXCEEDED", "stack_side:70000>32767")).toBe(false);
    expect(serverCanTake(HYBRID, "LIMIT_EXCEEDED", "stack_side:17000>16383")).toBe(false);
  });

  it("una imagen de más píxeles de los que abre el servidor no se sube para nada", () => {
    expect(serverCanTake(HYBRID, "LIMIT_EXCEEDED", "image_pixels:400>100")).toBe(false);
    expect(serverCanTake(HYBRID, "LIMIT_EXCEEDED", "image_pixels:90>50")).toBe(true);
  });

  it("lo demás daría lo mismo en el servidor, y las de navegador o servidor no cambian de sitio", () => {
    for (const [code, detail] of [
      ["CORRUPT_FILE", "pdf_damaged:a.pdf"],
      ["PASSWORD_REQUIRED", "a.pdf"],
      ["INVALID_OPTIONS", "page_missing:12>10"],
      ["INTERNAL", ""],
      ["CANCELLED", ""],
      ["LIMIT_EXCEEDED", "resize_side:30000>20000"],
    ])
      expect(serverCanTake(HYBRID, code, detail), `${code} ${detail}`).toBe(false);
    expect(serverCanTake({ where: "client" }, "LIMIT_EXCEEDED", "browser_memory")).toBe(false);
    expect(serverCanTake({ where: "server" }, "LIMIT_EXCEEDED", "browser_memory")).toBe(false);
  });
});

describe("dónde empieza una híbrida", () => {
  const pdf = (mb: number) => new File([new Uint8Array(mb * 1024 * 1024)], "a.pdf");
  it("en el navegador si cabe; en el servidor con archivos grandes u opciones de allí", () => {
    expect(runsInBrowser(HYBRID, [pdf(1)], 100)).toBe(true);
    expect(runsInBrowser(HYBRID, [pdf(2)], 1)).toBe(false);
    expect(runsInBrowser(HYBRID, [pdf(1)], 100, { color: "cmyk" })).toBe(false);
    expect(runsInBrowser(HYBRID, [pdf(1)], 100, { autoorientar: true })).toBe(false);
    const images = { where: "hybrid" as const, inputs: ["jpg", "png", "tiff"] };
    expect(runsInBrowser(images, [new File(["x"], "a.tiff")], 100)).toBe(false);
    expect(runsInBrowser(images, [new File(["x"], "a.png")], 100)).toBe(true);
  });
});

// API simulada como en server-job.test.ts: crear la tarea y leerla.
const job = (status: string, error: unknown = null) => ({
  id: "j1",
  tool: "pdf-a-imagenes",
  status,
  progress: 0,
  message: null,
  error,
  expires_at: null,
  inputs: [],
  outputs:
    status === "succeeded"
      ? [{ name: "a.png", size: 1, mime: "image/png", note: null, url: "x", url_expires_in: 1 }]
      : [],
});
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

let created: { url: string; body: Record<string, unknown> }[];
let createReply: () => Response;
let readReply: () => Response;

beforeEach(() => {
  vi.stubGlobal("document", { documentElement: { lang: "es" } });
  vi.stubGlobal("window", {
    sessionStorage: { getItem: () => null, setItem: () => undefined, removeItem: () => undefined },
  });
  created = [];
  createReply = () => json(job("queued"), 201);
  readReply = () => json(job("succeeded"));
  vi.stubGlobal("fetch", (url: string, init: RequestInit = {}) => {
    if (url.endsWith("/events")) return Promise.reject(new TypeError("Failed to fetch"));
    if (init.method === "POST") {
      created.push({ url, body: JSON.parse(String(init.body)) });
      return Promise.resolve(createReply());
    }
    return Promise.resolve(readReply());
  });
});
afterEach(() => vi.unstubAllGlobals());

/** Lo que hace ToolRunner: el navegador primero y, si hace falta, la tarea del servidor. */
function run(browserError: InstanceType<typeof ClientToolError> | null, online = true) {
  const browser = vi.fn(async () => {
    if (browserError) throw browserError;
    return "hecho en el navegador";
  });
  const server = vi.fn(() =>
    runServerJob("pdf-a-imagenes", [], { salida: "una_sola" }, "t", () => undefined, new AbortController().signal),
  );
  return { browser, server, done: runHybrid({ spec: HYBRID, inBrowser: true, online, browser, server }) };
}

describe("una híbrida que no cabe en el navegador", () => {
  it("si el navegador puede, no se sube nada", async () => {
    const { server, done } = run(null);
    expect(await done).toEqual({ where: "browser", result: "hecho en el navegador" });
    expect(server).not.toHaveBeenCalled();
    expect(created).toEqual([]);
  });

  it("«una sola imagen» de 80 MP se repite en el servidor y sale bien", async () => {
    const { browser, done } = run(new ClientToolError("LIMIT_EXCEEDED", "stack_pixels:80>50"));
    const outcome = await done;
    expect(browser).toHaveBeenCalledOnce();
    expect(outcome).toMatchObject({ where: "server", retried: true, result: { status: "succeeded" } });
    expect(created).toHaveLength(1);
    expect(created[0].url).toBe("http://api.test/v1/jobs");
    expect(created[0].body).toMatchObject({ tool: "pdf-a-imagenes", options: { salida: "una_sola" } });
  });

  it("sin memoria en el worker, también", async () => {
    const { done } = run(new ClientToolError("LIMIT_EXCEEDED", "browser_memory"));
    expect(await done).toMatchObject({ where: "server", retried: true });
  });

  it("los límites del plan los pone el servidor: su rechazo llega tal cual (con el pase como salida)", async () => {
    createReply = () => json({ error: { code: "LIMIT_EXCEEDED", message: "Supera las 100 páginas de tu plan." } }, 413);
    const { done } = run(new ClientToolError("LIMIT_EXCEEDED", "browser_memory"));
    const err = await done.catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toMatchObject({ code: "LIMIT_EXCEEDED", message: "Supera las 100 páginas de tu plan." });
  });

  it("si el servidor tampoco puede, la tarea termina con su error", async () => {
    readReply = () => json(job("failed", { code: "LIMIT_EXCEEDED", message: "Demasiado grande." }));
    const { done } = run(new ClientToolError("LIMIT_EXCEEDED", "stack_pixels:90>50"));
    expect(await done).toMatchObject({ where: "server", result: { status: "failed" } });
  });

  it("una imagen que el servidor tampoco abriría da el error del navegador, sin subirla", async () => {
    const { server, done } = run(new ClientToolError("LIMIT_EXCEEDED", "image_pixels:400>100"));
    await expect(done).rejects.toMatchObject({ code: "LIMIT_EXCEEDED", message: "image_pixels:400>100" });
    expect(server).not.toHaveBeenCalled();
    expect(created).toEqual([]);
  });

  it("sin conexión se queda el error del navegador (la página añade que con conexión se haría en el servidor)", async () => {
    const { server, done } = run(new ClientToolError("LIMIT_EXCEEDED", "browser_memory"), false);
    await expect(done).rejects.toMatchObject({ code: "LIMIT_EXCEEDED" });
    expect(server).not.toHaveBeenCalled();
  });

  it("cancelar en el navegador no la manda al servidor", async () => {
    const { server, done } = run(new ClientToolError("CANCELLED", ""));
    await expect(done).rejects.toMatchObject({ code: "CANCELLED" });
    expect(server).not.toHaveBeenCalled();
  });

  it("las que empiezan en el servidor no pasan por el navegador", async () => {
    const browser = vi.fn(async () => "no");
    const outcome = await runHybrid({
      spec: HYBRID,
      inBrowser: false,
      online: true,
      browser,
      server: async () => "servidor",
    });
    expect(outcome).toEqual({ where: "server", result: "servidor", retried: false });
    expect(browser).not.toHaveBeenCalled();
  });
});
