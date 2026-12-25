// desbloquear-office y proteger-office (D-467, D-468). Lo que cifra la herramienta se abre aquí con node:crypto siguiendo la norma
// (MS-OFFCRYPTO), y al revés: así un error en las dos direcciones a la vez no pasa por bueno.
import { createCipheriv, createDecipheriv, createHash, createHmac, randomBytes } from "node:crypto";

import { strFromU8, strToU8, unzipSync, zipSync } from "fflate";
import { describe, expect, it } from "vitest";

import { readCfb, writeCfb } from "../src/cfb";
import { withoutTag } from "../src/clavesoffice";
import { runClientTool } from "../src/index";
import { nodeCodec } from "./image-node";

const PASSWORD = "Clave ñ €1";
const utf16 = (s: string) => Buffer.from(s, "utf16le");
const le32 = (n: number) => {
  const b = Buffer.alloc(4);
  b.writeUInt32LE(n);
  return b;
};
const digest = (name: string, ...parts: Uint8Array[]) => {
  const h = createHash(name);
  for (const p of parts) h.update(p);
  return h.digest();
};
function spun(name: string, salt: Uint8Array, password: string, times: number) {
  let h = digest(name, salt, utf16(password));
  for (let i = 0; i < times; i += 1) h = digest(name, le32(i), h);
  return h;
}
const aes = (key: Uint8Array, iv: Uint8Array | null, data: Uint8Array, open: boolean) => {
  const mode = `aes-${key.length * 8}-${iv ? "cbc" : "ecb"}`;
  const c = open ? createDecipheriv(mode, key, iv) : createCipheriv(mode, key, iv);
  c.setAutoPadding(false);
  return Buffer.concat([c.update(data), c.final()]);
};

const book = (sheet = "", workbook = "") =>
  zipSync({
    "[Content_Types].xml": strToU8("<Types/>"),
    "xl/workbook.xml": strToU8(`<workbook>${workbook}<sheets/></workbook>`),
    "xl/worksheets/sheet1.xml": strToU8(
      `<worksheet><sheetData><c><v>1</v></c></sheetData>${sheet}<pageMargins/></worksheet>`,
    ),
  });

/** El cifrado de Office 2007: AES en bloques sueltos con SHA-1. */
function office2007(data: Uint8Array, password: string, bits: 128 | 256): Uint8Array {
  const [salt, verifier] = [randomBytes(16), randomBytes(16)];
  const final = digest("sha1", spun("sha1", salt, password, 50_000), le32(0));
  const half = (byte: number) =>
    digest(
      "sha1",
      Buffer.alloc(64, byte).map((v, i) => v ^ (final[i] ?? 0)),
    );
  const key = Buffer.concat([half(0x36), half(0x5c)]).subarray(0, bits / 8);
  const provider = utf16("Microsoft Enhanced RSA and AES Cryptographic Provider\0");
  const header = Buffer.concat([
    ...[0x24, 0, bits === 128 ? 0x660e : 0x6610, 0x8004, bits, 0x18, 0, 0].map(le32),
    provider,
  ]);
  const hash = Buffer.concat([digest("sha1", verifier), Buffer.alloc(12)]);
  const info = Buffer.concat([
    Buffer.from([3, 0, 2, 0]),
    le32(0x24),
    le32(header.length),
    header,
    le32(16),
    salt,
    aes(key, null, verifier, false),
    le32(20),
    aes(key, null, hash, false),
  ]);
  const size = Buffer.alloc(8);
  size.writeBigUInt64LE(BigInt(data.length));
  const filled = Buffer.concat([data, Buffer.alloc((16 - (data.length % 16)) % 16)]);
  return writeCfb([
    ["EncryptionInfo", new Uint8Array(info)],
    ["EncryptedPackage", new Uint8Array(Buffer.concat([size, aes(key, null, filled, false)]))],
  ]);
}

const unlock = (
  files: { name: string; bytes: Uint8Array }[],
  passwords?: Record<string, string>,
  locale: "es" | "en" = "es",
) => runClientTool("desbloquear-office", files, {}, { passwords, locale });
const protect = (bytes: Uint8Array, contrasena: string | null = PASSWORD, name = "cuentas.xlsx") =>
  runClientTool("proteger-office", [{ name, bytes }], { contrasena });

