// crear-zip (D-470): escribe un ZIP con archivos de cualquier tipo y tamaño sin tenerlos enteros en memoria. Cada archivo se
// lee a trozos y lo que sale va a un Blob, que el navegador guarda donde le conviene. Con contraseña, cifrado AES-256 como el
// de WinZip y 7-Zip (AE-2); los nombres se quedan a la vista, porque el formato no los cifra.
import { ecb } from "@noble/ciphers/aes.js";
import { hmac } from "@noble/hashes/hmac.js";
import { sha1 } from "@noble/hashes/legacy.js";
import { pbkdf2 } from "@noble/hashes/pbkdf2.js";
import { Deflate, deflateSync } from "fflate";

export interface ZipSource {
  /** Con sus carpetas, separadas por «/». */
  path: string;
  file: Blob & { lastModified?: number };
}
export interface ZipOptions {
  password?: string;
  onProgress?: (done: number, total: number) => void;
}

/** Un archivo de la lista que el sistema ya no deja leer: se ha movido, borrado o cambiado. */
export class UnreadableFile extends Error {}

/** Rutas sin barras de más ni saltos a otra carpeta, y con un número en las que se repiten. */
export function zipPaths(paths: string[]): string[] {
  const used = new Set<string>();
  return paths.map((path) => {
    const clean =
      path
        .replaceAll("\\", "/")
        .split("/")
        .filter((p) => p && p !== "." && p !== "..")
        .join("/") || "_";
    const slash = clean.lastIndexOf("/") + 1;
    const dot = clean.lastIndexOf(".");
    const cut = dot > slash ? dot : clean.length;
    let name = clean;
    // Windows y macOS no distinguen mayúsculas: «Foto.jpg» y «foto.jpg» se pisarían al sacarlos.
    for (let n = 2; used.has(name.toLowerCase()); n += 1) name = `${clean.slice(0, cut)} (${n})${clean.slice(cut)}`;
    used.add(name.toLowerCase());
    return name;
  });
}

const CRC = new Uint32Array(256).map((_, n) => {
  let c = n;
  for (let k = 0; k < 8; k += 1) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
  return c;
});
function crc32(crc: number, data: Uint8Array): number {
  let c = ~crc;
  for (let i = 0; i < data.length; i += 1) c = CRC[(c ^ data[i]) & 0xff] ^ (c >>> 8);
  return ~c >>> 0;
}

/** Trozos que se van juntando en Blobs: la memoria no crece con el archivo. */
class Pieces {
  size = 0;
  private done: Blob[] = [];
  private open: Uint8Array<ArrayBuffer>[] = [];
  private waiting = 0;
  add(data: Uint8Array): void {
    if (!data.length) return;
    this.open.push(data as Uint8Array<ArrayBuffer>);
    this.size += data.length;
    this.waiting += data.length;
    if (this.waiting > 16 * 2 ** 20) this.flush();
  }
  flush(): Blob[] {
    if (this.waiting) this.done.push(new Blob(this.open));
    this.open = [];
    this.waiting = 0;
    return this.done;
  }
}

/** AES-256 de WinZip: contador en little-endian desde 1, clave distinta en cada archivo y diez bytes que delatan un cambio. */
class Locker {
  private counter = 0;
  private stream: Uint8Array = new Uint8Array();
  private at = 0;
  private readonly mac;
  private constructor(
    private readonly key: Uint8Array,
    macKey: Uint8Array,
    readonly head: Uint8Array,
  ) {
    this.mac = hmac.create(sha1, macKey);
  }
  static async open(password: Uint8Array<ArrayBuffer>): Promise<Locker> {
    const salt = crypto.getRandomValues(new Uint8Array(16));
    // Con miles de archivos, el del navegador es mucho más rápido; fuera de HTTPS no lo hay.
    const keys = globalThis.crypto.subtle
      ? new Uint8Array(
          await crypto.subtle.deriveBits(
            { name: "PBKDF2", hash: "SHA-1", salt, iterations: 1000 },
            await crypto.subtle.importKey("raw", password, "PBKDF2", false, ["deriveBits"]),
            66 * 8,
          ),
        )
      : pbkdf2(sha1, password, salt, { c: 1000, dkLen: 66 });
    const head = new Uint8Array(18);
    head.set(salt);
    head.set(keys.subarray(64), 16);
    return new Locker(keys.slice(0, 32), keys.slice(32, 64), head);
  }
  lock(data: Uint8Array): Uint8Array {
    const out = new Uint8Array(data.length);
    for (let i = 0; i < data.length;) {
      if (this.at === this.stream.length) this.refill(data.length - i);
      const n = Math.min(data.length - i, this.stream.length - this.at);
      for (let j = 0; j < n; j += 1) out[i + j] = data[i + j] ^ this.stream[this.at + j];
      this.at += n;
      i += n;
    }
    this.mac.update(out);
    return out;
  }
  private refill(wanted: number): void {
    const blocks = Math.min(4096, Math.ceil(wanted / 16));
    const plain = new DataView(new ArrayBuffer(blocks * 16));
    for (let i = 0; i < blocks; i += 1) {
      this.counter += 1;
      plain.setUint32(i * 16, this.counter >>> 0, true);
      plain.setUint32(i * 16 + 4, Math.floor(this.counter / 2 ** 32), true);
    }
    this.stream = ecb(this.key, { disablePadding: true }).encrypt(new Uint8Array(plain.buffer));
    this.at = 0;
  }
  tail(): Uint8Array {
    return this.mac.digest().slice(0, 10);
  }
}

