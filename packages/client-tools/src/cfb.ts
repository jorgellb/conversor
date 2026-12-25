// Contenedor OLE2 (MS-CFB), el de los Office antiguos y el de los documentos con contraseña: se lee entero y se escribe la
// versión 3, la de sectores de 512 bytes, que es la que guarda Office.
import { ToolError } from "./tool-error";

const MAGIC = [0xd0, 0xcf, 0x11, 0xe0, 0xa1, 0xb1, 0x1a, 0xe1];
const FREE = 0xffffffff;
const END = 0xfffffffe;
const FAT = 0xfffffffd;
const DIFAT = 0xfffffffc;
const NONE = 0xffffffff;
const SECTOR = 512;
const MINI = 64;
const CUTOFF = 4096;

export const isCfb = (bytes: Uint8Array): boolean => MAGIC.every((b, i) => bytes[i] === b);

const damaged = () => new ToolError("CORRUPT_FILE", "file_damaged");

/** Cada secuencia de bytes del contenedor por su ruta: «EncryptionInfo», «\u0006DataSpaces/Version». */
export function readCfb(bytes: Uint8Array): Map<string, Uint8Array> {
  if (!isCfb(bytes) || bytes.length < SECTOR) throw damaged();
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const u32 = (at: number) => {
    if (at + 4 > bytes.length) throw damaged();
    return view.getUint32(at, true);
  };
  const size = 1 << view.getUint16(30, true);
  const mini = 1 << view.getUint16(32, true);
  if ((size !== 512 && size !== 4096) || mini !== MINI) throw damaged();
  const sectors = Math.ceil(bytes.length / size);
  const offset = (sector: number) => (sector + 1) * size;

  // La lista de sectores de la tabla: 109 en la cabecera y el resto encadenado.
  const fatSectors: number[] = [];
  for (let i = 0; i < 109; i += 1) fatSectors.push(u32(76 + i * 4));
  for (let next = u32(68), n = 0; next < DIFAT; n += 1) {
    if (n > sectors) throw damaged();
    for (let i = 0; i < size / 4 - 1; i += 1) fatSectors.push(u32(offset(next) + i * 4));
    next = u32(offset(next) + size - 4);
  }
  const tables = fatSectors.filter((s) => s < DIFAT);
  const nextOf = (sector: number) => {
    const table = tables[Math.floor(sector / (size / 4))];
    if (table === undefined) throw damaged();
    return u32(offset(table) + (sector % (size / 4)) * 4);
  };
  const chain = (start: number, length?: number): Uint8Array => {
    const list: number[] = [];
    for (let s = start; s < DIFAT; s = nextOf(s)) {
      list.push(s);
      if (list.length > sectors || offset(s) >= bytes.length) throw damaged();
    }
    const out = new Uint8Array(Math.min(length ?? list.length * size, list.length * size));
    if (length !== undefined && out.length < length) throw damaged();
    list.forEach((s, i) => {
      const room = out.length - i * size;
      if (room > 0) out.set(bytes.subarray(offset(s), offset(s) + Math.min(size, room)), i * size);
    });
    return out;
  };

  const directory = chain(u32(48));
  const dir = new DataView(directory.buffer);
  const entry = (id: number) => {
    const at = id * 128;
    if (at + 128 > directory.length) throw damaged();
    const chars = Math.max(0, Math.min(32, dir.getUint16(at + 64, true) / 2) - 1);
    let name = "";
    for (let i = 0; i < chars; i += 1) name += String.fromCharCode(dir.getUint16(at + i * 2, true));
    return {
      name,
      type: directory[at + 66],
      left: dir.getUint32(at + 68, true),
      right: dir.getUint32(at + 72, true),
      child: dir.getUint32(at + 76, true),
      start: dir.getUint32(at + 116, true),
      size: dir.getUint32(at + 120, true),
    };
  };
  const root = entry(0);
  const miniStream = root.start < DIFAT ? chain(root.start) : new Uint8Array();
  const miniFat = u32(60) < DIFAT ? chain(u32(60)) : new Uint8Array();
  const miniView = new DataView(miniFat.buffer);
  const small = (start: number, length: number): Uint8Array => {
    const out = new Uint8Array(length);
    let at = 0;
    for (let s = start; s < DIFAT && at < length; at += MINI) {
      if ((s + 1) * 4 > miniFat.length) throw damaged();
      out.set(miniStream.subarray(s * MINI, s * MINI + Math.min(MINI, length - at)), at);
      s = miniView.getUint32(s * 4, true);
    }
    if (at < length) throw damaged();
    return out;
  };

  const streams = new Map<string, Uint8Array>();
  const seen = new Set<number>();
  const pending: [id: number, path: string][] = [[root.child, ""]];
  while (pending.length) {
    const [id, path] = pending.pop()!;
    if (id === NONE || seen.has(id)) continue;
    seen.add(id);
    const e = entry(id);
    pending.push([e.left, path], [e.right, path]);
    if (e.type === 1) pending.push([e.child, `${path}${e.name}/`]);
    else if (e.type === 2) {
      if (e.size > bytes.length) throw damaged();
      streams.set(path + e.name, e.size < CUTOFF ? small(e.start, e.size) : chain(e.start, e.size));
    }
  }
  return streams;
}

