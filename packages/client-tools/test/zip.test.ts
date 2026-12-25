// crear-zip (D-470): lo que se escribe lo leen fflate, `unzip` y Python si están; el cifrado se deshace aquí con node:crypto.
import { spawnSync } from "node:child_process";
import { createDecipheriv, createHmac, pbkdf2Sync, randomBytes } from "node:crypto";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { inflateSync, strToU8, unzipSync } from "fflate";
import { afterEach, describe, expect, it, vi } from "vitest";

import { makeZip, UnreadableFile, zipPaths, type ZipSource } from "../src/zip";

const WHEN = new Date(2026, 4, 17, 21, 43, 58).getTime();
const source = (path: string, bytes: Uint8Array | string, lastModified = WHEN): ZipSource => ({
  path,
  file: Object.assign(new Blob([typeof bytes === "string" ? strToU8(bytes) : new Uint8Array(bytes)]), { lastModified }),
});
const bytesOf = async (blob: Blob) => new Uint8Array(await blob.arrayBuffer());
const text = "nombre;importe\n".repeat(5000);
const noise = new Uint8Array(randomBytes(700_000));

const python = (zip: Uint8Array, code: string) => {
  const dir = mkdtempSync(join(tmpdir(), "zip-"));
  try {
    writeFileSync(join(dir, "a.zip"), zip);
    const run = spawnSync(
      "python3",
      ["-I", "-c", `import zipfile,sys\nz=zipfile.ZipFile(sys.argv[1])\n${code}`, join(dir, "a.zip")],
      {
        encoding: "utf8",
      },
    );
    if (run.error) return null;
    expect(run.stderr).toBe("");
    return run.stdout.trim();
  } finally {
    rmSync(dir, { recursive: true });
  }
};

/** Una entrada cifrada, leída a mano según la norma de WinZip. */
function opened(zip: Uint8Array, at: number, password: string) {
  const view = new DataView(zip.buffer, zip.byteOffset);
  const [packed, size, name, extra] = [
    view.getUint32(at + 18, true),
    view.getUint32(at + 22, true),
    view.getUint16(at + 26, true),
    view.getUint16(at + 28, true),
  ];
  const extras = Buffer.from(zip.subarray(at + 30 + name, at + 30 + name + extra));
  const aes = extras.subarray(extras.indexOf(Buffer.from([0x01, 0x99, 0x07, 0x00])) + 4);
  const body = Buffer.from(zip.subarray(at + 30 + name + extra, at + 30 + name + extra + packed));
  const keys = pbkdf2Sync(password, body.subarray(0, 16), 1000, 66, "sha1");
  const data = body.subarray(18, -10);
  const mac = createHmac("sha1", keys.subarray(32, 64)).update(data).digest().subarray(0, 10);
  const plain = Buffer.alloc(data.length);
  // El contador va en little-endian, así que se cifra bloque a bloque.
  for (let i = 0; i < data.length; i += 16) {
    const block = Buffer.alloc(16);
    block.writeUInt32LE(i / 16 + 1);
    const c = createDecipheriv("aes-256-ctr", keys.subarray(0, 32), block);
    c.update(data.subarray(i, i + 16)).copy(plain, i);
  }
  const method = aes.readUInt16LE(5);
  return {
    good: body.subarray(16, 18).equals(keys.subarray(64)) && mac.equals(body.subarray(-10)),
    header: {
      flags: view.getUint16(at + 6, true),
      method: view.getUint16(at + 8, true),
      crc: view.getUint32(at + 14, true),
      size,
    },
    vendor: [aes.readUInt16LE(0), aes.toString("latin1", 2, 4), aes[4]],
    data: () => new Uint8Array(method === 8 ? inflateSync(new Uint8Array(plain)) : plain),
    salt: body.toString("hex", 0, 16),
    next: at + 30 + name + extra + packed,
  };
}

afterEach(() => vi.unstubAllGlobals());

