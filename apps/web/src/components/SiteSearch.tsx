"use client";

// Buscador de la cabecera (D-312): en todas las páginas, con «/» o Ctrl/⌘+K. Antes solo había buscador en la portada y,
// desde una herramienta, a las otras 330 se llegaba por el menú. Las herramientas se piden al abrirlo (/api/search),
// no van en cada página; sin escribir, propone las usadas hace poco o las más usadas.
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";

import { recent } from "@/lib/prefs";
import { findTools, vocabulary } from "@/lib/search";
import { loadSearchIndex, type SearchIndex } from "@/lib/search-client";
import type { SearchTool } from "@/lib/search-index";

import { OWN_PERMISSIONS } from "./PageLink";

export type SiteSearchLabels = {
  open: string;
  title: string;
  placeholder: string;
  close: string;
  loading: string;
  error: string;
  retry: string;
  none: string;
  /** Con «{query}»: la búsqueda corregida. */
  corrected: string;
  popular: string;
  recent: string;
  inBrowser: string;
};

/** Escribiendo en un campo, «/» es una barra; en un editor de texto enriquecido, tampoco se le quita Ctrl+K. */
function editing(target: EventTarget | null): { field: boolean; rich: boolean } {
  const el = target instanceof HTMLElement ? target : null;
  const rich = Boolean(el?.isContentEditable) || el?.tagName === "TEXTAREA";
  return { field: rich || /^(INPUT|SELECT)$/.test(el?.tagName ?? ""), rich };
}

function SearchIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      <circle cx="11" cy="11" r="6.5" fill="none" stroke="currentColor" strokeWidth="2" />
      <path d="m16 16 4 4" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
    </svg>
  );
}

