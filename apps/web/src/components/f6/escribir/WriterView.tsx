"use client";

// escribir-pdf (A.1, F6-O1, D-234): editor de documentos con TipTap (solo paquetes MIT del registro público de npm) en la
// página. El PDF lo hace el servidor (Gotenberg, con índice en dos pasadas) y aquí se le añaden los campos rellenables
// con pdf-lib; Word (docx) y Markdown se generan en el navegador. Borrador y versiones en IndexedDB.
//
// La vista se pinta en el servidor con la barra, el panel y la hoja vacía; el editor (WriterEngine, con TipTap y
// ProseMirror) llega con import() por partes al quedar ociosa la página o al primer gesto sobre la hoja o la barra, y
// sustituye a la hoja vacía sin mover nada. Lo que se pulse o se escriba mientras llega se aplica al llegar.
import "katex/dist/katex.min.css";
import "./writer.css";

import type { Editor } from "@tiptap/react";
import { useLocale, useTranslations } from "next-intl";
import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from "react";

import { ApiError } from "@/lib/api-client";
import { detailText, toolErrorParts } from "@/lib/error-text";
import { deleteVersion, listVersions, loadDraft, saveDraft, saveVersion, type SavedDoc } from "@/lib/escribir/drafts";
import { OPEN_ACCEPT, OpenError, htmlFromFile } from "@/lib/escribir/open";
import { PAPER_MM, plainText, type PageOptions, type PMNode } from "@/lib/escribir/model";
import { TEMPLATE_KEYS, template, type TemplateKey } from "@/lib/escribir/templates";
import type { Recipients } from "@conversor/client-tools/tarjeta/model";
import { identityToken } from "@/lib/identity";
import { recordUse, rememberedOptions, rememberOptions } from "@/lib/prefs";
import type { ClientSpec } from "@/lib/registry";
import { getConfig } from "@/lib/runtime";
import { useStickyScrollPadding } from "@/lib/sticky-bar";
import { runServerJob, type Phase } from "@/lib/server-job";

import { FileField } from "../../FileField";
import { OptionsForm, defaultsOf } from "../../OptionsForm";
import { solveTurnstile } from "../../turnstile";
import { loadWriterEngine } from "./engine-load";
import type { WriterEngine } from "./WriterEngine";

const FONTS = [
  ["", "default"],
  ['"Noto Serif", serif', "Noto Serif"],
  ['"Noto Sans", sans-serif', "Noto Sans"],
  ['"Noto Sans Mono", monospace', "Noto Sans Mono"],
  ['"Liberation Serif", "Times New Roman", serif', "Times"],
  ['"Liberation Sans", Arial, sans-serif', "Arial"],
] as const;
const SIZES = ["", "9pt", "10pt", "11pt", "12pt", "14pt", "16pt", "18pt", "24pt", "32pt"];
const SPECIAL = [
  "—",
  "–",
  "…",
  "«",
  "»",
  "“",
  "”",
  "¿",
  "¡",
  "€",
  "£",
  "$",
  "©",
  "®",
  "™",
  "°",
  "±",
  "×",
  "÷",
  "≠",
  "≤",
  "≥",
  "≈",
  "∞",
  "→",
  "←",
  "↑",
  "↓",
  "✓",
  "✗",
  "★",
  "♥",
  "§",
  "¶",
  "†",
  "‰",
  "½",
  "¼",
  "¾",
  "²",
  "³",
  "µ",
  "Ω",
  "π",
  "α",
  "β",
  "Δ",
];
const EMOJI = [
  "😀",
  "😊",
  "😉",
  "😍",
  "🤔",
  "😢",
  "👍",
  "👏",
  "🙏",
  "🎉",
  "🎂",
  "🎁",
  "❤️",
  "⭐",
  "🔥",
  "✅",
  "❌",
  "⚠️",
  "📌",
  "📎",
  "📅",
  "📞",
  "✉️",
  "💡",
  "🚀",
  "🌱",
  "☀️",
  "🌧️",
  "🏠",
  "🚗",
];
const MAX_IMAGE_SIDE = 1600;
const IDLE_STATE = {
  bold: false,
  italic: false,
  underline: false,
  strike: false,
  sub: false,
  sup: false,
  bullet: false,
  ordered: false,
  task: false,
  table: false,
  link: false,
  quote: false,
  code: false,
  align: "left" as "left" | "center" | "right" | "justify",
  block: "p",
  font: "",
  size: "",
  color: "#111827",
  canUndo: false,
  canRedo: false,
  words: 0,
};
const MM_PX = 96 / 25.4;

type ToolState = typeof IDLE_STATE;
type Align = ToolState["align"];

/** Lo que la barra enseña pulsado o desactivado, leído del editor en cada transacción. */
function readToolState(e: Editor): ToolState {
  return {
    bold: e.isActive("bold"),
    italic: e.isActive("italic"),
    underline: e.isActive("underline"),
    strike: e.isActive("strike"),
    sub: e.isActive("subscript"),
    sup: e.isActive("superscript"),
    bullet: e.isActive("bulletList"),
    ordered: e.isActive("orderedList"),
    task: e.isActive("taskList"),
    table: e.isActive("table"),
    link: e.isActive("link"),
    quote: e.isActive("blockquote"),
    code: e.isActive("codeBlock"),
    align: ((["left", "center", "right", "justify"] as const).find((a) => e.isActive({ textAlign: a })) ??
      "left") as Align,
    block: e.isActive("heading", { level: 1 })
      ? "h1"
      : e.isActive("heading", { level: 2 })
        ? "h2"
        : e.isActive("heading", { level: 3 })
          ? "h3"
          : "p",
    font: String(e.getAttributes("textStyle").fontFamily ?? ""),
    size: String(e.getAttributes("textStyle").fontSize ?? ""),
    color: String(e.getAttributes("textStyle").color ?? "#111827"),
    canUndo: e.can().undo(),
    canRedo: e.can().redo(),
    words: e.storage.characterCount?.words?.() ?? 0,
  };
}

const sameState = (a: ToolState, b: ToolState) =>
  (Object.keys(a) as (keyof ToolState)[]).every((k) => Object.is(a[k], b[k]));

type Busy =
  | { kind: "idle" }
  | { kind: "running"; what: "pdf" | "preview" | "docx" | "md" | "odt" | "open" | "merge"; phase?: Phase }
  | { kind: "error"; message: string };

type Recognition = {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  start(): void;
  stop(): void;
  onresult:
    | ((e: { resultIndex: number; results: ArrayLike<{ isFinal: boolean; 0: { transcript: string } }> }) => void)
    | null;
  onend: (() => void) | null;
  onerror: (() => void) | null;
};

async function imageToDataUrl(file: File): Promise<string> {
  const bitmap = await createImageBitmap(file);
  const scale = Math.min(1, MAX_IMAGE_SIDE / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(bitmap.width * scale));
  canvas.height = Math.max(1, Math.round(bitmap.height * scale));
  canvas.getContext("2d")!.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();
  const png = file.type === "image/png" || file.type === "image/gif" || file.type === "image/webp";
  return canvas.toDataURL(png ? "image/png" : "image/jpeg", 0.9);
}

