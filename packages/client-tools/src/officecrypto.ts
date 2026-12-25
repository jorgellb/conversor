// La contraseña de apertura de los documentos de Office (MS-OFFCRYPTO): abre el cifrado de Office 2010 en adelante («ágil») y
// el de 2007 («estándar»), y escribe el que usa Office hoy: AES-256 con SHA-512 y 100 000 vueltas.
import { cbc, ecb } from "@noble/ciphers/aes.js";
import { hmac } from "@noble/hashes/hmac.js";
import { md5, sha1 } from "@noble/hashes/legacy.js";
import { sha256, sha384, sha512 } from "@noble/hashes/sha2.js";

import { isCfb, readCfb, writeCfb } from "./cfb";
import { attribute, eachTag } from "./officeimages";
import { ToolError } from "./tool-error";

type Hash = typeof sha512;
const HASHES: Record<string, Hash> = {
  MD5: md5 as unknown as Hash,
  SHA1: sha1 as unknown as Hash,
  "SHA-1": sha1 as unknown as Hash,
  SHA256: sha256 as unknown as Hash,
  SHA384: sha384 as unknown as Hash,
  SHA512: sha512,
};
const SPINS = 100_000;
/** El máximo de la norma. */
const MOST_SPINS = 10_000_000;
const SEGMENT = 4096;
const BLOCK = {
  verifierInput: [0xfe, 0xa7, 0xd2, 0x76, 0x3b, 0x4b, 0x9e, 0x79],
  verifierValue: [0xd7, 0xaa, 0x0f, 0x6d, 0x30, 0x61, 0x34, 0x4e],
  key: [0x14, 0x6e, 0x0b, 0xe7, 0xab, 0xac, 0xd0, 0xd6],
  hmacKey: [0x5f, 0xb2, 0xad, 0x01, 0x0c, 0xb9, 0xe1, 0xf6],
  hmacValue: [0xa0, 0x67, 0x7f, 0x02, 0xb2, 0x2c, 0x84, 0x33],
};

const damaged = () => new ToolError("CORRUPT_FILE", "file_damaged");
const base64 = (bytes: Uint8Array) => btoa(String.fromCharCode(...bytes));
function fromBase64(text: string | null | undefined): Uint8Array {
  try {
    return Uint8Array.from(atob(text ?? ""), (c) => c.charCodeAt(0));
  } catch {
    throw damaged();
  }
}

function concat(...parts: (Uint8Array | number[])[]): Uint8Array {
  const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
  let at = 0;
  for (const p of parts) {
    out.set(p, at);
    at += p.length;
  }
  return out;
}
const u32 = (...values: number[]) => new Uint8Array(new Uint32Array(values).buffer);
function utf16(text: string): Uint8Array {
  const out = new Uint8Array(text.length * 2);
  for (let i = 0; i < text.length; i += 1) {
    out[i * 2] = text.charCodeAt(i) & 0xff;
    out[i * 2 + 1] = text.charCodeAt(i) >> 8;
  }
  return out;
}
/** Al largo pedido: lo que sobra se corta y lo que falta se rellena. */
function sized(bytes: Uint8Array, length: number, fill = 0x36): Uint8Array {
  const out = new Uint8Array(length).fill(fill);
  out.set(bytes.subarray(0, length));
  return out;
}
const same = (a: Uint8Array, b: Uint8Array) => a.length === b.length && a.every((v, i) => v === b[i]);
const padded = (bytes: Uint8Array) => sized(bytes, Math.ceil(bytes.length / 16) * 16, 0);

const encryptCbc = (key: Uint8Array, iv: Uint8Array, data: Uint8Array) =>
  cbc(key, iv, { disablePadding: true }).encrypt(data);
const decryptCbc = (key: Uint8Array, iv: Uint8Array, data: Uint8Array) =>
  cbc(key, iv, { disablePadding: true }).decrypt(data);

/** La contraseña pasada por el resumen muchas veces: lo que hace lento probar una tras otra. */
function spin(hash: Hash, salt: Uint8Array, password: string, times: number): Uint8Array {
  let h = hash(concat(salt, utf16(password)));
  const buffer = new Uint8Array(4 + h.length);
  const view = new DataView(buffer.buffer);
  for (let i = 0; i < times; i += 1) {
    view.setUint32(0, i, true);
    buffer.set(h, 4);
    h = hash(buffer);
  }
  return h;
}

