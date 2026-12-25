// Lo que es de un archivo, o de lo que se escribe en él, no se recuerda para el siguiente (D-451).
import { beforeEach, describe, expect, it, vi } from "vitest";

import { isOwnOption } from "../src/lib/own-options";
import { rememberedOptions, rememberOptions } from "../src/lib/prefs";
import { TOOLS as ALL } from "../src/lib/registry";

interface Prop {
  type?: string;
  enum?: unknown[];
  items?: { enum?: unknown[] };
  pattern?: string;
  anyOf?: { type?: string }[];
}
const TOOLS = ALL as unknown as {
  slug_es: string;
  secret_fields: string[];
  options_schema: { properties?: Record<string, Prop> };
}[];

/** Texto libre que sí es una preferencia: se usa igual en un archivo que en otro. */
const PREFERENCES = new Set([
  "idiomas", // del OCR
  "glosario",
  "patron", // de la numeración
  "patron_nombre",
  "tamanos_ico",
  "raiz",
  "elemento",
  "marca-de-agua-pdf.texto", // el nombre de la empresa, «CONFIDENCIAL»
  "marca-de-agua-imagen.texto",
  "redactar-pdf.texto", // lo que pone en el recuadro
  "buscar-en-pdf.texto", // su página no recuerda nada
  "nombre", // del favicon y del que firma
  "crear-factura.moneda",
  "pdf-a-factura-electronica.perfil",
  "escribir-pdf.encabezado", // van con el borrador
  "escribir-pdf.pie",
  "escribir-pdf.marca_agua",
]);
/** Tienen su propia página, que no guarda opciones. */
const OWN_PAGE = new Set(["firmar-pdf", "solicitar-firmas"]);

const freeText = (p: Prop) => {
  const types = [p.type, ...(p.anyOf ?? []).map((a) => a.type)];
  return (
    !p.enum &&
    !p.items?.enum &&
    !p.pattern?.startsWith("^#") &&
    types.some((t) => t === "string" || t === "array" || t === "object")
  );
};

describe("qué se recuerda", () => {
  beforeEach(() => {
    const store = new Map<string, string>();
    vi.stubGlobal("window", {
      localStorage: {
        getItem: (k: string) => store.get(k) ?? null,
        setItem: (k: string, v: string) => void store.set(k, v),
        removeItem: (k: string) => void store.delete(k),
      },
    });
  });

  it("de cada opción de texto libre se ha decidido si es del archivo o una preferencia", () => {
    const pending = TOOLS.filter((t) => !OWN_PAGE.has(t.slug_es)).flatMap((t) =>
      Object.entries(t.options_schema.properties ?? {})
        .filter(([name, p]) => freeText(p) && !t.secret_fields.includes(name) && !isOwnOption(t.slug_es, name))
        .filter(([name]) => !PREFERENCES.has(name) && !PREFERENCES.has(`${t.slug_es}.${name}`))
        .map(([name]) => `${t.slug_es}.${name}`),
    );
    expect(pending).toEqual([]);
  });

  it("lo que se elige de una lista se recuerda, salvo los datos de un código QR y cómo estaba la última foto", () => {
    const lost = TOOLS.filter((t) => !["generar-codigo-qr", "girar-imagen"].includes(t.slug_es)).flatMap((t) =>
      Object.entries(t.options_schema.properties ?? {})
        .filter(([name, p]) => (p.enum || p.type === "boolean") && isOwnOption(t.slug_es, name))
        .map(([name]) => `${t.slug_es}.${name}`),
    );
    expect(lost).toEqual([]);
  });

  it("ni páginas, ni títulos, ni contraseñas; la calidad y el formato, sí", () => {
    rememberOptions("pdf-a-jpg", { paginas: "2-5", dpi: 300, contrasena: "x", otra: "s" }, ["contrasena", "otra"]);
    expect(rememberedOptions("pdf-a-jpg")).toEqual({ dpi: 300 });
    rememberOptions("recortar-imagen", { proporcion: "1:1", izquierda: 40, ancho: 200, calidad: 80 }, []);
    expect(rememberedOptions("recortar-imagen")).toEqual({ proporcion: "1:1", calidad: 80 });
    rememberOptions("redimensionar-imagen", { modo: "ancho", ancho: 1080 }, []);
    expect(rememberedOptions("redimensionar-imagen")).toEqual({ modo: "ancho", ancho: 1080 });
    rememberOptions("generar-codigo-qr", { tipo: "sepa", sepa_iban: "ES00", vcard_telefono: "600", tamano: 512 }, []);
    expect(rememberedOptions("generar-codigo-qr")).toEqual({ tipo: "sepa", tamano: 512 });
  });

  it("lo que se guardó antes se borra al volver", () => {
    const key = "conversor:opciones:convertir-desde-pdf";
    window.localStorage.setItem(key, JSON.stringify({ formato: "png", contrasena: "secreta", paginas: "3" }));
    expect(rememberedOptions("convertir-desde-pdf")).toEqual({ formato: "png" });
    expect(window.localStorage.getItem(key)).toBe(JSON.stringify({ formato: "png" }));
  });
});
