// Lo que comparten el lienzo de Konva (CollageStage), su vista previa sin Konva (StagePreview) y las vistas de
// crear-collage y crear-tarjeta. Va aparte para que importar una constante o un tipo no traiga Konva a la página.
import type { PageMeta } from "@conversor/client-tools/collage/editor";
import type { CollageDoc, CollagePage } from "@conversor/client-tools/collage/model";
import type { KeyboardEvent } from "react";

export type Selection = { kind: "cell"; index: number } | { kind: "item"; id: string } | null;

export interface StagePhoto {
  bitmap: ImageBitmap | HTMLCanvasElement;
  width: number;
  height: number;
}

export interface CollageStageProps {
  doc: CollageDoc;
  pageIndex: number;
  page: CollagePage;
  /** Rótulo de las celdas vacías (ID-1: «Anverso» y «Reverso»). */
  cellLabels?: string[];
  meta: PageMeta;
  photos: Map<string, StagePhoto>;
  selection: Selection;
  /** En las plantillas libres, arrastrar dentro de la celda seleccionada encuadra la foto en lugar de moverla. */
  panMode: boolean;
  label: string;
  onSelect: (selection: Selection) => void;
  /** `key` agrupa en el historial los cambios seguidos del mismo gesto. */
  onChange: (page: CollagePage, key?: string) => void;
  onDropPhoto: (id: string, cellIndex: number) => void;
  onKeyDown: (event: KeyboardEvent<HTMLDivElement>) => void;
}

export const PHOTO_MIME = "application/x-collage-photo";

/** Fuentes del lienzo: las Noto que se incrustan al exportar. Las pide el lienzo de Konva, solo las que usa la página. */
export const STAGE_FAMILY = { sans: "NotoSansEditor", serif: "NotoSerifEditor", mono: "NotoMonoEditor" } as const;

/**
 * Letras de la vista previa (y de respaldo del lienzo mientras llegan las Noto): las del sistema, que no se descargan.
 * Con las del editor, el navegador pedía al abrir la página sus TTF, unos 300 KB cada una (hasta 2,4 MB en la tarjeta).
 */
export const PREVIEW_FAMILY = {
  sans: "'Noto Sans', sans-serif",
  serif: "'Noto Serif', serif",
  mono: "'Noto Sans Mono', monospace",
} as const;

/** Recuadro del lienzo: el de Konva y el de la vista previa son el mismo, para que al cambiar uno por otro nada se mueva. */
export const STAGE_BOX_CLASS =
  "w-full overflow-hidden rounded bg-[color:var(--line)] p-3 outline-none focus-visible:ring-2 focus-visible:ring-[color:var(--accent)]";

/** Margen interior del recuadro (`p-3` a cada lado): lo que se resta de su ancho para ver cuánto cabe la página. */
const STAGE_PADDING = 24;

/**
 * Escala px/mm del lienzo: la página entera cabe en el ancho disponible y en el 78 % del alto de la ventana. La vista
 * previa hace la misma cuenta en CSS (`stageSizeStyle`), para que al llegar Konva el lienzo ocupe lo mismo.
 */
export function stageScale(clientWidth: number, innerHeight: number, W: number, H: number): number {
  const width = Math.max(200, (clientWidth || 600) - STAGE_PADDING);
  const height = Math.max(320, innerHeight * 0.78);
  return Math.max(0.5, Math.min(width / W, height / H));
}

/** `stageScale` en CSS (el ancho del recuadro aún no se sabe en el servidor); el alto sale de la proporción de la página. */
export function stageSizeStyle(W: number, H: number): { width: string; aspectRatio: string } {
  const ratio = Math.round((W / H) * 1e5) / 1e5;
  return {
    width: `max(${W / 2}px, min(max(200px, 100%), calc(max(320px, 78dvh) * ${ratio})))`,
    aspectRatio: `${W} / ${H}`,
  };
}