/** El paquete va en trozos de 4096 bytes, cada uno con su vector. */
function segments(
  data: Uint8Array,
  hash: Hash,
  salt: Uint8Array,
  work: (iv: Uint8Array, part: Uint8Array) => Uint8Array,
): Uint8Array {
  const out = new Uint8Array(data.length);
  for (let i = 0; i * SEGMENT < data.length; i += 1) {
    const iv = sized(hash(concat(salt, u32(i))), 16);
    out.set(work(iv, data.subarray(i * SEGMENT, (i + 1) * SEGMENT)), i * SEGMENT);
  }
  return out;
}

function openAgile(info: Uint8Array, body: Uint8Array, password: string): Uint8Array | null {
  let [data, key] = ["", ""];
  eachTag(new TextDecoder().decode(info), (name, attrs) => {
    if (name === "keyData") data ||= attrs;
    else if (name === "encryptedKey" && attribute(attrs, "spinCount")) key ||= attrs;
  });
  // Sin clave de contraseña: cifrado con un certificado, que solo abre quien lo tiene.
  if (!data || !key) throw new ToolError("UNSUPPORTED_FORMAT", "office_certificate");
  const setup = (attrs: string) => {
    const hash = HASHES[attribute(attrs, "hashAlgorithm") ?? ""];
    const bits = Number(attribute(attrs, "keyBits"));
    if (!hash || attribute(attrs, "cipherAlgorithm") !== "AES" || ![128, 192, 256].includes(bits)) throw damaged();
    if (attribute(attrs, "cipherChaining") !== "ChainingModeCBC") throw damaged();
    return { hash, bits, salt: fromBase64(attribute(attrs, "saltValue")) };
  };
  const k = setup(key);
  const d = setup(data);
  const spins = Number(attribute(key, "spinCount"));
  if (!Number.isInteger(spins) || spins < 0 || spins > MOST_SPINS) throw damaged();
  const start = spin(k.hash, k.salt, password, spins);
  const iv = sized(k.salt, 16);
  const unwrap = (block: number[], name: string) =>
    decryptCbc(sized(k.hash(concat(start, block)), k.bits / 8), iv, fromBase64(attribute(key, name)));
  const input = unwrap(BLOCK.verifierInput, "encryptedVerifierHashInput");
  const value = unwrap(BLOCK.verifierValue, "encryptedVerifierHashValue");
  const wanted = k.hash(input.subarray(0, k.salt.length));
  if (!same(value.subarray(0, wanted.length), wanted)) return null;
  const secret = unwrap(BLOCK.key, "encryptedKeyValue").subarray(0, d.bits / 8);
  return segments(body, d.hash, d.salt, (v, part) => decryptCbc(secret, v, part));
}

function openStandard(info: Uint8Array, body: Uint8Array, password: string): Uint8Array | null {
  const view = new DataView(info.buffer, info.byteOffset, info.byteLength);
  const header = view.getUint32(8, true);
  const [algorithm, bits] = [view.getUint32(12 + 8, true), view.getUint32(12 + 16, true) || 128];
  const at = 12 + header;
  // RC4 y lo que no sea AES: solo lo escribían los Office de antes de 2007.
  if (![0x660e, 0x660f, 0x6610].includes(algorithm) || at + 72 > info.length || ![128, 192, 256].includes(bits))
    throw new ToolError("UNSUPPORTED_FORMAT", "office_cipher");
  const salt = info.subarray(at + 4, at + 20);
  const final = sha1(concat(spin(sha1 as unknown as Hash, salt, password, 50_000), u32(0)));
  const half = (byte: number) => sha1(new Uint8Array(64).fill(byte).map((v, i) => v ^ (final[i] ?? 0)));
  const key = concat(half(0x36), half(0x5c)).subarray(0, bits / 8);
  const aes = ecb(key, { disablePadding: true });
  const verifier = aes.decrypt(info.subarray(at + 20, at + 36));
  const hash = aes.decrypt(info.subarray(at + 40, at + 72));
  if (!same(hash.subarray(0, 20), sha1(verifier))) return null;
  return aes.decrypt(body);
}

/** Si es un documento de Office con contraseña de apertura. */
export function officeStreams(bytes: Uint8Array): { info: Uint8Array; body: Uint8Array } | null {
  if (!isCfb(bytes)) return null;
  const streams = readCfb(bytes);
  const [info, body] = [streams.get("EncryptionInfo"), streams.get("EncryptedPackage")];
  return info && body && info.length > 12 && body.length > 8 ? { info, body } : null;
}

