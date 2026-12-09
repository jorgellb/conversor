"use client";

import Link from "@/components/Link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";

export function LanguageSwitch({
  map,
  label,
  ariaLabel,
}: {
  map: Record<string, string>;
  label: string;
  ariaLabel: string;
}) {
  const pathname = usePathname() || "/es";
  const target = map[pathname.replace(/\/$/, "")] ?? (pathname.startsWith("/en") ? "/es" : "/en");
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
  return (
    // El nombre accesible empieza por el texto visible (WCAG 2.5.3): «English: Cambiar a inglés». En pantallas estrechas se
    // ve «EN» (D-312): con la lupa del buscador, el nombre de la web se quedaba en «Producto …».
    <Link
      href={`${target}${query}`}
      aria-label={`${label}: ${ariaLabel}`}
      hrefLang={target.slice(1, 3)}
      className="rounded border px-2 py-1"
      style={{ borderColor: "var(--line)" }}
    >
      <span className="lang-long">{label}</span>
      <span className="lang-short" aria-hidden="true">
        {target.slice(1, 3).toUpperCase()}
      </span>
    </Link>
  );
}
