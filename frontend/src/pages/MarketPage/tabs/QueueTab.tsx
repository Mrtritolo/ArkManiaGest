/**
 * QueueTab -- shop orders of every player still waiting for /ritiro, the ones
 * the plugin failed to deliver first, with a refund per order.
 *
 * Any panel role may read it; only an operator may refund.
 */
import { useTranslation } from "react-i18next";
import { Inbox, RefreshCw, RotateCcw } from "lucide-react";
import { Alert, Button, EmptyState, Table } from "../../../components/ui";
import type { useAdminOrders } from "../hooks/useAdminOrders";
import { fmtRelative } from "../marketUtils";
import { Points } from "../components/Points";

export function QueueTab({ queue, canOperate }: {
  queue: ReturnType<typeof useAdminOrders>;
  canOperate: boolean;
}) {
  const { t } = useTranslation();
  const readOnlyReason = canOperate ? undefined : t("market.queue.readOnly");

  return (
    <div className="l-stack">
      <div className="l-cluster">
        <Button variant="ghost" icon={RefreshCw} loading={queue.loading} onClick={queue.load}>
          {t("common.refresh")}
        </Button>
        <span className="u-muted u-text-sm">{t("market.queue.hint")}</span>
      </div>
      {!canOperate && <Alert tone="info">{t("market.queue.readOnly")}</Alert>}

      {queue.orders.length === 0 ? (
        <EmptyState icon={Inbox} title={t("market.queue.empty")} />
      ) : (
        <Table label={t("market.tab.queue")} minWidth={760}>
          <thead>
            <tr>
              <th scope="col">{t("market.queue.col.player")}</th>
              <th scope="col">{t("market.shop.col.what")}</th>
              <th scope="col" className="u-text-end">{t("market.shop.col.price")}</th>
              <th scope="col">{t("market.queue.col.attempts")}</th>
              <th scope="col">{t("market.shop.col.when")}</th>
              <th scope="col"><span className="u-sr-only">{t("market.queue.refund")}</span></th>
            </tr>
          </thead>
          <tbody>
            {queue.orders.map(o => (
              <tr key={o.id}>
                <td className="ui-cell-wrap">{o.player_name || o.eos_id}</td>
                <td className="ui-cell-wrap">
                  {o.gene_trait
                    ? t("market.shop.geneTierLabel", { name: o.gene_trait, tier: o.gene_tier })
                    : o.quantity > 1
                      ? `${o.item_key} ${t("market.card.quantity", { n: o.quantity })}`
                      : o.item_key}
                </td>
                <td className="u-text-end"><Points value={o.price} /></td>
                <td>
                  {o.attempts}
                  {o.last_error && (
                    <div className="u-text-sm u-secondary">
                      {t("market.shop.lastError", { v: o.last_error })}
                    </div>
                  )}
                </td>
                <td className="u-muted u-text-sm">{fmtRelative(o.created_at, t)}</td>
                <td className="u-text-end">
                  <Button
                    size="sm"
                    variant="danger"
                    icon={RotateCcw}
                    loading={queue.busyId === o.id}
                    disabled={!canOperate || queue.busyId !== null}
                    title={readOnlyReason}
                    onClick={() => queue.refund(o)}
                  >
                    {t("market.queue.refund")}
                  </Button>
                </td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
    </div>
  );
}