describe("el contenedor OLE2", () => {
  it("devuelve lo que se guardó: partes chicas, grandes, vacías y dentro de carpetas", () => {
    const big = new Uint8Array(200_000).map((_, i) => i * 7);
    const parts: [string, Uint8Array][] = [
      ["Vacío", new Uint8Array()],
      ["Uno", new Uint8Array([1, 2, 3])],
      ["Justo", new Uint8Array(4096).fill(5)],
      ["\u0006Carpeta/Dentro/Más", new Uint8Array(4095).fill(9)],
      ["\u0006Carpeta/Otro", new Uint8Array(65).fill(4)],
      ["Grande", big],
    ];
    const back = readCfb(writeCfb(parts));
    expect([...back.keys()].toSorted()).toEqual(parts.map(([p]) => p).toSorted());
    for (const [path, data] of parts) expect(back.get(path), path).toEqual(data);
  });
  it("con más de 7 MB la tabla sigue fuera de la cabecera", () => {
    const big = new Uint8Array(17_000_000).map((_, i) => i >> 9);
    const file = writeCfb([
      ["A", big],
      ["B", new Uint8Array([7])],
    ]);
    expect(new DataView(file.buffer).getUint32(72, true)).toBeGreaterThan(1);
    const back = readCfb(file);
    expect(createHash("md5").update(back.get("A")!).digest("hex")).toBe(createHash("md5").update(big).digest("hex"));
    expect(back.get("B")).toEqual(new Uint8Array([7]));
  });
  it("dañado, cortado o con una cadena que da vueltas: error, no un bucle", () => {
    const file = writeCfb([["A", new Uint8Array(9000).fill(1)]]);
    for (const cut of [300, 600, 1500, 5000]) expect(() => readCfb(file.slice(0, cut)), String(cut)).toThrow();
    const loop = file.slice();
    // La primera entrada de la tabla que apunta a un sector de datos, hacia sí misma.
    const view = new DataView(loop.buffer);
    for (let i = 0; i < 128; i += 1)
      if (view.getUint32(512 + i * 4, true) < 0xfffffff0) view.setUint32(512 + i * 4, i, true);
    expect(() => readCfb(loop)).toThrow("file_damaged");
  });
});

describe("proteger-office", () => {
  it("cifra como Office: se abre con la norma en la mano, y la integridad cuadra", async () => {
    const source = book();
    const { outputs, notes } = await protect(source);
    expect(outputs.map((o) => o.name)).toEqual(["cuentas-protegido.xlsx"]);
    expect(outputs[0].mime).toMatch(/spreadsheetml\.sheet$/);
    expect(notes[0]).toContain("nadie puede recuperarla");
    const parts = readCfb(outputs[0].bytes);
    expect([...parts.keys()].toSorted()).toEqual([
      "\u0006DataSpaces/DataSpaceInfo/StrongEncryptionDataSpace",
      "\u0006DataSpaces/DataSpaceMap",
      "\u0006DataSpaces/TransformInfo/StrongEncryptionTransform/\u0006Primary",
      "\u0006DataSpaces/Version",
      "EncryptedPackage",
      "EncryptionInfo",
    ]);
    const info = strFromU8(parts.get("EncryptionInfo")!.slice(8));
    const values = (tag: string) =>
      Object.fromEntries(
        [...new RegExp(`<${tag} ([^>]*)/>`).exec(info)![1].matchAll(/(\w+)="([^"]*)"/g)].map((m) => [m[1], m[2]]),
      );
    const bin = (s: string) => Buffer.from(s, "base64");
    const [data, key, whole] = [values("keyData"), values("p:encryptedKey"), values("dataIntegrity")];
    expect([data.keyBits, data.hashAlgorithm, key.spinCount]).toEqual(["256", "SHA512", "100000"]);
    const start = spun("sha512", bin(key.saltValue), PASSWORD, 100_000);
    const part = (block: string, value: string) =>
      aes(digest("sha512", start, Buffer.from(block, "hex")).subarray(0, 32), bin(key.saltValue), bin(value), true);
    const verifier = part("fea7d2763b4b9e79", key.encryptedVerifierHashInput);
    expect(part("d7aa0f6d3061344e", key.encryptedVerifierHashValue)).toEqual(digest("sha512", verifier));
    const secret = part("146e0be7abacd0d6", key.encryptedKeyValue);
    const vector = (block: Uint8Array) => digest("sha512", bin(data.saltValue), block).subarray(0, 16);
    const body = Buffer.from(parts.get("EncryptedPackage")!);
    const hmacKey = aes(secret, vector(Buffer.from("5fb2ad010cb9e1f6", "hex")), bin(whole.encryptedHmacKey), true);
    expect(aes(secret, vector(Buffer.from("a0677f02b22c8433", "hex")), bin(whole.encryptedHmacValue), true)).toEqual(
      createHmac("sha512", hmacKey).update(body).digest(),
    );
    const plain: Buffer[] = [];
    for (let i = 0; 8 + i * 4096 < body.length; i += 1)
      plain.push(aes(secret, vector(le32(i)), body.subarray(8 + i * 4096, 8 + (i + 1) * 4096), true));
    expect(new Uint8Array(Buffer.concat(plain).subarray(0, Number(body.readBigUInt64LE(0))))).toEqual(source);
  });

  it("dos veces el mismo documento no da el mismo archivo, y varios van en un ZIP", async () => {
    const [a, b] = [await protect(book()), await protect(book())];
    expect(a.outputs[0].bytes).not.toEqual(b.outputs[0].bytes);
    const two = await runClientTool(
      "proteger-office",
      [
        { name: "a.docx", bytes: book() },
        { name: "b.docx", bytes: book() },
      ],
      { contrasena: "x" },
    );
    expect(two.outputs.map((o) => o.name)).toEqual([
      "a-protegido.docx",
      "b-protegido.docx",
      "documentos-protegidos.zip",
    ]);
  });

  it("sin contraseña, ya protegido, antiguo o que no es un documento: lo dice", async () => {
    const twice = (await protect(book())).outputs[0].bytes;
    const old = writeCfb([["Workbook", new Uint8Array(5000)]]);
    for (const [bytes, password, detail] of [
      [book(), "", "protect_empty"],
      [book(), null, "protect_empty"],
      [twice, "otra", "protect_twice:cuentas.xlsx"],
      [old, "x", "office_old:cuentas.xlsx"],
      [zipSync({ "a.txt": strToU8("x") }), "x", "file_damaged:cuentas.xlsx"],
    ] as const)
      await expect(protect(bytes, password), detail).rejects.toThrow(detail);
  });
});

