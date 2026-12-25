/** Cuánto falta para que acabe una tarea, al ritmo que lleva (D-427). */

const ENOUGH_MS = 20_000;
const ENOUGH_PROGRESS = 0.03;

/**
 * Recibe cada avance (de 0 a 1) y devuelve los minutos que faltan, o nada mientras no hay con qué calcularlo o falta menos
 * de un minuto. Cuenta desde el primer avance: antes, la tarea estaba en cola o cargando.
 */
export function pace(now: () => number = Date.now): (progress: number) => number | undefined {
  let start: { at: number; progress: number } | null = null;
  return (progress) => {
    if (progress <= 0) return undefined;
    start ??= { at: now(), progress };
    const spent = now() - start.at;
    const made = progress - start.progress;
    if (spent < ENOUGH_MS || made < ENOUGH_PROGRESS) return undefined;
    const left = ((1 - progress) * spent) / made / 60_000;
    return left >= 1 ? Math.round(left) : undefined;
  };
}
