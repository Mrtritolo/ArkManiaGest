/**
 * DiscordChip — the linked Discord account of a player, as a button that opens
 * the quick-action modal.  Shared by the Players and Online players tables.
 */
import { useTranslation } from "react-i18next";
import { Button } from "./ui";
import DiscordIcon from "./DiscordIcon";
import type { DiscordAccount } from "../services/api";

export interface DiscordChipProps {
  account: DiscordAccount;
  onOpen: (account: DiscordAccount) => void;
}

export default function DiscordChip({ account, onOpen }: DiscordChipProps) {
  const { t } = useTranslation();
  const name = account.discord_global_name ?? account.discord_username ?? t("players.discord.linked");

  return (
    <Button
      size="sm"
      aria-label={t("players.discord.chipAria", { name })}
      title={t("players.discord.chipTitle")}
      onClick={e => {
        e.stopPropagation();
        onOpen(account);
      }}
    >
      <DiscordIcon size={12} />
      {name}
    </Button>
  );
}
