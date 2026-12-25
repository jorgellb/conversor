"use client";

// recortar-imagen (D-447): el recuadro se dibuja, se mueve y se estira sobre la propia foto. Lo que se ve es lo que sale: el
// trozo se calcula con la misma función que lo recorta (`cropArea`). Con el teclado, sus medidas se escriben en las opciones.
import { cropArea, cropRatio, type Area, type CropRegion } from "@conversor/client-tools/cropgeometry";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";

type Corner = readonly [-1 | 0 | 1, -1 | 0 | 1];
const HANDLES: Corner[] = [
  [-1, -1],
  [0, -1],
  [1, -1],
  [1, 0],
  [1, 1],
  [0, 1],
  [-1, 1],
  [-1, 0],
];
/** Lo que cuenta como dar en un tirador, en píxeles de pantalla: un dedo no acierta en menos. */
const REACH = 22;
const CURSORS: Record<string, string> = {
  "-1,-1": "nwse-resize",
  "1,1": "nwse-resize",
  "1,-1": "nesw-resize",
  "-1,1": "nesw-resize",
  "0,-1": "ns-resize",
  "0,1": "ns-resize",
  "1,0": "ew-resize",
  "-1,0": "ew-resize",
};

const between = (n: number, low: number, high: number) => Math.min(high, Math.max(low, n));

/** El recuadro entre un punto fijo y el puntero, con su proporción si la tiene y sin salirse de la imagen. */
export function stretch(
  fixed: { x: number; y: number },
  to: { x: number; y: number },
  ratio: number | null,
  image: { width: number; height: number },
): Area {
  const right = to.x >= fixed.x;
  const down = to.y >= fixed.y;
  const roomX = right ? image.width - fixed.x : fixed.x;
  const roomY = down ? image.height - fixed.y : fixed.y;
  let width = Math.min(Math.abs(to.x - fixed.x), roomX);
  let height = Math.min(Math.abs(to.y - fixed.y), roomY);
  if (ratio) {
    width = Math.min(Math.max(width, height * ratio), roomX, roomY * ratio);
    height = width / ratio;
  }
  return { x: right ? fixed.x : fixed.x - width, y: down ? fixed.y : fixed.y - height, width, height };
}

type Drag =
  | { kind: "draw"; fixed: { x: number; y: number } }
  | { kind: "move"; from: { x: number; y: number }; area: Area }
  | { kind: "side"; corner: Corner; area: Area };

