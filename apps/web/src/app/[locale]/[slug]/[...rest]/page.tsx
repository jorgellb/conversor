import { notFound } from "next/navigation";

// Rutas de más de un tramo (/es/pdf/a/word): la página de «no encontrada» del idioma, con su cabecera, su pie y sus
// propuestas, en vez de la de fuera de /es y /en, que no tiene nada (D-301).
export default function NestedNotFound(): never {
  notFound();
}
