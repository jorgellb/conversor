"use client";

import { useLocale, useTranslations } from "next-intl";
import { useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

import { deletionFailure, VIEWS, viewOfHash, type ToolMap, type View } from "@/lib/account";
import { authClient } from "@/lib/auth-client";
import { clearIdentity } from "@/lib/identity";
import { forgetPrefs } from "@/lib/prefs-sync";

import { FilesView } from "./account/FilesView";
import { OverviewView } from "./account/OverviewView";
import { PrivacyView } from "./account/PrivacyView";
import { ProfileView } from "./account/ProfileView";
import { PurchasesView } from "./account/PurchasesView";
import { mine } from "./account/shared";
import { SharedView } from "./account/SharedView";

/** Antigüedad máxima de la sesión para borrar la cuenta (24 h en Better Auth, con un margen). */
const FRESH_MS = 23.5 * 3_600_000;

/** Panel de la cuenta (D-279): una vista por apartado, en el fragmento de la dirección, y cada una carga lo suyo. */
export function AccountPage({ tools = {} }: { tools?: ToolMap }) {
  const t = useTranslations("account");
  const tn = useTranslations("nav");
  const locale = useLocale();
  const router = useRouter();
  const params = useSearchParams();
  const session = authClient.useSession();
  const [view, setView] = useState<View | null>(null);
  const [danger, setDanger] = useState<"" | "busy" | "stale" | "error">("");
  const title = useRef<HTMLHeadingElement>(null);
  // Al salir o borrar la cuenta la sesión desaparece antes de cambiar de página: no es una visita sin sesión.
  const leaving = useRef(false);

  useEffect(() => {
    if (session.isPending || leaving.current) return;
    if (!session.data?.user) {
      // Un enlace del correo caducado vuelve aquí con ?error=…: la página de entrar lo explica (D-277).
      const error = new URLSearchParams(window.location.search).has("error") ? "&error=enlace" : "";
      router.replace(
        `/${locale}/${locale === "en" ? "sign-in" : "entrar"}?volver=${encodeURIComponent(window.location.pathname)}${error}`,
      );
    }
  }, [session.isPending, session.data, router, locale]);

  useEffect(() => {
    let first = true;
    const sync = () => {
      setView(viewOfHash(window.location.hash));
      // Al cambiar de vista, el foco va a su título: un lector de pantalla se entera y se empieza por arriba.
      if (!first)
        window.requestAnimationFrame(() => {
          title.current?.focus({ preventScroll: true });
          title.current?.scrollIntoView({ block: "nearest" });
        });
      first = false;
    };
    sync();
    window.addEventListener("hashchange", sync);
    return () => window.removeEventListener("hashchange", sync);
  }, []);

  // Enlace a un apartado concreto de la vista (#facturas): cuando ya está pintado.
  const ready = Boolean(session.data?.user) && view !== null;
  useEffect(() => {
    const id = window.location.hash.slice(1);
    if (!ready || !id || (VIEWS as readonly string[]).includes(id)) return;
    const timer = window.setTimeout(() => document.getElementById(id)?.scrollIntoView({ block: "start" }), 150);
    return () => window.clearTimeout(timer);
  }, [ready, view]);

  // En móvil la navegación se desplaza en horizontal: la vista actual, a la vista.
  const nav = useRef<HTMLElement>(null);
  useEffect(() => {
    const list = nav.current?.querySelector("ul");
    const link = nav.current?.querySelector<HTMLElement>('[aria-current="page"]');
    if (ready && list && link) list.scrollLeft = link.offsetLeft - list.offsetLeft - 16;
  }, [ready, view]);

  const forget = () => {
    clearIdentity();
    forgetPrefs();
  };
  const signOut = useCallback(
    async (back: string) => {
      leaving.current = true;
      forget();
      await authClient.signOut();
      router.replace(back);
    },
    [router],
  );
  const signInAgain = () =>
    void signOut(
      `/${locale}/${locale === "en" ? "sign-in" : "entrar"}?volver=${encodeURIComponent(window.location.pathname)}`,
    );

  // Better Auth solo borra la cuenta con una sesión de menos de 24 h: se comprueba antes de preguntar y de borrar los
  // datos, para no dejar la cuenta a medias (D-277). La API lo vuelve a exigir con la hora que lleva el JWT.
  const canDelete = () => {
    const created = session.data?.session.createdAt;
    const fresh = !created || Date.now() - new Date(created).getTime() <= FRESH_MS;
    setDanger(fresh ? "" : "stale");
    return fresh;
  };
  const deleteAccount = async () => {
    if (!canDelete()) return;
    setDanger("busy");
    try {
      await mine("/v1/me", { method: "DELETE" });
      leaving.current = true;
      const res = await authClient.deleteUser();
      if (res.error) throw new Error(res.error.code);
      forget();
    } catch (err) {
      leaving.current = false;
      setDanger(deletionFailure(err));
      return;
    }
    router.replace(`/${locale}`);
  };

  const user = session.data?.user;
  if (!user || !view)
    return (
      <p className="acc-loading" role="status">
        <span className="sr-only">{t("loading")}</span>
      </p>
    );

  return (
    <div className="acc">
      <header className="acc-head">
        <div className="min-w-0">
          <p className="eyebrow">{t("eyebrow")}</p>
          <h1 className="acc-title">{t("title")}</h1>
          <p className="muted acc-break mt-1">
            {user.name && user.name !== user.email.split("@")[0] ? `${user.name} · ${user.email}` : user.email}
          </p>
        </div>
        <button type="button" className="btn-secondary btn" onClick={() => void signOut(`/${locale}`)}>
          {tn("signOut")}
        </button>
      </header>

      {params.get("pago") === "ok" && (
        <p role="status" className="acc-flash">
          {t("paymentOk")}
        </p>
      )}
      {params.get("error") ? (
        <p role="alert" className="auth-error mt-4">
          {t("linkExpired")}
        </p>
      ) : (
        params.has("correo") && (
          <p role="status" className="acc-flash">
            {t("emailStep")}
          </p>
        )
      )}

      <div className="acc-layout">
        <nav ref={nav} className="acc-nav" aria-label={t("sectionsNav")}>
          <ul>
            {VIEWS.map((id) => (
              <li key={id}>
                <a href={`#${id}`} aria-current={view === id ? "page" : undefined}>
                  {t(`views.${id}`)}
                </a>
              </li>
            ))}
          </ul>
        </nav>
        <div className="acc-main" data-view={view}>
          <h2 id="vista-t" ref={title} tabIndex={-1} className="acc-view-title">
            {t(`views.${view}`)}
          </h2>
          {view === "resumen" && <OverviewView tools={tools} />}
          {view === "archivos" && <FilesView tools={tools} />}
          {view === "compartidos" && <SharedView tools={tools} />}
          {view === "compras" && <PurchasesView />}
          {view === "perfil" && (
            <ProfileView
              key={user.id}
              user={{ name: user.name ?? "", email: user.email }}
              sessionId={session.data?.session.id ?? ""}
              onAgain={signInAgain}
              onUser={() => void session.refetch()}
            />
          )}
          {view === "privacidad" && (
            <PrivacyView
              account={user}
              deleteState={danger}
              canDelete={canDelete}
              onDelete={() => void deleteAccount()}
              onAgain={signInAgain}
            />
          )}
        </div>
      </div>
    </div>
  );
}