/** El documento sin cifrar, o null si la contraseña no es la suya. */
export function decryptOffice({ info, body }: { info: Uint8Array; body: Uint8Array }, password: string) {
  const view = new DataView(info.buffer, info.byteOffset, info.byteLength);
  const [major, minor] = [view.getUint16(0, true), view.getUint16(2, true)];
  const length = Number(new DataView(body.buffer, body.byteOffset, 8).getBigUint64(0, true));
  const data = body.subarray(8, 8 + Math.floor((body.length - 8) / 16) * 16);
  if (length > data.length) throw damaged();
  const open = major === 4 && minor === 4 ? openAgile(info.subarray(8), data, password) : null;
  if (major === 4 && minor === 4) return open && open.slice(0, length);
  if (minor !== 2) throw new ToolError("UNSUPPORTED_FORMAT", "office_cipher");
  return openStandard(info, data, password)?.slice(0, length) ?? null;
}

const text4 = (text: string) => {
  const chars = utf16(text);
  return concat(u32(chars.length), sized(chars, Math.ceil(chars.length / 4) * 4, 0));
};

/** Lo que dice qué parte va cifrada y cómo: siempre igual, y Office lo espera. */
function dataSpaces(): [string, Uint8Array][] {
  const versions = u32(1, 1, 1);
  const entry = concat(u32(1, 0), text4("EncryptedPackage"), text4("StrongEncryptionDataSpace"));
  const id = text4("{FF9A3F03-56EF-4613-BDD5-5A41C1D07246}");
  const base = "\u0006DataSpaces";
  return [
    [`${base}/Version`, concat(text4("Microsoft.Container.DataSpaces"), versions)],
    [`${base}/DataSpaceMap`, concat(u32(8, 1, entry.length + 4), entry)],
    [`${base}/DataSpaceInfo/StrongEncryptionDataSpace`, concat(u32(8, 1), text4("StrongEncryptionTransform"))],
    [
      `${base}/TransformInfo/StrongEncryptionTransform/\u0006Primary`,
      concat(u32(id.length + 8, 1), id, text4("Microsoft.Container.EncryptionTransform"), versions, u32(0, 0, 0, 4)),
    ],
  ];
}

export function encryptOffice(bytes: Uint8Array, password: string): Uint8Array {
  const random = (n: number) => crypto.getRandomValues(new Uint8Array(n));
  const [dataSalt, keySalt, secret, verifier, hmacKey] = [random(16), random(16), random(32), random(16), random(64)];
  const start = spin(sha512, keySalt, password, SPINS);
  const wrap = (block: number[], data: Uint8Array) =>
    base64(encryptCbc(sized(sha512(concat(start, block)), 32), keySalt, padded(data)));
  const size = new Uint8Array(8);
  new DataView(size.buffer).setBigUint64(0, BigInt(bytes.length), true);
  const body = concat(
    size,
    segments(padded(bytes), sha512, dataSalt, (iv, part) => encryptCbc(secret, iv, part)),
  );
  const signed = (block: number[], data: Uint8Array) =>
    base64(encryptCbc(secret, sized(sha512(concat(dataSalt, block)), 16), data));
  const cipher =
    'blockSize="16" keyBits="256" hashSize="64" cipherAlgorithm="AES" cipherChaining="ChainingModeCBC" hashAlgorithm="SHA512"';
  const ns = "http://schemas.microsoft.com/office/2006";
  const xml =
    `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n<encryption xmlns="${ns}/encryption" xmlns:p="${ns}/keyEncryptor/password" xmlns:c="${ns}/keyEncryptor/certificate">` +
    `<keyData saltSize="16" ${cipher} saltValue="${base64(dataSalt)}"/>` +
    `<dataIntegrity encryptedHmacKey="${signed(BLOCK.hmacKey, hmacKey)}" encryptedHmacValue="${signed(BLOCK.hmacValue, hmac(sha512, hmacKey, body))}"/>` +
    `<keyEncryptors><keyEncryptor uri="${ns}/keyEncryptor/password"><p:encryptedKey spinCount="${SPINS}" saltSize="16" ${cipher} saltValue="${base64(keySalt)}"` +
    ` encryptedVerifierHashInput="${wrap(BLOCK.verifierInput, verifier)}" encryptedVerifierHashValue="${wrap(BLOCK.verifierValue, sha512(verifier))}"` +
    ` encryptedKeyValue="${wrap(BLOCK.key, secret)}"/></keyEncryptor></keyEncryptors></encryption>`;
  return writeCfb([
    ...dataSpaces(),
    ["EncryptionInfo", concat([4, 0, 4, 0, 0x40, 0, 0, 0], new TextEncoder().encode(xml))],
    ["EncryptedPackage", body],
  ]);
}
