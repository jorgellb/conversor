// Dónde va y cuánto mide la marca de agua de una foto (marca-de-agua-imagen, D-456). Solo cuentas.
export interface Size {
  width: number;
  height: number;
}
export interface Point {
  x: number;
  y: number;
}

export interface MarkPlace {
  /** Lo que ocupa la marca, de 1 a 100 % del ancho (o del alto, si es más alta que ancha en proporción a la foto). */
  tamano: number;
  /** «arriba-izquierda», «centro»… o «mosaico». */
  posicion: string;
  /** En grados; positivo, en el sentido de las agujas del reloj. */
  angulo: number;
  /** Al borde de la foto o, en mosaico, entre una marca y otra: % del lado menor de la foto. */
  margen: number;
}

/** Medida de la marca sin girar y centros donde va. Girada y todo, nunca se sale de la foto (salvo el mosaico, que la llena). */
export function placeMark(photo: Size, mark: Size, o: MarkPlace): Size & { at: Point[] } {
  const angle = (o.angulo * Math.PI) / 180;
  const [c, s] = [Math.abs(Math.cos(angle)), Math.abs(Math.sin(angle))];
  const box = { width: mark.width * c + mark.height * s, height: mark.width * s + mark.height * c };
  const gap = (Math.min(photo.width, photo.height) * o.margen) / 100;
  const tiles = o.posicion === "mosaico";
  const room = (side: number) => Math.max(1, Math.min((side * o.tamano) / 100, tiles ? side : side - 2 * gap));
  const k = Math.min(room(photo.width) / box.width, room(photo.height) / box.height);
  const size = { width: Math.max(1, mark.width * k), height: Math.max(1, mark.height * k) };
  const [w, h] = [box.width * k, box.height * k];
  if (!tiles) {
    const along = (side: number, own: number, start: string, end: string) =>
      o.posicion.includes(start) ? gap + own / 2 : o.posicion.includes(end) ? side - gap - own / 2 : side / 2;
    return {
      ...size,
      at: [{ x: along(photo.width, w, "izquierda", "derecha"), y: along(photo.height, h, "arriba", "abajo") }],
    };
  }
  // Desde el centro hacia fuera, con las filas alternas corridas media marca: así no quedan calles vacías de arriba abajo.
  const [dx, dy] = [w + Math.max(gap, 1), h + Math.max(gap, 1)];
  const rows = Math.ceil((photo.height + h) / 2 / dy);
  const cols = Math.ceil((photo.width + w) / 2 / dx) + 1;
  const at: Point[] = [];
  for (let r = -rows; r <= rows; r += 1)
    for (let i = -cols; i <= cols; i += 1) {
      const x = photo.width / 2 + (i + (r % 2 ? 0.5 : 0)) * dx;
      const y = photo.height / 2 + r * dy;
      if (x + w / 2 > 0 && x - w / 2 < photo.width && y + h / 2 > 0 && y - h / 2 < photo.height) at.push({ x, y });
    }
  return { ...size, at };
}
