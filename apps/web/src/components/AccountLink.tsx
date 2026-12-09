"use client";

import Link from "@/components/Link";
import { useEffect, useState } from "react";

type SessionState = { data?: { user?: { id?: string } | null } | null };

/**
 * Id de la persona con sesión, o `undefined`. El cliente de Better Auth (unos 60 KB sin comprimir con sus plugins y
 * better-fetch) se carga aparte, después de hidratar: con `authClient.useSession()` iba en el JS de entrada de todas las
 * páginas solo para elegir entre «Entrar» y «Mi cuenta». Se escucha el mismo átomo de sesión que `useSession`, así que
 * entrar, salir o volver a la pestaña lo siguen actualizando igual.
 */
function useSessionUserId(): string | undefined {
  const [userId, setUserId] = useState<string>();
  useEffect(() => {
    let stop: (() => void) | undefined;
    let alive = true;
    void import("@/lib/auth-client").then(({ authClient }) => {
      if (!alive) return;
      const session = authClient.$store.atoms.session;
      const sync = (state: SessionState) => setUserId(state?.data?.user?.id ?? undefined);
      // Escuchar monta el átomo, y montarlo pide la sesión (como hace `useSession`).
      stop = session.listen(sync);
      sync(session.get());
    });
    return () => {
      alive = false;
      stop?.();
    };
  }, []);
  return userId;
}

export function AccountLink({
  labels,
  accountHref,
  signInHref,
}: {
  locale: string;
  labels: { account: string; signIn: string };
  accountHref: string;
  signInHref: string;
}) {
  const userId = useSessionUserId();
  // Favoritas y recientes de la cuenta (D-279): se carga solo con sesión.
  useEffect(() => {
    if (userId) void import("@/lib/prefs-sync").then((m) => m.startPrefsSync(userId));
  }, [userId]);
  return userId ? <Link href={accountHref}>{labels.account}</Link> : <Link href={signInHref}>{labels.signIn}</Link>;
}
