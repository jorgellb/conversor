"use client";

import { useTranslations } from "next-intl";
import Link from "@/components/Link";
import { useState } from "react";

import { timeLeft, type ToolMap } from "@/lib/account";

import { Card, ConfirmButton, Empty, Loaded, mine, useDates, useResource } from "./shared";

interface ShareRow {
  id: string;
  filename: string;
  expires_at: string;
  downloads: number;
  revoked: boolean;
}
interface RequestRow {
  id: string;
  document_name: string;
  status: string;
  created_at: string;
  expires_at: string;
  signers: { name: string; status: string }[];
}

export function SharedView({ tools }: { tools: ToolMap }) {
  const t = useTranslations("account");
  const { when } = useDates();
  const shares = useResource<{ shares: ShareRow[] }>("/v1/shares");
  const requests = useResource<{ requests: RequestRow[] }>("/v1/signature-requests");
  const [note, setNote] = useState("");
  const share = tools["compartir-pdf"];
  const sign = tools["solicitar-firmas"];
  const revoke = async (row: ShareRow) => {
    try {
      await mine(`/v1/shares/${row.id}`, { method: "DELETE" });
      setNote(t("revoked"));
      await shares.reload();
    } catch {
      setNote(t("actionError"));
    }
  };
  return (
    <>
      <Card
        id="enlaces"
        title={t("shares")}
        aside={
          share && (
            <Link className="acc-link" href={share.href}>
              {t("newShare")}
            </Link>
          )
        }
      >
        <p className="muted text-sm">{t("sharesIntro")}</p>
        <p role="status" className="acc-note">
          {note}
        </p>
        <Loaded from={shares}>
          {({ shares: rows }) =>
            rows.filter((s) => !s.revoked).length === 0 ? (
              <Empty>{t("noShares")}</Empty>
            ) : (
              <div className="acc-table-wrap">
                <table className="acc-table">
                  <thead>
                    <tr>
                      <th scope="col">{t("file")}</th>
                      <th scope="col">{t("expires")}</th>
                      <th scope="col" className="num">
                        {t("downloads")}
                      </th>
                      <th scope="col">
                        <span className="sr-only">{t("revoke")}</span>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows
                      .filter((s) => !s.revoked)
                      .map((s) => (
                        <tr key={s.id}>
                          <td className="acc-cell-name" title={s.filename}>
                            {s.filename}
                          </td>
                          <td title={when(s.expires_at)}>{timeLeft(s.expires_at) || t("status.expired")}</td>
                          <td className="num">{s.downloads}</td>
                          <td className="num">
                            <ConfirmButton
                              className="acc-link acc-danger"
                              ariaLabel={`${t("revoke")}: ${s.filename}`}
                              question={t("revokeConfirm", { name: s.filename })}
                              yes={t("revokeYes")}
                              no={t("confirmNo")}
                              onConfirm={() => void revoke(s)}
                            >
                              {t("revoke")}
                            </ConfirmButton>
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
      {sign && (
        <Card
          id="firmas"
          title={t("signatures")}
          aside={
            <Link className="acc-link" href={sign.href}>
              {t("manageSign")}
            </Link>
          }
        >
          <Loaded from={requests}>
            {({ requests: rows }) =>
              rows.length === 0 ? (
                <Empty>{t("noSign")}</Empty>
              ) : (
                <div className="acc-table-wrap">
                  <table className="acc-table">
                    <thead>
                      <tr>
                        <th scope="col">{t("file")}</th>
                        <th scope="col">{t("date")}</th>
                        <th scope="col">{t("signed")}</th>
                        <th scope="col">{t("state")}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {rows.slice(0, 20).map((r) => (
                        <tr key={r.id}>
                          <td className="acc-cell-name" title={r.document_name}>
                            {r.document_name}
                          </td>
                          <td>{when(r.created_at)}</td>
                          <td>
                            {r.signers.filter((s) => s.status === "signed").length} / {r.signers.length}
                          </td>
                          <td>
                            <span className={`acc-badge acc-badge-${r.status}`}>
                              {t.has(`signStatus.${r.status}`) ? t(`signStatus.${r.status}`) : r.status}
                            </span>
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
      )}
    </>
  );
}
