// Los bloques de metadatos que comparten todos los formatos: EXIF (un TIFF pequeño) y XMP (XML).

/** Un carácter por byte. `TextDecoder("latin1")` es en realidad windows-1252: al volver a escribir el texto, la «É» de un
 *  XMP en UTF-8 (C3 89) acababa en otra cosa (D-430). */
export function latin1(b: Uint8Array): string {
  let out = "";
  for (let i = 0; i < b.length; i += 0x8000) out += String.fromCharCode(...b.subarray(i, i + 0x8000));
  return out;
}

export function latin1Bytes(s: string): Uint8Array {
  const out = new Uint8Array(s.length);
  for (let i = 0; i < s.length; i += 1) out[i] = s.charCodeAt(i) & 0xff;
  return out;
}

// ——— EXIF (bloque TIFF) ———

/** Borra en el sitio el IFD de GPS de un bloque TIFF: quita la entrada 0x8825 del IFD0 y pone a cero sus datos. */
export function scrubGps(b: Uint8Array, start: number, end: number): boolean {
  const len = end - start;
  if (len < 8) return false;
  const le = b[start] === 0x49;
  const u16 = (o: number) => (le ? b[start + o] | (b[start + o + 1] << 8) : (b[start + o] << 8) | b[start + o + 1]);
  const u32 = (o: number) =>
    le
      ? (b[start + o] | (b[start + o + 1] << 8) | (b[start + o + 2] << 16) | (b[start + o + 3] << 24)) >>> 0
      : ((b[start + o] << 24) | (b[start + o + 1] << 16) | (b[start + o + 2] << 8) | b[start + o + 3]) >>> 0;
  const ifd0 = u32(4);
  if (ifd0 + 2 > len) return false;
  const count = u16(ifd0);
  if (ifd0 + 2 + count * 12 + 4 > len) return false;
  let gps = -1;
  for (let i = 0; i < count; i += 1) {
    const e = ifd0 + 2 + i * 12;
    if (u16(e) !== 0x8825) continue;
    gps = u32(e + 8);
    // Sube las entradas siguientes y el puntero al siguiente IFD; los 12 bytes sobrantes quedan a cero.
    const tail = ifd0 + 2 + count * 12 + 4;
    b.copyWithin(start + e, start + e + 12, start + tail);
    b.fill(0, start + tail - 12, start + tail);
    const n = count - 1;
    if (le) {
      b[start + ifd0] = n & 0xff;
      b[start + ifd0 + 1] = n >> 8;
    } else {
      b[start + ifd0] = n >> 8;
      b[start + ifd0 + 1] = n & 0xff;
    }
    break;
  }
  if (gps < 0) return false;
  if (gps + 2 <= len) {
    // Las entradas que quepan: hay programas que no escriben el puntero final, y un bloque cortado también lleva datos.
    const n = Math.min(u16(gps), Math.floor((len - gps - 2) / 12));
    const size = [0, 1, 1, 2, 4, 8, 1, 1, 2, 4, 8, 4, 8];
    for (let i = 0; i < n; i += 1) {
      const e = gps + 2 + i * 12;
      const bytes = (size[u16(e + 2)] ?? 1) * u32(e + 4);
      const at = u32(e + 8);
      if (bytes > 4 && at < len) b.fill(0, start + at, start + Math.min(len, at + bytes));
    }
    b.fill(0, start + gps, start + Math.min(len, gps + 2 + n * 12 + 4));
  }
  return true;
}

/** EXIF mínimo con solo la orientación (para no perder el giro de la foto al quitar el resto). */
export function orientationOnlyExif(orientation: number): Uint8Array {
  return new Uint8Array([
    0x4d,
    0x4d,
    0,
    0x2a,
    0,
    0,
    0,
    8,
    0,
    1,
    0x01,
    0x12,
    0,
    3,
    0,
    0,
    0,
    1,
    0,
    orientation,
    0,
    0,
    0,
    0,
    0,
    0,
    0,
    0,
  ]);
}

// ——— XMP ———

/** Sustituye por espacios los valores de las propiedades GPS de un XMP (misma longitud: nada se mueve). */
export function blankXmpGps(text: string): { text: string; found: boolean } {
  let found = false;
  const spaces = (s: string) => " ".repeat(s.length);
  let out = text.replace(
    /(\s[\w.-]+:gps[\w.-]*\s*=\s*)(["'])([^"']*)\2/gi,
    (_m, pre: string, q: string, value: string) => {
      if (value.trim()) found = true;
      return `${pre}${q}${spaces(value)}${q}`;
    },
  );
  out = out.replace(
    /(<([\w.-]+:gps[\w.-]*)(?:\s[^>]*)?>)([\s\S]*?)(<\/\2>)/gi,
    (_m, open: string, _n: string, inner: string, close: string) => {
      if (inner.trim()) found = true;
      return `${open}${spaces(inner)}${close}`;
    },
  );
  return { text: out, found };
}
