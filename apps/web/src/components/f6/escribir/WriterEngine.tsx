"use client";

// escribir-pdf: el editor TipTap de verdad, aparte de la vista (WriterView), que se pinta en el servidor con la barra y la
// hoja vacía y lo pide con import() al quedar ociosa la página o al primer gesto sobre la hoja o la barra. TipTap y
// ProseMirror son unos 150 KB comprimidos: en el trozo de la vista, su evaluación y la creación del editor eran tareas
// largas de 200-280 ms en un móvil antes de poder hacer nada (Lighthouse móvil 81-82, TBT 760-800 ms).
import { TableKit } from "@tiptap/extension-table";
import { TaskItem, TaskList } from "@tiptap/extension-list";
import Highlight from "@tiptap/extension-highlight";
import Subscript from "@tiptap/extension-subscript";
import Superscript from "@tiptap/extension-superscript";
import TextAlign from "@tiptap/extension-text-align";
import { TextStyleKit } from "@tiptap/extension-text-style";
import Typography from "@tiptap/extension-typography";
import { CharacterCount, Placeholder } from "@tiptap/extensions";
import {
  EditorContent,
  NodeViewWrapper,
  ReactNodeViewRenderer,
  useEditor,
  useEditorState,
  type Editor,
  type NodeViewProps,
} from "@tiptap/react";
import StarterKit from "@tiptap/starter-kit";
import { useLocale, useTranslations } from "next-intl";
import { useLayoutEffect, useMemo } from "react";

import { BlockMath, InlineMath } from "@/lib/escribir/math";
import type { PMNode } from "@/lib/escribir/model";
import { Columns, Footnote, FormField, PageBreak, SizedImage, TableOfContents } from "@/lib/escribir/nodes";

/** Índice en el editor: la lista de títulos (en el PDF, con los números de página reales). */
function TocView({ editor }: NodeViewProps) {
  const t = useTranslations("escribir");
  const headings = useEditorState({
    editor,
    selector: ({ editor: e }) => {
      const out: { level: number; text: string }[] = [];
      e.state.doc.descendants((n) => {
        if (n.type.name === "heading" && Number(n.attrs.level) <= 3 && n.textContent.trim())
          out.push({ level: Number(n.attrs.level), text: n.textContent.trim() });
        return n.type.name !== "heading";
      });
      return out;
    },
    equalityFn: (a, b) => JSON.stringify(a) === JSON.stringify(b),
  });
  return (
    <NodeViewWrapper as="nav" data-type="indice" className="indice-editor" contentEditable={false}>
      <p className="font-bold">{t("toc")}</p>
      {headings.length ? (
        <ol className="list-none pl-0">
          {headings.map((h, i) => (
            <li key={i} style={{ paddingLeft: `${(h.level - 1) * 12}pt` }}>
              {h.text} <span className="muted">· · · #</span>
            </li>
          ))}
        </ol>
      ) : (
        <p className="muted text-sm">{t("tocEmpty")}</p>
      )}
    </NodeViewWrapper>
  );
}

/**
 * Crea el editor con el documento de partida (el borrador guardado o la plantilla en blanco: así no hay que cambiarlo
 * después, que era otra tarea larga) y se lo pasa a la vista antes de pintar, a la vez que su HTML sustituye a la hoja
 * vacía del servidor.
 */
export function WriterEngine({
  content,
  onReady,
}: {
  content: string | PMNode;
  onReady: (editor: Editor | null) => void;
}) {
  const t = useTranslations("escribir");
  const locale = useLocale();
  const extensions = useMemo(
    () => [
      StarterKit.configure({
        link: { openOnClick: false, autolink: true, protocols: ["http", "https", "mailto"] },
        heading: { levels: [1, 2, 3, 4, 5, 6] },
      }),
      TextStyleKit,
      TextAlign.configure({ types: ["heading", "paragraph"] }),
      Highlight.configure({ multicolor: true }),
      Subscript,
      Superscript,
      Typography,
      TaskList,
      TaskItem.configure({ nested: true }),
      TableKit.configure({ table: { resizable: false } }),
      SizedImage.configure({ allowBase64: true, inline: false }),
      InlineMath.configure({ katexOptions: { throwOnError: false } }),
      BlockMath.configure({ katexOptions: { throwOnError: false, displayMode: true } }),
      PageBreak,
      Columns,
      Footnote,
      FormField,
      TableOfContents.extend({ addNodeView: () => ReactNodeViewRenderer(TocView) }),
      Placeholder.configure({ placeholder: t("placeholder") }),
      CharacterCount,
    ],
    [t],
  );

  // Solo se monta en el navegador (llega con import() tras hidratar): el editor puede crearse ya en el primer render.
  const editor = useEditor({
    extensions,
    content: content as never,
    immediatelyRender: true,
    editorProps: {
      attributes: { "aria-label": t("editorLabel"), "data-escribir-editor": "", spellcheck: "true", lang: locale },
    },
  });

  useLayoutEffect(() => {
    if (!editor) return;
    onReady(editor);
    return () => onReady(null);
  }, [editor, onReady]);

  return <EditorContent editor={editor} />;
}
