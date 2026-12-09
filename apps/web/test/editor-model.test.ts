import { describe, expect, it } from "vitest";

import {
  bbox,
  centeredObj,
  closePolygonIn,
  closesPolygon,
  polygonVertices,
  resizeBy,
  type EditorPage,
  type Obj,
  type Style,
  type Tool,
} from "../src/components/editor/model";

const STYLE: Style = {
  color: "#000000",
  fill: null,
  strokeWidth: 2,
  opacity: 1,
  font: "sans",
  size: 14,
  bold: false,
  italic: false,
  align: "left",
};

const page = (objects: Obj[]): EditorPage => ({
  key: "p0",
  source: null,
  baseWidth: 595,
  baseHeight: 842,
  rotate: 0,
  objects,
});

describe("polígono con el dedo", () => {
  // Tres vértices puestos y el que sigue al dedo (repetido en el último toque).
  const draft: [number, number][] = [
    [100, 100],
    [200, 100],
    [150, 200],
    [150, 200],
  ];

  it("pulsar cerca del primer vértice lo cierra si ya hay tres", () => {
    expect(closesPolygon(draft, [104, 97], 12)).toBe(true);
    expect(closesPolygon(draft, [130, 100], 12)).toBe(false);
  });

  it("con menos de tres vértices, pulsar el primero no cierra (sería una línea)", () => {
    expect(
      closesPolygon(
        [
          [100, 100],
          [200, 100],
          [101, 101],
        ],
        [101, 101],
        12,
      ),
    ).toBe(false);
  });

  it("los vértices definitivos no llevan el que sigue al puntero ni los repetidos del doble clic", () => {
    expect(polygonVertices(draft)).toEqual([
      [100, 100],
      [200, 100],
      [150, 200],
    ]);
    expect(
      polygonVertices([
        [0, 0],
        [50, 0],
        [50, 0.5],
        [50, 50],
        [60, 60],
      ]),
    ).toEqual([
      [0, 0],
      [50, 0],
      [50, 50],
    ]);
  });

  it("terminar el polígono lo deja con sus vértices o lo quita si no llega a tres", () => {
    const poly: Obj = { id: "a", type: "polygon", points: draft, stroke: "#000000" };
    const other: Obj = { id: "b", type: "check", x: 0, y: 0, size: 10 };
    const [done] = closePolygonIn([page([poly, other])], { page: 0, id: "a" });
    expect(done.objects).toHaveLength(2);
    expect(done.objects[0]).toMatchObject({ points: polygonVertices(draft) });
    const short: Obj = {
      id: "a",
      type: "polygon",
      points: [
        [0, 0],
        [10, 10],
        [10, 10],
      ],
      stroke: "#000000",
    };
    expect(closePolygonIn([page([short, other])], { page: 0, id: "a" })[0].objects).toEqual([other]);
  });
});

describe("cambiar el tamaño con Alt + flechas", () => {
  it("un rectángulo crece desde su esquina y no baja de 4 pt", () => {
    const rect: Obj = { id: "r", type: "rect", x: 10, y: 10, width: 100, height: 50, stroke: "#000000" };
    expect(bbox(resizeBy(rect, 10, -5))).toEqual({ x: 10, y: 10, width: 110, height: 45 });
    expect(bbox(resizeBy(rect, -500, -500))).toMatchObject({ width: 4, height: 4 });
  });

  it("una línea mueve su extremo final, como su segunda asa", () => {
    const line: Obj = { id: "l", type: "line", x1: 0, y1: 0, x2: 50, y2: 0, stroke: "#000000" };
    expect(resizeBy(line, 10, 5)).toMatchObject({ x1: 0, y1: 0, x2: 60, y2: 5 });
  });

  it("lo que no tiene asa (notas, trazos) se queda igual", () => {
    const note: Obj = { id: "n", type: "note", x: 5, y: 5, text: "hola" };
    expect(resizeBy(note, 10, 10)).toBe(note);
  });
});

describe("colocar con el teclado en el centro de la página", () => {
  const opts = { id: "x", today: "09/12/2026" };

  it("cada forma queda centrada en la página", () => {
    for (const tool of ["rect", "ellipse", "whiteout", "highlight", "line", "arrow", "polygon", "check"] as Tool[]) {
      const obj = centeredObj(tool, 600, 800, STYLE, opts)!;
      const box = bbox(obj);
      expect(box.x + box.width / 2, tool).toBeCloseTo(300, 0);
      expect(box.y + box.height / 2, tool).toBeCloseTo(400, 0);
    }
  });

  it("el polígono es un pentágono y la fecha lleva la de hoy", () => {
    const poly = centeredObj("polygon", 600, 800, STYLE, opts);
    expect(poly?.type === "polygon" && poly.points).toHaveLength(5);
    const date = centeredObj("date", 600, 800, STYLE, opts);
    expect(date).toMatchObject({ type: "text", text: "09/12/2026" });
    expect(centeredObj("text", 600, 800, STYLE, opts)).toMatchObject({ type: "text", text: "" });
  });

  it("tapar usa el color de la redacción si lo hay y el resaltado no es negro", () => {
    expect(centeredObj("whiteout", 600, 800, STYLE, { ...opts, redactColor: "#123456" })).toMatchObject({
      color: "#123456",
    });
    expect(centeredObj("whiteout", 600, 800, STYLE, opts)).toMatchObject({ color: "#FFFFFF" });
    expect(centeredObj("highlight", 600, 800, STYLE, opts)).toMatchObject({ color: "#FFEB3B", opacity: 0.5 });
  });

  it("elegir, mano alzada, imagen y firma no se colocan así", () => {
    for (const tool of ["select", "ink", "image", "signature", "initials"] as Tool[])
      expect(centeredObj(tool, 600, 800, STYLE, opts), tool).toBeNull();
  });
});
