"use client";

// censurar-imagen (D-449): las zonas se dibujan, se mueven y se estiran sobre la foto, que ya se ve tapada con las mismas
// funciones que escriben el resultado. Con el teclado: «Añadir zona», flechas para moverla y Mayús para cambiarla de tamaño.
import {
  formatZones,
  hidePixels,
  parseZones,
  zoneInside,
  type HideStyle,
  type Zone,
} from "@conversor/client-tools/hidezones";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";

import { CURSORS, HANDLES, between, grabbed, isInside, moved, pulled, stretch, type Corner, type Point } from "./frame";

/** Lado mayor con el que se pinta la foto en la página. */
const SHOWN_SIDE = 1600;

type Drag =
  | { kind: "draw"; fixed: Point }
  | { kind: "move"; from: Point; index: number; zone: Zone }
  | { kind: "side"; corner: Corner; index: number; zone: Zone };

const rgb = (hex: string): [number, number, number] => {
  const n = parseInt(/^#([0-9a-f]{6})$/i.exec(hex)?.[1] ?? "0", 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
};

export function ImageZonesPicker({
  file,
  zones: text,
  style,
  color,
  onChange,
}: {
  file: File;
  zones: string;
  style: HideStyle;
  color: string;
  onChange: (zones: string) => void;
}) {
  const t = useTranslations("zonesImage");
  const locale = useLocale();
  const box = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [photo, setPhoto] = useState<HTMLImageElement | null>(null);
  const [failed, setFailed] = useState(false);
  const [selected, setSelected] = useState(-1);
  const [drag, setDrag] = useState<Drag | null>(null);
  const [draft, setDraft] = useState<Zone | null>(null);
  const [cursor, setCursor] = useState("crosshair");
  /** Al dibujar, mover o añadir una zona, el teclado pasa a ella: así Supr y las flechas funcionan al momento. */
  const toFocus = useRef(false);
  const addButton = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const url = URL.createObjectURL(file);
    const img = new Image();
    let alive = true;
    setPhoto(null);
    setFailed(false);
    setSelected(-1);
    img.onload = () => alive && setPhoto(img);
    img.onerror = () => alive && setFailed(true);
    img.src = url;
    return () => {
      alive = false;
      URL.revokeObjectURL(url);
    };
  }, [file]);

  const image = photo && { width: photo.naturalWidth, height: photo.naturalHeight };
  const saved = parseZones(text) ?? [];
  const index = drag ? (drag.kind === "draw" ? saved.length : drag.index) : selected;
  const zones = draft ? Object.assign([...saved], { [index]: draft }) : saved;
  const current = zones[index];
  const key = `${formatZones(zones)}|${style}|${color}`;

  useEffect(() => {
    if (!photo || !canvas.current) return;
    const k = Math.min(1, SHOWN_SIDE / Math.max(photo.naturalWidth, photo.naturalHeight));
    const c = canvas.current;
    const size = {
      width: Math.max(1, Math.round(photo.naturalWidth * k)),
      height: Math.max(1, Math.round(photo.naturalHeight * k)),
    };
    if (c.width !== size.width || c.height !== size.height) Object.assign(c, size);
    const ctx = c.getContext("2d", { willReadFrequently: true });
    if (!ctx) return;
    ctx.clearRect(0, 0, c.width, c.height);
    ctx.drawImage(photo, 0, 0, c.width, c.height);
    // Las zonas se leen del original, no de lo ya tapado: así se ve igual que en el resultado.
    const covered = zones.flatMap((z) => {
      const at = zoneInside({ x: z.x * k, y: z.y * k, width: z.width * k, height: z.height * k }, c);
      if (!at) return [];
      const px = ctx.getImageData(at.x, at.y, at.width, at.height);
      hidePixels(px, style, rgb(color));
      return [{ at, px }];
    });
    for (const { at, px } of covered) ctx.putImageData(px, at.x, at.y);
    // `key` resume las zonas, el estilo y el color.
    // oxlint-disable-next-line react-hooks/exhaustive-deps
  }, [photo, key]);

  useEffect(() => {
    if (!toFocus.current || drag) return;
    toFocus.current = false;
    box.current?.querySelectorAll<HTMLElement>("[data-zone]")[selected]?.focus({ preventScroll: true });
  }, [key, selected, drag]);

  if (failed) return <p className="muted text-sm">{t("noPreview")}</p>;
  const pct = (n: number, of: number) => `${(n / of) * 100}%`;
  const point = (e: React.PointerEvent) => {
    const r = box.current!.getBoundingClientRect();
    const scale = image!.width / r.width;
    return {
      x: between((e.clientX - r.left) * scale, 0, image!.width),
      y: between((e.clientY - r.top) * scale, 0, image!.height),
      scale,
    };
  };
  const aim = (e: React.PointerEvent): Drag => {
    const p = point(e);
    // Primero, la marcada, que es la que enseña sus tiradores; después, la de más arriba.
    if (current) {
      const corner = grabbed(current, p, p.scale);
      if (corner) return { kind: "side", corner, index, zone: current };
    }
    const hit = current && isInside(current, p) ? index : saved.findLastIndex((z) => isInside(z, p));
    return hit >= 0 ? { kind: "move", from: p, index: hit, zone: saved[hit] } : { kind: "draw", fixed: p };
  };
  const follow = (d: Drag, p: Point): Zone => {
    if (d.kind === "draw") return stretch(d.fixed, p, null, image!);
    if (d.kind === "move") return moved(d.zone, p.x - d.from.x, p.y - d.from.y, image!);
    return pulled(d.zone, d.corner, p, null, image!);
  };
  const put = (at: number, zone: Zone) => {
    const x = Math.round(between(zone.x, 0, image!.width - 1));
    const y = Math.round(between(zone.y, 0, image!.height - 1));
    const width = between(Math.round(zone.width), 1, image!.width - x);
    const height = between(Math.round(zone.height), 1, image!.height - y);
    toFocus.current = true;
    onChange(formatZones(Object.assign([...saved], { [at]: { x, y, width, height } })));
    setSelected(at);
  };
  const remove = (at: number) => {
    onChange(formatZones(saved.filter((_, i) => i !== at)));
    setSelected(-1);
    addButton.current?.focus({ preventScroll: true });
  };
  const add = () => {
    const width = image!.width / 4;
    const height = image!.height / 8;
    // Cada una un poco más abajo, para que no queden una encima de otra.
    const shift = (saved.length % 5) * height;
    put(saved.length, { x: (image!.width - width) / 2, y: height + shift, width, height });
  };
  const onKeyDown = (e: React.KeyboardEvent, at: number) => {
    const zone = saved[at];
    if (e.key === "Delete" || e.key === "Backspace") {
      e.preventDefault();
      remove(at);
      return;
    }
    const by = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
    if (!by) return;
    e.preventDefault();
    const step = Math.max(1, Math.round(image!.width / 100));
    const [dx, dy] = by.map((n) => n * step);
    put(
      at,
      e.shiftKey
        ? { ...zone, width: Math.max(step, zone.width + dx), height: Math.max(step, zone.height + dy) }
        : moved(zone, dx, dy, image!),
    );
  };
  const n = (v: number) => Math.round(v).toLocaleString(locale);

  return (
    <div className="flex min-w-0 flex-col gap-2">
      <p className="muted text-sm">{t("hint")}</p>
      <div
        ref={box}
        className="crop-image relative touch-none select-none self-start"
        style={{ cursor: drag ? undefined : cursor }}
        data-zones-image
        role="group"
        aria-label={t("label")}
        onPointerDown={(e) => {
          if (!image || !e.isPrimary || e.button > 0) return;
          e.currentTarget.setPointerCapture(e.pointerId);
          const next = aim(e);
          if (next.kind !== "draw") setSelected(next.index);
          setDrag(next);
        }}
        onPointerMove={(e) => {
          if (!image) return;
          if (drag) return setDraft(follow(drag, point(e)));
          const next = aim(e);
          setCursor(next.kind === "side" ? CURSORS[String(next.corner)] : next.kind === "move" ? "move" : "crosshair");
        }}
        onPointerUp={(e) => {
          if (drag && draft) {
            const { scale } = point(e);
            // Un toque sin arrastrar no deja una zona de un píxel; quita la marca de la que la tuviera.
            if (draft.width >= 4 * scale && draft.height >= 4 * scale) put(index, draft);
          } else if (drag?.kind === "draw") setSelected(-1);
          else toFocus.current = true;
          setDrag(null);
          setDraft(null);
        }}
        onPointerCancel={() => {
          setDrag(null);
          setDraft(null);
        }}
      >
        <canvas ref={canvas} className={photo ? undefined : "hidden"} />
        {image &&
          zones.map((zone, i) => (
            <button
              key={i}
              type="button"
              className="zone-image-area"
              data-zone
              aria-pressed={i === index}
              aria-label={t("zone", { n: i + 1, w: n(zone.width), h: n(zone.height) })}
              style={{
                left: pct(zone.x, image.width),
                top: pct(zone.y, image.height),
                width: pct(zone.width, image.width),
                height: pct(zone.height, image.height),
              }}
              onFocus={() => setSelected(i)}
              onKeyDown={(e) => onKeyDown(e, i)}
            >
              {i === index &&
                HANDLES.map(([x, y]) => (
                  <span
                    key={`${x},${y}`}
                    className="crop-image-handle"
                    style={{ left: `${(x + 1) * 50}%`, top: `${(y + 1) * 50}%` }}
                  />
                ))}
            </button>
          ))}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <button ref={addButton} type="button" className="btn btn-secondary" disabled={!image} onClick={add}>
          {t("add")}
        </button>
        <button
          type="button"
          className="btn btn-secondary"
          disabled={!saved[selected]}
          onClick={() => remove(selected)}
        >
          {t("remove")}
        </button>
        <p className="muted text-sm" role="status">
          {image ? t("count", { n: saved.length }) : t("loading")}
        </p>
      </div>
    </div>
  );
}