export function SiteSearch({ locale, labels }: { locale: string; labels: SiteSearchLabels }) {
  const router = useRouter();
  const dialogRef = useRef<HTMLDialogElement>(null);
  const listRef = useRef<HTMLUListElement>(null);
  const [index, setIndex] = useState<SearchIndex | null>(null);
  const [failed, setFailed] = useState(false);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const [recents, setRecents] = useState<string[]>([]);
  const id = useId();
  /** Lo buscado al pulsar Intro antes de que llegara la lista: se abre en cuanto llega, sin tener que pulsar otra vez. */
  const waiting = useRef("");

  const close = () => dialogRef.current?.close();

  const go = useCallback(
    (href: string) => {
      close();
      // Las páginas con cámara o micrófono se abren con una carga completa, como sus enlaces (PageLink, D-246).
      if (OWN_PERMISSIONS.test(href)) window.location.assign(href);
      else router.push(href);
    },
    [router],
  );

  const load = useCallback(() => {
    setFailed(false);
    loadSearchIndex(locale).then(
      (loaded) => {
        setIndex(loaded);
        const [first] = waiting.current
          ? findTools(waiting.current, loaded.tools, 1, vocabulary(loaded.tools)).tools
          : [];
        waiting.current = "";
        if (first && dialogRef.current?.open) go(first.href);
      },
      () => setFailed(true),
    );
  }, [locale, go]);

  const open = useCallback(() => {
    const dialog = dialogRef.current;
    if (!dialog || dialog.open) return;
    setRecents(recent());
    setQuery("");
    setActive(0);
    waiting.current = "";
    dialog.showModal();
    load();
  }, [load]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.isComposing || e.altKey) return;
      const where = editing(e.target);
      const k = (e.key === "k" || e.key === "K") && (e.metaKey || e.ctrlKey) && !e.shiftKey && !where.rich;
      const slash = e.key === "/" && !e.metaKey && !e.ctrlKey && !where.field;
      if (k || slash) {
        e.preventDefault();
        open();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  const vocab = useMemo(() => (index ? vocabulary(index.tools) : undefined), [index]);
  const view = useMemo(() => {
    if (!index) return { items: [] as SearchTool[], heading: null, corrected: null };
    if (!query.trim()) {
      const byId = new Map(index.tools.map((t) => [t.id, t]));
      const pick = (ids: string[]) => ids.map((x) => byId.get(x)).filter((t): t is SearchTool => Boolean(t));
      const mine = pick(recents).slice(0, 5);
      return mine.length
        ? { items: mine, heading: labels.recent, corrected: null }
        : { items: pick(index.popular), heading: labels.popular, corrected: null };
    }
    const found = findTools(query, index.tools, 8, vocab);
    return { items: found.tools, heading: null, corrected: found.corrected };
  }, [index, query, recents, vocab, labels.recent, labels.popular]);

  useEffect(() => {
    listRef.current?.querySelector(`[data-index="${active}"]`)?.scrollIntoView({ block: "nearest" });
  }, [active]);

  const optionId = (i: number) => `${id}-op-${i}`;
  const count = view.items.length;

  return (
    <>
      <button
        type="button"
        className="site-search-btn"
        onClick={open}
        aria-haspopup="dialog"
        aria-label={labels.open}
        onPointerEnter={() => void loadSearchIndex(locale).catch(() => undefined)}
      >
        <SearchIcon />
        <span className="site-search-text" aria-hidden="true">
          {labels.open}
        </span>
        <kbd className="site-search-kbd" aria-hidden="true">
          /
        </kbd>
      </button>
      <dialog
        ref={dialogRef}
        className="search-dialog"
        aria-labelledby={`${id}-title`}
        onClick={(e) => {
          if (e.target === e.currentTarget) close();
        }}
      >
        <div className="search-panel">
          <h2 id={`${id}-title`} className="sr-only">
            {labels.title}
          </h2>
          <div className="search-field">
            <SearchIcon />
            <input
              type="search"
              autoFocus
              autoComplete="off"
              spellCheck={false}
              enterKeyHint="go"
              placeholder={labels.placeholder}
              aria-label={labels.title}
              role="combobox"
              aria-expanded={count > 0}
              aria-controls={`${id}-list`}
              aria-autocomplete="list"
              aria-activedescendant={count ? optionId(Math.min(active, count - 1)) : undefined}
              value={query}
              onChange={(e) => {
                setQuery(e.target.value);
                setActive(0);
                waiting.current = "";
              }}
              onKeyDown={(e) => {
                // En un campo de búsqueda, Chromium y Firefox gastan el primer Esc en vaciarlo: aquí cierra siempre.
                if (e.key === "Escape") {
                  e.preventDefault();
                  close();
                } else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                  e.preventDefault();
                  if (count) setActive((a) => (a + (e.key === "ArrowDown" ? 1 : count - 1)) % count);
                } else if (e.key === "Enter" && count) {
                  e.preventDefault();
                  go(view.items[Math.min(active, count - 1)].href);
                } else if (e.key === "Enter" && !index) {
                  e.preventDefault();
                  waiting.current = query.trim();
                }
              }}
            />
            <button type="button" className="search-close" onClick={close}>
              {labels.close}
            </button>
          </div>
          <div className="search-body" aria-live="polite">
            {!index && !failed && <p className="muted search-note">{labels.loading}</p>}
            {failed && (
              <p className="search-note" role="alert">
                {labels.error}{" "}
                <button type="button" className="search-retry" onClick={load}>
                  {labels.retry}
                </button>
              </p>
            )}
            {index && query.trim() && !count && <p className="muted search-note">{labels.none}</p>}
            {view.corrected && (
              <p className="muted search-note" data-search-corrected>
                {labels.corrected.replace("{query}", view.corrected)}
              </p>
            )}
            {view.heading && count > 0 && (
              <p className="eyebrow search-heading" id={`${id}-heading`}>
                {view.heading}
              </p>
            )}
            <ul
              ref={listRef}
              id={`${id}-list`}
              role="listbox"
              aria-label={view.heading ?? labels.title}
              className="search-results"
            >
              {view.items.map((tool, i) => (
                // Sin enlace dentro: una opción no puede llevar otro control (axe, «nested-interactive»). Con Ctrl, ⌘ o la
                // rueda se abre en otra pestaña, como un enlace.
                <li
                  key={tool.id}
                  id={optionId(i)}
                  role="option"
                  aria-selected={i === active}
                  data-index={i}
                  data-href={tool.href}
                  className="search-option"
                  onPointerMove={() => setActive(i)}
                  onClick={(e) =>
                    e.metaKey || e.ctrlKey ? window.open(tool.href, "_blank", "noopener") : go(tool.href)
                  }
                  onAuxClick={(e) => {
                    if (e.button === 1) window.open(tool.href, "_blank", "noopener");
                  }}
                >
                  <span className="search-name">
                    {tool.name}
                    {tool.client && (
                      <span className="mm-local" title={labels.inBrowser} aria-label={labels.inBrowser} role="img" />
                    )}
                  </span>
                  <span className="search-summary">{tool.summary}</span>
                </li>
              ))}
            </ul>
          </div>
        </div>
      </dialog>
    </>
  );
}