describe("makeZip", () => {
  it("guarda carpetas, tildes, archivos vacíos y fechas, y cada cual como menos ocupa", async () => {
    const steps: number[] = [];
    const zip = await bytesOf(
      await makeZip([source("Año/cuentas ñ.csv", text), source("Año/foto.jpg", noise), source("vacío.txt", "")], {
        onProgress: (n, all) => steps.push(n / all),
      }),
    );
    const files = unzipSync(zip);
    expect(Object.keys(files)).toEqual(["Año/cuentas ñ.csv", "Año/foto.jpg", "vacío.txt"]);
    expect(files["Año/cuentas ñ.csv"]).toEqual(strToU8(text));
    expect(files["Año/foto.jpg"]).toEqual(noise);
    expect(files["vacío.txt"]).toHaveLength(0);
    expect(zip.length).toBeLessThan(noise.length + 2000);
    expect(steps.at(-1)).toBe(1);
    expect(steps).toEqual(steps.toSorted((a, b) => a - b));
    const seen = python(
      zip,
      "print(z.testzip(), [(i.filename, i.compress_type, i.date_time, oct(i.external_attr >> 16)) for i in z.infolist()])",
    );
    if (seen !== null)
      expect(seen).toBe(
        "None [('Año/cuentas ñ.csv', 8, (2026, 5, 17, 21, 43, 58), '0o100644'), " +
          "('Año/foto.jpg', 0, (2026, 5, 17, 21, 43, 58), '0o100644'), ('vacío.txt', 0, (2026, 5, 17, 21, 43, 58), '0o100644')]",
      );
  });

  it("lo que comprimido ocuparía más se guarda tal cual, aunque sea pequeño", async () => {
    const small = new Uint8Array(randomBytes(3000));
    const zip = await bytesOf(await makeZip([source("a.bin", small)]));
    expect(new DataView(zip.buffer).getUint16(8, true)).toBe(0);
    expect(unzipSync(zip)["a.bin"]).toEqual(small);
  });

  it("sin el compresor del navegador ni su PBKDF2, el resultado se abre igual", async () => {
    vi.stubGlobal("CompressionStream", undefined);
    vi.stubGlobal("crypto", { getRandomValues: crypto.getRandomValues.bind(crypto) });
    expect(unzipSync(await bytesOf(await makeZip([source("a.csv", text)])))["a.csv"]).toEqual(strToU8(text));
    const locked = opened(await bytesOf(await makeZip([source("a.csv", text)], { password: "ñ" })), 0, "ñ");
    expect([locked.good, locked.data()]).toEqual([true, strToU8(text)]);
  });

  it("con contraseña, AES-256 de WinZip (AE-2), con una sal distinta por archivo y sin el CRC a la vista", async () => {
    const zip = await bytesOf(
      await makeZip([source("a.csv", text), source("b.bin", noise), source("c.txt", "")], { password: "Clave ñ €1" }),
    );
    let at = 0;
    const salts = new Set<string>();
    for (const data of [strToU8(text), noise, new Uint8Array()]) {
      const entry = opened(zip, at, "Clave ñ €1");
      expect(entry.good).toBe(true);
      expect(entry.data()).toEqual(data);
      expect(entry.header).toEqual({ flags: 0x801, method: 99, crc: 0, size: data.length });
      expect(entry.vendor).toEqual([2, "AE", 3]);
      expect(opened(zip, at, "clave ñ €1").good).toBe(false);
      salts.add(entry.salt);
      at = entry.next;
    }
    expect(salts.size).toBe(3);
  });

  it("más de 65 535 archivos: índice ZIP64", async () => {
    const one = source("x", "");
    const zip = await bytesOf(await makeZip(Array.from({ length: 65_600 }, (_, i) => ({ ...one, path: `n/${i}` }))));
    // El final de siempre dice «no cabe», y delante va el de 64 bits con la cuenta de verdad.
    const view = new DataView(zip.buffer);
    expect(view.getUint16(zip.length - 22 + 10, true)).toBe(0xffff);
    expect(view.getUint32(zip.length - 22 - 20 - 56 + 32, true)).toBe(65_600);
    const seen = python(zip, "print(len(z.namelist()), z.namelist()[-1])");
    if (seen !== null) expect(seen).toBe("65600 n/65599");
  }, 60_000);

  it("un archivo que ya no se puede leer: dice cuál", async () => {
    const gone = Object.assign(new Blob(["x"]), {
      stream: () =>
        new ReadableStream<Uint8Array<ArrayBuffer>>({
          start: (c) => c.error(new DOMException("se ha movido", "NotReadableError")),
        }),
    });
    for (const password of [undefined, "x"])
      await expect(makeZip([source("a.txt", "a"), { path: "fotos/b.jpg", file: gone }], { password })).rejects.toEqual(
        new UnreadableFile("fotos/b.jpg"),
      );
  });

  it("las fechas que el formato no admite no lo rompen", async () => {
    const zip = await bytesOf(await makeZip([source("a", "1", 0), source("b", "2", Date.UTC(2200, 1, 1))]));
    expect(Object.keys(unzipSync(zip))).toEqual(["a", "b"]);
    const seen = python(zip, "print([i.date_time[0] for i in z.infolist()])");
    if (seen !== null) expect(seen).toBe("[1980, 2107]");
  });
});

describe("rutas", () => {
  it("las repetidas llevan número, sin distinguir mayúsculas, y ninguna sale de su carpeta", () => {
    expect(
      zipPaths(["a/foto.JPG", "a/Foto.jpg", "a/foto (2).jpg", "b/foto.jpg", "LEEME", "leeme", ".env", ".env"]),
    ).toEqual([
      "a/foto.JPG",
      "a/Foto (2).jpg",
      "a/foto (2) (2).jpg",
      "b/foto.jpg",
      "LEEME",
      "leeme (2)",
      ".env",
      ".env (2)",
    ]);
    expect(zipPaths(["/etc/x", "../../y", "a\\b.txt", "./c//d", ".."])).toEqual(["etc/x", "y", "a/b.txt", "c/d", "_"]);
  });
});
