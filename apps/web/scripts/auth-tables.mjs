// Tablas propias de la web junto a las de Better Auth, que crea scripts/migrate-auth.mjs (el servicio `migrateauth`, que
// corre antes de la web en docker-compose.yml, en docker-compose.coolify.yml y en scripts/dev_local.py). Sin
// dependencias: la imagen copia este archivo junto al script de migración (apps/web/Dockerfile).

/**
 * Cupo por destinatario de los correos de autenticación (D-343, src/lib/auth-mail-quota.ts): una fila por clave (HMAC
 * de la dirección), ventana y comienzo de la ventana. Antes se creaba al primer uso desde la web.
 */
export const AUTH_MAIL_QUOTA_TABLE = `CREATE TABLE IF NOT EXISTS auth_mail_quota (
  key text NOT NULL,
  seconds integer NOT NULL,
  window_start timestamptz NOT NULL,
  count integer NOT NULL,
  PRIMARY KEY (key, seconds, window_start)
)`;

/** Por orden; cada una se puede repetir sin cambiar nada. */
export const AUTH_EXTRA_TABLES = [AUTH_MAIL_QUOTA_TABLE];
