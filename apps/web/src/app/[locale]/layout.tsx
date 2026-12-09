import type { Metadata, Viewport } from "next";
import { hasLocale, NextIntlClientProvider } from "next-intl";
import { getMessages, getTranslations, setRequestLocale } from "next-intl/server";
import localFont from "next/font/local";
import { headers } from "next/headers";
import { notFound } from "next/navigation";
import type { ReactNode } from "react";

import "../globals.css";

import { Footer } from "@/components/Footer";
import { Header } from "@/components/Header";
import { ServiceWorker } from "@/components/ServiceWorker";
import { AnimationsReady } from "@/components/art/AnimationsReady";
import { pickMessages } from "@/components/ViewMessages";
import { routing, type Locale } from "@/i18n/routing";
import { openGraph } from "@/lib/page-text";
import { PRE_HYDRATION_SCRIPT } from "@/lib/pre-hydration";
import { languageSlugs, SITE_NAME, webUrl } from "@/lib/site";

// Titulares y cifras (D-297): Fraunces variable (peso y tamaño óptico), solo el juego latino, desde el propio dominio.
// next/font la precarga y ajusta la serif de reserva a sus medidas, para que el titular no salte al llegar la fuente.
const fraunces = localFont({
  src: "../../fonts/fraunces-latin-opsz-normal.woff2",
  weight: "100 900",
  style: "normal",
  display: "swap",
  variable: "--font-fraunces",
  adjustFontFallback: "Times New Roman",
});

export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#ffffff" },
    { media: "(prefers-color-scheme: dark)", color: "#111317" },
  ],
};

export async function generateMetadata({ params }: { params: Promise<{ locale: string }> }): Promise<Metadata> {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "meta" });
  return {
    metadataBase: new URL(webUrl()),
    title: { default: `${t("homeTitle")} | ${SITE_NAME}`, template: `%s | ${SITE_NAME}` },
    description: t("homeDescription"),
    applicationName: SITE_NAME,
    manifest: `/${locale}/manifest.webmanifest`,
    // Al compartir el enlace (D-311): la portada y lo que no ponga los suyos; la imagen grande también en X.
    openGraph: openGraph(locale as Locale, t("homeTitle"), t("homeDescription")),
    twitter: { card: "summary_large_image" },
  };
}

export default async function LocaleLayout({
  children,
  params,
}: {
  children: ReactNode;
  params: Promise<{ locale: string }>;
}) {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();
  setRequestLocale(locale);
  // Leer las cabeceras hace la página dinámica: cada respuesta lleva su nonce de CSP (12.4).
  const nonce = (await headers()).get("x-nonce") ?? undefined;
  const messages = pickMessages((await getMessages()) as Record<string, unknown>);
  const t = await getTranslations({ locale, namespace: "nav" });
  return (
    <html lang={locale} className={fraunces.variable} suppressHydrationWarning>
      <body className="min-h-screen flex flex-col antialiased">
        {/* Apunta lo que se escribe o elige antes de hidratar (lib/early-input.ts lo entrega) y atiende los archivos soltados fuera de su recuadro. */}
        <script nonce={nonce} dangerouslySetInnerHTML={{ __html: PRE_HYDRATION_SCRIPT }} />
        <a href="#contenido" className="sr-only-focusable absolute left-2 top-2 z-50 btn">
          {t("skip")}
        </a>
        <NextIntlClientProvider locale={locale} messages={messages}>
          <Header locale={locale as Locale} languageSlugs={languageSlugs(locale as Locale)} />
          <main id="contenido" className="flex-1">
            {children}
          </main>
          <Footer locale={locale as Locale} />
          <ServiceWorker nonce={nonce} />
          <AnimationsReady />
        </NextIntlClientProvider>
      </body>
    </html>
  );
}
