"use client";

// montar-pdf (A.4): varios PDF e imágenes en columnas; arrastrar páginas entre documentos; crear, girar, borrar y
// duplicar; guardar cada documento o todos en ZIP. Todo en el navegador.
import { useTranslations } from "next-intl";
import { useEffect, useMemo, useRef, useState } from "react";

import { sniffImage } from "@conversor/client-tools/sniff";

import { askViewer, askWorker, runInBrowser } from "@/lib/client-runner";
import { errorText, toolErrorParts, type ErrorParts } from "@/lib/error-text";
import { acceptOf, extOf } from "@/lib/file-name";
import type { ClientSpec } from "@/lib/registry";
import { useFocusWhenLost } from "@/lib/use-focus-when-lost";

import { FileSources } from "../extras/FileSources";
import { lockedPdf, PdfPasswordForm } from "../PdfPasswordForm";
import { PageCanvas } from "../viewer/shared";

type Rot = 0 | 90 | 180 | 270;
interface Card {
  key: string;
  file: number;
  page: number;
  rotate: Rot;
}
interface Column {
  id: string;
  name: string;
  cards: Card[];
}
interface Source {
  file: File;
  docId: string | null;
  pages: { width: number; height: number }[];
  image: string | null;
}

let seq = 0;
const uid = (p: string) => `${p}${Date.now().toString(36)}${(seq += 1)}`;
const THUMB = 110;

type Opened = { docId: string; pages: { width: number; height: number }[] };
const openPdf = (file: File, passwords: Record<string, string>) => askWorker<Opened>("__open", file, {}, passwords);

/** Lo que le pasa a una imagen elegida, con los mismos detalles que da la herramienta al guardar. */
async function imageProblem(file: File): Promise<ErrorParts | null> {
  if (!file.size) return { code: "CORRUPT_FILE", detail: `file_empty:${file.name}` };
  const head = new Uint8Array(await file.slice(0, 1024).arrayBuffer());
  if (sniffImage(head)) return null;
  if (new TextDecoder("latin1").decode(head).includes("%PDF-"))
    return { code: "UNSUPPORTED_FORMAT", detail: `wrong_type:PDF>${file.name}` };
  return { code: "CORRUPT_FILE", detail: `file_damaged:${file.name}` };
}

