"use client";

// recortar-imagen (D-447): el recuadro se dibuja, se mueve y se estira sobre la propia foto. Lo que se ve es lo que sale: el
// trozo se calcula con la misma función que lo recorta (`cropArea`). Con el teclado, sus medidas se escriben en las opciones.
import { cropArea, cropRatio, type Area, type CropRegion } from "@conversor/client-tools/cropgeometry";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";

import { CURSORS, HANDLES, between, grabbed, isInside, moved, pulled, stretch, type Corner, type Point } from "./frame";

type Drag =
  | { kind: "draw"; fixed: Point }
  | { kind: "move"; from: Point; area: Area }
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
  useEffect(() => {
    const next = URL.createObjectURL(file);
    setUrl(next);
    setImage(null);
    setFailed(false);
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
  const isWhole = (a: Area) => a.width >= image!.width && a.height >= image!.height;
  const aim = (e: React.PointerEvent): Drag => {
    const p = point(e);
    const corner = grabbed(area!, p, p.scale, handles);
    if (corner) return { kind: "side", corner, area: area! };
    if (isInside(area!, p) && !isWhole(area!)) return { kind: "move", from: p, area: area! };
    return { kind: "draw", fixed: p };
  };
  const follow = (d: Drag, p: Point): Area => {
    if (d.kind === "draw") return stretch(d.fixed, p, ratio, image!);
    if (d.kind === "move") return moved(d.area, p.x - d.from.x, p.y - d.from.y, image!);
    return pulled(d.area, d.corner, p, ratio, image!);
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
