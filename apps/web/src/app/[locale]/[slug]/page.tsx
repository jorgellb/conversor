import type { Metadata } from "next";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { headers } from "next/headers";
import Link from "@/components/Link";

import { PageLink } from "@/components/PageLink";
import { CategoryIcon, categoryColor } from "@/components/art/CategoryIcon";
import { notFound, permanentRedirect } from "next/navigation";

import {
  BoardEditor,
  BookmarksEditor,
  ChatPdfView,
  CardView,
  CollageView,
  CompareView,
  MermaidView,
  WriterView,
  CopyView,
  FormDesigner,
  PdfEditor,
  PdfViewer,
  QrGeneratorView,
  ScannerView,
  InvoiceDesigner,
  SearchView,
  SignatureRequestView,
  Viewer3D,
  GcodeViewer,
  RenderModelView,
  ToolRunner,
} from "@/components/LazyViews";
import { Feedback } from "@/components/Feedback";
import { CategoryPage } from "@/components/CategoryPage";
import { StaticPage } from "@/components/StaticPage";
import { ViewMessages, type ViewNamespace } from "@/components/ViewMessages";
import type { NextTool } from "@/components/ToolRunner";
import type { Locale } from "@/i18n/routing";
import { contentReady, toolContent } from "@/lib/content";
import { needsPass } from "@/lib/pass";
import { FileSourcesProvider } from "@/components/extras/FileSourcesProvider";
import { fileSources } from "@/lib/cloud-config";
import { disabledByEnv } from "@/lib/flags";
import { HeicHelp, HEVC_TOOLS } from "@/components/HeicHelp";
import {
  CATEGORIES,
  clientSpec,
  findTool,
  nameOf,
  PLANS,
  slugOf,
  summaryOf,
  TOOLS,
  toolBySlugEs,
  type ToolSpec,
} from "@/lib/registry";
import {
  alternatePaths,
  CATEGORY_PAGES,
  categoryOfSlug,
  categoryPath,
  PRIVATE_PAGES,
  staticKeyOf,
  toolPath,
  webUrl,
} from "@/lib/site";
import { converterRoute } from "@/lib/converter-route";
import { formatName } from "@/lib/conversions";
import { notFoundMetadata, openGraph, pageText } from "@/lib/page-text";

