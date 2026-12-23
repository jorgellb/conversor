import type { Download, Locator, Page } from "@playwright/test";

/** Baja lo que da un enlace del resultado de ToolRunner con un clic: no se mueve al llegar la vista previa (D-314). */
export async function downloadFrom(page: Page, link: Locator): Promise<Download> {
  const [file] = await Promise.all([page.waitForEvent("download"), link.click()]);
  return file;
}
