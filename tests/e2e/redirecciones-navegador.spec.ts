import { expect, test } from "@playwright/test";

// D-342 (d): la barra final, las mayúsculas y el slug del otro idioma se arreglan en un solo 308 (src/proxy.ts, con
// `skipTrailingSlashRedirect`), con la consulta tal cual. test/proxy.test.ts prueba el proxy; esto, que Next no añade
// su propia redirección de la barra delante y que la respuesta llega relativa.
const CASES: [string, string][] = [
  ["/en/unir-pdf/", "/en/merge-pdf"],
  ["/en/unir-pdf", "/en/merge-pdf"],
  ["/es/unir-pdf/", "/es/unir-pdf"],
  ["/es/Unir-PDF", "/es/unir-pdf"],
  ["/ES/Unir-PDF/", "/es/unir-pdf"],
  ["/es/", "/es"],
  ["/en/Unir-PDF/?Origen=Correo&b=XyZ", "/en/merge-pdf?Origen=Correo&b=XyZ"],
  // «Redactar PDF» se llama ahora «Censurar PDF».
  ["/es/redactar-pdf", "/es/censurar-pdf"],
  ["/en/redactar-pdf", "/en/redact-pdf"],
];

for (const [from, to] of CASES)
  test(`${from} → 308 ${to} en un salto`, async ({ request }) => {
    const res = await request.get(from, { maxRedirects: 0 });
    expect(res.status()).toBe(308);
    expect(res.headers()["location"]).toBe(to);
    // Y ahí ya no hay otra redirección.
    const final = await request.get(to, { maxRedirects: 0 });
    expect(final.status()).toBe(200);
    expect(final.headers()["content-security-policy"]).toMatch(/'nonce-[^']+'/);
  });

test("las rutas que no son páginas no cambian de mayúsculas", async ({ request }) => {
  // Un token o una ruta desconocida: 404, sin redirigir a la versión en minúsculas.
  expect((await request.get("/es/AbCdEf123", { maxRedirects: 0 })).status()).toBe(404);
  expect((await request.get("/es/unir-pdf/AbC", { maxRedirects: 0 })).status()).toBe(404);
  // La consulta de una página llega sin tocar.
  expect((await request.get("/es/nueva-contrasena?token=AbC.DeF", { maxRedirects: 0 })).status()).toBe(200);
});
