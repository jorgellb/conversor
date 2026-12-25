// Vigilancia de las tareas de servidor (D-287): un corte de red no es un fallo, y el permiso se renueva.
import { afterEach, beforeEach, expect, test, vi } from "vitest";

vi.mock("../src/lib/runtime", () => ({
  getConfig: async () => ({ apiUrl: "http://api.test", uploadUrl: "http://up.test" }),
}));
vi.mock("../src/lib/identity", () => ({ renewedToken: vi.fn(async (t: string) => t) }));

const { runServerJob } = await import("../src/lib/server-job");
const { renewedToken } = await import("../src/lib/identity");
const { ApiError } = await import("../src/lib/api-client");

const job = (status: string, outputs: unknown[] = []) => ({
  id: "j1",
  tool: "web-a-pdf",
  status,
  progress: 0,
  message: null,
  error: null,
  expires_at: null,
  inputs: [],
  outputs,
});
const OUT = [{ name: "a.pdf", size: 1, mime: "application/pdf", note: null, url: "x", url_expires_in: 1 }];
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const down = () => Promise.reject(new TypeError("Failed to fetch"));

type Reply = () => Promise<Response> | Response;
let creates: Reply[], reads: Reply[], events: Reply, calls: string[], tokens: string[];

beforeEach(() => {
  vi.useFakeTimers();
  vi.mocked(renewedToken).mockImplementation(async (t) => t);
  vi.stubGlobal("document", { documentElement: { lang: "es" } });
  vi.stubGlobal("window", {
    sessionStorage: { getItem: () => null, setItem: () => undefined, removeItem: () => undefined },
  });
  creates = [() => json(job("queued"), 201)];
  reads = [() => json(job("succeeded", OUT))];
  events = down;
  calls = [];
  tokens = [];
  vi.stubGlobal("fetch", (url: string, init: RequestInit = {}) => {
    const kind = url.endsWith("/events") ? "events" : (init.method ?? "GET");
    calls.push(kind);
    tokens.push((init.headers as Record<string, string>).Authorization);
    if (kind === "events") return Promise.resolve(events());
    const queue = kind === "POST" ? creates : reads;
    return Promise.resolve((queue.length > 1 ? queue.shift()! : queue[0])());
  });
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

async function run(ms: number, signal = new AbortController().signal) {
  const result = runServerJob("web-a-pdf", [], {}, "t", () => undefined, signal).then(
    (v) => ({ ok: v }),
    (e: unknown) => ({ error: e as InstanceType<typeof ApiError> }),
  );
  await vi.advanceTimersByTimeAsync(ms);
  return result;
}

test("la red se corta mientras se espera y vuelve: la tarea termina bien", async () => {
  reads = [down, down, () => json({}, 503), () => json(job("running")), () => json(job("succeeded", OUT))];
  expect(await run(60_000)).toMatchObject({ ok: { status: "succeeded" } });
});

test("si la red no vuelve en cinco minutos, lo dice", async () => {
  reads = [down];
  expect(await run(400_000)).toMatchObject({ error: { code: "NETWORK" } });
});

test("un error de verdad no se repite", async () => {
  reads = [() => json({ error: { code: "NOT_FOUND", message: "" } }, 404)];
  expect(await run(10_000)).toMatchObject({ error: { code: "NOT_FOUND" } });
  expect(calls.filter((c) => c === "GET")).toHaveLength(1);
});

test("se corta al crear la tarea: se repite; «cola llena», no", async () => {
  creates = [down, () => json(job("queued"), 201)];
  expect(await run(30_000)).toMatchObject({ ok: { status: "succeeded" } });
  expect(calls.filter((c) => c === "POST")).toHaveLength(2);
  calls = [];
  creates = [() => json({ error: { code: "QUEUE_FULL", message: "" } }, 503)];
  expect(await run(30_000)).toMatchObject({ error: { code: "QUEUE_FULL" } });
  expect(calls.filter((c) => c === "POST")).toHaveLength(1);
});

test("una conexión muda no deja esperando para siempre", async () => {
  events = () =>
    new Response(
      new ReadableStream({
        start() {
          /* nunca manda nada ni se cierra */
        },
      }),
      { status: 200 },
    );
  expect(await run(60_000)).toMatchObject({ ok: { status: "succeeded" } });
});

test("cada consulta lleva el permiso renovado", async () => {
  let n = 0;
  vi.mocked(renewedToken).mockImplementation(async () => `t${++n}`);
  reads = [() => json(job("running")), () => json(job("succeeded", OUT))];
  await run(30_000);
  expect(new Set(tokens.filter((t) => t !== "Bearer t")).size).toBeGreaterThanOrEqual(3);
});

test("cancelar durante un corte termina enseguida y para la tarea en el servidor", async () => {
  reads = [down];
  const controller = new AbortController();
  const pending = run(0, controller.signal);
  await vi.advanceTimersByTimeAsync(20_000);
  controller.abort();
  await vi.advanceTimersByTimeAsync(100);
  expect(await pending).toMatchObject({ error: { code: "CANCELLED" } });
  expect(calls).toContain("DELETE");
});

test("mientras se procesa, dice los minutos que faltan cuando ya se puede saber (D-427)", async () => {
  const at = (progress: number) => () => json({ ...job("running"), progress });
  reads = [
    at(0.1),
    ...Array.from({ length: 15 }, (_, i) => at(0.1 + (i + 1) / 100)),
    () => json(job("succeeded", OUT)),
  ];
  const minutes: (number | undefined)[] = [];
  const done = runServerJob(
    "web-a-pdf",
    [],
    {},
    "t",
    (p) => p.kind === "running" && minutes.push(p.minutes),
    new AbortController().signal,
  );
  await vi.advanceTimersByTimeAsync(60_000);
  await done;
  // Un 1 % cada dos segundos: a los veinte segundos, con un 20 % hecho, faltan casi tres minutos.
  expect(minutes.slice(0, 10)).toEqual(Array(10).fill(undefined));
  expect(minutes[10]).toBe(3);
});
