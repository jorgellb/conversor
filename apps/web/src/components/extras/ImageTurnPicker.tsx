"use client";

// girar-imagen (D-453): la foto se ve girada tal como va a salir, con botones que actúan sobre lo que se está viendo.
import { flipped, rotated, turnMatrix, turnedSize, type Turn } from "@conversor/client-tools/turn";
import { useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";

/** Lado mayor con el que se pinta la foto en la página. */
const SHOWN_SIDE = 1200;

export function ImageTurnPicker({
  file,
  turn,
  onChange,
}: {
  file: File;
  turn: Turn;
  onChange: (turn: { giro: string; voltear: string }) => void;
}) {
  const t = useTranslations("turnImage");
  const canvas = useRef<HTMLCanvasElement>(null);
  const [photo, setPhoto] = useState<HTMLImageElement | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const url = URL.createObjectURL(file);
    const img = new Image();
    let alive = true;
    setPhoto(null);
    setFailed(false);
    img.onload = () => alive && setPhoto(img);
    img.onerror = () => alive && setFailed(true);
    img.src = url;
    return () => {
      alive = false;
      URL.revokeObjectURL(url);
    };
  }, [file]);
  const { giro, voltear } = turn;
  useEffect(() => {
    const c = canvas.current;
    if (!photo || !c) return;
    const k = Math.min(1, SHOWN_SIDE / Math.max(photo.naturalWidth, photo.naturalHeight));
    const image = {
      width: Math.max(1, Math.round(photo.naturalWidth * k)),
      height: Math.max(1, Math.round(photo.naturalHeight * k)),
    };
    Object.assign(c, turnedSize(image, { giro, voltear }));
    const ctx = c.getContext("2d");
    if (!ctx) return;
    ctx.setTransform(...turnMatrix(image, { giro, voltear }));
    ctx.drawImage(photo, 0, 0, image.width, image.height);
  }, [photo, giro, voltear]);

  const set = (next: Turn) => onChange({ giro: String(next.giro), voltear: next.voltear });
  const actions: [string, () => Turn][] = [
    [t("left"), () => rotated(turn, -90)],
    [t("right"), () => rotated(turn, 90)],
    [t("mirror"), () => flipped(turn, "horizontal")],
    [t("upsideDown"), () => flipped(turn, "vertical")],
  ];
  return (
    <div className="flex min-w-0 flex-col gap-3">
      <div className="grid max-w-md grid-cols-2 gap-2">
        {actions.map(([label, next]) => (
          <button key={label} type="button" className="btn btn-secondary" onClick={() => set(next())}>
            {label}
          </button>
        ))}
      </div>
      {failed ? (
        <p className="muted text-sm">{t("noPreview")}</p>
      ) : (
        <div className="crop-image turn-image self-start">
          <canvas
            ref={canvas}
            role="img"
            aria-label={t("label")}
            data-turn-image
            className={photo ? undefined : "hidden"}
          />
        </div>
      )}
    </div>
  );
}
