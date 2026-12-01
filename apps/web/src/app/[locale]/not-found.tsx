import type { Metadata } from "next";
import { useTranslations } from "next-intl";
import { getTranslations } from "next-intl/server";
import Link from "@/components/Link";

// El título de una página que no existe (D-279): sin esto salía el de la portada.
export async function generateMetadata(): Promise<Metadata> {
  const t = await getTranslations("notFound");
  return { title: t("title"), description: t("text"), robots: { index: false } };
}

export default function LocaleNotFound() {
  const t = useTranslations("notFound");
  return (
    <div className="mx-auto max-w-2xl px-4 py-16 text-center">
      <h1 className="text-4xl font-extrabold">{t("title")}</h1>
      <p className="muted mt-3">{t("text")}</p>
      <Link className="btn mt-6" href="/">{t("back")}</Link>
    </div>
  );
}
