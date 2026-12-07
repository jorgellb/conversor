/** «Ahorro de datos» del navegador (Chrome en Android, sobre todo): lo que no hace falta no se descarga (D-314, D-316). */
export function saveData(): boolean {
  if (typeof navigator === "undefined") return false;
  return Boolean((navigator as Navigator & { connection?: { saveData?: boolean } }).connection?.saveData);
}
