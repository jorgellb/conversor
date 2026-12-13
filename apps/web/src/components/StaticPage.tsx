import { getTranslations } from "next-intl/server";

import Link from "@/components/Link";

import type { Locale } from "@/i18n/routing";
import { fileSources } from "@/lib/cloud-config";
import { FileSourcesProvider } from "./extras/FileSourcesProvider";
import { formatName } from "@/lib/conversions";
import { converterRoute, converterRoutes } from "@/lib/converter-route";
import { disabledByEnv } from "@/lib/flags";
import { PLANS, TOOLS, clientSpec, nameOf, toolBySlugEs, type PlanLimits } from "@/lib/registry";
import { pagePath, toolPath, type StaticKey } from "@/lib/site";

import type { AuthLimits } from "./AuthPage";
import {
  AccountPage,
  AdminPage,
  AuthPage,
  ConverterPage,
  FileConverter,
  PassCheckout,
  PasswordPage,
  SignerPage,
  ToolRunner,
} from "./LazyViews";
import { ContactPage } from "./ContactPage";
import { CreatePdfPage } from "./CreatePdfPage";
import { HelpPage } from "./HelpPage";
import { LegalPage } from "./LegalPage";
import { PricingPage } from "./PricingPage";
import { FILE_SOURCE_NAMESPACES, TOOL_NAMESPACES, ViewMessages } from "./ViewMessages";

const ADMIN_EMAIL = process.env.ADMIN_EMAILS?.split(",")[0]?.trim() || "admin@ejemplo.test";

/** Dónde se hace la conversión elegida en convertir-archivo (las híbridas pasan al servidor con archivos grandes). */
const ROUTE_WHERE = { client: "routeClient", hybrid: "routeHybrid", server: "routeServer" } as const;

/** Lo que cambia al tener cuenta gratuita, con los límites reales de los planes (la página de registro los compara). */
function accountLimits(): AuthLimits {
  const rows: [AuthLimits[number]["key"], (p: PlanLimits) => string][] = [
    ["light", (p) => String(p.light_tasks_day)],
    ["maxFile", (p) => `${p.max_file_mb} MB`],
    ["files", (p) => String(p.files_per_task)],
    ["pdfPages", (p) => String(p.pdf_pages)],
    ["retention", (p) => `${p.retention_hours} h`],
  ];
  return rows.map(([key, value]) => ({ key, anon: value(PLANS.anon), free: value(PLANS.free) }));
}

