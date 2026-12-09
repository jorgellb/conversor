"use client";

import { useLocale, useTranslations } from "next-intl";
import { useCallback, useEffect, useRef, useState } from "react";

import { api, ApiError } from "@/lib/api-client";
import { downloadWithToken, formatEuros } from "@/lib/billing";
import { userToken } from "@/lib/identity";

import { ConfirmButton } from "../account/shared";

type Sales = { orders: number; gross_cents: number; refunds: number; refunded_cents: number; net_cents: number };
type Summary = {
  today: Sales;
  last_7_days: Sales;
  last_30_days: Sales;
  active_passes: number;
  invoices: number;
  pending_orders: number;
};
type AdminOrder = {
  id: string;
  status: string;
  total_cents: number;
  created_at: string;
  paid_at: string | null;
  email: string;
  payer_email: string | null;
  provider_order_id: string | null;
  invoices: { id: string; number: string; kind: string }[];
};

/** Ventas, pedidos, devoluciones y libro registro de facturas (D-273). */
export function AdminBilling() {
  const t = useTranslations("adminBilling");
  const locale = useLocale();
  const [summary, setSummary] = useState<Summary | null>(null);
  const [orders, setOrders] = useState<AdminOrder[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [message, setMessage] = useState<{ text: string; bad?: boolean } | null>(null);
  // Solo cuenta la última búsqueda: al escribir deprisa las respuestas llegan desordenadas.
  const run = useRef(0);
  const [range, setRange] = useState(() => {
    const now = new Date();
    const first = new Date(now.getFullYear(), Math.floor(now.getMonth() / 3) * 3, 1);
    const iso = (d: Date) =>
      `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    return { start: iso(first), end: iso(now) };
  });

  const load = useCallback(async () => {
    const id = ++run.current;
    try {
      const token = await userToken();
      const query = new URLSearchParams({ limit: "100" });
      if (q) query.set("q", q);
      if (status) query.set("status", status);
      const [s, o] = await Promise.all([
        api<Summary>("/v1/admin/billing/summary", { token }),
        api<{ orders: AdminOrder[] }>(`/v1/admin/billing/orders?${query}`, { token }),
      ]);
      if (run.current !== id) return;
      setSummary(s);
      setOrders(o.orders);
      setFailed(false);
    } catch {
      if (run.current === id) setFailed(true);
    }
  }, [q, status]);

  // La búsqueda espera a que se deje de escribir: antes, cada letra pedía el resumen y los pedidos.
  useEffect(() => {
    const id = window.setTimeout(() => setQ(text.trim()), 300);
    return () => window.clearTimeout(id);
  }, [text]);
  useEffect(() => {
    void load();
  }, [load]);

  const refund = async (order: AdminOrder) => {
    setMessage(null);
    try {
      const token = await userToken();
      const res = await api<{ rectifying_invoice: string | null }>(`/v1/admin/billing/orders/${order.id}/refund`, {
        method: "POST",
        token,
      });
      setMessage({ text: t("refunded", { number: res.rectifying_invoice ?? "—" }) });
      await load();
    } catch (err) {
      // El texto de PAYMENT_FAILED es el del comprador («No se te ha cobrado nada»): aquí no sirve.
      const own = err instanceof ApiError && err.message && err.code !== "PAYMENT_FAILED";
      setMessage({ text: own ? err.message : t("refundFailed"), bad: true });
    }
  };
  const download = (path: string, name: string) => {
    setMessage(null);
    void downloadWithToken(path, name).catch(() => setMessage({ text: t("downloadFailed", { name }), bad: true }));
  };

  const eur = (c: number) => formatEuros(c, locale);
  const when = (iso: string) =>
    new Date(iso).toLocaleString(locale === "en" ? "en-GB" : "es-ES", { dateStyle: "short", timeStyle: "short" });
  return (
    <section className="card flex flex-col gap-4 p-4" aria-labelledby="admin-billing">
      <h2 id="admin-billing" className="font-semibold">
        {t("title")}
      </h2>
      {failed && (
        <p role="alert" className="auth-error">
          {t("loadFailed")}{" "}
          <button type="button" className="underline" onClick={() => void load()}>
            {t("retry")}
          </button>
        </p>
      )}
      {summary && (
        <dl className="acc-stats">
          {(["today", "last_7_days", "last_30_days"] as const).map((k) => (
            <div key={k}>
              <dt>{t(`period.${k}`)}</dt>
              <dd>{eur(summary[k].net_cents)}</dd>
              <dd className="acc-stat-note">
                {t("ordersRefunds", { orders: summary[k].orders, refunds: summary[k].refunds })}
              </dd>
            </div>
          ))}
          <div>
            <dt>{t("activePasses")}</dt>
            <dd>{summary.active_passes}</dd>
          </div>
          <div>
            <dt>{t("invoices")}</dt>
            <dd>{summary.invoices}</dd>
          </div>
        </dl>
      )}

      <div className="flex flex-wrap items-end gap-2">
        <label className="acc-field acc-search">
          <span>{t("search")}</span>
          <input
            className="field"
            type="search"
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder={t("searchPlaceholder")}
          />
        </label>
        <label className="acc-field">
          <span>{t("status")}</span>
          <select className="field" value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">{t("all")}</option>
            {["paid", "refunded", "created", "failed"].map((s) => (
              <option key={s} value={s}>
                {t(`orderStatus.${s}`)}
              </option>
            ))}
          </select>
        </label>
      </div>
      {message && (
        <p role={message.bad ? "alert" : "status"} className={message.bad ? "checkout-error" : undefined}>
          {message.text}
        </p>
      )}

      {orders && orders.length === 0 ? (
        <p className="muted">{q || status ? t("noMatches") : t("noOrders")}</p>
      ) : (
        orders && (
          <div className="acc-table-wrap">
            <table className="acc-table">
              <thead>
                <tr>
                  <th scope="col">{t("date")}</th>
                  <th scope="col">{t("customer")}</th>
                  <th scope="col">{t("status")}</th>
                  <th scope="col" className="num">
                    {t("amount")}
                  </th>
                  <th scope="col">{t("invoicesCol")}</th>
                  <th scope="col">
                    <span className="sr-only">{t("actions")}</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {orders.map((o) => (
                  <tr key={o.id}>
                    <td>{when(o.paid_at ?? o.created_at)}</td>
                    <td className="acc-cell-name" title={o.provider_order_id ?? ""}>
                      {o.email || o.payer_email}
                    </td>
                    <td>
                      <span className={`acc-badge acc-badge-${o.status}`}>{t(`orderStatus.${o.status}`)}</span>
                    </td>
                    <td className="num">{eur(o.total_cents)}</td>
                    <td>
                      {o.invoices.map((inv) => (
                        <button
                          key={inv.id}
                          type="button"
                          className="acc-link mono mr-2"
                          aria-label={t("downloadInvoice", { number: inv.number })}
                          onClick={() => download(`/v1/billing/invoices/${inv.id}/pdf`, `${inv.number}.pdf`)}
                        >
                          {inv.number}
                        </button>
                      ))}
                    </td>
                    <td className="num">
                      {o.status === "paid" && (
                        <ConfirmButton
                          className="acc-link acc-danger"
                          ariaLabel={`${t("refund")}: ${o.email || o.payer_email || o.id}`}
                          question={t("refundConfirm", { email: o.email || o.payer_email || o.id })}
                          yes={t("refundYes")}
                          no={t("refundNo")}
                          onConfirm={() => void refund(o)}
                        >
                          {t("refund")}
                        </ConfirmButton>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )
      )}

      <div className="flex flex-wrap items-end gap-2 border-t pt-4" style={{ borderColor: "var(--line)" }}>
        <label className="acc-field">
          <span>{t("from")}</span>
          <input
            className="field"
            type="date"
            value={range.start}
            onChange={(e) => setRange((r) => ({ ...r, start: e.target.value }))}
          />
        </label>
        <label className="acc-field">
          <span>{t("to")}</span>
          <input
            className="field"
            type="date"
            value={range.end}
            onChange={(e) => setRange((r) => ({ ...r, end: e.target.value }))}
          />
        </label>
        <button
          type="button"
          className="btn-secondary btn"
          disabled={!range.start || !range.end || range.start > range.end}
          onClick={() =>
            download(
              `/v1/admin/billing/invoices.csv?start=${range.start}&end=${range.end}`,
              `${locale === "en" ? "invoices" : "facturas"}-${range.start}-${range.end}.csv`,
            )
          }
        >
          {t("exportCsv")}
        </button>
      </div>
    </section>
  );
}
