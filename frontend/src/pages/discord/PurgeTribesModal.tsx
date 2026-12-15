/**
 * PurgeTribesModal — queue the tribes of a player who left the Discord server
 * for the DecayManager purge. Nothing is destroyed here: the next purge on
 * each map does it, and a login of any member takes the tribe out of the queue.
 *
 * Tribes with another member still in the server are listed but never queued.
 */
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Bomb } from "lucide-react";
import { Alert, Badge, Button, Modal, Spinner, useToast } from "../../components/ui";
import { discordApi, type DiscordAccount, type DiscordPurgePreview } from "../../services/api";
import { extractError } from "../../utils/errors";
import { fmtDateTime } from "../../utils/format";

interface Props {
  account: DiscordAccount | null;
  name: string;
  onClose: () => void;
}

export function PurgeTribesModal({ account, name, onClose }: Props) {
  const { t } = useTranslation();
  const toast = useToast();
  const [preview, setPreview] = useState<DiscordPurgePreview | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    setPreview(null);
    setError("");
    if (!account) return;
    let alive = true;
    discordApi
      .purgePreview(account.discord_user_id)
      .then((res) => alive && setPreview(res.data))
      .catch((err: unknown) => alive && setError(extractError(err, t("discord.accounts.purge.loadFailed"))));
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [account]);

  const teams = (preview?.tribes ?? [])
    .filter((tribe) => tribe.blocked_by.length === 0 && !tribe.pending)
    .map((tribe) => tribe.targeting_team);

  async function queue(): Promise<void> {
    if (!account || teams.length === 0 || saving) return;
    setSaving(true);
    setError("");
    try {
      const res = await discordApi.queuePurge(account.discord_user_id, teams);
      toast.success(t("discord.accounts.purge.queued", { count: res.data.queued.length }));
      onClose();
    } catch (err: unknown) {
      setError(extractError(err, t("discord.accounts.purge.queueFailed")));
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal
      open={account !== null}
      onClose={onClose}
      dismissible={!saving}
      title={t("discord.accounts.purge.title", { user: name })}
      size="lg"
      footer={
        <>
          <Button onClick={onClose} disabled={saving}>
            {t("common.cancel")}
          </Button>
          <Button
            variant="danger"
            icon={Bomb}
            disabled={teams.length === 0 || preview?.online}
            loading={saving}
            loadingLabel={t("discord.accounts.purge.queueing")}
            onClick={() => void queue()}
          >
            {t("discord.accounts.purge.queue", { count: teams.length })}
          </Button>
        </>
      }
    >
      <div className="l-stack">
        <Alert tone="warning">{t("discord.accounts.purge.intro")}</Alert>
        {error && <Alert tone="danger">{error}</Alert>}
        {preview?.online && <Alert tone="danger">{t("discord.accounts.purge.online")}</Alert>}
        {!preview && !error && <Spinner block label={t("discord.accounts.purge.loading")} />}
        {preview?.tribes.length === 0 && <p className="u-secondary">{t("discord.accounts.purge.none")}</p>}
        {preview?.tribes.map((tribe) => (
          <div key={tribe.targeting_team} className="ui-cell-2">
            <span className="l-cluster">
              <strong>{tribe.tribe_name || `#${tribe.targeting_team}`}</strong>
              {tribe.pending && <Badge>{t("discord.accounts.purge.alreadyQueued")}</Badge>}
              {tribe.blocked_by.length > 0 && (
                <Badge tone="warning">{t("discord.accounts.purge.blocked")}</Badge>
              )}
            </span>
            <span>
              {tribe.servers.join(", ")}
              {tribe.last_login &&
                ` · ${t("discord.accounts.purge.lastLogin", { date: fmtDateTime(tribe.last_login) })}`}
            </span>
            {tribe.blocked_by.length > 0 && (
              <span>{t("discord.accounts.purge.blockedBy", { names: tribe.blocked_by.join(", ") })}</span>
            )}
          </div>
        ))}
      </div>
    </Modal>
  );
}
