// Imagen que sale al compartir un enlace (WhatsApp, Slack, X, LinkedIn…), con el diseño de la web (D-274, D-297, D-311):
// papel claro, titular en Fraunces, texto en Inter y las marcas de registro de imprenta en las esquinas del recuadro.
import { readFile } from "node:fs/promises";
import { join } from "node:path";

import { ImageResponse } from "next/og";

import { webUrl } from "./site";

export const OG_SIZE = { width: 1200, height: 630 };

/** Los colores de cada categoría (`--c-<id>` del tema claro en globals.css; la prueba comprueba que no se separan). */
export const CATEGORY_COLORS: Record<string, string> = {
  pdf: "#d6411e",
  office: "#2459c4",
  image: "#c22f6b",
  audio: "#a8670a",
  video: "#6b3fc9",
  ai: "#0d8478",
  data: "#2f7d32",
  "3d": "#c0560c",
  sign: "#364fc7",
  invoice: "#5a7317",
  convert: "#47505e",
};

const INK = "#15171b";
const MUTED = "#5a606b";
const PAPER = "#fbfbfa";
const LINE = "#d3d3cd";
const OK = "#1b6b34";

// El icono de la web (src/app/icon.svg), dibujado aquí para no leerlo en cada imagen.
const ICON = `data:image/svg+xml;base64,${Buffer.from(
  '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="14" fill="#c9620a"/><path d="M20 14h17l9 9v27a4 4 0 0 1-4 4H20a4 4 0 0 1-4-4V18a4 4 0 0 1 4-4z" fill="#fff"/><path d="M37 14v9h9" fill="#ffe3cf"/><path d="M23 38h18M23 44h12" stroke="#c9620a" stroke-width="3" stroke-linecap="round"/></svg>',
).toString("base64")}`;

type Font = { name: string; data: Buffer; weight: 400 | 500 | 600; style: "normal" };

// Instancias fijas de las fuentes variables de la web (Satori no lee WOFF2 ni fuentes variables), en public/fonts/og, que
// la imagen de Docker ya copia. Noto Sans, al final, pone lo que no esté en el juego latino de las otras.
const FONTS: [file: string, name: string, weight: Font["weight"]][] = [
  ["og/fraunces-480.ttf", "Fraunces", 500],
  ["og/fraunces-600.ttf", "Fraunces", 600],
  ["og/inter-400.ttf", "Inter", 400],
  ["og/inter-600.ttf", "Inter", 600],
  ["NotoSans-Regular.ttf", "Noto Sans", 400],
];

let loaded: Promise<Font[]> | null = null;

function fonts(): Promise<Font[]> {
  loaded ??= Promise.all(
    FONTS.map(async ([file, name, weight]) => ({
      name,
      weight,
      style: "normal" as const,
      data: await readFile(join(process.cwd(), "public/fonts", file)),
    })),
  ).catch((error: unknown) => {
    loaded = null;
    throw error;
  });
  return loaded;
}

/** Recorta por palabras para que la descripción quepa en tres líneas. */
export function clip(text: string, max = 170): string {
  const clean = text.replace(/\s+/g, " ").trim();
  if (clean.length <= max) return clean;
  const cut = clean.slice(0, max - 1);
  return `${cut.slice(0, Math.max(cut.lastIndexOf(" "), max * 0.6)).replace(/[\s,;:.·–-]+$/, "")}…`;
}

export type OgCard = {
  site: string;
  title: string;
  description?: string;
  /** Categoría, encima del titular, en su color. */
  eyebrow?: { text: string; color: string };
  /** Línea de abajo: dónde se hace o lo gratis que es; `ok` la marca con el punto verde de las herramientas del navegador. */
  note: { text: string; ok?: boolean };
};

const mark = (style: Record<string, number>) => <div style={{ position: "absolute", background: INK, ...style }} />;

export async function ogImage(card: OgCard): Promise<ImageResponse> {
  const titleSize = card.title.length > 44 ? 58 : card.title.length > 26 ? 68 : 80;
  return new ImageResponse(
    <div
      style={{ width: "100%", height: "100%", display: "flex", padding: 40, background: PAPER, fontFamily: "Inter" }}
    >
      <div
        style={{
          flex: 1,
          display: "flex",
          flexDirection: "column",
          justifyContent: "space-between",
          position: "relative",
          border: `1.5px solid ${LINE}`,
          borderRadius: 28,
          padding: "52px 64px 48px",
        }}
      >
        {mark({ left: 20, top: 20, width: 24, height: 2 })}
        {mark({ left: 20, top: 20, width: 2, height: 24 })}
        {mark({ right: 20, top: 20, width: 24, height: 2 })}
        {mark({ right: 20, top: 20, width: 2, height: 24 })}
        {mark({ left: 20, bottom: 20, width: 24, height: 2 })}
        {mark({ left: 20, bottom: 20, width: 2, height: 24 })}
        {mark({ right: 20, bottom: 20, width: 24, height: 2 })}
        {mark({ right: 20, bottom: 20, width: 2, height: 24 })}
        <div style={{ display: "flex", alignItems: "center" }}>
          <img src={ICON} width={52} height={52} alt="" />
          <div
            style={{
              marginLeft: 16,
              fontFamily: "Fraunces",
              fontWeight: 600,
              fontSize: 32,
              color: INK,
              letterSpacing: -0.5,
            }}
          >
            {card.site}
          </div>
        </div>
        <div style={{ display: "flex", flexDirection: "column" }}>
          {card.eyebrow && (
            <div style={{ display: "flex", alignItems: "center", marginBottom: 18 }}>
              <div style={{ width: 14, height: 14, borderRadius: 3, background: card.eyebrow.color }} />
              <div
                style={{
                  marginLeft: 12,
                  fontWeight: 600,
                  fontSize: 24,
                  letterSpacing: 3,
                  textTransform: "uppercase",
                  color: card.eyebrow.color,
                }}
              >
                {card.eyebrow.text}
              </div>
            </div>
          )}
          <div
            style={{
              fontFamily: "Fraunces",
              fontWeight: 500,
              fontSize: titleSize,
              lineHeight: 1.06,
              letterSpacing: -titleSize * 0.012,
              color: INK,
              maxWidth: 1000,
            }}
          >
            {card.title}
          </div>
          {card.description && (
            <div style={{ marginTop: 22, fontSize: 28, lineHeight: 1.4, color: MUTED, maxWidth: 980 }}>
              {clip(card.description)}
            </div>
          )}
        </div>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", fontSize: 24 }}>
          <div style={{ display: "flex", alignItems: "center", fontWeight: 600, color: INK }}>
            <div
              style={{ width: 12, height: 12, borderRadius: 6, background: card.note.ok ? OK : LINE, marginRight: 12 }}
            />
            {card.note.text}
          </div>
          <div style={{ color: MUTED }}>{new URL(webUrl()).host}</div>
        </div>
      </div>
    </div>,
    { ...OG_SIZE, fonts: await fonts() },
  );
}