interface Node {
  name: string;
  data?: Uint8Array;
  children: Node[];
  id: number;
  left: number;
  right: number;
  child: number;
  red: boolean;
  start: number;
}

/** El orden de los nombres en el directorio: primero los cortos y, a igual largo, en mayúsculas. */
const byName = (a: Node, b: Node) => {
  const [x, y] = [a.name.toUpperCase(), b.name.toUpperCase()];
  return a.name.length - b.name.length || (x < y ? -1 : x > y ? 1 : 0);
};

export function writeCfb(streams: [path: string, data: Uint8Array][]): Uint8Array {
  const node = (name: string, data?: Uint8Array): Node => ({
    name,
    data,
    children: [],
    id: 0,
    left: NONE,
    right: NONE,
    child: NONE,
    red: false,
    start: END,
  });
  const root = node("Root Entry");
  for (const [path, data] of streams) {
    const steps = path.split("/");
    let parent = root;
    for (const step of steps.slice(0, -1)) {
      let next = parent.children.find((c) => c.name === step);
      if (!next) parent.children.push((next = node(step)));
      parent = next;
    }
    parent.children.push(node(steps.at(-1)!, data));
  }
  const all: Node[] = [];
  const number = (n: Node) => {
    n.id = all.length;
    all.push(n);
    n.children.forEach(number);
  };
  number(root);
  // Los hermanos forman un árbol de búsqueda equilibrado; el último piso, si no está lleno, en rojo.
  const tree = (list: Node[], depth: number, floors: number): number => {
    if (!list.length) return NONE;
    const mid = Math.floor(list.length / 2);
    const top = list[mid];
    top.red = depth === floors && depth > 1;
    top.left = tree(list.slice(0, mid), depth + 1, floors);
    top.right = tree(list.slice(mid + 1), depth + 1, floors);
    return top.id;
  };
  for (const n of all) {
    const count = n.children.length;
    const floors = Math.ceil(Math.log2(count + 1));
    n.child = tree(n.children.toSorted(byName), 1, count === 2 ** floors - 1 ? Infinity : floors);
  }

  const files = all.filter((n) => n.data);
  const smalls = files.filter((n) => n.data!.length < CUTOFF && n.data!.length);
  const bigs = files.filter((n) => n.data!.length >= CUTOFF);
  const miniChain: number[] = [];
  for (const n of smalls) {
    n.start = miniChain.length;
    const count = Math.ceil(n.data!.length / MINI);
    for (let i = 1; i <= count; i += 1) miniChain.push(i === count ? END : n.start + i);
  }
  const count = (length: number, unit = SECTOR) => Math.ceil(length / unit);
  const dirSectors = count(all.length * 128);
  const miniFatSectors = count(miniChain.length * 4);
  const miniSectors = count(miniChain.length * MINI);
  const rest = dirSectors + miniFatSectors + miniSectors + bigs.reduce((sum, n) => sum + count(n.data!.length), 0);
  let [fat, difat] = [0, 0];
  for (;;) {
    const f = count((rest + fat + difat) * 4);
    const d = f > 109 ? Math.ceil((f - 109) / (SECTOR / 4 - 1)) : 0;
    if (f === fat && d === difat) break;
    [fat, difat] = [f, d];
  }

  const total = rest + fat + difat;
  const out = new Uint8Array((total + 1) * SECTOR);
  const view = new DataView(out.buffer);
  const at = (sector: number) => (sector + 1) * SECTOR;
  const table = new Uint32Array(fat * (SECTOR / 4)).fill(FREE);
  let used = 0;
  const take = (sectors: number, mark?: number): number => {
    if (!sectors) return END;
    const first = used;
    for (let i = 0; i < sectors; i += 1) table[used + i] = mark ?? (i === sectors - 1 ? END : used + i + 1);
    used += sectors;
    return first;
  };
  const fatStart = take(fat, FAT);
  const difatStart = take(difat, DIFAT);
  const dirStart = take(dirSectors);
  const miniFatStart = take(miniFatSectors);
  const miniStart = take(miniSectors);
  for (const n of bigs) {
    n.start = take(count(n.data!.length));
    out.set(n.data!, at(n.start));
  }
  root.start = miniStart;
  for (const n of smalls) out.set(n.data!, at(miniStart) + n.start * MINI);

  out.set(MAGIC);
  view.setUint16(24, 0x3e, true);
  view.setUint16(26, 3, true);
  view.setUint16(28, 0xfffe, true);
  view.setUint16(30, 9, true);
  view.setUint16(32, 6, true);
  view.setUint32(44, fat, true);
  view.setUint32(48, dirStart, true);
  view.setUint32(56, CUTOFF, true);
  view.setUint32(60, miniFatStart, true);
  view.setUint32(64, miniFatSectors, true);
  view.setUint32(68, difatStart, true);
  view.setUint32(72, difat, true);
  for (let i = 0; i < 109; i += 1) view.setUint32(76 + i * 4, i < fat ? fatStart + i : FREE, true);
  for (let d = 0; d < difat; d += 1) {
    const base = at(difatStart + d);
    for (let i = 0; i < 127; i += 1) {
      const k = 109 + d * 127 + i;
      view.setUint32(base + i * 4, k < fat ? fatStart + k : FREE, true);
    }
    view.setUint32(base + 508, d === difat - 1 ? END : difatStart + d + 1, true);
  }
  table.forEach((v, i) => view.setUint32(at(fatStart) + i * 4, v, true));
  for (let i = 0; i < miniFatSectors * (SECTOR / 4); i += 1)
    view.setUint32(at(miniFatStart) + i * 4, miniChain[i] ?? FREE, true);
  for (let i = 0; i < dirSectors * 4; i += 1) {
    const base = at(dirStart) + i * 128;
    const n = all[i];
    if (!n) {
      for (const k of [68, 72, 76]) view.setUint32(base + k, NONE, true);
      continue;
    }
    for (let c = 0; c < n.name.length; c += 1) view.setUint16(base + c * 2, n.name.charCodeAt(c), true);
    view.setUint16(base + 64, (n.name.length + 1) * 2, true);
    out[base + 66] = n === root ? 5 : n.data ? 2 : 1;
    out[base + 67] = n.red ? 0 : 1;
    view.setUint32(base + 68, n.left, true);
    view.setUint32(base + 72, n.right, true);
    view.setUint32(base + 76, n.child, true);
    view.setUint32(base + 116, n === root || n.data ? n.start : 0, true);
    view.setUint32(base + 120, n === root ? miniChain.length * MINI : (n.data?.length ?? 0), true);
  }
  return out;
}
