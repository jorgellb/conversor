import type { Download, Locator, Page } from "@playwright/test";

/**
 * Baja lo que da un enlace del resultado de ToolRunner, activándolo con el teclado (Intro) en lugar de con un clic.
 * La vista previa del resultado (D-314) se pinta encima del enlace cuando llega su código y su imagen, unos milisegundos
 * después de que aparezca «Resultado»: si el enlace baja entre el mousedown y el mouseup, el click va al <li> y no hay
 * descarga (Playwright solo comprueba el destino en el primer evento). En Firefox pasaba 3 de cada 40 veces.
 */
export async function downloadFrom(page: Page, link: Locator): Promise<Download> {
  const [file] = await Promise.all([page.waitForEvent("download"), link.press("Enter")]);
  return file;
}
