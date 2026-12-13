"use client";

// Lienzo de crear-collage y crear-tarjeta sin Konva de entrada (como los visores 3D con three.js, D-339). Konva y
// react-konva son unos 135 KB comprimidos y una tarea larga de más de 200 ms en un móvil: la página trae solo la vista
// previa, la página dibujada en SVG con las mismas reglas que la exportación (svg.ts) y del mismo tamaño que el lienzo,
// que ya se pinta en el servidor. Konva llega con import() cuando hace falta: al poner una foto, al seleccionar algo
// (también con el teclado o desde los controles), o en cuanto el puntero o el foco llegan al lienzo o se arrastra una
// foto encima. El recuadro, su nombre, el teclado y soltar una foto funcionan igual en los dos (D-103, D-346). La
// vista previa escribe con las letras del sistema: las Noto del editor (TTF de unos 300 KB) las pide el lienzo.
import { cellAt } from "@conversor/client-tools/collage/editor";
import type { CollageDoc, CollagePage, FontKind } from "@conversor/client-tools/collage/model";
import { collageSvgParts } from "@conversor/client-tools/collage/svg";
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ComponentType } from "react";

import { isStaleBuild } from "@/lib/stale-build";

import {
  PHOTO_MIME,
  PREVIEW_FAMILY,
  STAGE_BOX_CLASS,
  stageSizeStyle,
  type CollageStageProps,
  type StagePhoto,
} from "./stage-shared";

type StageModule = typeof import("./CollageStage");
let stageModule: Promise<StageModule> | null = null;

/** Pide el lienzo de Konva una sola vez; un fallo no se queda guardado y el siguiente intento lo vuelve a pedir. */
export function preloadStage(): Promise<StageModule> {
  stageModule ??= import("./CollageStage").catch((err: unknown) => {
    stageModule = null;
    throw err;
  });
  return stageModule;
}

const esc = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const n = (v: number) => (Math.round(v * 1000) / 1000).toString();

/**
 * Avance aproximado de una letra (en mm) para el texto en curva. El lienzo mide con el canvas; aquí tiene que dar lo
 * mismo en el servidor y en el navegador (si no, el SVG no casaría al hidratar), así que es una media por tipo de letra.
 */
