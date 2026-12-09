import { fileURLToPath } from "node:url";

import { defineConfig } from "vitest/config";

// `@/` como en tsconfig.json: las pruebas que pintan una vista en el servidor importan lo mismo que ella.
export default defineConfig({
  resolve: { alias: { "@/": fileURLToPath(new URL("./src/", import.meta.url)) } },
  test: {
    environment: "node",
    include: ["test/**/*.test.ts"],
    // next-intl/middleware importa «next/server» sin extensión, que Node no resuelve como ESM; pasándolo por Vite, sí
    // (test/proxy.test.ts prueba el proxy de verdad).
    server: { deps: { inline: ["next-intl"] } },
  },
});
