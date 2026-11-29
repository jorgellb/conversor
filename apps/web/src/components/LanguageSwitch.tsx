"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";

export function LanguageSwitch({ map, label, ariaLabel }: { map: Record<string, string>; label: string; ariaLabel: string }) {
  const pathname = usePathname() || "/es";
  const target = map[pathname.replace(/\/$/, "")] ?? (pathname.startsWith("/en") ? "/es" : "/en");
  // Con los parámetros que haya (la conversión elegida en convertir-archivo, la búsqueda…), leídos al montar: useSearchParams
  // obligaría a renderizar la cabecera en el navegador.
  const [query, setQuery] = useState("");
  useEffect(() => setQuery(window.location.search.includes("volver=") ? "" : window.location.search), [pathname]);
  return (
    // El nombre accesible empieza por el texto visible (WCAG 2.5.3): «English: Cambiar a inglés».
    <Link href={`${target}${query}`} aria-label={`${label}: ${ariaLabel}`} hrefLang={target.slice(1, 3)} className="rounded border px-2 py-1" style={{ borderColor: "var(--line)" }}>
      {label}
    </Link>
  );
}