const SAMPLE = 128 * 1024;
/** Fotos, vídeos, PDF y otros ZIP ya van comprimidos: se mira en dos trozos y se guardan tal cual, que es mucho más rápido. */
async function worthDeflating(file: Blob): Promise<boolean> {
  if (file.size < 4 * SAMPLE) return true;
  for (const at of [0, Math.floor(file.size / 2)]) {
    const part = new Uint8Array(await file.slice(at, at + SAMPLE).arrayBuffer());
    if (deflateSync(part, { level: 1 }).length < part.length * 0.97) return true;
  }
  return false;
}

async function* chunksOf(stream: ReadableStream<Uint8Array>): AsyncGenerator<Uint8Array> {
  const reader = stream.getReader();
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return;
    yield value;
  }
}

/** Lo mismo comprimido: con el compresor del navegador, unas diez veces más rápido, o con el nuestro. */
async function deflate(data: AsyncIterable<Uint8Array>, out: (chunk: Uint8Array) => void): Promise<void> {
  let native: CompressionStream | null = null;
  try {
    native = new CompressionStream("deflate-raw");
  } catch {
    // Safari anterior al 16.4.
  }
  if (!native) {
    const own = new Deflate({ level: 6 }, (chunk) => out(chunk));
    for await (const chunk of data) own.push(chunk.slice());
    own.push(new Uint8Array(), true);
    return;
  }
  const writer = native.writable.getWriter();
  const writing = (async () => {
    try {
      for await (const chunk of data) await writer.write(chunk as Uint8Array<ArrayBuffer>);
      await writer.close();
    } catch (err) {
      await writer.abort(err).catch(() => undefined);
      throw err;
    }
  })();
  const reading = (async () => {
    for await (const chunk of chunksOf(native.readable)) out(chunk);
  })();
  const [wrote, read] = await Promise.allSettled([writing, reading]);
  if (wrote.status === "rejected") throw wrote.reason;
  if (read.status === "rejected") throw read.reason;
}

const LIMIT = 0xffffffff;
/** Por encima, el ZIP se queda con el archivo del disco en lugar de copiarlo. */
const KEEP_COPY = 64 * 2 ** 20;

function fields(...parts: [size: 2 | 4 | 8, value: number][]): Uint8Array<ArrayBuffer> {
  const view = new DataView(new ArrayBuffer(parts.reduce((n, [size]) => n + size, 0)));
  let at = 0;
  for (const [size, value] of parts) {
    if (size === 2) view.setUint16(at, value, true);
    else {
      view.setUint32(at, value % 2 ** 32, true);
      if (size === 8) view.setUint32(at + 4, Math.floor(value / 2 ** 32), true);
    }
    at += size;
  }
  return new Uint8Array(view.buffer);
}

/** Fecha y hora locales, como las guarda el formato: de dos en dos segundos y desde 1980. */
function dosTime(ms: number): [time: number, date: number] {
  const d = new Date(ms);
  const year = Math.min(2107, Math.max(1980, d.getFullYear()));
  if (year !== d.getFullYear()) return [0, ((year - 1980) << 9) | (1 << 5) | 1];
  return [
    (d.getHours() << 11) | (d.getMinutes() << 5) | (d.getSeconds() >> 1),
    ((year - 1980) << 9) | ((d.getMonth() + 1) << 5) | d.getDate(),
  ];
}