function download(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

function Tool({
  label,
  active,
  disabled,
  onClick,
  children,
  data,
  unavailable = false,
}: {
  label: string;
  active?: boolean;
  disabled?: boolean;
  onClick: () => void;
  children: React.ReactNode;
  data?: string;
  /** El navegador no lo tiene: invisible y fuera del orden del foco, pero ocupando su sitio. */
  unavailable?: boolean;
}) {
  return (
    <button
      type="button"
      title={label}
      aria-label={label}
      aria-pressed={active === undefined ? undefined : active}
      aria-hidden={unavailable || undefined}
      disabled={disabled || unavailable}
      data-tool={data}
      className={`min-w-7 rounded px-2 py-1 text-sm ${active ? "bg-[color:var(--accent-soft)] text-[color:var(--accent-text)]" : "hover:bg-[color:var(--card-2)]"} disabled:opacity-40 ${unavailable ? "invisible" : ""}`}
      onMouseDown={(e) => e.preventDefault()}
      onClick={onClick}
    >
      {/* El signo es un dibujo, no el nombre del botón («x²» no es «Superíndice»): va fuera del texto de la página. */}
      {typeof children === "string" ? (
        <span aria-hidden="true" className="tool-glyph" data-glyph={children} />
      ) : (
        children
      )}
    </button>
  );
}

export function WriterView({ spec }: { spec: ClientSpec }) {
  const t = useTranslations("escribir");
  const te = useTranslations("errors");
  const locale = useLocale() as "es" | "en";
  const properties = spec.schema.properties;
  const [values, setValues] = useState<Record<string, unknown>>(() => ({ ...defaultsOf(properties), idioma: locale }));
  const [letterhead, setLetterhead] = useState<File | null>(null);
  const [busy, setBusy] = useState<Busy>({ kind: "idle" });
  const [preview, setPreview] = useState<string | null>(null);
  // En el móvil la hoja se ajusta al ancho de la pantalla; «Ver como página» la deja a su tamaño real (writer.css).
  const [fitScreen, setFitScreen] = useState(true);
  const [status, setStatus] = useState("");
  const [saved, setSaved] = useState<number | null>(null);
  const [versions, setVersions] = useState<SavedDoc[]>([]);
  const [panel, setPanel] = useState<null | "chars" | "find" | "link" | "math" | "note" | "field">(null);
  const [find, setFind] = useState({ text: "", replace: "", caseSensitive: false });
  const [linkUrl, setLinkUrl] = useState("");
  const [mathText, setMathText] = useState({ latex: "", block: false });
  const [noteText, setNoteText] = useState("");
  const [fieldAttrs, setFieldAttrs] = useState<{ tipo: "texto" | "casilla" | "fecha"; nombre: string; ancho: number }>({
    tipo: "texto",
    nombre: "",
    ancho: 50,
  });
  const imageInput = useRef<HTMLInputElement>(null);
  const openInput = useRef<HTMLInputElement>(null);
  const listInput = useRef<HTMLInputElement>(null);
  const [recipients, setRecipients] = useState<Recipients | null>(null);
  const [mergeMode, setMergeMode] = useState<"zip" | "uno">("zip");
  const [nameColumn, setNameColumn] = useState(0);
  const [listening, setListening] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const speechNotice = useRef(false);
  const recognition = useRef<Recognition | null>(null);
  // Dictado y lectura en voz alta: en el servidor no se sabe si el navegador los tiene. Los botones se pintan como en
  // Chrome y Safari, que tienen los dos, y si falta alguno se vuelve invisible en su sitio (sin mover la barra).
  const [speech, setSpeech] = useState({ dictate: true, read: true });
  useEffect(() => {
    const w = window as unknown as {
      SpeechRecognition?: unknown;
      webkitSpeechRecognition?: unknown;
      speechSynthesis?: unknown;
    };
    const dictate = Boolean(w.SpeechRecognition || w.webkitSpeechRecognition);
    const read = Boolean(w.speechSynthesis);
    if (!dictate || !read) setSpeech({ dictate, read });
  }, []);
  const turnstileBox = useRef<HTMLDivElement>(null);
  const toolbar = useRef<HTMLDivElement>(null);
  const restored = useRef(false);
  // Si se ha mirado ya el borrador guardado, y el que llegó tarde (IndexedDB a veces tarda) a falta de ponerlo.
  const [draftChecked, setDraftChecked] = useState(false);
  const [lateDraft, setLateDraft] = useState<PMNode | null>(null);

  const [editor, setEditor] = useState<Editor | null>(null);
  const [Engine, setEngine] = useState<typeof WriterEngine | null>(null);
  // El documento de partida, tras mirar si hay un borrador: el editor se crea ya con él.
  const [start, setStart] = useState<{ content: string | PMNode } | null>(null);
  const [toolState, setToolState] = useState<ToolState>(IDLE_STATE);
  const [engineError, setEngineError] = useState<unknown>(null);
  const engineAsked = useRef(false);
  // Lo pulsado en la barra o escrito en la hoja mientras llega el editor, y si la hoja tenía el foco.
  const pending = useRef<((e: Editor) => void) | null>(null);
  const typed = useRef("");
  const sheetFocused = useRef(false);

  /** Pide el editor (una vez; tras un corte de red, de nuevo al volver la conexión o con el siguiente gesto). */
  const startEngine = useCallback(() => {
    if (engineAsked.current) return;
    engineAsked.current = true;
    loadWriterEngine().then(
      (m) => setEngine(() => m.WriterEngine),
      (err: unknown) => {
        engineAsked.current = false;
        // Sin red se vuelve a pedir al volver la conexión (abajo) o con el siguiente gesto. Una página de antes de un
        // despliegue pide trozos que ya no existen: lo resuelve el error de la ruta (D-305).
        if (navigator.onLine !== false) setEngineError(err);
      },
    );
  }, []);

  // Las Noto de la hoja (la TTF de la serifa son 340 KB) solo cuando hacen falta: hay texto, o el puntero o el foco
  // llegan a la hoja. Hasta entonces la hoja vacía escribe su marcador con la letra del sistema, que no se descarga.
  const [noto, setNoto] = useState(false);
  const wantNoto = useCallback(() => setNoto(true), []);
  const wakeSheet = useCallback(() => {
    setNoto(true);
    startEngine();
  }, [startEngine]);

  // Al quedar ociosa la página (Safari no tiene requestIdleCallback: poco después de hidratar).
  useEffect(() => {
    const w = window as Window & {
      requestIdleCallback?: (cb: () => void, o?: { timeout: number }) => number;
      cancelIdleCallback?: (id: number) => void;
    };
    if (typeof w.requestIdleCallback === "function") {
      const id = w.requestIdleCallback(startEngine, { timeout: 2500 });
      return () => w.cancelIdleCallback?.(id);
    }
    const id = setTimeout(startEngine, 200);
    return () => clearTimeout(id);
  }, [startEngine]);

  useEffect(() => {
    window.addEventListener("online", startEngine);
    return () => window.removeEventListener("online", startEngine);
  }, [startEngine]);

  /** Una orden de la barra: ya, o en cuanto llegue el editor. */
  const act = (fn: (e: Editor) => unknown) => () => {
    if (editor) {
      fn(editor);
      return;
    }
    pending.current = fn;
    startEngine();
  };

  const onEngineReady = useCallback((e: Editor | null) => {
    // Antes de quitar la hoja vacía: si tenía el foco, lo recibe el editor.
    if (e) sheetFocused.current = Boolean(document.activeElement?.closest("[data-escribir-hoja-vacia]"));
    setEditor(e);
  }, []);

  // Al llegar el editor: se hace lo pulsado (una plantilla, por ejemplo) y el foco vuelve a la hoja si lo tenía, con
  // lo escrito mientras tanto al final.
  useEffect(() => {
    if (!editor) return;
    const fn = pending.current;
    pending.current = null;
    fn?.(editor);
    const text = typed.current;
    typed.current = "";
    if (sheetFocused.current || text) {
      editor.commands.focus("end");
      if (text) editor.commands.insertContent({ type: "text", text });
    }
  }, [editor]);

  // El borrador no se guarda hasta que el editor tiene el anterior (si no, lo escrito antes de cargarlo lo pisaría).
  const ready = Boolean(editor) && draftChecked && !lateDraft;

  // Lo que enseña la barra, en cada cambio del documento o de la selección.
  useEffect(() => {
    if (!editor) return;
    const update = () => {
      if (!editor.isEmpty) setNoto(true);
      setToolState((old) => {
        const next = readToolState(editor);
        return sameState(old, next) ? old : next;
      });
    };
    update();
    editor.on("transaction", update);
    editor.on("focus", wantNoto);
    const dom = editor.view.dom;
    dom.addEventListener("pointerenter", wantNoto);
    return () => {
      editor.off("transaction", update);
      editor.off("focus", wantNoto);
      dom.removeEventListener("pointerenter", wantNoto);
    };
  }, [editor, wantNoto]);

  /** Teclas sobre la hoja vacía mientras llega el editor: el texto se guarda para escribirlo al llegar. */
  function onSheetKey(e: KeyboardEvent<HTMLDivElement>) {
    wakeSheet();
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key.length === 1) {
      typed.current += e.key;
      e.preventDefault();
    } else if (e.key === "Enter" || e.key === "Backspace") {
      e.preventDefault();
      if (e.key === "Backspace") typed.current = typed.current.slice(0, -1);
    }
  }

  const page = values as unknown as PageOptions;
  const [paperW, paperH] = PAPER_MM[page.papel] ?? PAPER_MM.A4;
  const landscape = page.orientacion === "horizontal";
  const sheetW = (landscape ? paperH : paperW) * MM_PX;
  const sheetH = (landscape ? paperW : paperH) * MM_PX;
  const margin = Math.max(5, Number(page.margenes_mm) || 25) * MM_PX;
  // Sin las Noto, las del sistema (las mismas si están instaladas): el interlineado es fijo, así que la hoja no cambia de
  // alto al llegar.
  const fontCss =
    (noto
      ? {
          serif: '"NotoSerifEditor", "Noto Serif", serif',
          sans: '"NotoSansEditor", "Noto Sans", sans-serif',
          mono: '"NotoMonoEditor", monospace',
        }
      : { serif: '"Noto Serif", serif', sans: '"Noto Sans", sans-serif', mono: '"Noto Sans Mono", monospace' }
    )[page.fuente] ?? "serif";

  // Borrador recordado y opciones de la última vez, mientras llega el editor: se crea ya con el borrador (antes se
  // creaba con la plantilla en blanco y se cambiaba después, otra tarea larga y un parpadeo).
  useEffect(() => {
    if (restored.current) return;
    restored.current = true;
    const remembered = rememberedOptions(spec.slug);
    let started = false;
    const blank = () => {
      started = true;
      setStart({ content: template("blanco", locale).html });
    };
    // Si IndexedDB no contesta enseguida, el editor no espera: empieza en blanco y el borrador se pone al llegar.
    const wait = setTimeout(blank, 3000);
    void (async () => {
      const draft = await loadDraft();
      clearTimeout(wait);
      if (draft?.doc) {
        setNoto(true);
        setValues((v) => ({ ...v, ...remembered, ...draft.page }));
        setSaved(draft.savedAt);
        setStatus(t("draftRestored"));
      } else if (Object.keys(remembered).length) {
        setValues((v) => ({ ...v, ...remembered }));
      }
      if (!started) {
        if (draft?.doc) setStart({ content: draft.doc as PMNode });
        else blank();
      } else if (draft?.doc) setLateDraft(draft.doc as PMNode);
      setDraftChecked(true);
      setVersions(await listVersions());
    })();
  }, [spec.slug, t, locale]);

  useEffect(() => {
    if (!editor || !lateDraft) return;
    editor.commands.setContent(lateDraft as never);
    setLateDraft(null);
  }, [editor, lateDraft]);

  // Guardado automático del borrador al poco de dejar de escribir o de cambiar una opción de la página.
  useEffect(() => {
    if (!editor || !ready) return;
    let timer: ReturnType<typeof setTimeout> | null = null;
    const save = () => {
      if (timer) clearTimeout(timer);
      timer = setTimeout(async () => {
        if (await saveDraft(editor.getJSON() as PMNode, values, String(values.titulo ?? ""))) setSaved(Date.now());
        else setSaved(null); // sin sitio o sin almacenamiento: no se dice que está guardado
      }, 1500);
    };
    editor.on("update", save);
    save();
    return () => {
      editor.off("update", save);
      if (timer) clearTimeout(timer);
    };
  }, [editor, values, ready]);

  useEffect(
    () => () => {
      if (preview) URL.revokeObjectURL(preview);
    },
    [preview],
  );

  const token = useCallback(async () => {
    const config = await getConfig();
    return identityToken(async () => {
      if (!turnstileBox.current) throw new ApiError("TURNSTILE_FAILED", "", 403);
      return solveTurnstile(turnstileBox.current, config.turnstileSiteKey, locale);
    });
  }, [locale]);

  /** Pulsada antes de que llegue el editor, se aplica al llegar. */
  function applyTemplate(key: TemplateKey) {
    act((e) => {
      const tpl = template(key, locale);
      e.commands.setContent(tpl.html);
      setValues((v) => ({ ...defaultsOf(properties), idioma: locale, titulo: v.titulo, autor: v.autor, ...tpl.page }));
      e.commands.focus("start");
      setStatus(t("templateApplied"));
    })();
  }

  function fail(err: unknown) {
    if (err instanceof DOMException && err.name === "AbortError") return;
    if (err instanceof Error && !(err instanceof ApiError) && err.message === "filas") {
      setBusy({ kind: "error", message: t("mergeSplitFailed") });
      return;
    }
    const code = err instanceof ApiError ? err.code : "INTERNAL";
    setBusy({
      kind: "error",
      message: err instanceof ApiError && err.message ? err.message : te.has(code) ? te(code) : te("INTERNAL"),
    });
  }

  /** Un trabajo de otra herramienta (abrir ODT o PDF, guardar en ODT): el primer archivo que devuelve. */
  async function serverFile(tool: string, file: File, options: Record<string, unknown>): Promise<Blob> {
    const job = await runServerJob(
      tool,
      [file],
      options,
      await token(),
      (phase) => setBusy((b) => (b.kind === "running" ? { ...b, phase } : b)),
      new AbortController().signal,
    );
    if (job.status !== "succeeded" || !job.outputs.length)
      throw new ApiError(job.error?.code ?? "INTERNAL", job.error?.message ?? "", 0);
    return (await fetch(job.outputs[0].url)).blob();
  }

  async function openDocument(file: File | undefined) {
    if (!file || !editor) return;
    setBusy({ kind: "running", what: "open" });
    try {
      const html = await htmlFromFile(file, serverFile);
      editor.commands.setContent(html);
      setValues((v) => ({ ...v, titulo: String(v.titulo ?? "") || file.name.replace(/\.[^.]+$/, "") }));
      setBusy({ kind: "idle" });
      setStatus(t("opened", { name: file.name }));
    } catch (err) {
      if (err instanceof OpenError) setBusy({ kind: "error", message: t(`openErrors.${err.key}`) });
      else fail(err);
    }
  }

  async function exportOdt() {
    if (!editor) return;
    setBusy({ kind: "running", what: "odt" });
    try {
      const { toDocx } = await import("@/lib/escribir/docx");
      const docx = new File([await toDocx(editor.getJSON() as PMNode, page, { toc: t("toc") })], `${fileBase()}.docx`, {
        type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
      });
      download(await serverFile("docx-a-odt", docx, {}), `${fileBase()}.odt`);
      setBusy({ kind: "idle" });
      setStatus(t("odtReady"));
    } catch (err) {
      fail(err);
    }
  }

  async function loadList(file: File | undefined) {
    if (!file) return;
    try {
      const { parseRecipients } = await import("@conversor/client-tools/tarjeta/recipients");
      const list = parseRecipients(file.name, new Uint8Array(await file.arrayBuffer()), locale);
      setRecipients(list);
      setNameColumn(0);
      setStatus(t("listLoaded", { n: list.rows.length }));
    } catch (err) {
      // Sin destinatarios, demasiados o demasiado grande lo dice (D-336); si no, cómo tiene que ser la lista.
      setBusy({ kind: "error", message: detailText(te, toolErrorParts(err).detail) ?? t("listUnreadable") });
    }
  }

  /** Combinación de correspondencia: un solo PDF en el servidor con una sección por fila y, si se pide, partido por filas. */
  async function exportMerge() {
    if (!editor || !recipients) return;
    setBusy({ kind: "running", what: "merge" });
    try {
      // Con KaTeX, que pasa las fórmulas a MathML: va aparte para no cargarlo al abrir la página.
      const { MAX_MERGE_ROWS, mergedHtml, rowFileNames } = await import("@/lib/escribir/merge");
      const body = mergedHtml(editor.getHTML(), recipients, { toc: t("toc"), notes: t("notesTitle") });
      const files = [new File([body], "documento.html", { type: "text/html" }), ...(letterhead ? [letterhead] : [])];
      const options = Object.fromEntries(Object.entries(values).filter(([k]) => k in properties));
      const job = await runServerJob(
        spec.slug,
        files,
        options,
        await token(),
        (phase) => setBusy({ kind: "running", what: "merge", phase }),
        new AbortController().signal,
      );
      if (job.status !== "succeeded") throw new ApiError(job.error?.code ?? "INTERNAL", job.error?.message ?? "", 0);
      const out = job.outputs.find((o) => o.name.toLowerCase().endsWith(".pdf"));
      if (!out) throw new ApiError("INTERNAL", "", 0);
      const bytes = new Uint8Array(await (await fetch(out.url)).arrayBuffer());
      const tools = await import("@conversor/client-tools/escribir");
      const rows = Math.min(recipients.rows.length, MAX_MERGE_ROWS);
      const html = editor.getHTML();
      // Un PDF por fila sale de partir el PDF de todas: el índice y los números de página son los del conjunto (D-246).
      const { unknownFields } = await import("@conversor/client-tools/tarjeta/model");
      const unknown = unknownFields(editor.getText(), recipients.headers);
      const unknownNote = unknown.length
        ? [
            t("mergeUnknown", {
              fields: unknown
                .slice(0, 5)
                .map((f) => `{${f}}`)
                .join(", "),
            }),
          ]
        : [];
      const zipCaveat =
        mergeMode !== "uno" && (/data-toc/.test(html) || (values.numeros_pagina ?? "pie") !== "ninguno")
          ? [t("mergeZipCaveat")]
          : [];
      if (mergeMode === "uno") {
        download(
          new Blob([(await tools.addFieldsFromLinks(bytes, locale)).bytes as BlobPart], { type: "application/pdf" }),
          `${fileBase()}.pdf`,
        );
      } else {
        const parts = await tools.splitByRows(bytes, rows, locale);
        const names = rowFileNames(recipients, nameColumn, fileBase());
        const { zipSync } = await import("fflate");
        const zip = zipSync(Object.fromEntries(parts.map((p, i) => [names[i], [p, { level: 0 }]])) as never);
        download(new Blob([zip as BlobPart], { type: "application/zip" }), `${fileBase()}.zip`);
      }
      rememberOptions(spec.slug, values, spec.secretFields);
      recordUse(spec.slug);
      setBusy({ kind: "idle" });
      setStatus(
        [
          t("mergeReady", { n: rows }),
          ...(recipients.rows.length > MAX_MERGE_ROWS ? [t("mergeCut", { max: MAX_MERGE_ROWS })] : []),
          ...zipCaveat,
          ...unknownNote,
        ].join(" "),
      );
    } catch (err) {
      fail(err);
    }
  }

  function insertListField(header: string) {
    // Como texto y no como HTML: una cabecera «Importe <EUR>» o «<b>Nombre</b>» se queda tal cual (D-246).
    editor
      ?.chain()
      .focus()
      .insertContent({ type: "text", text: `{${header}}` })
      .run();
  }

  /** El dictado y la voz del navegador pueden usar un servicio del fabricante (Google en Chrome, Microsoft en Edge): se
   * avisa una vez antes de usarlos (D-246). */
  function speechAllowed(): boolean {
    if (speechNotice.current) return true;
    if (!window.confirm(t("speechNotice"))) return false;
    speechNotice.current = true;
    return true;
  }

  /** Dictado con la Web Speech API del navegador (no gasta peticiones de IA); el texto reconocido va donde está el cursor. */
  function toggleDictation() {
    if (listening) {
      recognition.current?.stop();
      return;
    }
    const w = window as unknown as {
      SpeechRecognition?: new () => Recognition;
      webkitSpeechRecognition?: new () => Recognition;
    };
    const Ctor = w.SpeechRecognition ?? w.webkitSpeechRecognition;
    if (!Ctor || !editor || !speechAllowed()) return;
    const rec = new Ctor();
    rec.lang = locale === "en" ? "en-GB" : "es-ES";
    rec.continuous = true;
    rec.interimResults = false;
    rec.onresult = (e) => {
      for (let i = e.resultIndex; i < e.results.length; i += 1) {
        if (e.results[i].isFinal)
          editor
            .chain()
            .focus()
            .insertContent({ type: "text", text: `${e.results[i][0].transcript.trim()} ` })
            .run();
      }
    };
    rec.onend = () => setListening(false);
    rec.onerror = () => {
      setListening(false);
      setStatus(t("dictationFailed"));
    };
    recognition.current = rec;
    rec.start();
    setListening(true);
  }

  /** Lectura en voz alta de la selección o, si no hay, del documento entero (síntesis de voz del navegador). */
  function toggleReading() {
    const synth = window.speechSynthesis;
    if (speaking) {
      synth.cancel();
      setSpeaking(false);
      return;
    }
    if (!editor) return;
    const { from, to } = editor.state.selection;
    const text = (from !== to ? editor.state.doc.textBetween(from, to, "\n") : editor.getText()).trim();
    if (!text) return;
    const lang = locale === "en" ? "en-GB" : "es-ES";
    // Mejor una voz del propio dispositivo (localService): las de red mandan el texto al fabricante del navegador.
    const local = synth.getVoices().find((v) => v.localService && v.lang.toLowerCase().startsWith(lang.slice(0, 2)));
    if (!local && !speechAllowed()) return;
    const utter = new SpeechSynthesisUtterance(text.slice(0, 30000));
    utter.lang = lang;
    if (local) utter.voice = local;
    utter.onend = () => setSpeaking(false);
    utter.onerror = () => setSpeaking(false);
    synth.speak(utter);
    setSpeaking(true);
  }

  useEffect(
    () => () => {
      recognition.current?.stop();
      if (typeof window !== "undefined" && window.speechSynthesis) window.speechSynthesis.cancel();
    },
    [],
  );

  /** El PDF del servidor con los campos rellenables ya puestos. */
  async function buildPdf(what: "pdf" | "preview"): Promise<{ blob: Blob; name: string; notes: string[] } | null> {
    if (!editor) return null;
    setBusy({ kind: "running", what });
    const { exportHtml } = await import("@/lib/escribir/html");
    const body = exportHtml(editor.getHTML(), { toc: t("toc"), notes: t("notesTitle") });
    const files = [new File([body], "documento.html", { type: "text/html" }), ...(letterhead ? [letterhead] : [])];
    const options = Object.fromEntries(Object.entries(values).filter(([k]) => k in properties));
    const job = await runServerJob(
      spec.slug,
      files,
      options,
      await token(),
      (phase) => setBusy({ kind: "running", what, phase }),
      new AbortController().signal,
    );
    if (job.status !== "succeeded") throw new ApiError(job.error?.code ?? "INTERNAL", job.error?.message ?? "", 0);
    const out = job.outputs.find((o) => o.name.toLowerCase().endsWith(".pdf"));
    if (!out) throw new ApiError("INTERNAL", "", 0);
    let bytes: Uint8Array = new Uint8Array(await (await fetch(out.url)).arrayBuffer());
    const notes = out.note ? [out.note] : [];
    if (body.includes("campo.invalid")) {
      const { addFieldsFromLinks } = await import("@conversor/client-tools/escribir");
      const res = await addFieldsFromLinks(bytes, locale);
      bytes = res.bytes;
      if (res.fields) notes.push(t("fieldsAdded", { n: res.fields }));
    }
    rememberOptions(spec.slug, values, spec.secretFields);
    recordUse(spec.slug);
    return { blob: new Blob([bytes as BlobPart], { type: "application/pdf" }), name: out.name, notes };
  }

  async function exportPdf(what: "pdf" | "preview") {
    try {
      const res = await buildPdf(what);
      if (!res) return;
      if (what === "preview") {
        setPreview((old) => {
          if (old) URL.revokeObjectURL(old);
          return URL.createObjectURL(res.blob);
        });
      } else {
        download(res.blob, res.name);
      }
      setBusy({ kind: "idle" });
      setStatus([t(what === "preview" ? "previewReady" : "pdfReady"), ...res.notes].join(" "));
    } catch (err) {
      fail(err);
    }
  }

  async function exportDocx() {
    if (!editor) return;
    setBusy({ kind: "running", what: "docx" });
    try {
      const { toDocx } = await import("@/lib/escribir/docx");
      download(await toDocx(editor.getJSON() as PMNode, page, { toc: t("toc") }), `${fileBase()}.docx`);
      setBusy({ kind: "idle" });
      setStatus(t("docxReady"));
    } catch {
      setBusy({ kind: "error", message: t("exportFailed") });
    }
  }

  async function exportMarkdown() {
    if (!editor) return;
    try {
      const { toMarkdown } = await import("@/lib/escribir/markdown");
      download(
        new Blob([toMarkdown(editor.getJSON() as PMNode, { toc: t("toc"), notes: t("notesTitle") })], {
          type: "text/markdown",
        }),
        `${fileBase()}.md`,
      );
      setStatus(t("mdReady"));
    } catch {
      setBusy({ kind: "error", message: t("exportFailed") });
    }
  }

  function fileBase(): string {
    const title =
      String(values.titulo ?? "").trim() ||
      plainText(
        (editor?.getJSON() as PMNode)?.content?.find((n) => n.type === "heading") ?? { type: "text", text: "" },
      ).trim();
    return (
      title
        .replace(/[^\p{L}\p{N} ._-]+/gu, "")
        .trim()
        .slice(0, 80) || "documento"
    );
  }

  async function addImage(file: File | undefined) {
    if (!file || !editor) return;
    try {
      const src = await imageToDataUrl(file);
      editor
        .chain()
        .focus()
        .setImage({ src, alt: file.name.replace(/\.[^.]+$/, "") })
        .run();
    } catch {
      setStatus(t("imageFailed"));
    }
  }

  /** Buscar y reemplazar en el texto del documento (sin cruzar nodos). */
  function matches(): { from: number; to: number }[] {
    if (!editor || !find.text) return [];
    const out: { from: number; to: number }[] = [];
    // Con una expresión sobre el texto original: pasar a minúsculas puede cambiar la longitud («İ») y desplazar el reemplazo.
    const re = new RegExp(find.text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), find.caseSensitive ? "gu" : "giu");
    editor.state.doc.descendants((node, pos) => {
      if (!node.isText || !node.text) return;
      for (const m of node.text.matchAll(re))
        out.push({ from: pos + (m.index ?? 0), to: pos + (m.index ?? 0) + m[0].length });
    });
    return out;
  }

  function findNext() {
    if (!editor) return;
    const list = matches();
    if (!list.length) return setStatus(t("findNone"));
    const after = list.find((m) => m.from > editor.state.selection.from) ?? list[0];
    editor.chain().focus().setTextSelection(after).scrollIntoView().run();
    setStatus(t("findCount", { n: list.length }));
  }

  function replace(all: boolean) {
    if (!editor) return;
    const list = matches();
    if (!list.length) return setStatus(t("findNone"));
    const targets = all ? list : [list.find((m) => m.from >= editor.state.selection.from) ?? list[0]];
    let tr = editor.state.tr;
    for (const m of [...targets].reverse())
      tr = find.replace ? tr.insertText(find.replace, m.from, m.to) : tr.delete(m.from, m.to);
    editor.view.dispatch(tr);
    setStatus(t("replaced", { n: targets.length }));
  }

  async function newVersion() {
    if (!editor) return;
    const list = await saveVersion(editor.getJSON() as PMNode, values, fileBase());
    if (list) {
      setVersions(list);
      setStatus(t("versionSaved"));
    } else {
      setStatus(t("storageUnavailable"));
    }
  }

  function restoreVersion(v: SavedDoc) {
    if (!editor) return;
    editor.commands.setContent(v.doc as never);
    setValues((old) => ({ ...old, ...v.page }));
    setStatus(t("versionRestored", { title: v.title }));
  }

  // La barra va pegada arriba: lo que recibe el foco al subir con Mayús+Tab quedaba detrás (WCAG 2.4.11).
  useStickyScrollPadding(toolbar, null, !!editor);

  if (engineError) throw engineError;
  const state = toolState;
  const running = busy.kind === "running";
  const inTable = state.table;

  return (
    <div className="flex flex-col gap-4">
      <div
        ref={toolbar}
        role="toolbar"
        aria-label={t("toolbar")}
        className="card sticky top-[var(--header-h)] z-10 p-2"
        onPointerEnter={startEngine}
        onFocus={startEngine}
      >
        {/* En el móvil, una sola fila que se desliza (`fila-desliza`): en seis filas tapaba un tercio de la pantalla. */}
        <div className="fila-desliza flex flex-wrap items-center gap-1">
          <Tool label={t("undo")} disabled={!state.canUndo} onClick={act((e) => e.chain().focus().undo().run())}>
            ↶
          </Tool>
          <Tool label={t("redo")} disabled={!state.canRedo} onClick={act((e) => e.chain().focus().redo().run())}>
            ↷
          </Tool>
          <label className="sr-only" htmlFor="escribir-bloque">
            {t("blockType")}
          </label>
          <select
            id="escribir-bloque"
            className="input w-auto py-1 text-sm"
            value={state.block}
            onChange={(e) => {
              const v = e.target.value;
              if (v === "p") editor?.chain().focus().setParagraph().run();
              else
                editor
                  ?.chain()
                  .focus()
                  .toggleHeading({ level: Number(v[1]) as 1 | 2 | 3 })
                  .run();
            }}
          >
            <option value="p">{t("paragraph")}</option>
            <option value="h1">{t("heading", { n: 1 })}</option>
            <option value="h2">{t("heading", { n: 2 })}</option>
            <option value="h3">{t("heading", { n: 3 })}</option>
          </select>
          <label className="sr-only" htmlFor="escribir-fuente">
            {t("font")}
          </label>
          <select
            id="escribir-fuente"
            className="input w-auto py-1 text-sm"
            value={state.font}
            onChange={(e) =>
              e.target.value
                ? editor?.chain().focus().setFontFamily(e.target.value).run()
                : editor?.chain().focus().unsetFontFamily().run()
            }
          >
            {FONTS.map(([v, label]) => (
              <option key={label} value={v}>
                {v ? label : t("fontDefault")}
              </option>
            ))}
          </select>
          <label className="sr-only" htmlFor="escribir-tamano">
            {t("size")}
          </label>
          <select
            id="escribir-tamano"
            className="input w-auto py-1 text-sm"
            value={state.size}
            onChange={(e) =>
              e.target.value
                ? editor?.chain().focus().setFontSize(e.target.value).run()
                : editor?.chain().focus().unsetFontSize().run()
            }
          >
            {SIZES.map((v) => (
              <option key={v} value={v}>
                {v || t("sizeDefault")}
              </option>
            ))}
          </select>
          <label className="flex items-center" title={t("color")}>
            <span className="sr-only">{t("color")}</span>
            <input
              type="color"
              className="h-7 w-8"
              value={/^#[0-9a-f]{6}$/i.test(state.color) ? state.color : "#111827"}
              onChange={(e) => editor?.chain().focus().setColor(e.target.value).run()}
            />
          </label>
          <Tool
            label={t("highlight")}
            onClick={act((e) => e.chain().focus().toggleHighlight({ color: "#fef08a" }).run())}
          >
            <mark>A</mark>
          </Tool>
          <Tool
            label={t("bold")}
            active={state.bold}
            onClick={act((e) => e.chain().focus().toggleBold().run())}
            data="negrita"
          >
            <b>N</b>
          </Tool>
          <Tool label={t("italic")} active={state.italic} onClick={act((e) => e.chain().focus().toggleItalic().run())}>
            <i>K</i>
          </Tool>
          <Tool
            label={t("underline")}
            active={state.underline}
            onClick={act((e) => e.chain().focus().toggleUnderline().run())}
          >
            <u>S</u>
          </Tool>
          <Tool label={t("strike")} active={state.strike} onClick={act((e) => e.chain().focus().toggleStrike().run())}>
            <s>T</s>
          </Tool>
          <Tool
            label={t("subscript")}
            active={state.sub}
            onClick={act((e) => e.chain().focus().toggleSubscript().run())}
          >
            x₂
          </Tool>
          <Tool
            label={t("superscript")}
            active={state.sup}
            onClick={act((e) => e.chain().focus().toggleSuperscript().run())}
          >
            x²
          </Tool>
          {(["left", "center", "right", "justify"] as const).map((a) => (
            <Tool
              key={a}
              label={t(`align.${a}`)}
              active={state.align === a}
              onClick={act((e) => e.chain().focus().setTextAlign(a).run())}
            >
              {{ left: "⯇", center: "≡", right: "⯈", justify: "☰" }[a]}
            </Tool>
          ))}
          <Tool
            label={t("bulletList")}
            active={state.bullet}
            onClick={act((e) => e.chain().focus().toggleBulletList().run())}
          >
            •
          </Tool>
          <Tool
            label={t("orderedList")}
            active={state.ordered}
            onClick={act((e) => e.chain().focus().toggleOrderedList().run())}
          >
            1.
          </Tool>
          <Tool
            label={t("taskList")}
            active={state.task}
            onClick={act((e) => e.chain().focus().toggleTaskList().run())}
          >
            ☑
          </Tool>
          <Tool
            label={t("quote")}
            active={state.quote}
            onClick={act((e) => e.chain().focus().toggleBlockquote().run())}
          >
            ❝
          </Tool>
          <Tool
            label={t("codeBlock")}
            active={state.code}
            onClick={act((e) => e.chain().focus().toggleCodeBlock().run())}
          >
            {"</>"}
          </Tool>
          <Tool
            label={t("link")}
            active={state.link}
            onClick={() => {
              setLinkUrl(String(editor?.getAttributes("link").href ?? "https://"));
              setPanel(panel === "link" ? null : "link");
            }}
          >
            🔗
          </Tool>
          <Tool label={t("image")} onClick={() => imageInput.current?.click()} data="imagen">
            🖼
          </Tool>
          <input
            ref={imageInput}
            type="file"
            className="sr-only"
            accept="image/png,image/jpeg,image/webp,image/gif"
            aria-label={t("image")}
            onChange={(e) => {
              void addImage(e.target.files?.[0]);
              e.target.value = "";
            }}
          />
          <Tool
            label={t("table")}
            onClick={act((e) => e.chain().focus().insertTable({ rows: 3, cols: 3, withHeaderRow: true }).run())}
            data="tabla"
          >
            ▦
          </Tool>
          <Tool
            label={t("formula")}
            onClick={() => {
              // KaTeX llega mientras se escribe la fórmula: al insertarla ya se pinta.
              if (panel !== "math") void import("@/lib/escribir/math").then((m) => m.loadKatex()).catch(() => {});
              setPanel(panel === "math" ? null : "math");
            }}
            data="formula"
          >
            ∑
          </Tool>
          <Tool label={t("footnote")} onClick={() => setPanel(panel === "note" ? null : "note")} data="nota">
            ¹
          </Tool>
          <Tool label={t("field")} onClick={() => setPanel(panel === "field" ? null : "field")} data="campo">
            ⌸
          </Tool>
          <Tool label={t("columns")} onClick={act((e) => e.chain().focus().insertColumns(2).run())}>
            ⫴
          </Tool>
          <Tool label={t("tocInsert")} onClick={act((e) => e.chain().focus().insertToc().run())} data="indice">
            ☷
          </Tool>
          <Tool label={t("pageBreak")} onClick={act((e) => e.chain().focus().insertPageBreak().run())} data="salto">
            ⤓
          </Tool>
          <Tool label={t("special")} onClick={() => setPanel(panel === "chars" ? null : "chars")}>
            Ω
          </Tool>
          <Tool label={t("find")} onClick={() => setPanel(panel === "find" ? null : "find")} data="buscar">
            🔍
          </Tool>
          <Tool
            label={listening ? t("dictationStop") : t("dictation")}
            active={listening}
            onClick={toggleDictation}
            unavailable={!speech.dictate}
          >
            🎤
          </Tool>
          <Tool
            label={speaking ? t("readStop") : t("readAloud")}
            active={speaking}
            onClick={toggleReading}
            unavailable={!speech.read}
          >
            🔊
          </Tool>
          {inTable && (
            <span className="flex flex-wrap gap-1 border-l pl-1" role="group" aria-label={t("tableTools")}>
              <Tool label={t("rowAfter")} onClick={act((e) => e.chain().focus().addRowAfter().run())}>
                +⎯
              </Tool>
              <Tool label={t("colAfter")} onClick={act((e) => e.chain().focus().addColumnAfter().run())}>
                +⏐
              </Tool>
              <Tool label={t("rowDelete")} onClick={act((e) => e.chain().focus().deleteRow().run())}>
                −⎯
              </Tool>
              <Tool label={t("colDelete")} onClick={act((e) => e.chain().focus().deleteColumn().run())}>
                −⏐
              </Tool>
              <Tool label={t("headerRow")} onClick={act((e) => e.chain().focus().toggleHeaderRow().run())}>
                H
              </Tool>
              <Tool label={t("tableDelete")} onClick={act((e) => e.chain().focus().deleteTable().run())}>
                ✕
              </Tool>
            </span>
          )}
        </div>
      </div>

      {panel && (
        <div className="card flex flex-wrap items-end gap-2 p-3" role="group" aria-label={t(`panels.${panel}`)}>
          {panel === "chars" && (
            <div className="flex flex-col gap-2">
              <div className="flex flex-wrap gap-1">
                {SPECIAL.map((c) => (
                  <button
                    key={c}
                    type="button"
                    className="btn-secondary btn px-2 py-1"
                    onClick={act((e) => e.chain().focus().insertContent(c).run())}
                  >
                    {c}
                  </button>
                ))}
              </div>
              <div className="flex flex-wrap gap-1">
                {EMOJI.map((c) => (
                  <button
                    key={c}
                    type="button"
                    className="btn-secondary btn px-2 py-1"
                    aria-label={c}
                    onClick={act((e) => e.chain().focus().insertContent(c).run())}
                  >
                    {c}
                  </button>
                ))}
              </div>
            </div>
          )}
          {panel === "link" && (
            <>
              <label className="flex flex-col text-sm">
                {t("linkUrl")}
                <input className="input" value={linkUrl} onChange={(e) => setLinkUrl(e.target.value)} />
              </label>
              <button
                type="button"
                className="btn"
                onClick={() => {
                  if (/^(https?:|mailto:)/i.test(linkUrl))
                    editor?.chain().focus().extendMarkRange("link").setLink({ href: linkUrl }).run();
                  setPanel(null);
                }}
              >
                {t("apply")}
              </button>
              <button
                type="button"
                className="btn-secondary btn"
                onClick={() => {
                  editor?.chain().focus().unsetLink().run();
                  setPanel(null);
                }}
              >
                {t("removeLink")}
              </button>
            </>
          )}
          {panel === "math" && (
            <>
              <label className="flex flex-col text-sm">
                {t("latex")}
                <input
                  className="input font-mono"
                  value={mathText.latex}
                  placeholder="\\frac{a}{b}"
                  onChange={(e) => setMathText((m) => ({ ...m, latex: e.target.value }))}
                />
              </label>
              <label className="flex items-center gap-1 text-sm">
                <input
                  type="checkbox"
                  checked={mathText.block}
                  onChange={(e) => setMathText((m) => ({ ...m, block: e.target.checked }))}
                />
                {t("mathBlock")}
              </label>
              <button
                type="button"
                className="btn"
                disabled={!mathText.latex.trim()}
                onClick={() => {
                  const chain = editor?.chain().focus();
                  if (!chain) return;
                  if (mathText.block) chain.insertBlockMath({ latex: mathText.latex }).run();
                  else chain.insertInlineMath({ latex: mathText.latex }).run();
                  setMathText({ latex: "", block: false });
                  setPanel(null);
                }}
              >
                {t("insert")}
              </button>
            </>
          )}
          {panel === "note" && (
            <>
              <label className="flex flex-1 flex-col text-sm">
                {t("noteText")}
                <input
                  className="input"
                  value={noteText}
                  maxLength={1000}
                  onChange={(e) => setNoteText(e.target.value)}
                />
              </label>
              <button
                type="button"
                className="btn"
                disabled={!noteText.trim()}
                onClick={() => {
                  editor?.chain().focus().insertFootnote(noteText.trim()).run();
                  setNoteText("");
                  setPanel(null);
                }}
              >
                {t("insert")}
              </button>
            </>
          )}
          {panel === "field" && (
            <>
              <label className="flex flex-col text-sm">
                {t("fieldType")}
                <select
                  className="input"
                  value={fieldAttrs.tipo}
                  onChange={(e) => setFieldAttrs((f) => ({ ...f, tipo: e.target.value as "texto" }))}
                >
                  <option value="texto">{t("fieldTypes.texto")}</option>
                  <option value="casilla">{t("fieldTypes.casilla")}</option>
                  <option value="fecha">{t("fieldTypes.fecha")}</option>
                </select>
              </label>
              <label className="flex flex-col text-sm">
                {t("fieldName")}
                <input
                  className="input"
                  value={fieldAttrs.nombre}
                  maxLength={60}
                  onChange={(e) => setFieldAttrs((f) => ({ ...f, nombre: e.target.value }))}
                />
              </label>
              {fieldAttrs.tipo !== "casilla" && (
                <label className="flex flex-col text-sm">
                  {t("fieldWidth")}
                  <input
                    className="input w-24"
                    type="number"
                    min={5}
                    max={180}
                    value={fieldAttrs.ancho}
                    onChange={(e) => setFieldAttrs((f) => ({ ...f, ancho: Number(e.target.value) || 50 }))}
                  />
                </label>
              )}
              <button
                type="button"
                className="btn"
                disabled={!fieldAttrs.nombre.trim()}
                onClick={() => {
                  editor
                    ?.chain()
                    .focus()
                    .insertField({ ...fieldAttrs, nombre: fieldAttrs.nombre.trim() })
                    .run();
                  setFieldAttrs((f) => ({ ...f, nombre: "" }));
                  setPanel(null);
                }}
              >
                {t("insert")}
              </button>
              <p className="muted w-full text-xs">{t("fieldHelp")}</p>
            </>
          )}
          {panel === "find" && (
            <>
              <label className="flex flex-col text-sm">
                {t("findText")}
                <input
                  className="input"
                  value={find.text}
                  onChange={(e) => setFind((f) => ({ ...f, text: e.target.value }))}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") findNext();
                  }}
                />
              </label>
              <label className="flex flex-col text-sm">
                {t("replaceText")}
                <input
                  className="input"
                  value={find.replace}
                  onChange={(e) => setFind((f) => ({ ...f, replace: e.target.value }))}
                />
              </label>
              <label className="flex items-center gap-1 text-sm">
                <input
                  type="checkbox"
                  checked={find.caseSensitive}
                  onChange={(e) => setFind((f) => ({ ...f, caseSensitive: e.target.checked }))}
                />
                {t("caseSensitive")}
              </label>
              <button type="button" className="btn-secondary btn" onClick={findNext}>
                {t("findNext")}
              </button>
              <button type="button" className="btn-secondary btn" onClick={() => replace(false)}>
                {t("replaceOne")}
              </button>
              <button type="button" className="btn-secondary btn" onClick={() => replace(true)} data-reemplazar-todo>
                {t("replaceAll")}
              </button>
            </>
          )}
          <button type="button" className="btn-secondary btn ml-auto" onClick={() => setPanel(null)}>
            {t("close")}
          </button>
        </div>
      )}

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_20rem]">
        <div className={`min-w-0 overflow-x-auto rounded bg-[color:var(--line)] p-4 ${fitScreen ? "max-sm:p-2" : ""}`}>
          <div className="mb-2 flex justify-end sm:hidden">
            <button
              type="button"
              className="btn-secondary btn px-3 py-1 text-sm"
              aria-pressed={!fitScreen}
              onClick={() => setFitScreen(!fitScreen)}
            >
              {t("pageView")}
            </button>
          </div>
          <div
            className="escribir-hoja"
            data-ajustada={fitScreen ? "" : undefined}
            style={{
              width: sheetW,
              minHeight: sheetH,
              padding: margin,
              fontFamily: fontCss,
              ["--alto-pagina" as string]: `${sheetH - 2 * margin}px`,
            }}
          >
            {Engine && start && <Engine content={start.content} onReady={onEngineReady} />}
            {!editor && (
              // La hoja vacía como la pinta el editor (mismas clases y alto): al llegar se cambia por él sin mover nada.
              // Recibe el foco y las teclas como él, y el primer gesto adelanta la descarga.
              <div>
                <div
                  className="tiptap ProseMirror"
                  role="textbox"
                  aria-multiline="true"
                  aria-label={t("editorLabel")}
                  aria-busy="true"
                  tabIndex={0}
                  translate="no"
                  lang={locale}
                  data-escribir-hoja-vacia=""
                  onPointerEnter={wakeSheet}
                  onPointerDown={wakeSheet}
                  onFocus={wakeSheet}
                  onKeyDown={onSheetKey}
                >
                  <p className="is-empty is-editor-empty" data-placeholder={t("placeholder")}>
                    <br className="ProseMirror-trailingBreak" />
                  </p>
                </div>
              </div>
            )}
          </div>
          <p className="muted mt-2 text-center text-xs">
            {fitScreen ? (
              <>
                <span className="sm:hidden">{t("fitHelp")}</span>
                <span className="max-sm:hidden">{t("pageGuides")}</span>
              </>
            ) : (
              t("pageGuides")
            )}{" "}
            · {t("words", { n: state.words })}
          </p>
        </div>

        <aside className="flex flex-col gap-4">
          <section className="card flex flex-col gap-2 p-4" aria-label={t("templates")}>
            <h2 className="font-semibold">{t("templates")}</h2>
            <div className="grid grid-cols-2 gap-2">
              {TEMPLATE_KEYS.map((k) => (
                <button
                  key={k}
                  type="button"
                  className="btn-secondary btn text-sm"
                  data-plantilla={k}
                  onClick={() => applyTemplate(k)}
                >
                  {t(`templateNames.${k}`)}
                </button>
              ))}
            </div>
            <p className="muted text-xs">{t("templateHelp")}</p>
          </section>
          <section className="card flex flex-col gap-2 p-4" aria-label={t("open")}>
            <h2 className="font-semibold">{t("open")}</h2>
            <button
              type="button"
              className="btn-secondary btn text-sm"
              disabled={running}
              data-abrir
              onClick={() => openInput.current?.click()}
            >
              {busy.kind === "running" && busy.what === "open" ? t("working") : t("openFile")}
            </button>
            <input
              ref={openInput}
              type="file"
              className="sr-only"
              accept={OPEN_ACCEPT}
              aria-label={t("openFile")}
              onChange={(e) => {
                void openDocument(e.target.files?.[0]);
                e.target.value = "";
              }}
            />
            <p className="muted text-xs">{t("openHelp")}</p>
          </section>
          <section className="card flex flex-col gap-2 p-4" aria-label={t("page")}>
            <h2 className="font-semibold">{t("page")}</h2>
            <OptionsForm
              properties={properties}
              values={values}
              onChange={setValues}
              locale={locale}
              secretFields={spec.secretFields}
              moreLabel={t("moreOptions")}
            />
            <FileField label={t("letterhead")} accept="application/pdf,.pdf" file={letterhead} onFile={setLetterhead} />
            {letterhead && (
              <button type="button" className="btn-secondary btn text-sm" onClick={() => setLetterhead(null)}>
                {t("removeLetterhead", { name: letterhead.name })}
              </button>
            )}
          </section>
          <section className="card flex flex-col gap-2 p-4" aria-label={t("export")}>
            <h2 className="font-semibold">{t("export")}</h2>
            <button
              type="button"
              className="btn"
              disabled={running}
              data-exportar="pdf"
              onClick={() => void exportPdf("pdf")}
            >
              {busy.kind === "running" && busy.what === "pdf" ? t("working") : t("exportPdf")}
            </button>
            <button
              type="button"
              className="btn-secondary btn"
              disabled={running}
              data-exportar="vista"
              onClick={() => void exportPdf("preview")}
            >
              {busy.kind === "running" && busy.what === "preview" ? t("working") : t("exactPreview")}
            </button>
            <button
              type="button"
              className="btn-secondary btn"
              disabled={running}
              data-exportar="docx"
              onClick={() => void exportDocx()}
            >
              {t("exportDocx")}
            </button>
            <button
              type="button"
              className="btn-secondary btn"
              disabled={running}
              data-exportar="md"
              onClick={() => void exportMarkdown()}
            >
              {t("exportMd")}
            </button>
            <button
              type="button"
              className="btn-secondary btn"
              disabled={running}
              data-exportar="odt"
              onClick={() => void exportOdt()}
            >
              {busy.kind === "running" && busy.what === "odt" ? t("working") : t("exportOdt")}
            </button>
            <div ref={turnstileBox} aria-live="polite" />
            {busy.kind === "running" && busy.phase?.kind === "upload" && (
              <p className="muted text-sm">{t("uploading", { p: Math.round(busy.phase.percent) })}</p>
            )}
            {busy.kind === "error" && (
              <p role="alert" className="text-sm text-danger">
                {busy.message}
              </p>
            )}
            <p className="muted text-xs">{t("privacy")}</p>
          </section>
          <section className="card flex flex-col gap-2 p-4" aria-label={t("merge")}>
            <h2 className="font-semibold">{t("merge")}</h2>
            <p className="muted text-xs">{t("mergeHelp")}</p>
            <div className="flex flex-wrap gap-2">
              <button type="button" className="btn-secondary btn text-sm" onClick={() => listInput.current?.click()}>
                {recipients ? t("changeList") : t("loadList")}
              </button>
              <input
                ref={listInput}
                type="file"
                className="sr-only"
                accept=".csv,.txt,.xlsx"
                aria-label={t("loadList")}
                onChange={(e) => {
                  void loadList(e.target.files?.[0]);
                  e.target.value = "";
                }}
              />
              {recipients && (
                <button type="button" className="btn-secondary btn text-sm" onClick={() => setRecipients(null)}>
                  {t("removeList")}
                </button>
              )}
            </div>
            {recipients && (
              <>
                <p className="text-sm" data-combinar-filas>
                  {t("listCount", { n: recipients.rows.length })}
                </p>
                <div className="flex flex-wrap gap-1" role="group" aria-label={t("listFields")}>
                  {recipients.headers.map((h) => (
                    <button
                      key={h}
                      type="button"
                      className="btn-secondary btn px-2 py-0.5 text-xs"
                      onClick={() => insertListField(h)}
                    >{`{${h}}`}</button>
                  ))}
                </div>
                <label className="flex flex-col gap-1 text-sm">
                  {t("mergeMode")}
                  <select
                    className="input"
                    value={mergeMode}
                    onChange={(e) => setMergeMode(e.target.value as "zip" | "uno")}
                  >
                    <option value="zip">{t("mergeZip")}</option>
                    <option value="uno">{t("mergeOne")}</option>
                  </select>
                </label>
                {mergeMode === "zip" && (
                  <label className="flex flex-col gap-1 text-sm">
                    {t("mergeNames")}
                    <select
                      className="input"
                      value={nameColumn}
                      onChange={(e) => setNameColumn(Number(e.target.value))}
                    >
                      {recipients.headers.map((h, i) => (
                        <option key={h} value={i}>
                          {h}
                        </option>
                      ))}
                      <option value={-1}>{t("mergeNumbered")}</option>
                    </select>
                  </label>
                )}
                <button
                  type="button"
                  className="btn"
                  disabled={running}
                  data-combinar
                  onClick={() => void exportMerge()}
                >
                  {busy.kind === "running" && busy.what === "merge" ? t("working") : t("mergeCreate")}
                </button>
              </>
            )}
          </section>
          <section className="card flex flex-col gap-2 p-4" aria-label={t("versions")}>
            <h2 className="font-semibold">{t("versions")}</h2>
            <p className="muted text-xs">
              {saved ? t("draftSaved", { time: new Date(saved).toLocaleTimeString(locale) }) : t("draftNotSaved")}
            </p>
            <button type="button" className="btn-secondary btn text-sm" onClick={() => void newVersion()}>
              {t("saveVersion")}
            </button>
            {versions.length > 0 && (
              <ul className="flex flex-col gap-1 text-sm">
                {versions.map((v) => (
                  <li key={v.id} className="flex items-center gap-2">
                    <span className="flex-1 truncate" title={v.title}>
                      {v.title} · {new Date(v.savedAt).toLocaleString(locale)}
                    </span>
                    <button
                      type="button"
                      className="btn-secondary btn px-2 py-0.5 text-xs"
                      aria-label={t("restoreVersion", { title: v.title })}
                      onClick={() => restoreVersion(v)}
                    >
                      {t("restore")}
                    </button>
                    <button
                      type="button"
                      className="btn-secondary btn px-2 py-0.5 text-xs"
                      aria-label={t("deleteVersion", { title: v.title })}
                      onClick={() => void deleteVersion(v.id).then(async () => setVersions(await listVersions()))}
                    >
                      ×
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </aside>
      </div>

      {preview && (
        <section className="card flex flex-col gap-2 p-3" aria-label={t("exactPreview")}>
          <div className="flex items-center justify-between">
            <h2 className="font-semibold">{t("exactPreview")}</h2>
            <div className="flex gap-2">
              <a className="btn-secondary btn text-sm" href={preview} download={`${fileBase()}.pdf`}>
                {t("downloadPreview")}
              </a>
              <button type="button" className="btn-secondary btn text-sm" onClick={() => setPreview(null)}>
                {t("close")}
              </button>
            </div>
          </div>
          <iframe
            title={t("exactPreview")}
            src={preview}
            className="h-[80svh] w-full rounded border"
            data-vista-previa
          />
        </section>
      )}
      <div aria-live="polite" className="sr-only" data-escribir-status>
        {status}
      </div>
      <p className="muted text-sm" aria-hidden>
        {status}
      </p>
    </div>
  );
}
