import NextLink from "next/link";
import type { ComponentProps } from "react";

/**
 * El enlace de Next sin precarga (D-287): las páginas se generan en cada visita (la CSP lleva un nonce) y sin `loading.tsx`
 * no hay nada que adelantar, así que cada enlace a la vista era una petición al servidor que no servía: hasta 99 por visita.
 */
export default function Link(props: ComponentProps<typeof NextLink>) {
  return <NextLink prefetch={false} {...props} />;
}
