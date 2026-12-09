"use client";

import Link from "@/components/Link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";

import { otherLanguagePath } from "@/lib/language-path";

export function LanguageSwitch({
  slugs,
  label,
  ariaLabel,
}: {
  /** Slug de cada página de este idioma → el del otro (lib/site.ts, `languageSlugs`). */
  slugs: Record<string, string>;
  label: string;
  ariaLabel: string;
}) {
  const pathname = usePathname() || "/es";
  const target = otherLanguagePath(pathname, slugs);
  // Con los parámetros que haya (la conversión elegida en convertir-archivo, la búsqueda…), leídos al montar: useSearchParams
  // obligaría a renderizar la cabecera en el navegador.
  const [query, setQuery] = useState("");
  useEffect(() => {
    const search = window.location.search.includes("volver=") ? "" : window.location.search;
    if (!/^\/(es\/cuenta|en\/account)$/.test(pathname)) {
      setQuery(search);
      return;
    }
    // La vista del panel de la cuenta va en el fragmento (D-279).
    const sync = () => setQuery(`${search}${window.location.hash}`);
    sync();
    window.addEventListener("hashchange", sync);
    return () => window.removeEventListener("hashchange", sync);
  }, [pathname]);
  const lang = target.slice(1, 3);
  return (
    // El nombre accesible sale del contenido y empieza por el texto visible en cada ancho (WCAG 2.5.3): «English: Cambiar a
    // inglés» y, en pantallas estrechas, donde se ve «EN» (D-312), «EN: Cambiar a inglés». Con un aria-label fijo, en móvil
    // el texto visible («EN») no estaba en el nombre y axe lo marcaba en todas las páginas. La parte oculta va con `lang`
    // de la página; el nombre del idioma, con el suyo, para que el lector de pantalla lo pronuncie bien.
    <Link
      href={`${target}${query}`}
      hrefLang={lang}
      className="rounded border px-2 py-1"
      style={{ borderColor: "var(--line)" }}
    >
      <span className="lang-long" lang={lang}>
        {label}
      </span>
      <span className="lang-short" lang={lang}>
        {lang.toUpperCase()}
      </span>
      <span className="sr-only">: {ariaLabel}</span>
    </Link>
  );
}