export async function makeZip(sources: ZipSource[], options: ZipOptions = {}): Promise<Blob> {
  const password = options.password ? new TextEncoder().encode(options.password) : null;
  const paths = zipPaths(sources.map((s) => s.path));
  const total = sources.reduce((n, s) => n + s.file.size, 0);
  const body: BlobPart[] = [];
  const index: Uint8Array<ArrayBuffer>[] = [];
  let offset = 0;
  let done = 0;

  for (const [i, { file }] of sources.entries()) {
    const start = done;
    let crc = 0;
    let size = 0;
    const read = async function* () {
      crc = size = 0;
      try {
        for await (const chunk of chunksOf(file.stream())) {
          crc = crc32(crc, chunk);
          size += chunk.length;
          options.onProgress?.(start + size, total);
          yield chunk;
        }
      } catch {
        throw new UnreadableFile(paths[i]);
      }
    };
    const pack = async (squeeze: boolean) => {
      const out = new Pieces();
      const locker = password && (await Locker.open(password));
      const put = (chunk: Uint8Array) => out.add(locker ? locker.lock(chunk) : chunk);
      if (locker) out.add(locker.head);
      let whole: Blob | null = null;
      if (squeeze) await deflate(read(), put);
      else if (!locker && file.size > KEEP_COPY) {
        for await (const _ of read());
        whole = file;
      } else for await (const chunk of read()) put(chunk);
      if (locker) out.add(locker.tail());
      return { squeeze, blobs: whole ? [whole] : out.flush(), bytes: whole ? size : out.size };
    };
    let packed;
    try {
      packed = await pack(file.size > 0 && (await worthDeflating(file)));
    } catch (err) {
      if (err instanceof UnreadableFile || !(err instanceof DOMException)) throw err;
      throw new UnreadableFile(paths[i]);
    }
    if (packed.squeeze && packed.bytes >= size + (password ? 28 : 0)) packed = await pack(false);
    done = start + size;

    const name = new TextEncoder().encode(paths[i]);
    const modified = file.lastModified ?? Date.now();
    const [time, date] = dosTime(modified);
    const method = packed.squeeze ? 8 : 0;
    const seconds = Math.floor(modified / 1000);
    const extras = [
      ...(Math.abs(seconds) < 2 ** 31
        ? [fields([2, 0x5455], [2, 5]), new Uint8Array([1]), fields([4, seconds >>> 0])]
        : []),
      // AE-2: el CRC no se guarda, que daría pistas de lo que hay dentro; lo sustituyen los diez bytes del final.
      ...(password ? [fields([2, 0x9901], [2, 7], [2, 2], [2, 0x4541]), new Uint8Array([3]), fields([2, method])] : []),
    ];
    const big = size >= LIMIT || packed.bytes >= LIMIT;
    const far = offset >= LIMIT;
    const local = [...(big ? [fields([2, 1], [2, 16], [8, size], [8, packed.bytes])] : []), ...extras];
    const central = [
      ...(big || far
        ? [
            fields(
              [2, 1],
              [2, (big ? 16 : 0) + (far ? 8 : 0)],
              ...(big
                ? ([
                    [8, size],
                    [8, packed.bytes],
                  ] as [8, number][])
                : []),
              ...(far ? ([[8, offset]] as [8, number][]) : []),
            ),
          ]
        : []),
      ...extras,
    ];
    const lengthOf = (list: Uint8Array[]) => list.reduce((n, x) => n + x.length, 0);
    const needs = password ? 51 : big || far ? 45 : 20;
    const common = (extra: number): [2 | 4 | 8, number][] => [
      [2, needs],
      [2, 0x800 | (password ? 1 : 0)], // nombres en UTF-8
      [2, password ? 99 : method],
      [2, time],
      [2, date],
      [4, password ? 0 : crc],
      [4, big ? LIMIT : packed.bytes],
      [4, big ? LIMIT : size],
      [2, name.length],
      [2, extra],
    ];
    const header = [fields([4, 0x04034b50], ...common(lengthOf(local))), name, ...local];
    body.push(...header, ...packed.blobs);
    index.push(
      // Hecho en Unix, para que lleve los permisos de siempre (rw-r--r--) y no salga como ejecutable o sin permisos.
      fields(
        [4, 0x02014b50],
        [2, (3 << 8) | 63],
        ...common(lengthOf(central)),
        [2, 0],
        [2, 0],
        [2, 0],
        [4, 0o100644 * 2 ** 16],
        [4, far ? LIMIT : offset],
      ),
      name,
      ...central,
    );
    offset += lengthOf(header) + packed.bytes;
  }

  const size = index.reduce((n, x) => n + x.length, 0);
  const count = sources.length;
  const huge = offset >= LIMIT || size >= LIMIT || count >= 0xffff;
  if (huge)
    index.push(
      fields(
        [4, 0x06064b50],
        [8, 44],
        [2, (3 << 8) | 63],
        [2, 45],
        [4, 0],
        [4, 0],
        [8, count],
        [8, count],
        [8, size],
        [8, offset],
      ),
      fields([4, 0x07064b50], [4, 0], [8, offset + size], [4, 1]),
    );
  const few = Math.min(count, 0xffff);
  const [end, from] = [Math.min(size, LIMIT), Math.min(offset, LIMIT)];
  index.push(fields([4, 0x06054b50], [2, 0], [2, 0], [2, few], [2, few], [4, end], [4, from], [2, 0]));
  return new Blob([...body, ...index], { type: "application/zip" });
}