describe("desbloquear-office", () => {
  it("con su contraseña devuelve el documento de antes, byte a byte; sin ella la pide y con otra lo dice", async () => {
    const source = book();
    for (const [name, bytes] of [
      ["hoy.xlsx", (await protect(source)).outputs[0].bytes],
      ["de2007.xlsx", office2007(source, PASSWORD, 128)],
      ["de2007-256.xlsx", office2007(source, PASSWORD, 256)],
    ] as const) {
      const file = { name, bytes };
      await expect(unlock([file])).rejects.toMatchObject({ code: "PASSWORD_REQUIRED", message: name });
      await expect(unlock([file], { [name]: "clave ñ €1" })).rejects.toMatchObject({
        code: "WRONG_PASSWORD",
        message: name,
      });
      const { outputs, notes } = await unlock([file], { [name]: PASSWORD });
      expect(outputs[0].name).toBe(name.replace(".xlsx", "-desbloqueado.xlsx"));
      expect(outputs[0].bytes).toEqual(source);
      expect(notes).toEqual([`${name}: se abre sin contraseña.`]);
    }
  });

  it("la contraseña ya escrita se prueba con los demás archivos", async () => {
    const files = [
      { name: "a.docx", bytes: (await protect(book(), "misma")).outputs[0].bytes },
      { name: "b.docx", bytes: (await protect(book(), "misma")).outputs[0].bytes },
      { name: "c.docx", bytes: (await protect(book(), "otra")).outputs[0].bytes },
    ];
    await expect(unlock(files, { "a.docx": "misma" })).rejects.toMatchObject({
      code: "PASSWORD_REQUIRED",
      message: "c.docx",
    });
    const { outputs } = await unlock(files, { "a.docx": "misma", "c.docx": "otra" });
    expect(outputs.map((o) => o.name)).toEqual(
      ["a", "b", "c"].map((n) => `${n}-desbloqueado.docx`).concat("documentos-desbloqueados.zip"),
    );
  });

  it("la contraseña fija de Office no se pide: nadie la ha escrito", async () => {
    const bytes = office2007(book("", '<workbookProtection lockStructure="1"/>'), "VelvetSweatshop", 128);
    const { notes } = await unlock([{ name: "a.xlsx", bytes }]);
    expect(notes).toEqual(["a.xlsx: se abre sin contraseña; ya se pueden añadir, mover y borrar hojas."]);
  });

  it("quita la protección que solo impide editar, y lo demás no cambia", async () => {
    const sheet = '<sheetProtection algorithmName="SHA-512" hashValue="ab/c+d==" saltValue="x" sheet="1" objects="1"/>';
    const source = book(
      sheet,
      '<fileSharing userName="Ana" reservationPassword="83AF"/><workbookProtection lockStructure="1"></workbookProtection>',
    );
    const { outputs, notes } = await unlock([{ name: "a.xlsx", bytes: source }]);
    const [before, after] = [unzipSync(source), unzipSync(outputs[0].bytes)];
    expect(strFromU8(after["xl/worksheets/sheet1.xml"])).toBe(
      strFromU8(before["xl/worksheets/sheet1.xml"]).replace(sheet, ""),
    );
    expect(strFromU8(after["xl/workbook.xml"])).toBe("<workbook><sheets/></workbook>");
    expect(notes).toEqual([
      "a.xlsx: 1 hoja desprotegida; ya se pueden añadir, mover y borrar hojas; se puede guardar sin contraseña de escritura.",
    ]);
    const word = zipSync({
      "[Content_Types].xml": strToU8("<Types/>"),
      "word/settings.xml": strToU8(
        '<w:settings><w:writeProtection w:hash="x"/><w:documentProtection w:edit="forms" w:enforcement="1"/><w:zoom/></w:settings>',
      ),
      "_xmlsignatures/sig1.xml": strToU8("<x/>"),
    });
    const doc = await unlock([{ name: "a.docx", bytes: word }], undefined, "en");
    expect(strFromU8(unzipSync(doc.outputs[0].bytes)["word/settings.xml"])).toBe("<w:settings><w:zoom/></w:settings>");
    expect(doc.notes[0]).toBe("a.docx: all of it can be edited; it can be saved without a write password.");
    expect(doc.notes[1]).toContain("signature");
    const slides = zipSync({
      "[Content_Types].xml": strToU8("<Types/>"),
      "ppt/presentation.xml": strToU8('<p:presentation><p:sldSz/><p:modifyVerifier hashData="x"/></p:presentation>'),
    });
    const deck = await unlock([{ name: "a.pptx", bytes: slides }]);
    expect(strFromU8(unzipSync(deck.outputs[0].bytes)["ppt/presentation.xml"])).toBe(
      "<p:presentation><p:sldSz/></p:presentation>",
    );
  });

  it("sin nada que quitar, el mismo archivo y se dice", async () => {
    const { outputs, notes } = await unlock([{ name: "a.xlsx", bytes: book() }]);
    expect(outputs[0].bytes).toEqual(book());
    expect(notes[0]).toContain("no tenía contraseña ni protección");
  });

  it("solo quita etiquetas enteras: ni el texto que las nombra ni otras que empiezan igual", () => {
    const xml =
      '<a>sheetProtection</a><sheetProtectionX/><x:sheetProtection a="1"/><b/><sheetProtection>dentro</sheetProtection><c/>';
    expect(strFromU8(withoutTag(strToU8(xml), "sheetProtection"))).toBe(
      "<a>sheetProtection</a><sheetProtectionX/><b/><c/>",
    );
    const same = strToU8("<worksheet/>");
    expect(withoutTag(same, "sheetProtection")).toBe(same);
  });

  it("cifrado con un certificado o con RC4: no se puede, y se dice por qué", async () => {
    const info = (xml: string) => new Uint8Array([4, 0, 4, 0, 0x40, 0, 0, 0, ...strToU8(xml)]);
    const wrap = (data: Uint8Array) =>
      writeCfb([
        ["EncryptionInfo", data],
        ["EncryptedPackage", new Uint8Array(5000)],
      ]);
    const certificate = wrap(
      info('<encryption><keyData saltSize="16"/><c:encryptedKey encryptedKeyValue="x"/></encryption>'),
    );
    await expect(unlock([{ name: "a.docx", bytes: certificate }])).rejects.toThrow("office_certificate:a.docx");
    const rc4 = new Uint8Array(200);
    rc4.set([2, 0, 2, 0]);
    rc4[8] = 40;
    await expect(unlock([{ name: "a.docx", bytes: wrap(rc4) }])).rejects.toThrow("office_cipher:a.docx");
  });
});

it("comprimir-office abre el que tiene contraseña y lo devuelve con la misma", async () => {
  const text = strToU8(Array.from({ length: 4000 }, (_, i) => `<p>${i}</p>`).join(""));
  const loose = zipSync({ "[Content_Types].xml": strToU8("<Types/>"), "word/document.xml": text }, { level: 0 });
  const file = { name: "a.docx", bytes: (await protect(loose, PASSWORD, "a.docx")).outputs[0].bytes };
  const shrink = (passwords?: Record<string, string>) =>
    runClientTool(
      "comprimir-office",
      [file],
      { nivel: "pantalla", fotos_png: true },
      { codec: nodeCodec(), passwords },
    );
  await expect(shrink()).rejects.toMatchObject({ code: "PASSWORD_REQUIRED", message: "a.docx" });
  const { outputs } = await shrink({ "a.docx": PASSWORD });
  expect(outputs[0].bytes.length).toBeLessThan(file.bytes.length / 2);
  const back = await unlock([{ name: "a.docx", bytes: outputs[0].bytes }], { "a.docx": PASSWORD });
  expect(unzipSync(back.outputs[0].bytes)["word/document.xml"]).toEqual(text);
});
