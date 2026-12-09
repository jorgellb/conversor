// Plantilla común de los correos de la cuenta (Better Auth): texto plano y HTML sencillo con la misma información.
// Es la gemela de `packages/core/core/mails.py`, la del servidor (enviar por correo, firmas, recibos): si cambia el
// aspecto aquí, cambia allí. Línea sobria de la web (D-274): tinta, una línea fina y el naranja de la marca solo en el
// botón; una columna fluida hasta 560 px (móvil) y colores de su tema oscuro para los clientes que lo piden.
import type { Locale } from "@/i18n/routing";

export type Block =
  | { kind: "p"; text: string }
  /** La acción del correo: botón con texto que dice qué hace y, debajo, el mismo enlace en claro. */
  | { kind: "button"; label: string; url: string }
  | { kind: "link"; label: string; url: string }
  /** Letra pequeña al pie. Solo se enlazan las direcciones de `links` (son nuestras). */
  | { kind: "note"; text: string; links?: string[] };

export interface Mail {
  subject: string;
  text: string;
  html: string;
}

const FALLBACK: Record<Locale, string> = {
  es: "Si el botón no funciona, copia y pega este enlace en el navegador:",
  en: "If the button does not work, copy and paste this link into your browser:",
};

const FONT = "Inter,-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif";
const STYLE =
  ":root{color-scheme:light dark}a{color:#a14d07}" +
  "@media (prefers-color-scheme:dark){" +
  ".m-bg{background:#0e1013!important}.m-card{background:#15181c!important;border-color:#262a31!important}" +
  ".m-fg{color:#eceef1!important}.m-muted{color:#a3a9b4!important}a{color:#f0954a!important}" +
  "a.m-btn{background:#b35609!important;color:#ffffff!important}}";
const P = "margin:0 0 16px;font-size:16px;line-height:1.55;color:#15171b";
const SMALL = "margin:0 0 10px;font-size:13px;line-height:1.5;color:#5a606b";
const A = "color:#a14d07;word-break:break-all";

/** Escapa lo que va dentro del HTML (también comillas, por los atributos). */
export function escapeHtml(value: string): string {
  return value
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#x27;");
}

const esc = (value: string) => escapeHtml(value).replace(/\n/g, "<br>");

/** Valor de cabecera de una sola línea: un dato con saltos de línea no puede añadir cabeceras. */
export function headerValue(value: string, limit = 200): string {
  return value.split(/\s+/).filter(Boolean).join(" ").slice(0, limit);
}

function textOf(block: Block): string {
  switch (block.kind) {
    case "p":
    case "note":
      return block.text;
    case "button":
    case "link":
      return `${block.label}:\n${block.url}`;
  }
}

function htmlOf(block: Block, locale: Locale): string {
  switch (block.kind) {
    case "p":
      return `<p class="m-fg" style="${P}">${esc(block.text)}</p>`;
    case "button": {
      const url = escapeHtml(block.url);
      return (
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:8px 0 12px">' +
        `<tr><td style="border-radius:6px;background:#b35609"><a class="m-btn" href="${url}" ` +
        'style="display:inline-block;padding:12px 20px;border-radius:6px;background:#b35609;color:#ffffff;' +
        `font-size:16px;font-weight:600;line-height:1.25;text-decoration:none">${esc(block.label)}</a></td></tr></table>` +
        `<p class="m-muted" style="margin:0 0 20px;font-size:13px;line-height:1.5;color:#5a606b">${esc(FALLBACK[locale])}` +
        `<br><a href="${url}" style="${A}">${url}</a></p>`
      );
    }
    case "link": {
      const url = escapeHtml(block.url);
      return `<p class="m-fg" style="${P}">${esc(block.label)}:<br><a href="${url}" style="${A}">${url}</a></p>`;
    }
    case "note": {
      let text = esc(block.text);
      for (const link of block.links ?? []) {
        const safe = escapeHtml(link);
        text = text.replace(safe, `<a href="${safe}" style="${A}">${safe}</a>`);
      }
      return `<p class="m-muted" style="${SMALL}">${text}</p>`;
    }
  }
}

/**
 * El correo en texto y en HTML. El texto plano lleva primero el enlace de la acción (las e2e lo leen así en Mailpit) y
 * termina con quién lo manda y su web; `notes` va al pie del HTML, en letra pequeña.
 */
export function compose(
  locale: Locale,
  site: string,
  web: string,
  subject: string,
  blocks: Block[],
  notes: Block[] = [],
): Mail {
  const home = `${web.replace(/\/$/, "")}/${locale}`;
  const title = headerValue(subject);
  const text = `${[...blocks, ...notes].map(textOf).join("\n\n")}\n\n-- \n${site}\n${home}\n`;
  // Lo que la bandeja enseña junto al asunto: el primer párrafo que no sea un saludo.
  const first = blocks.find((b) => b.kind === "p" && !/^[^.]{0,60}[:,]$/.test(b.text));
  const preheader = first && first.kind === "p" ? first.text.slice(0, 140) : "";
  const body = blocks.map((b) => htmlOf(b, locale)).join("");
  const foot = notes.map((b) => htmlOf(b, locale)).join("");
  const html =
    `<!DOCTYPE html><html lang="${locale}"><head><meta charset="utf-8">` +
    '<meta name="viewport" content="width=device-width,initial-scale=1">' +
    '<meta name="color-scheme" content="light dark"><meta name="supported-color-schemes" content="light dark">' +
    `<title>${escapeHtml(title)}</title><style>${STYLE}</style></head>` +
    `<body class="m-bg" style="margin:0;padding:0;background:#f3f3f1;font-family:${FONT}">` +
    `<div style="display:none;max-height:0;overflow:hidden;opacity:0">${escapeHtml(preheader)}</div>` +
    '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" class="m-bg" ' +
    'style="background:#f3f3f1"><tr><td align="center" style="padding:24px 12px">' +
    '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" class="m-card" ' +
    'style="max-width:560px;background:#ffffff;border:1px solid #e6e6e2;border-radius:8px">' +
    '<tr><td style="padding:28px 24px 12px">' +
    `<p class="m-fg" style="margin:0 0 20px;font-size:15px;font-weight:700;color:#15171b">${escapeHtml(site)}</p>` +
    `${body}</td></tr>` +
    (foot ? `<tr><td style="padding:4px 24px 16px;border-top:1px solid #e6e6e2">${foot}</td></tr>` : "") +
    "</table>" +
    '<p class="m-muted" style="margin:16px 0 0;font-size:12px;line-height:1.5;color:#5a606b">' +
    `<a href="${escapeHtml(home)}" style="color:#5a606b">${escapeHtml(site)}</a></p>` +
    "</td></tr></table></body></html>";
  return { subject: title, text, html };
}