export async function StaticPage({
  pageKey,
  locale,
  search = {},
}: {
  pageKey: StaticKey;
  locale: Locale;
  search?: Record<string, string | string[] | undefined>;
}) {
  const wrap = (children: React.ReactNode) => <div className="mx-auto max-w-4xl px-4 py-8">{children}</div>;
  const authWrap = (children: React.ReactNode) => (
    <div className="mx-auto max-w-5xl px-4 py-8 sm:py-12">
      <ViewMessages namespaces={["auth"]}>{children}</ViewMessages>
    </div>
  );
  switch (pageKey) {
    case "precios":
      return (
        <div className="mx-auto max-w-6xl px-4 py-8 sm:py-12">
          <PricingPage locale={locale} plans={PLANS} />
        </div>
      );
    case "pase":
      return (
        <div className="mx-auto max-w-5xl px-4 py-8 sm:py-12">
          <ViewMessages namespaces={["pass"]}>
            <PassCheckout />
          </ViewMessages>
        </div>
      );
    case "cuenta":
      return (
        <div className="mx-auto max-w-6xl px-4 py-8">
          <ViewMessages namespaces={["account", "auth"]}>
            <AccountPage
              tools={Object.fromEntries(
                TOOLS.map((x) => [x.slug_es, { name: nameOf(x, locale), href: toolPath(locale, x) }]),
              )}
            />
          </ViewMessages>
        </div>
      );
    case "admin":
      return wrap(
        <ViewMessages namespaces={["admin", "adminAi", "adminBilling"]}>
          <AdminPage tools={TOOLS.map((t) => ({ slug: t.slug_es, name: nameOf(t, locale) }))} />
        </ViewMessages>,
      );
    case "entrar":
      return authWrap(<AuthPage mode="signIn" />);
    case "firmarDocumento":
      return (
        <div className="mx-auto max-w-3xl px-4 py-8">
          <ViewMessages namespaces={["signerPage", "editor", "errors", "tool"]}>
            <SignerPage />
          </ViewMessages>
        </div>
      );
    case "registro":
      return authWrap(<AuthPage mode="signUp" limits={accountLimits()} />);
    case "recuperar":
      return authWrap(<PasswordPage mode="forgot" />);
    case "nuevaContrasena":
      return authWrap(<PasswordPage mode="reset" />);
    case "crearPdf":
      return wrap(<CreatePdfPage locale={locale} />);
    case "conversorPdf": {
      const tools = TOOLS.filter((t) => (t.where !== "client" || t.inputs.length) && !t.canonical_of).map((t) => ({
        name: nameOf(t, locale),
        href: toolPath(locale, t),
        inputs: t.inputs,
        outputs: t.outputs,
      }));
      return wrap(
        <FileSourcesProvider available={fileSources()}>
          <ViewMessages namespaces={["converter", ...FILE_SOURCE_NAMESPACES]}>
            <ConverterPage tools={tools} />
          </ViewMessages>
        </FileSourcesProvider>,
      );
    }
    case "convertirArchivo": {
      const tf = await getTranslations({ locale, namespace: "fileConverter" });
      const tt = await getTranslations({ locale, namespace: "tool" });
      const route = converterRoute(search);
      const tool = route ? toolBySlugEs(route.tool) : undefined;
      if (route && tool) {
        // Conversión elegida (o enlace compartido): la herramienta que la hace, aquí mismo y con el formato fijado.
        const names = { from: formatName(route.from), to: formatName(route.to) };
        return wrap(
          <FileSourcesProvider available={fileSources()}>
            <ViewMessages namespaces={TOOL_NAMESPACES}>
              <div className="flex flex-col gap-4" data-converter-route={`${route.from}>${route.to}`}>
                <nav aria-label={tt("breadcrumbLabel")} className="muted text-sm">
                  <Link href={pagePath(locale, "convertirArchivo")}>{tf("title")}</Link> › {names.from} → {names.to}
                </nav>
                <h1 className="text-3xl font-bold">{tf("routeTitle", names)}</h1>
                <p className="muted">{tf(ROUTE_WHERE[route.where], { tool: nameOf(tool, locale) })}</p>
                <ToolRunner
                  spec={{ ...clientSpec(tool, locale), maxFiles: tool.max_files ?? 100 }}
                  retentionHours={Number(PLANS.anon.retention_hours)}
                  nextTools={[]}
                  enabled={!disabledByEnv(tool.slug_es)}
                  preset={route.preset}
                />
                <Link className="btn-secondary btn self-start" href={pagePath(locale, "convertirArchivo")}>
                  {tf("change")}
                </Link>
              </div>
            </ViewMessages>
          </FileSourcesProvider>,
        );
      }
      const routes = Object.fromEntries(
        Object.entries(converterRoutes()).map(([from, list]) => [
          from,
          list.map((r) => ({ to: r.to, where: r.where })),
        ]),
      );
      return wrap(
        <FileSourcesProvider available={fileSources()}>
          <ViewMessages namespaces={["fileConverter", ...FILE_SOURCE_NAMESPACES]}>
            <FileConverter routes={routes} basePath={pagePath(locale, "convertirArchivo")} />
          </ViewMessages>
        </FileSourcesProvider>,
      );
    }
    case "ayuda":
      return wrap(<HelpPage locale={locale} />);
    case "contacto":
      return wrap(<ContactPage locale={locale} email={ADMIN_EMAIL} />);
    default:
      return wrap(<LegalPage pageKey={pageKey} locale={locale} email={ADMIN_EMAIL} />);
  }
}
