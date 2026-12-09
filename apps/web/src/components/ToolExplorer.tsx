"use client";

import { useTranslations } from "next-intl";
import { PageLink } from "@/components/PageLink";
import { useEffect, useMemo, useState } from "react";

import { useEarlyInput } from "@/lib/early-input";
import { findTools, vocabulary } from "@/lib/search";
import { favorites, frequent, recent, toggleFavorite } from "@/lib/prefs";

export interface ToolLink {
  slug: string;
  href: string;
  name: string;
  summary: string;
  category: string;
  /** Dónde se ejecuta (D-271: las tarjetas de los apartados marcan las que trabajan en el navegador). */
  where?: string;
}

export function FavoriteStar({ slug, name }: { slug: string; name: string }) {
  const t = useTranslations("tool");
  const [on, setOn] = useState(false);
  useEffect(() => {
    const sync = () => setOn(favorites().includes(slug));
    sync();
    window.addEventListener("conversor:prefs", sync);
    return () => window.removeEventListener("conversor:prefs", sync);
  }, [slug]);
  return (
    <button
      type="button"
      aria-pressed={on}
      aria-label={`${on ? t("unfavorite") : t("favorite")}: ${name}`}
      // 36 px para el dedo (eran 18 × 20, encima del enlace de la tarjeta), con el margen negativo para que la tarjeta
      // no cambie de tamaño.
      className="-m-2 grid h-9 w-9 place-items-center rounded-full text-xl leading-none hover:bg-[var(--card-2)]"
      style={{ color: on ? "var(--color-brand-500)" : "var(--muted)" }}
      onClick={() => setOn(toggleFavorite(slug).includes(slug))}
    >
      {on ? "★" : "☆"}
    </button>
  );
}

function List({ title, items }: { title: string; items: ToolLink[] }) {
  if (!items.length) return null;
  return (
    <section className="mt-4">
      <h2 className="eyebrow mb-2">{title}</h2>
      <ul className="flex flex-wrap gap-2">
        {items.map((tool) => (
          <li key={tool.slug}>
            <PageLink href={tool.href} className="chip no-underline">
              {tool.name}
            </PageLink>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** Buscador y listas personales (8.1), guardadas en el navegador. */
export function ToolExplorer({ tools }: { tools: ToolLink[] }) {
  const t = useTranslations("home");
  const [query, setQuery] = useState("");
  useEarlyInput();
  const [prefs, setPrefs] = useState<{ fav: string[]; rec: string[]; freq: string[] }>({ fav: [], rec: [], freq: [] });
  useEffect(() => {
    const sync = () => setPrefs({ fav: favorites(), rec: recent(), freq: frequent() });
    sync();
    window.addEventListener("conversor:prefs", sync);
    return () => window.removeEventListener("conversor:prefs", sync);
  }, []);
  const bySlug = useMemo(() => new Map(tools.map((tool) => [tool.slug, tool])), [tools]);
  const pick = (slugs: string[]) => slugs.map((s) => bySlug.get(s)).filter((x): x is ToolLink => Boolean(x));
  const vocab = useMemo(() => vocabulary(tools), [tools]);
  // Con erratas corregidas (D-312), como el buscador de la cabecera.
  const { tools: results, corrected } = useMemo(
    () => (query.trim() ? findTools(query, tools, 12, vocab) : { tools: [] as ToolLink[], corrected: null }),
    [query, tools, vocab],
  );
  return (
    <div>
      <label htmlFor="buscar" className="sr-only">
        {t("searchLabel")}
      </label>
      <div className="relative">
        <svg
          className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2"
          width="20"
          height="20"
          viewBox="0 0 24 24"
          aria-hidden="true"
          focusable="false"
          style={{ color: "var(--muted)" }}
        >
          <circle cx="11" cy="11" r="6.5" fill="none" stroke="currentColor" strokeWidth="2" />
          <path d="m16 16 4 4" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
        </svg>
        <input
          id="buscar"
          type="search"
          className="field py-3 pl-11 text-lg"
          placeholder={t("searchPlaceholder")}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          autoComplete="off"
        />
      </div>
      {/* El aviso de «ninguna», en una región que está siempre en la página: si aparece ya con el texto dentro, no
          siempre se anuncia. */}
      <p className={query.trim() && results.length === 0 ? "muted mt-3" : "sr-only"} role="status">
        {query.trim() && results.length === 0 ? t("noResults") : ""}
      </p>
      {query.trim() && results.length > 0 && (
        <ul className="mt-3 flex flex-col gap-1" aria-live="polite">
          {corrected && (
            <li className="muted text-sm" data-search-corrected>
              {t("searchCorrected", { query: corrected })}
            </li>
          )}
          {results.map((tool) => (
            <li key={tool.slug}>
              <PageLink
                href={tool.href}
                className="block rounded-lg px-3 py-2 no-underline transition-colors hover:bg-[var(--card-2)]"
              >
                <span className="font-medium">{tool.name}</span> <span className="muted text-sm">— {tool.summary}</span>
              </PageLink>
            </li>
          ))}
        </ul>
      )}
      <List title={t("favorites")} items={pick(prefs.fav)} />
      <List title={t("recent")} items={pick(prefs.rec.slice(0, 8))} />
      <List title={t("frequent")} items={pick(prefs.freq)} />
    </div>
  );
}
