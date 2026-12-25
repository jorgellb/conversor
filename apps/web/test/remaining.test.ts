import { expect, it } from "vitest";
import { pace } from "../src/lib/remaining";

it("dice los minutos que faltan al ritmo que lleva, y nada si aún no se sabe o falta poco (D-427)", () => {
  let clock = 1_000_000;
  const left = pace(() => clock);
  const after = (seconds: number, progress: number) => {
    clock += seconds * 1000;
    return left(progress);
  };
  expect(after(0, 0)).toBeUndefined();
  expect(after(300, 0)).toBeUndefined(); // en cola: ese rato no cuenta
  expect(after(5, 0.02)).toBeUndefined();
  expect(after(10, 0.1)).toBeUndefined(); // diez segundos no bastan
  expect(after(50, 0.12)).toBe(9); // un 10 % por minuto
  expect(after(240, 0.52)).toBe(5);
  expect(after(276, 0.95)).toBeUndefined(); // menos de un minuto
});

it("sin avance no se inventa nada", () => {
  let clock = 0;
  const left = pace(() => clock);
  left(0.3);
  clock = 600_000;
  expect(left(0.3)).toBeUndefined();
});
