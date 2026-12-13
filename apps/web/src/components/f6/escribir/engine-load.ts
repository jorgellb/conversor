// escribir-pdf: descarga del editor (WriterEngine) por partes. Cada import() evalúa solo los módulos que aún no se han
// evaluado, y entre uno y otro se cede el hilo principal: en lugar de una tarea larga de ~200 ms en un móvil al evaluar
// TipTap y ProseMirror de golpe, varias cortas en las que la página sigue respondiendo. Los trozos de código los comparte
// Turbopack entre estos import() (cada módulo se descarga una vez).

type EngineModule = typeof import("./WriterEngine");

let engine: Promise<EngineModule> | null = null;

/** Deja pasar lo que espera en el hilo principal (pulsaciones, pintado) antes de seguir. */
function yieldToMain(): Promise<void> {
  const scheduler = (globalThis as { scheduler?: { yield?: () => Promise<void> } }).scheduler;
  if (typeof scheduler?.yield === "function") return scheduler.yield();
  return new Promise((resolve) => setTimeout(resolve, 0));
}

/** El editor, una sola vez. Si falla la descarga (sin conexión), se puede volver a pedir. */
export function loadWriterEngine(): Promise<EngineModule> {
  engine ??= (async () => {
    // De lo que menos depende a lo que más: modelo y estado de ProseMirror, su vista, el núcleo de TipTap, el kit de
    // inicio (con los enlaces y linkify), las tablas y, por último, el resto de extensiones y el componente.
    await import("@tiptap/pm/state");
    await yieldToMain();
    await import("@tiptap/pm/view");
    await yieldToMain();
    await import("@tiptap/core");
    await yieldToMain();
    await import("@tiptap/starter-kit");
    await yieldToMain();
    await import("@tiptap/extension-table");
    await yieldToMain();
    return import("./WriterEngine");
  })().catch((err: unknown) => {
    engine = null;
    throw err;
  });
  return engine;
}
