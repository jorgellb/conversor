// escribir-pdf: fórmulas en línea y en bloque, con el mismo esquema, HTML, comandos de inserción y reglas de escritura
// que `@tiptap/extension-mathematics` (3.35), pero con KaTeX pedido con import() al pintar la primera fórmula. El paquete
// lo importa de forma estática y KaTeX son unos 76 KB comprimidos (265 KB sin comprimir) que la página cargaba siempre,
// aunque la mayoría de los documentos no lleva ninguna fórmula. Su CSS sigue con la vista: sin él, una fórmula ya pintada
// se vería dos veces (el HTML de KaTeX y su MathML).
import { InputRule, Node, mergeAttributes } from "@tiptap/core";
import type { KatexOptions } from "katex";

declare module "@tiptap/core" {
  interface Commands<ReturnType> {
    escribirMath: {
      insertInlineMath: (options: { latex: string; pos?: number }) => ReturnType;
      insertBlockMath: (options: { latex: string; pos?: number }) => ReturnType;
    };
  }
}

type Katex = typeof import("katex").default;

let katex: Promise<Katex> | null = null;

/** KaTeX, una sola vez. Si falla la descarga (sin conexión), se puede volver a pedir. */
export function loadKatex(): Promise<Katex> {
  katex ??= import("katex").then(
    (m) => m.default,
    (err: unknown) => {
      katex = null;
      throw err;
    },
  );
  return katex;
}

interface MathOptions {
  katexOptions: KatexOptions | undefined;
}

/**
 * Pinta la fórmula en `el`. Mientras llega KaTeX (o si no llega) se ve el LaTeX tal cual, como el paquete cuando la
 * fórmula no es válida.
 */
function renderInto(el: HTMLElement, latex: string, options: KatexOptions | undefined, errorClass: string) {
  el.textContent = latex;
  loadKatex().then(
    (k) => {
      try {
        k.render(latex, el, options);
        el.classList.remove(errorClass);
      } catch {
        el.textContent = latex;
        el.classList.add(errorClass);
      }
    },
    () => el.classList.add(errorClass),
  );
}

const latexAttribute = {
  latex: {
    default: "",
    parseHTML: (element: HTMLElement) => element.getAttribute("data-latex"),
    renderHTML: (attributes: Record<string, unknown>) => ({ "data-latex": attributes.latex }),
  },
};

/** El mismo criterio que el paquete: «$$x$$» sin un «$» delante (un lookbehind rompería WebKit antiguo). */
function findInlineMath(text: string) {
  const pattern = /\$\$([^$\n]+?)\$\$(?!\$)/g;
  for (let match = pattern.exec(text); match; match = pattern.exec(text)) {
    if (match.index === 0 || text[match.index - 1] !== "$")
      return { index: match.index, text: match[0], data: { latex: match[1] } };
    pattern.lastIndex = match.index + 1;
  }
  return null;
}

export const InlineMath = Node.create<MathOptions>({
  name: "inlineMath",
  group: "inline",
  inline: true,
  atom: true,
  addOptions: () => ({ katexOptions: undefined }),
  addAttributes: () => latexAttribute,
  parseHTML: () => [{ tag: 'span[data-type="inline-math"]' }],
  renderHTML: ({ HTMLAttributes }) => ["span", mergeAttributes(HTMLAttributes, { "data-type": "inline-math" })],
  addCommands() {
    return {
      insertInlineMath:
        ({ latex, pos }) =>
        ({ editor, tr }) => {
          if (!latex) return false;
          const from = pos ?? editor.state.selection.from;
          tr.replaceWith(from, from, this.type.create({ latex }));
          return true;
        },
    };
  },
  addInputRules() {
    return [
      new InputRule({
        find: findInlineMath,
        handler: ({ state, range, match }) => {
          const latex = match.data?.latex;
          if (typeof latex !== "string") return null;
          state.tr.replaceWith(range.from, range.to, this.type.create({ latex }));
        },
      }),
    ];
  },
  addNodeView() {
    const { katexOptions } = this.options;
    return ({ node }) => {
      const dom = document.createElement("span");
      dom.className = "tiptap-mathematics-render";
      if (this.editor.isEditable) dom.classList.add("tiptap-mathematics-render--editable");
      dom.dataset.type = "inline-math";
      dom.setAttribute("data-latex", node.attrs.latex);
      renderInto(dom, node.attrs.latex, katexOptions, "inline-math-error");
      return { dom };
    };
  },
});

export const BlockMath = Node.create<MathOptions>({
  name: "blockMath",
  group: "block",
  atom: true,
  addOptions: () => ({ katexOptions: undefined }),
  addAttributes: () => latexAttribute,
  parseHTML: () => [{ tag: 'div[data-type="block-math"]' }],
  renderHTML: ({ HTMLAttributes }) => ["div", mergeAttributes(HTMLAttributes, { "data-type": "block-math" })],
  addCommands() {
    return {
      insertBlockMath:
        ({ latex, pos }) =>
        ({ commands, editor }) =>
          latex
            ? commands.insertContentAt(pos ?? editor.state.selection.from, { type: this.name, attrs: { latex } })
            : false,
    };
  },
  addInputRules() {
    return [
      new InputRule({
        find: /^\$\$\$([^$]+)\$\$\$$/,
        handler: ({ state, range, match }) => {
          const [, latex] = match;
          const { tr } = state;
          const $from = state.doc.resolve(range.from);
          const node = this.type.create({ latex });
          // Un párrafo que solo tiene la fórmula se sustituye entero; si no, solo el texto escrito.
          const whole =
            $from.depth > 0 &&
            $from.parent.isTextblock &&
            range.from === $from.start() &&
            range.to === $from.end() &&
            $from.node(-1).canReplaceWith($from.index(-1), $from.indexAfter(-1), this.type);
          tr.replaceWith(whole ? $from.before() : range.from, whole ? $from.after() : range.to, node);
        },
      }),
    ];
  },
  addNodeView() {
    const { katexOptions } = this.options;
    return ({ node }) => {
      const dom = document.createElement("div");
      const inner = document.createElement("div");
      dom.className = "tiptap-mathematics-render";
      if (this.editor.isEditable) dom.classList.add("tiptap-mathematics-render--editable");
      inner.className = "block-math-inner";
      dom.dataset.type = "block-math";
      dom.setAttribute("data-latex", node.attrs.latex);
      dom.appendChild(inner);
      renderInto(inner, node.attrs.latex, katexOptions, "block-math-error");
      return { dom };
    };
  },
});