function approxAdvance(font: FontKind, bold: boolean, _italic: boolean, ch: string, size: number): number {
  if (ch === " ") return size * 0.26;
  const base = font === "mono" ? 0.6 : /[A-ZÁÉÍÓÚÑÜ]/.test(ch) ? 0.66 : /[iljtf.,;:'!|]/.test(ch) ? 0.3 : 0.55;
  return size * base * (bold && font !== "mono" ? 1.06 : 1);
}

/** La página como la dibuja el lienzo antes de tener fotos: fondo, huecos grises con su cruz, adornos y pies. */
function previewMarkup(doc: CollageDoc, pageIndex: number, cellLabels: string[] | undefined): string | null {
  try {
    const { defs, body } = collageSvgParts(doc, pageIndex, new Map(), {
      target: "raster",
      idPrefix: "vista-",
      family: PREVIEW_FAMILY,
      measure: approxAdvance,
      emptyCell: (_cell, index, area, outline) => {
        const cx = area.x + area.w / 2;
        const cy = area.y + area.h / 2;
        const label = cellLabels?.[index];
        return (
          outline('fill="#E5E7EB" opacity="0.85"') +
          `<path d="M${n(cx - 4)} ${n(cy)} L${n(cx + 4)} ${n(cy)} M${n(cx)} ${n(cy - 4)} L${n(cx)} ${n(cy + 4)}" fill="none" stroke="#9CA3AF" stroke-width="1"/>` +
          (label
            ? `<text x="${n(cx)}" y="${n(cy + 10)}" font-family="${PREVIEW_FAMILY.sans}" font-size="${n(Math.min(5, area.h / 6))}" text-anchor="middle" fill="#6B7280">${esc(label)}</text>`
            : "")
        );
      },
    });
    return `<defs>${defs}</defs>${body}`;
  } catch {
    // Un QR demasiado largo, por ejemplo: lo dibuja el lienzo de Konva, que avisa en su sitio.
    return null;
  }
}

function hasPhoto(doc: CollageDoc, page: CollagePage, photos: Map<string, StagePhoto>): boolean {
  const bg = page.background ?? doc.background;
  if (bg.kind === "imagen" && bg.image && photos.has(bg.image)) return true;
  return page.cells.some((c) => c.photo !== null && photos.has(c.photo));
}

/** Adorno (el de más arriba) que hay en el punto, en mm, con su giro; como al pulsarlo en el lienzo. */
function itemAt(page: CollagePage, x: number, y: number): string | null {
  for (let i = page.items.length - 1; i >= 0; i -= 1) {
    const it = page.items[i];
    const a = (-it.rotation * Math.PI) / 180;
    const dx = x - (it.x + it.w / 2);
    const dy = y - (it.y + it.h / 2);
    const u = dx * Math.cos(a) - dy * Math.sin(a);
    const v = dx * Math.sin(a) + dy * Math.cos(a);
    if (Math.abs(u) <= it.w / 2 && Math.abs(v) <= it.h / 2) return it.id;
  }
  return null;
}

function StagePreview({
  doc,
  pageIndex,
  page,
  label,
  markup,
  onSelect,
  onDropPhoto,
  onKeyDown,
  onWant,
}: CollageStageProps & { markup: string; onWant: () => void }) {
  const svg = useRef<SVGSVGElement>(null);
  const W = doc.paper.width;
  const H = doc.paper.height;
  // El punto del puntero en mm de la página.
  const at = (clientX: number, clientY: number) => {
    const r = svg.current?.getBoundingClientRect();
    if (!r || !r.width || !r.height) return null;
    return { x: ((clientX - r.left) * W) / r.width, y: ((clientY - r.top) * H) / r.height };
  };
  return (
    <div
      tabIndex={0}
      role="group"
      aria-label={label}
      data-collage-stage
      className={STAGE_BOX_CLASS}
      onKeyDown={onKeyDown}
      onFocus={onWant}
      onPointerEnter={onWant}
      onPointerDown={onWant}
      onDragEnter={onWant}
      onClick={(e) => {
        const p = at(e.clientX, e.clientY);
        if (!p || !svg.current?.contains(e.target as Node)) return;
        const id = itemAt(page, p.x, p.y);
        if (id) return onSelect({ kind: "item", id });
        const cell = cellAt(page, p.x, p.y);
        onSelect(cell >= 0 ? { kind: "cell", index: cell } : null);
      }}
      onDragOver={(e) => {
        if (e.dataTransfer.types.includes(PHOTO_MIME)) e.preventDefault();
      }}
      onDrop={(e) => {
        const id = e.dataTransfer.getData(PHOTO_MIME);
        const p = at(e.clientX, e.clientY);
        if (!id) return;
        e.preventDefault();
        onDropPhoto(id, p ? cellAt(page, p.x, p.y) : -1);
      }}
    >
      <svg
        ref={svg}
        viewBox={`0 0 ${W} ${H}`}
        className="mx-auto block shadow-md"
        style={stageSizeStyle(W, H)}
        aria-hidden="true"
        focusable="false"
        data-collage-preview={pageIndex + 1}
        dangerouslySetInnerHTML={{ __html: markup }}
      />
    </div>
  );
}

export function LazyStage(props: CollageStageProps) {
  const { doc, pageIndex, page, photos, selection, cellLabels } = props;
  const [Stage, setStage] = useState<ComponentType<CollageStageProps> | null>(null);
  const [failure, setFailure] = useState<unknown>(null);
  // Cuántas veces se ha pedido el lienzo por el puntero o el foco; tras un corte de red, el siguiente gesto lo reintenta.
  const [asked, setAsked] = useState(0);
  const loading = useRef(false);
  const holder = useRef<HTMLDivElement>(null);
  const hadFocus = useRef(false);
  const markup = useMemo(
    () => (Stage ? null : previewMarkup(doc, pageIndex, cellLabels)),
    [Stage, doc, pageIndex, cellLabels],
  );
  const needed = asked > 0 || selection !== null || markup === null || hasPhoto(doc, page, photos);

  // Una página abierta de antes de un despliegue pide un trozo que ya no existe: lo resuelve el error de la ruta (D-305).
  if (failure) throw failure;

  useEffect(() => {
    if (!needed || Stage || loading.current) return;
    loading.current = true;
    // Sin cancelar si deja de hacer falta mientras llega (se quita la selección, por ejemplo): ya está descargado.
    preloadStage().then(
      (m) => {
        loading.current = false;
        hadFocus.current = Boolean(holder.current?.contains(document.activeElement));
        setStage(() => m.CollageStage);
      },
      (err: unknown) => {
        loading.current = false;
        // Sin red se queda la vista previa y se reintenta al volver o con el siguiente gesto sobre el lienzo.
        if (navigator.onLine === false) window.addEventListener("online", () => setAsked((a) => a + 1), { once: true });
        else if (isStaleBuild(err as Error)) setFailure(err);
      },
    );
  }, [needed, Stage, asked]);

  // El foco sigue en el lienzo al cambiar la vista previa por el de Konva.
  useLayoutEffect(() => {
    if (!Stage || !hadFocus.current) return;
    hadFocus.current = false;
    holder.current?.querySelector<HTMLElement>("[data-collage-stage]")?.focus({ preventScroll: true });
  }, [Stage]);

  const want = () => {
    if (!Stage && !loading.current) setAsked((a) => a + 1);
  };

  return (
    <div ref={holder} className="contents">
      {Stage ? <Stage {...props} /> : <StagePreview {...props} markup={markup ?? ""} onWant={want} />}
    </div>
  );
}