type Params = {
  params: Promise<{ locale: string; slug: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

/** Editores que necesitan más ancho que el resto de páginas (paneles a los lados del lienzo). */
const WIDE_TOOLS = [
  "crear-collage",
  "crear-tarjeta",
  "escribir-pdf",
  "mermaid-a-svg",
  "mermaid-a-png",
  "visor-3d",
  "visor-gcode",
];

const EDITORS: Record<string, "editar" | "rellenar" | "redactar" | "anotar" | "firmar"> = {
  "editar-pdf": "editar",
  "rellenar-pdf": "rellenar",
  "redactar-pdf": "redactar",
  "anotar-pdf": "anotar",
  "firmar-pdf": "firmar",
};

/** Diseñador de campos (A.3, F4-B1): crear-formulario-pdf es la misma herramienta empezando en blanco. */
const FORM_DESIGNERS = ["hacer-pdf-rellenable", "crear-formulario-pdf"];

/** Mensajes propios de la vista de cada herramienta (D-197); el resto de páginas solo recibe los comunes. */
const VIEW_OF: Record<string, readonly ViewNamespace[]> = {
  "marcadores-pdf": ["bookmarks"],
  "comparar-pdf": ["compare"],
  "escaner-pdf": ["scanner"],
  "copiar-de-pdf": ["copy"],
  "generar-codigo-qr": ["qr"],
  "crear-collage": ["collage"],
  "mermaid-a-svg": ["mermaid"],
  "crear-tarjeta": ["tarjeta", "collage"],
  "escribir-pdf": ["escribir"],
  "mermaid-a-png": ["mermaid"],
  "visor-3d": ["visor3d"],
  "visor-gcode": ["visor3d"],
  "render-modelo-3d": ["visor3d"],
  "chat-pdf": ["chatPdf"],
  "lector-pdf": ["viewer"],
  "imprimir-pdf": ["printjob"],
  "hacer-pdf-rellenable": ["formDesigner"],
  "crear-formulario-pdf": ["formDesigner"],
  "editar-pdf": ["editor"],
  "rellenar-pdf": ["editor"],
  "redactar-pdf": ["editor"],
  "anotar-pdf": ["editor"],
  "firmar-pdf": ["editor", "signPdf"],
  "solicitar-firmas": ["signRequest"],
  "crear-factura": ["invoice"],
  "crear-factura-electronica": ["invoice"],
  "pdf-a-factura-electronica": ["invoice"],
};

/** «Convertir en factura electrónica» (A.2) solo si crear-factura-electronica existe y está encendida. */
function einvoiceHref(locale: Locale): string | undefined {
  const target = toolBySlugEs("crear-factura-electronica");
  return target && !disabledByEnv(target.slug_es) ? toolPath(locale, target) : undefined;
}

function isIndexable(tool: ToolSpec, locale: Locale): boolean {
  return tool.indexable && tool.launch && !disabledByEnv(tool.slug_es) && contentReady(locale, tool.slug_es);
}

/** Un alias apunta a la página canónica de su herramienta (y a sus versiones en cada idioma). */
function canonicalSlug(tool: ToolSpec, locale: Locale): string {
  const target = tool.canonical_of ? toolBySlugEs(tool.canonical_of) : undefined;
  return slugOf(target ?? tool, locale);
}

function alternates(locale: Locale, slug: string) {
  const alt = alternatePaths(locale, slug);
  const base = webUrl();
  return {
    canonical: `${base}${alt[locale]}`,
    languages: { es: `${base}${alt.es}`, en: `${base}${alt.en}`, "x-default": `${base}${alt.es}` },
  };
}

export async function generateMetadata({ params, searchParams }: Params): Promise<Metadata> {
  const { locale: raw, slug } = await params;
  const locale = raw as Locale;
  const text = await pageText(locale, slug);
  // La página llama a notFound() (o redirige): sin metadatos propios, al hidratar salía el título de la portada.
  if (!text) return notFoundMetadata(locale);
  if (text.kind === "tool") {
    return {
      title: text.title,
      description: text.description,
      alternates: alternates(locale, canonicalSlug(text.tool, locale)),
      robots: isIndexable(text.tool, locale) ? undefined : { index: false, follow: true },
      openGraph: openGraph(locale, text.title, text.description),
    };
  }
  if (text.kind === "category") {
    return {
      title: text.title,
      description: text.description,
      alternates: alternates(locale, slug),
      openGraph: openGraph(locale, text.title, text.description),
    };
  }
  const { key } = text;
  if (key === "convertirArchivo") {
    // 7.22: la página se indexa; un enlace con una conversión (?de=bmp&a=ico), exista o no, lleva noindex y no apunta
    // con canonical a la página: noindex y canonical juntos son señales contrarias. Otros parámetros (utm_…) no cuentan.
    const search = await searchParams;
    const tf = await getTranslations({ locale, namespace: "fileConverter" });
    const route = converterRoute(search);
    const shared = search.de !== undefined || search.a !== undefined;
    const title = route ? tf("routeTitle", { from: formatName(route.from), to: formatName(route.to) }) : text.title!;
    return {
      title,
      description: text.description,
      openGraph: openGraph(locale, title, text.description),
      ...(shared ? { robots: { index: false, follow: true } } : { alternates: alternates(locale, slug) }),
    };
  }
  return {
    ...(text.title ? { title: text.title, openGraph: openGraph(locale, text.title, text.description) } : {}),
    ...(text.description ? { description: text.description } : {}),
    alternates: alternates(locale, slug),
    robots: PRIVATE_PAGES.includes(key) ? { index: false, follow: false } : undefined,
  };
}

/** Herramientas con un límite propio del plan (9.3) que se enseña en su tabla. */
const TOOL_LIMITS: Record<string, "ttsChars"> = { "pdf-a-audio": "ttsChars" };

function LimitsTable({
  tool,
  locale,
  t,
}: {
  tool: ToolSpec;
  locale: Locale;
  t: Awaited<ReturnType<typeof getTranslations>>;
}) {
  const number = new Intl.NumberFormat(locale === "es" ? "es-ES" : "en-GB");
  const paid = needsPass(clientSpec(tool, locale), {});
  type Row = readonly [string, (p: Record<string, unknown>) => string];
  // Con IA, lo que se agota antes son las peticiones del día, que solo da el pase (D-281).
  const aiRow: Row = ["aiRequests", (p) => (p.id === "pro" ? String(p.ai_requests_day) : t("needsPass"))];
  const rows: Row[] = [
    ["maxFile", (p) => t("mb", { value: Number(p.max_file_mb) })],
    ["filesPerTask", (p) => String(Math.min(Number(p.files_per_task), tool.max_files ?? Infinity))],
    [
      "dailyTasks",
      (p) => {
        // Sin pase, de una herramienta con formatos ligeros y pesados solo se pueden usar los ligeros (D-281).
        if (paid && p.id !== "pro") return t("lightOnly", { n: Number(p.light_tasks_day) });
        return String((tool.task_class ?? tool.cost_class) === "heavy" ? p.heavy_tasks_day : p.light_tasks_day);
      },
    ],
    ...(tool.cost_class === "ai" ? [aiRow] : []),
    ["retention", (p) => t("hours", { value: Number(p.retention_hours) })],
  ];
  if (tool.task_class === "ai")
    rows.splice(
      rows.findIndex(([key]) => key === "dailyTasks"),
      1,
    );
  if (TOOL_LIMITS[tool.slug_es] === "ttsChars") {
    rows.push([
      "ttsChars",
      (p) => (Number(p.tts_chars_task) > 0 ? number.format(Number(p.tts_chars_task)) : t("noAccess")),
    ]);
  }
  // Lo que pide el pase de 24 h no tiene límites gratis que enseñar (D-273 y D-281).
  const plans = paid && !tool.light_when?.length ? (["pro"] as const) : (["anon", "free", "pro"] as const);
  return (
    <table className="w-full text-left text-sm">
      <thead>
        <tr>
          <td className="py-1" />
          {plans.map((p) => (
            // En el móvil, «Pase 24 h» se partía en dos líneas y las cifras iban pegadas a la columna de al lado.
            <th key={p} scope="col" className="whitespace-nowrap py-1 pl-3">
              {t(p)}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map(([key, value]) => (
          <tr key={key} className="border-t" style={{ borderColor: "var(--line)" }}>
            <th scope="row" className="py-1 font-normal">
              {t(key)}
            </th>
            {plans.map((p) => (
              <td key={p} className="py-1 pl-3">
                {value(PLANS[p] as Record<string, unknown>)}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export default async function SlugPage({ params, searchParams }: Params) {
  const { locale: raw, slug } = await params;
  const locale = raw as Locale;
  setRequestLocale(locale);
  const tool = findTool(slug, locale);
  if (!tool) {
    const categoryId = categoryOfSlug(slug, locale);
    if (categoryId) return <CategoryPage id={categoryId} locale={locale} />;
    const key = staticKeyOf(slug, locale);
    if (!key) {
      // Una dirección del otro idioma (/es/merge-pdf, /en/precios) lleva a la de este, con su consulta (D-301).
      const moved = alternatePaths(locale === "es" ? "en" : "es", slug)[locale];
      if (moved === `/${locale}`) notFound();
      const query = new URLSearchParams(
        Object.entries(await searchParams).flatMap(([name, value]) =>
          (Array.isArray(value) ? value : value === undefined ? [] : [value]).map((v) => [name, v]),
        ),
      ).toString();
      permanentRedirect(query ? `${moved}?${query}` : moved);
    }
    return <StaticPage pageKey={key} locale={locale} search={await searchParams} />;
  }
  const nonce = (await headers()).get("x-nonce") ?? undefined;
  const t = await getTranslations({ locale, namespace: "tool" });
  const tf = await getTranslations({ locale, namespace: "faq" });
  const tl = await getTranslations({ locale, namespace: "limits" });
  const content = toolContent(locale, tool.slug_es);
  const name = nameOf(tool, locale);
  const formats = tool.inputs.map((e) => e.toUpperCase()).join(", ");
  const related = tool.related.map((s) => TOOLS.find((x) => x.slug_es === s)).filter((x): x is ToolSpec => Boolean(x));
  const nextTools: NextTool[] = TOOLS.filter(
    (x) => x.slug_es !== tool.slug_es && x.inputs.length > 0 && !disabledByEnv(x.slug_es) && !x.canonical_of,
  )
    .filter((x) => tool.outputs.some((o) => x.inputs.includes(o)))
    // Las relacionadas, delante: «Seguir con otra herramienta» enseña solo las primeras.
    .sort((a, b) => Number(tool.related.includes(b.slug_es)) - Number(tool.related.includes(a.slug_es)))
    .map((x) => ({ slug: x.slug_es, name: nameOf(x, locale), href: toolPath(locale, x), inputs: x.inputs }));
  // Adónde llevar un PDF que no ha podido procesarse (D-300): no a la propia herramienta ni a una apagada.
  const fixTool = (slug: string) => {
    const fix = slug !== tool.slug_es && !disabledByEnv(slug) ? toolBySlugEs(slug) : undefined;
    return fix ? toolPath(locale, fix) : undefined;
  };
  const url = `${webUrl()}${toolPath(locale, tool)}`;
  const category = CATEGORIES.find((c) => c.id === tool.category);
  const categoryName = category ? (locale === "en" ? category.en : category.es) : null;
  // Migas Inicio › categoría › herramienta (D-271): la categoría lleva a su apartado.
  const categoryHref = category && CATEGORY_PAGES[category.id] ? categoryPath(locale, category.id) : null;
  // Pase de 24 h (D-273): las herramientas que usan mucho servidor cuestan 1 €; el resto, nada.
  const paid = tool.where !== "client" && (tool.cost_class !== "light" || Boolean(tool.needs_video));
  const faq = content?.faq ?? [
    { q: tf("privacyQ"), a: tool.where === "client" ? tf("privacyClient") : tf("privacyServer") },
    { q: tf("freeQ"), a: paid ? tf("freeAPaid") : tf("freeA") },
    ...(tool.inputs.includes("pdf") ? [{ q: tf("passwordQ"), a: tf("passwordA") }] : []),
  ];
  const jsonLd = [
    {
      "@context": "https://schema.org",
      "@type": "SoftwareApplication",
      name,
      description: summaryOf(tool, locale),
      url,
      applicationCategory: "UtilitiesApplication",
      operatingSystem: "Web",
      offers: { "@type": "Offer", price: paid ? "1.00" : "0", priceCurrency: "EUR" },
    },
    {
      "@context": "https://schema.org",
      "@type": "BreadcrumbList",
      itemListElement: [
        { "@type": "ListItem", position: 1, name: t("breadcrumbHome"), item: `${webUrl()}/${locale}` },
        ...(categoryHref
          ? [{ "@type": "ListItem", position: 2, name: categoryName, item: `${webUrl()}${categoryHref}` }]
          : []),
        { "@type": "ListItem", position: categoryHref ? 3 : 2, name, item: url },
      ],
    },
  ];
  return (
    <div className={`mx-auto px-4 py-8 ${WIDE_TOOLS.includes(tool.slug_es) ? "max-w-7xl" : "max-w-4xl"}`}>
      <script
        type="application/ld+json"
        nonce={nonce}
        dangerouslySetInnerHTML={{ __html: JSON.stringify(jsonLd).replace(/</g, "\\u003c") }}
      />
      <header
        className="tool-hero relative mb-1 overflow-hidden rounded-3xl border px-5 py-4 sm:px-6"
        style={categoryColor(tool.category)}
      >
        <nav aria-label={t("breadcrumbLabel")} className="muted relative mb-2 text-xs">
          <Link href={`/${locale}`}>{t("breadcrumbHome")}</Link> ›{" "}
          {categoryHref && (
            <>
              <Link href={categoryHref}>{categoryName}</Link> ›{" "}
            </>
          )}
          <span aria-current="page">{name}</span>
        </nav>
        <div className="relative flex items-start gap-4">
          <span className="icon-tile mt-1 hidden h-12 w-12 sm:grid" style={categoryColor(tool.category)}>
            <CategoryIcon id={tool.category} size={26} />
          </span>
          <div>
            <p className="eyebrow">
              {categoryName}
              <span aria-hidden="true">·</span>
              {t(tool.where === "client" ? "badgeClient" : tool.where === "hybrid" ? "badgeHybrid" : "badgeServer")}
            </p>
            <h1 className="mt-0.5 text-3xl font-extrabold sm:text-[2.2rem]">{name}</h1>
            <p className="muted mt-1 max-w-2xl">{summaryOf(tool, locale)}</p>
          </div>
        </div>
      </header>
      <ViewMessages namespaces={VIEW_OF[tool.slug_es] ?? []}>
        <FileSourcesProvider available={fileSources()}>
          <div className="mt-6">
            {tool.slug_es === "montar-pdf" && !disabledByEnv(tool.slug_es) ? (
              <BoardEditor spec={clientSpec(tool, locale)} />
            ) : tool.slug_es === "marcadores-pdf" && !disabledByEnv(tool.slug_es) ? (
              <BookmarksEditor spec={clientSpec(tool, locale)} />
            ) : tool.slug_es === "comparar-pdf" && !disabledByEnv(tool.slug_es) ? (
              <CompareView spec={clientSpec(tool, locale)} />
            ) : tool.slug_es === "buscar-en-pdf" && !disabledByEnv(tool.slug_es) ? (
              <SearchView spec={clientSpec(tool, locale)} ocrHref={toolPath(locale, findTool("ocr-pdf")!)} />
            ) : tool.slug_es === "escaner-pdf" && !disabledByEnv(tool.slug_es) ? (
              <ScannerView spec={clientSpec(tool, locale)} />
            ) : tool.slug_es === "copiar-de-pdf" && !disabledByEnv(tool.slug_es) ? (
              <CopyView spec={clientSpec(tool, locale)} retentionHours={Number(PLANS.anon.retention_hours)} />
            ) : tool.slug_es === "generar-codigo-qr" && !disabledByEnv(tool.slug_es) ? (
              <QrGeneratorView spec={clientSpec(tool, locale)} />
            ) : tool.slug_es === "crear-collage" && !disabledByEnv(tool.slug_es) ? (
              <CollageView spec={clientSpec(tool, locale)} />
            ) : tool.slug_es === "escribir-pdf" && !disabledByEnv(tool.slug_es) ? (
              <WriterView spec={clientSpec(tool, locale)} />
            ) : tool.slug_es === "crear-tarjeta" && !disabledByEnv(tool.slug_es) ? (
              <CardView spec={clientSpec(tool, locale)} />
            ) : (tool.slug_es === "mermaid-a-svg" || tool.slug_es === "mermaid-a-png") &&
              !disabledByEnv(tool.slug_es) ? (
              <MermaidView spec={clientSpec(tool, locale)} />
            ) : tool.slug_es === "visor-3d" && !disabledByEnv(tool.slug_es) ? (
              <Viewer3D spec={clientSpec(tool, locale)} />
            ) : tool.slug_es === "visor-gcode" && !disabledByEnv(tool.slug_es) ? (
              <GcodeViewer spec={clientSpec(tool, locale)} />
            ) : tool.slug_es === "render-modelo-3d" && !disabledByEnv(tool.slug_es) ? (
              <RenderModelView spec={clientSpec(tool, locale)} />
            ) : tool.slug_es === "chat-pdf" && !disabledByEnv(tool.slug_es) ? (
              <ChatPdfView spec={clientSpec(tool, locale)} />
            ) : tool.slug_es === "lector-pdf" && !disabledByEnv(tool.slug_es) ? (
              <PdfViewer spec={clientSpec(tool, locale)} nextTools={nextTools} />
            ) : tool.slug_es === "crear-factura" && !disabledByEnv(tool.slug_es) ? (
              <InvoiceDesigner spec={clientSpec(tool, locale)} einvoiceHref={einvoiceHref(locale)} />
            ) : tool.slug_es === "pdf-a-factura-electronica" && !disabledByEnv(tool.slug_es) ? (
              <InvoiceDesigner spec={clientSpec(tool, locale)} electronic fromPdf />
            ) : tool.slug_es === "crear-factura-electronica" && !disabledByEnv(tool.slug_es) ? (
              <InvoiceDesigner spec={clientSpec(tool, locale)} electronic />
            ) : tool.slug_es === "solicitar-firmas" && !disabledByEnv(tool.slug_es) ? (
              <SignatureRequestView spec={clientSpec(tool, locale)} />
            ) : FORM_DESIGNERS.includes(tool.slug_es) && !disabledByEnv(tool.slug_es) ? (
              <FormDesigner spec={clientSpec(tool, locale)} startBlank={tool.slug_es === "crear-formulario-pdf"} />
            ) : EDITORS[tool.slug_es] && !disabledByEnv(tool.slug_es) ? (
              <PdfEditor mode={EDITORS[tool.slug_es]} spec={clientSpec(tool, locale)} nextTools={nextTools} />
            ) : (
              // Sin <Suspense> (D-269): React 19.2 saca del HTML inicial los límites que no caben en sus 12,8 kB y los muestra
              // hasta 300 ms después del primer pintado, y el artículo de debajo bajaba de golpe (CLS de 0,4 a 0,55).
              <ToolRunner
                spec={{ ...clientSpec(tool, locale), maxFiles: tool.max_files ?? 100 }}
                retentionHours={Number(PLANS.anon.retention_hours)}
                nextTools={nextTools}
                enabled={!disabledByEnv(tool.slug_es)}
                pdfaHref={tool.slug_es === "validar-pdfa" ? toolPath(locale, toolBySlugEs("pdf-a-pdfa")!) : undefined}
                fixTools={
                  tool.inputs.includes("pdf")
                    ? { repair: fixTool("reparar-pdf"), unlock: fixTool("desbloquear-pdf") }
                    : undefined
                }
              />
            )}
            {HEVC_TOOLS.includes(tool.slug_es) && disabledByEnv(tool.slug_es) && (
              <HeicHelp locale={locale} jpgHref={toolPath(locale, toolBySlugEs("jpg-a-pdf")!)} />
            )}
          </div>
        </FileSourcesProvider>
      </ViewMessages>
      <article className="mx-auto mt-12 flex max-w-4xl flex-col gap-8">
        <section>
          <h2 className="mb-3 text-2xl font-bold">{t("whatItDoes")}</h2>
          {(content?.intro ?? [summaryOf(tool, locale)]).map((p, i) => (
            <p key={i} className="mb-2">
              {p}
            </p>
          ))}
        </section>
        <section>
          <h2 className="mb-3 text-2xl font-bold">{t("steps")}</h2>
          <ol className="prose-steps">
            {(
              content?.steps ??
              (tool.inputs.length
                ? [t("step1", { formats }), t("step2"), tool.where === "client" ? t("step3Client") : t("step3Server")]
                : [
                    t("step1NoFiles"),
                    t("step2"),
                    tool.where === "client" ? t("step3ClientNoFiles") : t("step3ServerNoFiles"),
                  ])
            ).map((s, i) => (
              <li key={i} className="mb-1">
                {s}
              </li>
            ))}
          </ol>
        </section>
        {/* Sin archivos de entrada ni de salida (generar-contrasena), «Entrada: — · Salida: —» no decía nada. */}
        {(formats || tool.outputs.length > 0) && (
          <section>
            <h2 className="mb-3 text-2xl font-bold">{t("formats")}</h2>
            <p>
              {t("input")}: {formats || "—"}
            </p>
            <p>
              {t("output")}: {tool.outputs.map((e) => e.toUpperCase()).join(", ") || "—"}
            </p>
          </section>
        )}
        {tool.where !== "client" && (
          <section>
            <h2 className="mb-3 text-2xl font-bold">{t("limits")}</h2>
            <LimitsTable tool={tool} locale={locale} t={tl} />
          </section>
        )}
        <section>
          <h2 className="mb-3 text-2xl font-bold">{t("faq")}</h2>
          {faq.map((item) => (
            <details key={item.q} className="card mb-2 p-3">
              <summary className="cursor-pointer font-medium">{item.q}</summary>
              <p className="mt-2">{item.a}</p>
            </details>
          ))}
        </section>
        {related.length > 0 && (
          <section>
            <h2 className="mb-3 text-2xl font-bold">{t("related")}</h2>
            <ul className="flex flex-wrap gap-2">
              {related.map((r) => (
                <li key={r.slug_es}>
                  <PageLink className="chip no-underline" href={toolPath(locale, r)}>
                    {nameOf(r, locale)}
                  </PageLink>
                </li>
              ))}
            </ul>
          </section>
        )}
      </article>
      <Feedback tool={tool.slug_es} />
    </div>
  );
}