export function BoardEditor({ spec }: { spec: ClientSpec }) {
  const t = useTranslations("board");
  const tt = useTranslations("tool");
  const te = useTranslations("errors");
  const [sources, setSources] = useState<Source[]>([]);
  const sourcesRef = useRef<Source[]>([]);
  const [columns, setColumns] = useState<Column[]>([]);
  const [drag, setDrag] = useState<{ col: string; key: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ name: string; url: string }[] | null>(null);
  const [error, setError] = useState<ErrorParts | null>(null);
  // PDF protegidos que esperan su contraseña, uno detrás de otro (con «wrong» si la escrita no valía). Las contraseñas
  // solo viven en memoria, por nombre de archivo, y sirven también al guardar (D-17, D-330).
  const [locked, setLocked] = useState<{ file: File; wrong: boolean }[]>([]);
  const passwords = useRef<Record<string, string>>({});
  // Lo que se anuncia al lector de pantalla al cambiar una página de sitio.
  const [said, setSaid] = useState("");
  // El botón de guardar se desactiva mientras trabaja y el foco se perdía: al terminar va a la primera descarga.
  const firstResult = useFocusWhenLost<HTMLAnchorElement>(result);

  useEffect(
    () => () => {
      for (const s of sourcesRef.current) {
        if (s.docId) void askViewer("__close", { docId: s.docId }).catch(() => undefined);
        if (s.image) URL.revokeObjectURL(s.image);
      }
      // Solo al desmontar.
    },
    [],
  );

  async function addFiles(list: FileList | File[]) {
    setError(null);
    const waiting: File[] = [];
    for (const file of Array.from(list)) {
      if (!spec.inputs.includes(extOf(file.name))) continue;
      let src: Source;
      if (extOf(file.name) === "pdf") {
        try {
          const d = await openPdf(file, passwords.current);
          src = { file, docId: d.docId, pages: d.pages, image: null };
        } catch (err) {
          const parts = toolErrorParts(err, "CORRUPT_FILE");
          // Con contraseña: se pide al terminar de añadir los demás, en lugar de mandar a «Desbloquear PDF».
          if (lockedPdf(parts)?.name === file.name) waiting.push(file);
          else setError(parts);
          continue;
        }
      } else {
        // Una imagen vacía o que no lo es se avisa al elegirla, no al guardar la columna.
        const problem = await imageProblem(file);
        if (problem) {
          setError(problem);
          continue;
        }
        src = { file, docId: null, pages: [{ width: 1, height: 1 }], image: URL.createObjectURL(file) };
      }
      addSource(src);
    }
    if (waiting.length) setLocked((prev) => [...prev, ...waiting.map((file) => ({ file, wrong: false }))]);
  }

  /** Un documento abierto pasa a ser una columna con sus páginas. */
  function addSource(src: Source) {
    const fileIndex = sourcesRef.current.length;
    sourcesRef.current = [...sourcesRef.current, src];
    setSources(sourcesRef.current);
    setColumns((cols) => [
      ...cols,
      {
        id: uid("c"),
        name: src.file.name.replace(/\.[^.]+$/, ""),
        cards: src.pages.map((_, page) => ({ key: uid("p"), file: fileIndex, page, rotate: 0 as Rot })),
      },
    ]);
  }

  /** Abre el primer PDF que espera contraseña con la escrita; si no vale, lo vuelve a pedir diciéndolo. */
  async function unlockFirst(password: string) {
    const first = locked[0];
    if (!first) return;
    const tried = { ...passwords.current, [first.file.name]: password };
    try {
      const d = await openPdf(first.file, tried);
      passwords.current = tried;
      setLocked((prev) => prev.slice(1));
      addSource({ file: first.file, docId: d.docId, pages: d.pages, image: null });
    } catch (err) {
      const parts = toolErrorParts(err, "CORRUPT_FILE");
      if (lockedPdf(parts)) setLocked((prev) => [{ ...prev[0], wrong: true }, ...prev.slice(1)]);
      else {
        setLocked((prev) => prev.slice(1));
        setError(parts);
      }
    }
  }

  const update = (col: string, fn: (cards: Card[]) => Card[]) =>
    setColumns((cols) => cols.map((c) => (c.id === col ? { ...c, cards: fn(c.cards) } : c)));

  /** Nombre de una página para el lector de pantalla y los botones: el que se ve bajo la miniatura. */
  const cardName = (card: Card) => `${sources[card.file]?.file.name ?? ""} · ${card.page + 1}`;

  /**
   * Lleva el foco a un control de una página cuando React ya la ha pintado (en su nuevo sitio). Si el botón quedó
   * desactivado (la página llegó arriba o abajo del todo), al de al lado.
   */
  const focusCard = (key: string, control: string, fallback?: string) => {
    requestAnimationFrame(() => {
      const card = document.querySelector(`[data-card-key="${key}"]`);
      const wanted = card?.querySelector<HTMLElement>(`[data-control="${control}"]:not(:disabled)`);
      const other = fallback ? card?.querySelector<HTMLElement>(`[data-control="${fallback}"]:not(:disabled)`) : null;
      (wanted ?? other)?.focus();
    });
  };

  /**
   * Cambia una página de sitio dentro de su documento: arrastrar no funciona en el móvil ni con el teclado. El foco se
   * queda en la misma página y se anuncia su nuevo puesto.
   */
  const shift = (col: string, card: Card, by: -1 | 1) => {
    const cards = columns.find((c) => c.id === col)?.cards ?? [];
    const at = cards.findIndex((x) => x.key === card.key);
    const to = at + by;
    if (at < 0 || to < 0 || to >= cards.length) return;
    update(col, (cs) => {
      const next = [...cs];
      [next[at], next[to]] = [next[to], next[at]];
      return next;
    });
    setSaid(t("movedTo", { name: cardName(card), n: to + 1, count: cards.length }));
    focusCard(card.key, by < 0 ? "up" : "down", by < 0 ? "down" : "up");
  };

  function moveCard(from: { col: string; key: string }, toCol: string, beforeKey: string | null) {
    setColumns((cols) => {
      const card = cols.find((c) => c.id === from.col)?.cards.find((x) => x.key === from.key);
      if (!card) return cols;
      return cols.map((c) => {
        let cards = c.id === from.col ? c.cards.filter((x) => x.key !== from.key) : c.cards;
        if (c.id === toCol) {
          const at = beforeKey ? cards.findIndex((x) => x.key === beforeKey) : -1;
          cards = at < 0 ? [...cards, card] : [...cards.slice(0, at), card, ...cards.slice(at)];
        }
        return { ...c, cards };
      });
    });
  }

  async function save() {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const docs = columns.map((c) => ({
        name: c.name,
        pages: c.cards.map(({ file, page, rotate }) => ({ file, page, rotate })),
      }));
      const res = await runInBrowser(
        spec.slug,
        sources.map((s) => s.file),
        { docs },
        () => undefined,
        passwords.current,
      );
      setResult(
        res.outputs.map((o) => ({
          name: o.name,
          url: URL.createObjectURL(new Blob([new Uint8Array(o.bytes)], { type: o.mime })),
        })),
      );
    } catch (err) {
      setError(toolErrorParts(err));
    } finally {
      setBusy(false);
    }
  }

  const accept = useMemo(() => acceptOf(spec.inputs), [spec.inputs]);

  return (
    <div className="flex flex-col gap-4">
      <div className="card flex flex-wrap items-center gap-3 p-4">
        <label className="btn cursor-pointer">
          {tt("choose")}
          <input
            type="file"
            multiple
            accept={accept}
            className="sr-only"
            onChange={(e) => {
              if (e.target.files) void addFiles(e.target.files);
              e.target.value = "";
            }}
          />
        </label>
        <button
          type="button"
          className="btn-secondary btn"
          onClick={() =>
            setColumns((c) => [...c, { id: uid("c"), name: t("newName", { n: c.length + 1 }), cards: [] }])
          }
        >
          {t("newDoc")}
        </button>
        <p className="text-sm font-medium" style={{ color: "var(--accent-text)" }}>
          {tt("clientNotice")}
        </p>
        <FileSources accept={spec.inputs} multiple onFiles={(list) => void addFiles(list)} align="start" />
        <p className="muted w-full text-sm">{t("hint")}</p>
      </div>
      {/* Un PDF protegido pide su contraseña aquí mismo, como la plantilla común; antes mandaba a «Desbloquear PDF». */}
      {locked[0] && (
        <PdfPasswordForm
          key={locked[0].file.name}
          name={locked[0].file.name}
          wrong={locked[0].wrong}
          submitLabel={t("openLocked")}
          onSubmit={(password) => void unlockFirst(password)}
          cancelLabel={t("skipLocked")}
          onCancel={() => setLocked((prev) => prev.slice(1))}
        />
      )}
      <div className="flex gap-3 overflow-x-auto pb-2" data-board>
        {columns.map((col) => (
          <section
            key={col.id}
            className="card flex w-56 shrink-0 flex-col gap-2 p-2"
            aria-label={col.name}
            data-column={col.name}
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              if (drag) moveCard(drag, col.id, null);
              setDrag(null);
            }}
          >
            <div className="flex items-center gap-1">
              <input
                className="field text-sm"
                aria-label={t("docName")}
                value={col.name}
                onChange={(e) =>
                  setColumns((cs) => cs.map((c) => (c.id === col.id ? { ...c, name: e.target.value } : c)))
                }
              />
              <button
                type="button"
                className="btn-secondary btn px-2 py-1"
                aria-label={t("deleteDoc", { name: col.name })}
                onClick={() => setColumns((cs) => cs.filter((c) => c.id !== col.id))}
              >
                ✕
              </button>
            </div>
            <p className="muted text-xs">{t("pages", { count: col.cards.length })}</p>
            <ul className="flex min-h-24 flex-col items-center gap-2">
              {col.cards.map((card, index) => {
                const src = sources[card.file];
                const size = src?.pages[card.page] ?? { width: 1, height: 1 };
                const name = cardName(card);
                return (
                  <li
                    key={card.key}
                    draggable
                    data-card={`${src?.file.name}#${card.page + 1}`}
                    data-card-key={card.key}
                    onDragStart={() => setDrag({ col: col.id, key: card.key })}
                    onDragOver={(e) => e.preventDefault()}
                    onDrop={(e) => {
                      e.preventDefault();
                      e.stopPropagation();
                      if (drag) moveCard(drag, col.id, card.key);
                      setDrag(null);
                    }}
                    className="flex flex-col items-center gap-1 rounded border p-1"
                    style={{ borderColor: "var(--line)" }}
                  >
                    <div style={{ transform: `rotate(${card.rotate}deg)` }}>
                      {src?.docId ? (
                        <PageCanvas
                          docId={src.docId}
                          index={card.page}
                          pageWidth={size.width}
                          pageHeight={size.height}
                          cssWidth={THUMB}
                        />
                      ) : src?.image ? (
                        <img src={src.image} alt="" style={{ width: THUMB }} />
                      ) : null}
                    </div>
                    <span className="muted text-xs">
                      {src?.file.name} · {card.page + 1}
                    </span>
                    <div className="flex flex-wrap justify-center gap-1">
                      <button
                        type="button"
                        className="btn-secondary btn min-h-6 px-2 py-0.5 text-xs"
                        aria-label={t("moveUp", { name })}
                        data-control="up"
                        disabled={index === 0}
                        onClick={() => shift(col.id, card, -1)}
                      >
                        ↑
                      </button>
                      <button
                        type="button"
                        className="btn-secondary btn min-h-6 px-2 py-0.5 text-xs"
                        aria-label={t("moveDown", { name })}
                        data-control="down"
                        disabled={index === col.cards.length - 1}
                        onClick={() => shift(col.id, card, 1)}
                      >
                        ↓
                      </button>
                      <button
                        type="button"
                        className="btn-secondary btn min-h-6 px-2 py-0.5 text-xs"
                        aria-label={t("rotate", { name })}
                        onClick={() =>
                          update(col.id, (cs) =>
                            cs.map((x) => (x.key === card.key ? { ...x, rotate: ((x.rotate + 90) % 360) as Rot } : x)),
                          )
                        }
                      >
                        ⟳
                      </button>
                      <button
                        type="button"
                        className="btn-secondary btn min-h-6 px-2 py-0.5 text-xs"
                        aria-label={t("duplicate", { name })}
                        onClick={() =>
                          update(col.id, (cs) =>
                            cs.flatMap((x) => (x.key === card.key ? [x, { ...x, key: uid("p") }] : [x])),
                          )
                        }
                      >
                        ⧉
                      </button>
                      <button
                        type="button"
                        className="btn-secondary btn min-h-6 px-2 py-0.5 text-xs"
                        aria-label={t("deletePage", { name })}
                        data-control="delete"
                        onClick={() => {
                          // El foco pasa a la página siguiente (o a la anterior) en lugar de perderse.
                          const neighbour = col.cards[index + 1] ?? col.cards[index - 1];
                          update(col.id, (cs) => cs.filter((x) => x.key !== card.key));
                          setSaid(t("deleted", { name }));
                          if (neighbour) focusCard(neighbour.key, "delete");
                        }}
                      >
                        ✕
                      </button>
                      {columns.length > 1 && (
                        <select
                          className="field min-h-6 w-auto px-1 py-0 text-xs"
                          aria-label={t("moveToLabel", { name })}
                          data-control="move-to"
                          value=""
                          onChange={(e) => {
                            const target = columns.find((c) => c.id === e.target.value);
                            if (!target) return;
                            moveCard({ col: col.id, key: card.key }, target.id, null);
                            setSaid(t("movedToDoc", { name, doc: target.name }));
                            // La página sigue teniendo el foco, ahora al final del otro documento.
                            focusCard(card.key, "move-to");
                          }}
                        >
                          <option value="">{t("moveTo")}</option>
                          {columns
                            .filter((c) => c.id !== col.id)
                            .map((c) => (
                              <option key={c.id} value={c.id}>
                                {c.name}
                              </option>
                            ))}
                        </select>
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>
          </section>
        ))}
      </div>
      <p className="sr-only" role="status" data-canvas-status>
        {said}
      </p>
      {columns.length > 0 && (
        <div className="flex flex-wrap items-center gap-3">
          <button
            type="button"
            className="btn"
            disabled={busy || !columns.some((c) => c.cards.length)}
            onClick={() => void save()}
          >
            {busy ? tt("running") : t("save")}
          </button>
        </div>
      )}
      {error && (
        <p role="alert" className="card p-4 text-danger">
          {errorText(te, error.code, error.detail)}
        </p>
      )}
      {result && (
        <section className="card flex flex-col gap-2 p-4" aria-label={tt("result")}>
          {result.map((r, i) => (
            <a
              key={r.url}
              ref={i === 0 ? firstResult : undefined}
              className={r.name.endsWith(".zip") ? "btn self-start" : "btn-secondary btn self-start"}
              href={r.url}
              download={r.name}
            >
              {r.name.endsWith(".zip") ? tt("downloadAll") : tt("download")} · {r.name}
            </a>
          ))}
        </section>
      )}
    </div>
  );
}
