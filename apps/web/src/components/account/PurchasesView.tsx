"use client";

import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";

import { ApiError } from "@/lib/api-client";
import { downloadWithToken, formatEuros } from "@/lib/billing";

import { PassCard } from "./PassCard";
import { Card, Empty, LoadError, Loaded, mine, useDates, useResource } from "./shared";

interface OrderRow {
  id: string;
  status: string;
  hours: number;
  total_cents: number;
  created_at: string;
  paid_at: string | null;
}
interface InvoiceRow {
  id: string;
  number: string;
  kind: string;
  issued_at: string;
  total_cents: number;
}
interface BillingProfile {
  name: string;
  tax_id: string;
  address: string;
  postal_code: string;
  city: string;
  country: string;
  complete: boolean;
}

const EMPTY: BillingProfile = {
  name: "",
  tax_id: "",
  address: "",
  postal_code: "",
  city: "",
  country: "ES",
  complete: false,
};

export function PurchasesView() {
  const t = useTranslations("account");
  const { locale, day, when } = useDates();
  const orders = useResource<{ orders: OrderRow[] }>("/v1/billing/orders");
  const invoices = useResource<{ invoices: InvoiceRow[] }>("/v1/billing/invoices");
  const stored = useResource<BillingProfile>("/v1/billing/profile");
  const [profile, setProfile] = useState<BillingProfile>(EMPTY);
  const [saved, setSaved] = useState<"" | "busy" | "ok" | "error" | "taxId">("");
  const [pdfError, setPdfError] = useState("");
  useEffect(() => {
    if (stored.data) setProfile(stored.data);
  }, [stored.data]);

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaved("busy");
    try {
      stored.setData(await mine<BillingProfile>("/v1/billing/profile", { method: "PUT", body: profile }));
      setSaved("ok");
    } catch (err) {
      // La API responde 422 tanto por un NIF que no cuadra como por un campo que no valida: solo lo primero es «NIF».
      setSaved(err instanceof ApiError && err.status === 422 && profile.tax_id.trim() ? "taxId" : "error");
    }
  };
  const pdf = async (inv: InvoiceRow) => {
    setPdfError("");
    await downloadWithToken(`/v1/billing/invoices/${inv.id}/pdf`, `${inv.number}.pdf`).catch(() =>
      setPdfError(t("invoiceError", { number: inv.number })),
    );
  };
  const field = (
    key: Exclude<keyof BillingProfile, "complete">,
    label: string,
    opts: { auto?: string; wide?: boolean; max?: number; code?: boolean } = {},
  ) => (
    <label className={`acc-field ${opts.wide ? "sm:col-span-2" : ""}`}>
      <span>{label}</span>
      <input
        className="field"
        disabled={!stored.data}
        value={profile[key] ?? ""}
        autoComplete={opts.auto}
        maxLength={opts.max}
        // El país es un código de dos letras (ES, PT, FR…): vacío o a medias, la API lo rechazaba y se leía «NIF no válido».
        required={opts.code}
        minLength={opts.code ? 2 : undefined}
        pattern={opts.code ? "[A-Za-z]{2}" : undefined}
        autoCapitalize={opts.code ? "characters" : undefined}
        spellCheck={opts.code ? false : undefined}
        onChange={(e) => {
          const value = opts.code ? e.target.value.toUpperCase() : e.target.value;
          setSaved("");
          setProfile((p) => ({ ...p, [key]: value }));
        }}
      />
    </label>
  );

  return (
    <>
      <PassCard />
      <Card id="facturas" title={t("invoices")}>
        {pdfError && (
          <p role="alert" className="checkout-error mb-2 text-sm">
            {pdfError}
          </p>
        )}
        <Loaded from={invoices}>
          {({ invoices: rows }) =>
            rows.length === 0 ? (
              <Empty>{t("noInvoices")}</Empty>
            ) : (
              <div className="acc-table-wrap">
                <table className="acc-table">
                  <thead>
                    <tr>
                      <th scope="col">{t("invoiceNumber")}</th>
                      <th scope="col">{t("date")}</th>
                      <th scope="col">{t("type")}</th>
                      <th scope="col" className="num">
                        {t("amount")}
                      </th>
                      <th scope="col">
                        <span className="sr-only">{t("download")}</span>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((inv) => (
                      <tr key={inv.id}>
                        <td className="mono">{inv.number}</td>
                        <td>{day(inv.issued_at)}</td>
                        <td>{t(`kind.${inv.kind}`)}</td>
                        <td className="num">{formatEuros(inv.total_cents, locale)}</td>
                        <td className="num">
                          <button type="button" className="acc-link" onClick={() => void pdf(inv)}>
                            {t("downloadPdf")}
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )
          }
        </Loaded>
      </Card>
      <Card id="pedidos" title={t("orders")}>
        <Loaded from={orders}>
          {({ orders: rows }) =>
            rows.length === 0 ? (
              <Empty>{t("noOrders")}</Empty>
            ) : (
              <div className="acc-table-wrap">
                <table className="acc-table">
                  <thead>
                    <tr>
                      <th scope="col">{t("date")}</th>
                      <th scope="col">{t("product")}</th>
                      <th scope="col">{t("state")}</th>
                      <th scope="col" className="num">
                        {t("amount")}
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((o) => (
                      <tr key={o.id}>
                        <td>{when(o.paid_at ?? o.created_at)}</td>
                        <td>{t("passProduct", { hours: o.hours })}</td>
                        <td>
                          <span className={`acc-badge acc-badge-${o.status}`}>{t(`orderStatus.${o.status}`)}</span>
                        </td>
                        <td className="num">{formatEuros(o.total_cents, locale)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )
          }
        </Loaded>
      </Card>
      <Card id="datos-facturacion" title={t("billingTitle")}>
        <p className="muted text-sm">{t("billingIntro")}</p>
        {stored.failed && !stored.data && <LoadError onRetry={() => void stored.reload()} />}
        <form className="acc-form" onSubmit={(e) => void save(e)}>
          {field("name", t("billingName"), { auto: "name", wide: true, max: 200 })}
          {field("tax_id", t("billingTaxId"), { max: 32 })}
          {field("country", t("billingCountry"), { auto: "country", max: 2, code: true })}
          {field("address", t("billingAddress"), { auto: "street-address", wide: true, max: 300 })}
          {field("postal_code", t("billingPostal"), { auto: "postal-code", max: 16 })}
          {field("city", t("billingCity"), { auto: "address-level2", max: 120 })}
          <div className="sm:col-span-2 flex flex-wrap items-center gap-3">
            <button type="submit" className="btn" disabled={!stored.data || saved === "busy"}>
              {t("billingSave")}
            </button>
            {saved === "ok" && (
              <span role="status" className="text-sm">
                {profile.complete ? t("billingSavedFull") : t("billingSaved")}
              </span>
            )}
            {saved === "taxId" && (
              <span role="alert" className="checkout-error text-sm">
                {t("billingTaxIdBad")}
              </span>
            )}
            {saved === "error" && (
              <span role="alert" className="checkout-error text-sm">
                {t("billingError")}
              </span>
            )}
          </div>
        </form>
      </Card>
    </>
  );
}
