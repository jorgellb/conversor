"use client";

// dividir-imagen (D-462): la foto con los cortes dibujados encima, los mismos que va a hacer la herramienta.
import { splitCount, splitCuts, type SplitGrid } from "@conversor/client-tools/splitgeometry";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState } from "react";

/** Con más cortes que estos, las rayas taparían la foto. */
const MOST_DRAWN = 1000;

export function ImageSplitPreview({ file, grid }: { file: File; grid: SplitGrid }) {
  const t = useTranslations("splitImage");
  const locale = useLocale();
  const [url, setUrl] = useState<string | null>(null);
  const [size, setSize] = useState<{ width: number; height: number } | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const next = URL.createObjectURL(file);
    setUrl(next);
    setSize(null);
    setFailed(false);
    return () => URL.revokeObjectURL(next);
  }, [file]);
  if (failed) return <p className="muted text-sm">{t("noPreview")}</p>;
  if (!url) return <div className="crop-image-wait" />;
  const cuts = size && splitCuts(size, grid);
  const count = cuts ? splitCount(cuts) : 0;
  const number = (n: number) => n.toLocaleString(locale);
  let lines = "";
  if (cuts && count <= MOST_DRAWN) {
    const [left, right] = [cuts.xs[0], cuts.xs.at(-1)!];
    const [top, bottom] = [cuts.ys[0], cuts.ys.at(-1)!];
    lines =
      cuts.xs.map((x) => `M${x} ${top}V${bottom}`).join("") + cuts.ys.map((y) => `M${left} ${y}H${right}`).join("");
  }
  return (
    <div className="flex min-w-0 flex-col gap-2">
      <div className="crop-image split-image self-start">
        <img
          src={url}
          alt={t("label")}
          onLoad={(e) => setSize({ width: e.currentTarget.naturalWidth, height: e.currentTarget.naturalHeight })}
          onError={() => setFailed(true)}
        />
        {size && cuts && (
          <svg viewBox={`0 0 ${size.width} ${size.height}`} preserveAspectRatio="none" aria-hidden data-split-lines>
            <path
              className="split-image-out"
              fillRule="evenodd"
              d={`M0 0H${size.width}V${size.height}H0ZM${cuts.xs[0]} ${cuts.ys[0]}H${cuts.xs.at(-1)}V${cuts.ys.at(-1)}H${cuts.xs[0]}Z`}
            />
            <path className="split-image-dark" d={lines} />
            <path className="split-image-light" d={lines} />
          </svg>
        )}
      </div>
      {cuts && (
        <p className="muted text-sm" role="status">
          {t("count", {
            count,
            width: number(cuts.xs[1] - cuts.xs[0]),
            height: number(cuts.ys[1] - cuts.ys[0]),
          })}
        </p>
      )}
    </div>
  );
}
