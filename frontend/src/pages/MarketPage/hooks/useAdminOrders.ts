/**
 * useAdminOrders -- the "Order queue" tab: shop orders of every player still
 * waiting for /ritiro, failed deliveries first, with a refund per order.
 *
 * Reading is allowed to any panel role; the refund is operator work, which the
 * tab enforces on the button (and the backend on the route).
 */
import { useCallback, useRef, useState } from "react";
import { webShopApi, type WebShopAdminOrder } from "../../../services/api";
import { extractError, type TFunc } from "../marketUtils";
import type { ConfirmOptions, ToastApi } from "../../../components/ui";

interface Args {
  setLoadError: (message: string) => void;
  toast: ToastApi;
  askConfirm: (options: ConfirmOptions) => Promise<boolean>;
  t: TFunc;
}

export function useAdminOrders({ setLoadError, toast, askConfirm, t }: Args) {
  const tRef = useRef(t);
  tRef.current = t;

  const [orders, setOrders] = useState<WebShopAdminOrder[]>([]);
  const [loading, setLoading] = useState(false);
  const [busyId, setBusyId] = useState<number | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const r = await webShopApi.adminOrders();
      setOrders(r.data.orders || []);
    } catch (e: unknown) {
      setLoadError(extractError(e, tRef.current("market.errors.loadQueue"), tRef.current));
    } finally {
      setLoading(false);
    }
  }, [setLoadError]);

  async function refund(o: WebShopAdminOrder) {
    const who = o.player_name || o.eos_id;
    if (!(await askConfirm({
      title: t("market.queue.confirmTitle"),
      description: t("market.queue.confirm", { item: o.item_key, name: who, n: o.price }),
      confirmLabel: t("market.queue.refund"),
      tone: "danger",
    }))) return;
    setBusyId(o.id);
    try {
      const r = await webShopApi.refundOrder(o.id);
      toast.success(t("market.queue.refunded", { n: r.data.points, name: who }));
    } catch (e: unknown) {
      toast.error(extractError(e, t("market.errors.refund"), t));
    } finally {
      setBusyId(null);
    }
    // Reload either way: a 409 means the plugin delivered it meanwhile.
    await load();
  }

  return { orders, loading, busyId, load, refund };
}
