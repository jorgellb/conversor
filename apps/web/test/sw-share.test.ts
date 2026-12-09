// «Compartir» con la app instalada (D-310): el service worker guarda los archivos y convertir-archivo los recoge.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import vm from "node:vm";
import { afterEach, describe, expect, it } from "vitest";

import { takeShared } from "../src/lib/shared-files";
import { pagePath } from "../src/lib/site";

const SOURCE = readFileSync(join(__dirname, "../public/sw.js"), "utf8");
const ORIGIN = "https://web.test";

/** Caché falsa con varias cachés por nombre, como `caches`. */
function fakeCaches() {
  const stores = new Map<string, Map<string, Response>>();
  const open = async (name: string) => {
    if (!stores.has(name)) stores.set(name, new Map());
    const store = stores.get(name)!;
    const url = (key: string | Request | { url: string }) =>
      new URL(typeof key === "string" ? key : key.url, ORIGIN).href;
    return {
      keys: async () => [...store.keys()].map((u) => new Request(u)),
      put: async (key: string, res: Response) => void store.set(url(key), res),
      match: async (key: Request) => store.get(url(key))?.clone(),
      delete: async (key: Request) => store.delete(url(key)),
    };
  };
  return { open, stores };
}

/** Carga sw.js y devuelve qué responde a una petición (o null si no la atiende). */
function load(caches: ReturnType<typeof fakeCaches>) {
  let onFetch: (event: unknown) => void = () => undefined;
  const context = vm.createContext({
    self: {
      addEventListener: (type: string, fn: (event: unknown) => void) => {
        if (type === "fetch") onFetch = fn;
      },
      navigator: { language: "es-ES" },
      location: { origin: ORIGIN },
    },
    caches,
    URL,
    Response,
    Request,
  });
  vm.runInContext(SOURCE, context);
  return async (request: Request): Promise<Response | null> => {
    let answer: Promise<Response> | null = null;
    onFetch({
      request,
      respondWith: (p: Promise<Response>) => {
        answer = p;
      },
      waitUntil: () => undefined,
    });
    return answer;
  };
}

function share(path: string, files: File[]): Request {
  const form = new FormData();
  for (const f of files) form.append("files", f);
  return new Request(`${ORIGIN}${path}`, { method: "POST", body: form });
}

afterEach(() => {
  delete (globalThis as { window?: unknown }).window;
  delete (globalThis as { caches?: unknown }).caches;
});

describe("compartir con la app", () => {
  it("guarda los archivos y abre convertir-archivo en su idioma, que los recoge en orden y una sola vez", async () => {
    const caches = fakeCaches();
    const fetch = load(caches);
    const res = (await fetch(
      share("/en/compartir", [
        new File(["%PDF-1.7"], "informe ñ.pdf", { type: "application/pdf" }),
        new File(["dos"], "b.png", { type: "image/png" }),
      ]),
    ))!;
    expect(res.status).toBe(303);
    const target = new URL(res.headers.get("location")!);
    expect(target.pathname).toBe(pagePath("en", "convertirArchivo"));
    const id = target.searchParams.get("compartido")!;
    expect(id).toMatch(/^[a-z0-9]+$/);

    Object.assign(globalThis, { caches, window: { caches } });
    const files = await takeShared(id);
    expect(files.map((f) => [f.name, f.type, f.size])).toEqual([
      ["informe ñ.pdf", "application/pdf", 8],
      ["b.png", "image/png", 3],
    ]);
    expect(await files[0].text()).toBe("%PDF-1.7");
    expect(await takeShared(id)).toEqual([]);
  });

  it("un envío nuevo quita el que nadie recogió, y sin archivos lo dice", async () => {
    const caches = fakeCaches();
    const fetch = load(caches);
    const first = new URL((await fetch(share("/es/compartir", [new File(["a"], "a.txt")])))!.headers.get("location")!);
    const second = new URL((await fetch(share("/es/compartir", [new File(["b"], "b.txt")])))!.headers.get("location")!);
    expect(second.pathname).toBe(pagePath("es", "convertirArchivo"));
    expect(caches.stores.get("conversor-compartido")!.size).toBe(1);
    Object.assign(globalThis, { caches, window: { caches } });
    expect(await takeShared(first.searchParams.get("compartido")!)).toEqual([]);
    expect((await takeShared(second.searchParams.get("compartido")!)).map((f) => f.name)).toEqual(["b.txt"]);

    const empty = (await fetch(share("/es/compartir", [])))!;
    expect(new URL(empty.headers.get("location")!).searchParams.get("compartido")).toBe("0");
  });

  it("solo atiende el envío a /es/compartir o /en/compartir, y no borra sus archivos al cambiar de versión", async () => {
    const fetch = load(fakeCaches());
    expect(await fetch(new Request(`${ORIGIN}/fr/compartir`, { method: "POST", body: new FormData() }))).toBeNull();
    expect(
      await fetch(new Request(`https://otra.test/es/compartir`, { method: "POST", body: new FormData() })),
    ).toBeNull();
    expect(SOURCE).toMatch(/k !== CACHE && k !== SHARED/);
  });

  it("un número que no es de un envío no se busca", async () => {
    let opened = false;
    Object.assign(globalThis, {
      window: { caches: {} },
      caches: {
        open: async () => {
          opened = true;
        },
      },
    });
    expect(await takeShared("../x")).toEqual([]);
    expect(await takeShared("0")).toEqual([]);
    expect(opened).toBe(false);
  });
});
