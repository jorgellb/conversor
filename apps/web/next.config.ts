import path from "node:path";

import type { NextConfig } from "next";
import createNextIntlPlugin from "next-intl/plugin";

import { wasmUrls } from "./scripts/wasm-assets.mjs";

const withNextIntl = createNextIntlPlugin("./src/i18n/request.ts");

const nextConfig: NextConfig = {
  output: "standalone",
  outputFileTracingRoot: path.join(import.meta.dirname, "../.."),
  transpilePackages: ["@conversor/client-tools", "@conversor/registry"],
  poweredByHeader: false,
  // La barra final la quita src/proxy.ts en el mismo salto que las mayúsculas y el slug del otro idioma (D-342): con la
  // de Next, /en/unir-pdf/ eran dos redirecciones. Las rutas que no pasan por el proxy (/api, /_next, archivos) se
  // sirven con o sin ella.
  skipTrailingSlashRedirect: true,
  reactStrictMode: true,
  typescript: {
    // La comprobación de tipos se hace con `npm run typecheck` (TypeScript 7) en la CI.
    ignoreBuildErrors: true,
  },
  images: { unoptimized: true },
  // D-231: elkjs (EPL-2.0) solo lo usa la disposición «elk» de Mermaid, que la web no ofrece: no se empaqueta.
  // D-236: en el navegador, `stream` vacío (jszip solo lo pide para su salida de Node; su polyfill traía un `Function(...)`
  // que la CSP anota) e is-generator-function sin construir funciones a partir de texto.
  turbopack: {
    resolveAlias: {
      "elkjs/lib/elk.bundled.js": "./src/lib/elk-stub.ts",
      "is-generator-function": "./src/lib/is-generator-function.js",
      stream: { browser: "./src/lib/stream-stub.cjs" },
    },
  },
  webpack: (config) => {
    config.resolve.alias = {
      ...config.resolve.alias,
      "elkjs/lib/elk.bundled.js": path.join(import.meta.dirname, "src/lib/elk-stub.ts"),
      "is-generator-function": path.join(import.meta.dirname, "src/lib/is-generator-function.js"),
    };
    if (!config.target || config.target === "web")
      config.resolve.fallback = {
        ...config.resolve.fallback,
        stream: path.join(import.meta.dirname, "src/lib/stream-stub.cjs"),
      };
    return config;
  },
  // URL del WebAssembly con el resumen de su contenido (scripts/copy-wasm.mjs lo copia a public/codecs/).
  env: { NEXT_PUBLIC_WASM_URLS: JSON.stringify(wasmUrls()) },
  // /sitemap.xml es el índice de los sitemaps por idioma (sitemap.ts los sirve en /sitemap/es.xml y /sitemap/en.xml, y
  // Next no deja una ruta propia en /sitemap.xml junto a esos metadatos).
  async rewrites() {
    return [{ source: "/sitemap.xml", destination: "/sitemap-index.xml" }];
  },
  async headers() {
    // Las cabeceras con valores de entorno (CSP con nonce) las pone src/proxy.ts en cada petición.
    return [
      {
        source: "/:path*",
        headers: [
          { key: "Strict-Transport-Security", value: "max-age=63072000; includeSubDomains; preload" },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=(), payment=(), usb=()" },
          { key: "Cross-Origin-Opener-Policy", value: "same-origin" },
        ],
      },
      {
        source: "/codecs/:file*",
        headers: [{ key: "Cache-Control", value: "public, max-age=31536000, immutable" }],
      },
      {
        source: "/fonts/:file*",
        headers: [{ key: "Cache-Control", value: "public, max-age=31536000, immutable" }],
      },
      {
        source: "/opencv/:file*",
        headers: [{ key: "Cache-Control", value: "public, max-age=31536000, immutable" }],
      },
      {
        // La cámara solo se permite en escaner-pdf, crear-collage, crear-tarjeta y firmar-pdf (12.4; la firma con la cámara de A.6); esta regla
        // va después y sustituye a la general.
        source:
          "/:locale(es|en)/:slug(escaner-pdf|pdf-scanner|crear-collage|collage-maker|crear-tarjeta|card-maker|firmar-pdf|sign-pdf)",
        headers: [
          { key: "Permissions-Policy", value: "camera=(self), microphone=(), geolocation=(), payment=(), usb=()" },
        ],
      },
      {
        // El dictado de escribir-pdf usa el micrófono con la Web Speech API del navegador (A.1, D-236).
        source: "/:locale(es|en)/:slug(escribir-pdf|write-pdf)",
        headers: [
          { key: "Permissions-Policy", value: "camera=(), microphone=(self), geolocation=(), payment=(), usb=()" },
        ],
      },
    ];
  },
};

export default withNextIntl(nextConfig);