export function ImageCropPicker({
  file,
  region,
  onChange,
}: {
  file: File;
  region: CropRegion;
  onChange: (r: Pick<CropRegion, "izquierda" | "superior" | "ancho" | "alto">) => void;
}) {
  const t = useTranslations("cropImage");
  const locale = useLocale();
  const box = useRef<HTMLDivElement>(null);
  const [url, setUrl] = useState<string | null>(null);
  const [image, setImage] = useState<{ width: number; height: number } | null>(null);
  const [failed, setFailed] = useState(false);
  const [drag, setDrag] = useState<Drag | null>(null);
  const [draft, setDraft] = useState<Area | null>(null);
  const [cursor, setCursor] = useState("crosshair");
  const shownFile = useRef(file);
  const reset = useRef(onChange);
  useEffect(() => {
    reset.current = onChange;
  });
  useEffect(() => {
    const next = URL.createObjectURL(file);
    setUrl(next);
    setImage(null);
    setFailed(false);
    // Otra foto: el trozo elegido era de la anterior.
    if (shownFile.current !== file) reset.current({ izquierda: 0, superior: 0, ancho: 0, alto: 0 });
    shownFile.current = file;
    return () => URL.revokeObjectURL(next);
  }, [file]);

  if (failed) return <p className="muted text-sm">{t("noPreview")}</p>;
  const area = image && (draft ?? cropArea(image, region));
  const ratio = image && cropRatio(region.proporcion, image);
  const pct = (n: number, of: number) => `${(n / of) * 100}%`;

  /** Del puntero a píxeles de la foto, y cuántos hay en uno de la pantalla. */
  const point = (e: React.PointerEvent) => {
    const r = box.current!.getBoundingClientRect();
    const scale = image!.width / r.width;
    return {
      x: between((e.clientX - r.left) * scale, 0, image!.width),
      y: between((e.clientY - r.top) * scale, 0, image!.height),
      scale,
    };
  };
  const handles = ratio ? HANDLES.filter(([x, y]) => x && y) : HANDLES;
  const at = (a: Area, [x, y]: Corner) => ({
    x: a.x + (a.width * (x + 1)) / 2,
    y: a.y + (a.height * (y + 1)) / 2,
  });
  const inside = (a: Area, p: { x: number; y: number }) =>
    p.x > a.x && p.x < a.x + a.width && p.y > a.y && p.y < a.y + a.height;
  const isWhole = (a: Area) => a.width >= image!.width && a.height >= image!.height;
  const aim = (e: React.PointerEvent): Drag => {
    const p = point(e);
    const near = handles
      .map((corner) => ({ corner, d: Math.hypot(at(area!, corner).x - p.x, at(area!, corner).y - p.y) }))
      .sort((a, b) => a.d - b.d)[0];
    // En un recuadro pequeño los tiradores no pueden comerse el centro, que es de donde se mueve.
    const reach = Math.min(REACH * p.scale, Math.max(6 * p.scale, Math.min(area!.width, area!.height) / 3));
    if (near.d <= reach) return { kind: "side", corner: near.corner, area: area! };
    if (inside(area!, p) && !isWhole(area!)) return { kind: "move", from: p, area: area! };
    return { kind: "draw", fixed: p };
  };
  const follow = (d: Drag, p: { x: number; y: number }): Area => {
    if (d.kind === "draw") return stretch(d.fixed, p, ratio, image!);
    if (d.kind === "move")
      return {
        ...d.area,
        x: between(d.area.x + p.x - d.from.x, 0, image!.width - d.area.width),
        y: between(d.area.y + p.y - d.from.y, 0, image!.height - d.area.height),
      };
    const [cx, cy] = d.corner;
    const fixed = at(d.area, [-cx as -1 | 0 | 1, -cy as -1 | 0 | 1]);
    if (cx && cy) return stretch(fixed, p, ratio, image!);
    // Un lado: la otra medida no cambia.
    const side = stretch(cx ? { x: fixed.x, y: d.area.y } : { x: d.area.x, y: fixed.y }, p, null, image!);
    return cx ? { ...d.area, x: side.x, width: side.width } : { ...d.area, y: side.y, height: side.height };
  };
  const commit = (a: Area) => {
    const x = Math.round(a.x);
    const y = Math.round(a.y);
    onChange({
      izquierda: x,
      superior: y,
      ancho: between(Math.round(a.width), 1, image!.width - x),
      alto: between(Math.round(a.height), 1, image!.height - y),
    });
  };
  const n = (v: number) => Math.round(v).toLocaleString(locale);

  return (
    <div className="flex min-w-0 flex-col gap-2">
      <p className="muted text-sm">{t("hint")}</p>
      <div
        ref={box}
        className="crop-image relative touch-none select-none self-start"
        style={{ cursor: drag ? undefined : cursor }}
        data-crop-image
        role="img"
        aria-label={t("label")}
        onPointerDown={(e) => {
          if (!area || !e.isPrimary || e.button > 0) return;
          e.currentTarget.setPointerCapture(e.pointerId);
          setDrag(aim(e));
        }}
        onPointerMove={(e) => {
          if (!area) return;
          if (drag) return setDraft(follow(drag, point(e)));
          const next = aim(e);
          setCursor(next.kind === "side" ? CURSORS[String(next.corner)] : next.kind === "move" ? "move" : "crosshair");
        }}
        onPointerUp={(e) => {
          if (drag && draft) {
            const { scale } = point(e);
            // Un toque sin arrastrar no borra el recuadro.
            if (draft.width >= 4 * scale && draft.height >= 4 * scale) commit(draft);
          }
          setDrag(null);
          setDraft(null);
        }}
        onPointerCancel={() => {
          setDrag(null);
          setDraft(null);
        }}
      >
        {url && (
          <img
            src={url}
            alt=""
            draggable={false}
            onLoad={(e) => setImage({ width: e.currentTarget.naturalWidth, height: e.currentTarget.naturalHeight })}
            onError={() => setFailed(true)}
          />
        )}
        {area && image && (
          <div
            className="crop-image-area"
            data-crop-area
            style={{
              left: pct(area.x, image.width),
              top: pct(area.y, image.height),
              width: pct(area.width, image.width),
              height: pct(area.height, image.height),
            }}
          >
            {handles.map(([x, y]) => (
              <span
                key={`${x},${y}`}
                className="crop-image-handle"
                style={{ left: `${(x + 1) * 50}%`, top: `${(y + 1) * 50}%` }}
              />
            ))}
          </div>
        )}
      </div>
      <p className="muted text-sm tabular-nums" role="status">
        {area && image
          ? t("size", { w: n(area.width), h: n(area.height), tw: n(image.width), th: n(image.height) })
          : t("loading")}
      </p>
    </div>
  );
}
