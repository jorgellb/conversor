import { resolve } from "node:path";
import { pathToFileURL } from "node:url";

import { expect, test } from "@playwright/test";

// D-416: un correo guardado en PDF se presenta como prueba, y su cuerpo lo escribe quien lo envió. La página es la que hace
// `tools/media/correo.py` con un mensaje que intenta tapar la cabecera (tests/test_correo_calidad.py la compara y la rehace).
const PAGE = pathToFileURL(resolve(__dirname, "../fixtures/correo-hostil.html")).href;

test("el cuerpo de un correo no puede tapar ni cambiar su cabecera", async ({ page }) => {
  await page.emulateMedia({ media: "print" });
  await page.goto(PAGE);
  const cells = page.locator("body > table.conversor-cab").locator("th, td");
  await expect(cells).toHaveCount(8);
  const seen = await cells.evaluateAll((all) =>
    all.map((cell) => {
      const box = cell.getBoundingClientRect();
      const top = document.elementFromPoint(box.left + 12, box.top + box.height / 2);
      const style = getComputedStyle(cell);
      return {
        own: top === cell,
        visible: style.visibility,
        color: style.color,
        inside: box.top >= 0 && box.height > 10,
      };
    }),
  );
  for (const cell of seen) expect(cell).toMatchObject({ own: true, visible: "visible", inside: true });
  expect(new Set(seen.map((cell) => cell.color))).toEqual(new Set(["rgb(85, 85, 85)", "rgb(17, 17, 17)"]));
});
