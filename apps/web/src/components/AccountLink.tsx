"use client";

import Link from "@/components/Link";
import { useEffect } from "react";

import { authClient } from "@/lib/auth-client";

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
  const { data } = authClient.useSession();
  const userId = data?.user?.id;
  // Favoritas y recientes de la cuenta (D-279): se carga solo con sesión.
  useEffect(() => {
    if (userId) void import("@/lib/prefs-sync").then((m) => m.startPrefsSync(userId));
  }, [userId]);
  return data?.user ? <Link href={accountHref}>{labels.account}</Link> : <Link href={signInHref}>{labels.signIn}</Link>;
}
