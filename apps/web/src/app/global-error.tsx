"use client";

import { useEffect } from "react";

const BOX = { maxWidth: "32rem", margin: "0 auto", padding: "4rem 1rem", textAlign: "center" } as const;
const BUTTON = {
  font: "inherit",
  padding: "0.6rem 1.1rem",
  borderRadius: "0.5rem",
  border: "1px solid currentColor",
  background: "transparent",
  color: "inherit",
  cursor: "pointer",
} as const;

/**
 * Si falla hasta la plantilla (cabecera, pie, textos), Next pinta esto en lugar de su «Application error» en inglés
 * (D-305). Sin textos traducidos ni estilos de la web, que pueden ser justo lo que ha fallado: en los dos idiomas a la vez.
 */
export default function GlobalError({ error }: { error: Error & { digest?: string } }) {
  useEffect(() => console.error(error), [error]);
  return (
    // `color-scheme` en <html>: es el que pinta el fondo de toda la ventana (en <body> el modo oscuro quedaba sobre blanco).
    <html lang="es" style={{ colorScheme: "light dark" }}>
      <body style={{ margin: 0, fontFamily: "system-ui, sans-serif", lineHeight: 1.6 }}>
        <main style={BOX} role="alert">
          <h1 style={{ fontSize: "1.75rem", lineHeight: 1.25 }}>No se ha podido mostrar la página</h1>
          <p lang="en" style={{ opacity: 0.75 }}>
            The page could not be shown
          </p>
          <p>
            Vuelve a cargarla para intentarlo otra vez. <span lang="en">Reload it to try again.</span>
          </p>
          <p
            style={{ display: "flex", gap: "0.5rem", justifyContent: "center", flexWrap: "wrap", marginTop: "1.5rem" }}
          >
            <button type="button" style={BUTTON} onClick={() => window.location.reload()}>
              Volver a cargar · <span lang="en">Reload</span>
            </button>
            {/* La raíz lleva al inicio en el idioma del navegador. Con la app rota, una carga completa y no la navegación de Next. */}
            {/* oxlint-disable-next-line nextjs/no-html-link-for-pages */}
            <a href="/" style={{ ...BUTTON, textDecoration: "none" }}>
              Ir al inicio · <span lang="en">Home</span>
            </a>
          </p>
          {error.digest && (
            <p style={{ marginTop: "2rem", fontSize: "0.875rem", opacity: 0.75 }}>
              Código · <span lang="en">Code</span>: <code>{error.digest}</code>
            </p>
          )}
        </main>
      </body>
    </html>
  );
}
