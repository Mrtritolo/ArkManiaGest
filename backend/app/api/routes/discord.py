"""
api/routes/discord.py — Discord integration HTTP surface.

Endpoints:
  GET   /config                              -- diagnostic (Phase 1)
  POST  /link-app-user/{discord_user_id}     -- admin: bind a Discord
                                                identity to an existing
                                                panel AppUser (so the
                                                next Discord OAuth login
                                                logs that AppUser in)
  DELETE /link-app-user/{discord_user_id}    -- admin: unbind
  GET   /accounts                            -- admin: list known
                                                Discord accounts +
                                                their links
  GET   /accounts/guild-membership           -- admin: which of them
                                                left the guild
  DELETE /accounts/{discord_user_id}         -- admin: delete one
  GET   /accounts/{discord_user_id}/purge    -- admin: tribes of a player
                                                who left the guild
  POST  /accounts/{discord_user_id}/purge    -- admin: queue them for the
                                                DecayManager purge

Subsequent phases (3-6) add /link, /role-mappings, /sync, /me/dashboard.
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import bindparam, select, text

from app.api.routes.arkmania_decay import schedule_tribe_purge
from app.core.audit import audit_event
from app.core.auth import require_admin
from app.core.config import server_settings
from app.core.env_writer import update_env_file
from app.db.models.app import AppUser
from app.db.session import get_db, get_plugin_db
from app.discord import client as dc_client
from app.discord.config import get_discord_config
from app.discord import store as dc_store
from app.discord.sync_vip import sync_vip_role, VipSyncReport
from app.discord.sync_roles import sync_role_mappings, RoleSyncReport
from app.services.player_names import resolved_name_sql
from app.db.models.app import DiscordRoleMap


router = APIRouter()
log = logging.getLogger("arkmaniagest.discord")


class DiscordConfigStatus(BaseModel):
    """Public-facing snapshot of the Discord settings."""

    # Public fields (safe to surface)
    client_id:     str
    public_key:    str
    guild_id:      str
    redirect_uri:  str
    # Booleans only -- never the actual secret values.
    has_client_secret: bool
    has_bot_token:     bool
    # Capability flags, derived from the above.
    oauth_ready:       bool
    bot_ready:         bool
    # Hint listing the .env keys still empty (e.g. ['DISCORD_BOT_TOKEN']).
    missing_for_oauth: list[str]
    missing_for_bot:   list[str]
    # Auto-promotion whitelists: every Discord ID listed here gets a
    # matching panel AppUser (`discord:<id>`) auto-created with the
    # listed role on first Discord login -- bypassing the explicit
    # link-app-user binding.  Read from .env, so editing requires a
    # service restart (Settings -> Discord -> Config tab spells this out).
    admin_user_ids:    list[str] = []
    operator_user_ids: list[str] = []
    viewer_user_ids:   list[str] = []
    # Phase 4 VIP sync: when set, the Settings -> Discord page enables
    # the manual 'Sync VIP' button.  Empty -> sync endpoint 409s.
    vip_role_id:       str = ""
    vip_sync_ready:    bool = False


@router.get(
    "/config",
    response_model=DiscordConfigStatus,
    dependencies=[Depends(require_admin)],
)
def get_config_status() -> DiscordConfigStatus:
    """
    Report which Discord settings are configured on this host.

    NEVER returns the secret values themselves -- only booleans.  Used
    by the upcoming Settings -> Discord page to drive the "what do I
    still need to fill in?" hint banner.
    """
    cfg = get_discord_config()
    # Whitelists live on ServerSettings, not on DiscordConfig (DiscordConfig
    # is the OAuth/bot credential surface).  Parse the CSVs here so the
    # admin UI can show them without re-implementing the split.
    from app.core.config import server_settings as _s
    def _split_ids(raw: str) -> list[str]:
        return [x.strip() for x in (raw or "").split(",") if x.strip()]
    return DiscordConfigStatus(
        client_id     = cfg.client_id,
        public_key    = cfg.public_key,
        guild_id      = cfg.guild_id,
        redirect_uri  = cfg.redirect_uri,
        has_client_secret = bool(cfg.client_secret),
        has_bot_token     = bool(cfg.bot_token),
        oauth_ready       = cfg.has_oauth and cfg.has_redirect,
        bot_ready         = cfg.has_bot,
        missing_for_oauth = cfg.missing_for_oauth(),
        missing_for_bot   = cfg.missing_for_bot(),
        admin_user_ids    = _split_ids(_s.DISCORD_ADMIN_USER_IDS),
        operator_user_ids = _split_ids(_s.DISCORD_OPERATOR_USER_IDS),
        viewer_user_ids   = _split_ids(_s.DISCORD_VIEWER_USER_IDS),
        vip_role_id       = (_s.DISCORD_VIP_ROLE_ID or "").strip(),
        vip_sync_ready    = bool((_s.DISCORD_VIP_ROLE_ID or "").strip()) and cfg.has_bot,
    )


# ── Edit Discord configuration in .env (admin only) ─────────────────────────
#
# The panel can write back to the backend's .env so the operator doesn't
# have to SSH in to rotate a token.  Pydantic loads .env once at boot, so
# changes take effect ONLY after a service restart -- the response carries
# `restart_required=True` and the client surfaces a banner with the exact
# command to run.
#
# Secret-field semantics:
#   - field absent or null -> leave unchanged (the form's empty default)
#   - field set to "" (empty string) -> CLEAR the value in .env
#   - field set to a non-empty string -> WRITE that value
# Non-secret fields use the same convention but their current value is
# already exposed in the GET, so the form pre-fills them.

class DiscordConfigUpdate(BaseModel):
    """Editable subset of DISCORD_* keys.  All fields optional."""
    client_id:         Optional[str]       = None
    client_secret:     Optional[str]       = None   # secret
    bot_token:         Optional[str]       = None   # secret
    public_key:        Optional[str]       = None
    guild_id:          Optional[str]       = None
    redirect_uri:      Optional[str]       = None
    vip_role_id:       Optional[str]       = None
    admin_user_ids:    Optional[list[str]] = None
    operator_user_ids: Optional[list[str]] = None
    viewer_user_ids:   Optional[list[str]] = None


class _ConfigUpdateResponse(BaseModel):
    """Response to a successful PUT /discord/config."""
    updated_keys:     list[str]
    restart_required: bool = True
    restart_hint:     str  = "systemctl restart arkmaniagest"


def _strip_or_none(v: Optional[str]) -> Optional[str]:
    """Trim whitespace; None passes through.  Used for token-shaped fields."""
    if v is None:
        return None
    return v.strip()


def _sanitize_id_list(ids: Optional[list[str]]) -> Optional[list[str]]:
    """De-dupe + strip a list of Discord snowflake ids; None -> None."""
    if ids is None:
        return None
    out: list[str] = []
    seen: set[str] = set()
    for raw in ids:
        s = (raw or "").strip()
        if not s or s in seen:
            continue
        seen.add(s)
        out.append(s)
    return out


_SNOWFLAKE_RE = re.compile(r"^[0-9]{17,20}$")


def _check_env_value(env_key: str, value: str, *, snowflake: bool = False) -> None:
    """
    422 on a value .env can't hold safely.  The writer only quotes on '\\n',
    python-dotenv also breaks lines on a bare '\\r', and the writer re-reads
    the file with str.splitlines(), which also splits on '\\x85', U+2028 and
    U+2029.  Any of these could smuggle in a second KEY=value binding
    (JWT_SECRET, ...), so every non-printable character is rejected.
    Empty strings pass: they clear the key.
    """
    if not value.isprintable():
        raise HTTPException(
            status_code=422,
            detail=f"{env_key} contains control or line-separator characters.",
        )
    if snowflake and value and not _SNOWFLAKE_RE.match(value):
        raise HTTPException(status_code=422, detail=f"{env_key} must be a Discord ID (17-20 digits).")


@router.put(
    "/config",
    response_model=_ConfigUpdateResponse,
)
async def update_discord_config(
    body: DiscordConfigUpdate,
    request: Request,
    admin: dict = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """
    Persist edited DISCORD_* keys back to the backend's .env file.

    Only the keys present (non-None) in the request body are touched;
    every other line in .env is preserved.  Comments and surrounding
    key order are preserved by the line-based writer.

    Returns the list of updated env keys + a `restart_required` flag
    (always True in the current implementation; pydantic loads .env
    once at boot, so the new values are NOT live until the service
    restarts).
    """
    updates: dict[str, str] = {}

    # String fields (with whitespace trim to defang Windows paste).
    string_map = [
        ("DISCORD_CLIENT_ID",      _strip_or_none(body.client_id)),
        ("DISCORD_CLIENT_SECRET",  _strip_or_none(body.client_secret)),
        ("DISCORD_BOT_TOKEN",      _strip_or_none(body.bot_token)),
        ("DISCORD_PUBLIC_KEY",     _strip_or_none(body.public_key)),
        ("DISCORD_GUILD_ID",       _strip_or_none(body.guild_id)),
        ("DISCORD_REDIRECT_URI",   _strip_or_none(body.redirect_uri)),
        ("DISCORD_VIP_ROLE_ID",    _strip_or_none(body.vip_role_id)),
    ]
    snowflake_keys = {"DISCORD_CLIENT_ID", "DISCORD_GUILD_ID", "DISCORD_VIP_ROLE_ID"}
    for env_key, value in string_map:
        if value is not None:
            _check_env_value(env_key, value, snowflake=env_key in snowflake_keys)
            updates[env_key] = value
    redirect_uri = updates.get("DISCORD_REDIRECT_URI")
    if redirect_uri and not redirect_uri.startswith(("http://", "https://")):
        raise HTTPException(status_code=422, detail="DISCORD_REDIRECT_URI must be an http(s) URL.")

    # CSV-list fields (admin / operator / viewer whitelists).
    csv_map = [
        ("DISCORD_ADMIN_USER_IDS",    _sanitize_id_list(body.admin_user_ids)),
        ("DISCORD_OPERATOR_USER_IDS", _sanitize_id_list(body.operator_user_ids)),
        ("DISCORD_VIEWER_USER_IDS",   _sanitize_id_list(body.viewer_user_ids)),
    ]
    for env_key, ids in csv_map:
        if ids is not None:
            for discord_id in ids:
                _check_env_value(env_key, discord_id, snowflake=True)
            updates[env_key] = ",".join(ids)

    if not updates:
        raise HTTPException(status_code=422, detail="No editable fields supplied.")

    try:
        await asyncio.to_thread(update_env_file, updates)
    except ValueError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from None
    except OSError as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to write .env: {exc}",
        ) from None

    # Key names only: the values include the bot token / client secret.
    await audit_event(db, action="discord.config_update", username=admin["sub"],
                      detail=", ".join(sorted(updates.keys())), request=request)
    return _ConfigUpdateResponse(updated_keys=sorted(updates.keys()))


# ── Discord <-> AppUser linking (admin only) ─────────────────────────────────
#
# An admin can pre-bind a Discord identity to an existing panel
# AppUser.  After the next Discord OAuth login, the callback issues
# a panel JWT for that AppUser and the Discord user gets dropped
# straight into the admin / operator UI.

class _DiscordAccountRead(BaseModel):
    discord_user_id:     str
    discord_username:    Optional[str] = None
    discord_global_name: Optional[str] = None
    discord_avatar:      Optional[str] = None
    eos_id:              Optional[str] = None
    app_user_id:         Optional[int] = None
    app_user_username:   Optional[str] = None
    app_user_role:       Optional[str] = None
    linked_at:           Optional[str] = None
    last_sync_at:        Optional[str] = None


class _LinkAppUserRequest(BaseModel):
    """Body for :func:`link_app_user`."""

    app_user_id:       Optional[int] = None
    app_user_username: Optional[str] = None


async def _resolve_app_user(
    db: AsyncSession,
    *,
    app_user_id: Optional[int],
    app_user_username: Optional[str],
) -> AppUser:
    """Load an AppUser by id OR username; raises 404 when neither matches."""
    if app_user_id is not None:
        u = await db.scalar(select(AppUser).where(AppUser.id == app_user_id))
        if u: return u
    if app_user_username:
        u = await db.scalar(
            select(AppUser).where(AppUser.username == app_user_username.lower().strip())
        )
        if u: return u
    raise HTTPException(
        status_code=404,
        detail="AppUser not found (pass app_user_id or app_user_username).",
    )


def _row_with_app_user(row: dict, app_user: Optional[AppUser]) -> _DiscordAccountRead:
    return _DiscordAccountRead(
        discord_user_id     = row["discord_user_id"],
        discord_username    = row.get("discord_username"),
        discord_global_name = row.get("discord_global_name"),
        discord_avatar      = row.get("discord_avatar"),
        eos_id              = row.get("eos_id"),
        app_user_id         = row.get("app_user_id"),
        app_user_username   = app_user.username if app_user else None,
        app_user_role       = app_user.role     if app_user else None,
        linked_at           = row.get("linked_at"),
        last_sync_at        = row.get("last_sync_at"),
    )


@router.post(
    "/link-app-user/{discord_user_id}",
    response_model=_DiscordAccountRead,
)
async def link_app_user(
    discord_user_id: str,
    body: _LinkAppUserRequest,
    request: Request,
    admin: dict = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """
    Bind a Discord identity to an existing panel AppUser.

    The Discord identity must already exist (i.e. the user logged in
    with Discord at least once so the OAuth callback created the
    discord_account row).  Admin bind/unbind only -- end users can't
    self-elevate.
    """
    existing = await dc_store.get_by_discord_id(db, discord_user_id)
    if not existing:
        raise HTTPException(
            status_code=404,
            detail=(
                f"No Discord account known for ID {discord_user_id}.  "
                "Ask the user to Sign in with Discord at least once first."
            ),
        )
    user = await _resolve_app_user(
        db,
        app_user_id=body.app_user_id,
        app_user_username=body.app_user_username,
    )
    # The UNIQUE index on app_user_id rejects an attempt to bind the
    # same AppUser to two different Discord identities.
    other = await dc_store.get_by_app_user_id(db, user.id)
    if other and other["discord_user_id"] != discord_user_id:
        raise HTTPException(
            status_code=409,
            detail=(
                f"AppUser {user.username} is already linked to Discord ID "
                f"{other['discord_user_id']}.  Unlink that one first."
            ),
        )
    fresh = await dc_store.set_app_user_link(
        db, discord_user_id=discord_user_id, app_user_id=user.id,
    )
    # A Discord login as this AppUser is a panel login: keep who bound it.
    await audit_event(db, action="discord.link_app_user", username=admin["sub"],
                      detail=f"discord {discord_user_id} -> '{user.username}' ({user.role})",
                      request=request)
    return _row_with_app_user(fresh, user)


@router.delete(
    "/link-app-user/{discord_user_id}",
    response_model=_DiscordAccountRead,
)
async def unlink_app_user(
    discord_user_id: str,
    request: Request,
    admin: dict = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Remove the AppUser link from a Discord account."""
    existing = await dc_store.get_by_discord_id(db, discord_user_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Discord account not found.")
    fresh = await dc_store.set_app_user_link(
        db, discord_user_id=discord_user_id, app_user_id=None,
    )
    await audit_event(db, action="discord.unlink_app_user", username=admin["sub"],
                      detail=f"discord {discord_user_id} (was app user id {existing.get('app_user_id')})",
                      request=request)
    return _row_with_app_user(fresh, None)


# ── Discord <-> ARK player linking (admin only) ──────────────────────────────
#
# Per the operator: "il link giocatore-discord lo farei io a mano dal pannello
# admin, cosi ho sicurezza del link tra i due".  Self-link is intentionally
# NOT exposed; only an admin can bind a Discord identity to an EOS player.
# The 1:1 enforcement is the existing UNIQUE index on
# arkmaniagest_discord_accounts.eos_id.

class _LinkEosRequest(BaseModel):
    """Body for :func:`link_eos_player`."""
    eos_id: str


class _PlayerSearchResult(BaseModel):
    """Single hit returned by :func:`search_players`."""
    eos_id:     str
    name:       Optional[str] = None
    tribe_name: Optional[str] = None


@router.get(
    "/players/search",
    response_model=list[_PlayerSearchResult],
    dependencies=[Depends(require_admin)],
)
async def search_players(
    q: str,
    limit: int = 25,
    plugin_db: AsyncSession = Depends(get_plugin_db),
):
    """
    Autocomplete-friendly search across the ARK Players table.

    Used by the admin "Link player" modal to resolve a partial name / EOS
    suffix / tribe substring into a concrete player row.  Matches against
    Players.Giocatore, Players.EOS_Id and ARKM_player_tribes.tribe_name
    (so 'Tritolo Tribe' resolves the tribe leader's row even when the
    operator only knows the tribe name).

    Capped at ``limit`` rows (default 25) to keep dropdowns snappy --
    operators are expected to refine the query, not paginate this.
    """
    q_clean = (q or "").strip()
    if len(q_clean) < 2:
        return []
    like = f"%{q_clean}%"
    limit = max(1, min(int(limit), 100))

    # Tribe-name match: collect EOS IDs whose tribe matches, then fold
    # them into the main Players query so a single hit set comes back.
    tribe_hits = await plugin_db.execute(
        text(
            "SELECT DISTINCT eos_id, tribe_name "
            "FROM ARKM_player_tribes "
            "WHERE tribe_name LIKE :q "
            "ORDER BY last_login DESC "
            "LIMIT :lim"
        ),
        {"q": like, "lim": limit * 4},
    )
    tribe_eos_to_name: dict[str, str] = {}
    for row in tribe_hits.fetchall():
        if row[0] and row[0] not in tribe_eos_to_name:
            tribe_eos_to_name[row[0]] = (row[1] or "").strip()

    # Main Players query: name OR EOS_Id OR EOS_Id IN tribe_eos
    if tribe_eos_to_name:
        eos_ids = list(tribe_eos_to_name.keys())
        placeholders = ",".join(f":e{i}" for i in range(len(eos_ids)))
        params = {f"e{i}": eid for i, eid in enumerate(eos_ids)}
        params["q"] = like
        params["lim"] = limit
        sql = (
            "SELECT EOS_Id, Giocatore FROM Players "
            f"WHERE Giocatore LIKE :q OR EOS_Id LIKE :q OR EOS_Id IN ({placeholders}) "
            "ORDER BY (CASE WHEN Giocatore LIKE :q THEN 0 ELSE 1 END), Id DESC "
            "LIMIT :lim"
        )
    else:
        sql = (
            "SELECT EOS_Id, Giocatore FROM Players "
            "WHERE Giocatore LIKE :q OR EOS_Id LIKE :q "
            "ORDER BY (CASE WHEN Giocatore LIKE :q THEN 0 ELSE 1 END), Id DESC "
            "LIMIT :lim"
        )
        params = {"q": like, "lim": limit}

    rows = (await plugin_db.execute(text(sql), params)).fetchall()

    # Backfill tribe_name for rows we hit via name/EOS but the operator
    # might still want to disambiguate by tribe.  One quick lookup per
    # batch keeps this O(1) per result row.
    seen_eos = [r[0] for r in rows]
    if seen_eos:
        ph = ",".join(f":t{i}" for i in range(len(seen_eos)))
        tparams = {f"t{i}": eid for i, eid in enumerate(seen_eos)}
        tribe_rows = (await plugin_db.execute(
            text(
                f"SELECT eos_id, tribe_name FROM ARKM_player_tribes "
                f"WHERE eos_id IN ({ph}) ORDER BY last_login DESC"
            ),
            tparams,
        )).fetchall()
        for tr in tribe_rows:
            tribe_eos_to_name.setdefault(tr[0], (tr[1] or "").strip())

    return [
        _PlayerSearchResult(
            eos_id     = r[0],
            name       = r[1],
            tribe_name = tribe_eos_to_name.get(r[0]) or None,
        )
        for r in rows
    ]


@router.post(
    "/link-eos/{discord_user_id}",
    response_model=_DiscordAccountRead,
)
async def link_eos_player(
    discord_user_id: str,
    body: _LinkEosRequest,
    request: Request,
    admin: dict = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
    plugin_db: AsyncSession = Depends(get_plugin_db),
):
    """
    Bind a Discord identity to an existing ARK player by EOS ID.

    The Discord row must already exist (Discord OAuth login at least once),
    and the EOS ID must resolve to a row in the plugin's ``Players`` table
    -- we refuse the link if either is missing so the admin doesn't end up
    with a dangling pointer.

    The 1:1 invariant (one Discord <-> one EOS) is enforced by the UNIQUE
    index on ``eos_id``: an attempt to bind two Discord identities to the
    same player raises an IntegrityError that we surface as 409.
    """
    # 1. Discord side must exist
    existing = await dc_store.get_by_discord_id(db, discord_user_id)
    if not existing:
        raise HTTPException(
            status_code=404,
            detail=(
                f"No Discord account known for ID {discord_user_id}.  "
                "Ask the user to Sign in with Discord at least once first."
            ),
        )

    # 2. EOS side must exist (otherwise the link is meaningless)
    eos_id = (body.eos_id or "").strip()
    if not eos_id:
        raise HTTPException(status_code=422, detail="eos_id is required.")
    player_row = (await plugin_db.execute(
        text("SELECT EOS_Id, Giocatore FROM Players WHERE EOS_Id = :e LIMIT 1"),
        {"e": eos_id},
    )).fetchone()
    if not player_row:
        raise HTTPException(
            status_code=404,
            detail=f"No ARK player found with EOS_Id={eos_id}.",
        )

    # 3. Reject if that EOS is already bound to ANOTHER Discord identity.
    other = await dc_store.get_by_eos_id(db, eos_id)
    if other and other["discord_user_id"] != discord_user_id:
        raise HTTPException(
            status_code=409,
            detail=(
                f"EOS {eos_id} is already linked to Discord ID "
                f"{other['discord_user_id']}.  Unlink that one first."
            ),
        )

    linked_by = await db.scalar(select(AppUser.id).where(AppUser.username == admin["sub"]))
    fresh = await dc_store.set_link(
        db, discord_user_id=discord_user_id, eos_id=eos_id,
        linked_by_user_id=linked_by,
    )
    await audit_event(db, action="discord.link_eos", username=admin["sub"],
                      detail=f"discord {discord_user_id} -> eos {eos_id}",
                      request=request)
    # Re-fetch the AppUser link side so the response stays a complete row.
    app_user = None
    if fresh.get("app_user_id"):
        app_user = await db.scalar(
            select(AppUser).where(AppUser.id == fresh["app_user_id"])
        )
    return _row_with_app_user(fresh, app_user)


@router.delete(
    "/link-eos/{discord_user_id}",
    response_model=_DiscordAccountRead,
)
async def unlink_eos_player(
    discord_user_id: str,
    request: Request,
    admin: dict = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Sever the Discord <-> EOS link (does NOT touch the AppUser link)."""
    existing = await dc_store.get_by_discord_id(db, discord_user_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Discord account not found.")
    fresh = await dc_store.set_link(
        db, discord_user_id=discord_user_id, eos_id=None,
    )
    await audit_event(db, action="discord.unlink_eos", username=admin["sub"],
                      detail=f"discord {discord_user_id} (was eos {existing.get('eos_id')})",
                      request=request)
    app_user = None
    if fresh.get("app_user_id"):
        app_user = await db.scalar(
            select(AppUser).where(AppUser.id == fresh["app_user_id"])
        )
    return _row_with_app_user(fresh, app_user)


@router.get(
    "/accounts",
    response_model=list[_DiscordAccountRead],
    dependencies=[Depends(require_admin)],
)
async def list_discord_accounts(db: AsyncSession = Depends(get_db)):
    """
    List every known Discord identity + its current player / AppUser link.

    Used by the (Phase 3+) admin Discord-management page to show 'who
    has signed in', 'who is linked to whom', 'who needs linking'.
    """
    res = await db.execute(
        text(
            "SELECT d.*, u.username AS _u_name, u.role AS _u_role "
            "FROM arkmaniagest_discord_accounts d "
            "LEFT JOIN arkmaniagest_users u ON u.id = d.app_user_id "
            "ORDER BY d.linked_at DESC, d.created_at DESC"
        )
    )
    out: list[_DiscordAccountRead] = []
    for row in res.mappings().fetchall():
        m = dict(row)
        u_name = m.pop("_u_name", None)
        u_role = m.pop("_u_role", None)
        # Reuse the row->dict normaliser for date / token cleanup.
        # We use a tiny stub so we don't have to re-decrypt -- accounts
        # listing is admin-only metadata, no tokens involved.
        # Format dates inline:
        for f in ("token_expires_at", "linked_at", "last_sync_at",
                  "created_at", "updated_at"):
            if m.get(f) and hasattr(m[f], "isoformat"):
                m[f] = m[f].isoformat()
        m.pop("access_token_enc",  None)
        m.pop("refresh_token_enc", None)
        out.append(_DiscordAccountRead(
            discord_user_id     = m["discord_user_id"],
            discord_username    = m.get("discord_username"),
            discord_global_name = m.get("discord_global_name"),
            discord_avatar      = m.get("discord_avatar"),
            eos_id              = m.get("eos_id"),
            app_user_id         = m.get("app_user_id"),
            app_user_username   = u_name,
            app_user_role       = u_role,
            linked_at           = m.get("linked_at"),
            last_sync_at        = m.get("last_sync_at"),
        ))
    return out


class _GuildMembershipRead(BaseModel):
    """Known Discord accounts whose user is no longer in the guild."""
    not_in_guild: list[str] = []


@router.get(
    "/accounts/guild-membership",
    response_model=_GuildMembershipRead,
    dependencies=[Depends(require_admin)],
)
async def accounts_guild_membership(db: AsyncSession = Depends(get_db)):
    """
    Flag the known Discord accounts whose user left the guild (or deleted
    their Discord account), so the Accounts tab can point the operator at
    the stale rows to delete by hand.

    One member-list walk (1000 per page) rather than one call per account.
    Past the walk cap an absent ID proves nothing, so those are looked up
    one by one (404 = not a member).  Needs the bot and the GUILD_MEMBERS
    intent, like the Members tab.
    """
    bot_token, guild_id = _require_bot_ready()
    known = [
        str(row[0]) for row in (await db.execute(
            text("SELECT discord_user_id FROM arkmaniagest_discord_accounts")
        )).fetchall()
    ]
    if not known:
        return _GuildMembershipRead()

    async def _find_missing() -> list[str]:
        members: set[str] = set()
        after: Optional[str] = None
        for _ in range(25):   # 25 * 1000 = 25k member ceiling, as in role sync
            page = await dc_client.list_guild_members(
                bot_token=bot_token, guild_id=guild_id, limit=1000, after=after,
            ) or []
            members.update(str((m.get("user") or {}).get("id") or "") for m in page)
            if len(page) < 1000:
                return [d for d in known if d not in members]
            after = str((page[-1].get("user") or {}).get("id") or "")
            if not after:
                break
        missing: list[str] = []
        for d in known:
            if d in members:
                continue
            try:
                await dc_client.get_guild_member(
                    bot_token=bot_token, guild_id=guild_id, user_id=d,
                )
            except dc_client.DiscordAPIError as exc:
                if exc.status != 404:
                    raise
                missing.append(d)
        return missing

    return _GuildMembershipRead(not_in_guild=await _wrap_discord_call(_find_missing)())


@router.delete(
    "/accounts/{discord_user_id}",
    status_code=204,
)
async def delete_discord_account(
    discord_user_id: str,
    request: Request,
    admin: dict = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """
    Delete a known Discord identity, typically one that left the guild:
    the row (profile, encrypted OAuth tokens, player and AppUser links)
    and the auto-provisioned ``discord:<id>`` stub AppUser -- the same
    scope as the self-service GDPR erasure in me.py.  A manually-created
    AppUser that was linked is only unlinked.  The person can sign in
    with Discord again later and comes back as a fresh, unlinked identity.
    """
    existing = await dc_store.get_by_discord_id(db, discord_user_id, include_tokens=True)
    if not existing:
        raise HTTPException(status_code=404, detail="Discord account not found.")
    stub_username = f"discord:{discord_user_id}"
    if admin["sub"] == stub_username:
        raise HTTPException(status_code=400, detail="You cannot delete your own account.")

    await db.execute(
        text("DELETE FROM arkmaniagest_users WHERE username = :u"),
        {"u": stub_username},
    )
    await db.execute(
        text("DELETE FROM arkmaniagest_discord_accounts WHERE discord_user_id = :d"),
        {"d": discord_user_id},
    )
    await db.commit()

    # After the commit and bounded, as in the GDPR erasure: revoking only
    # stops the tokens working before they expire, it must not hold up or
    # fail a delete that already happened.
    token = existing.get("refresh_token") or existing.get("access_token")
    cfg = get_discord_config()
    if token and cfg.has_oauth:
        try:
            await asyncio.wait_for(
                dc_client.revoke_token(
                    client_id=cfg.client_id, client_secret=cfg.client_secret, token=token,
                ),
                timeout=5.0,
            )
        except Exception as exc:   # noqa: BLE001 - the delete is already committed
            log.warning("Discord token revoke skipped: %s", type(exc).__name__)

    await audit_event(db, action="discord.account_delete", username=admin["sub"],
                      detail=(f"discord {discord_user_id} (was eos {existing.get('eos_id')}, "
                              f"app user id {existing.get('app_user_id')})"),
                      request=request)
    return None


# ── Discord bot interaction (admin only) ─────────────────────────────────────
#
# The bot must be invited to the guild AND its role must sit ABOVE the
# target's highest role for moderation calls.  Discord returns 50013
# ("Missing Permissions") otherwise; we surface the message verbatim so
# the operator can act on the actual fix instead of a generic 500.

# -- Purge of the tribes of a player who left the guild -----------------------

class _PurgeTribeRead(BaseModel):
    """One current tribe of the player, on one or more maps."""
    targeting_team:  int
    tribe_name:      Optional[str] = None
    servers:         list[str]
    last_login:      Optional[str] = None
    pending:         bool
    # Members other than the player who still belong to the guild, or whose
    # membership is unknown (no linked Discord).  Any of them blocks the purge.
    blocked_by:      list[str] = []


class _PurgePreviewRead(BaseModel):
    eos_id:  str
    online:  bool
    tribes:  list[_PurgeTribeRead]


class _PurgeRequest(BaseModel):
    """The teams the operator reviewed; nothing else is queued."""
    targeting_teams: list[int]


# A player's current team on a map is the row with his latest login there,
# the same rule as DecayManager's GetPlayerCurrentTeams: older rows for the
# same server are tribes he has left.
_CURRENT_TEAM_SQL = (
    "pt.last_login = (SELECT MAX(p2.last_login) FROM ARKM_player_tribes p2 "
    "WHERE p2.eos_id = pt.eos_id AND p2.server_key = pt.server_key)"
)


async def _gone_player_tribes(
    db: AsyncSession, plugin_db: AsyncSession, discord_user_id: str,
) -> _PurgePreviewRead:
    """
    Current tribes of a linked player who left the guild.

    Raises 409 when the account has no player or is still in the guild: the
    list in the browser may be stale, and the purge cannot be undone.
    """
    account = await dc_store.get_by_discord_id(db, discord_user_id)
    if not account:
        raise HTTPException(status_code=404, detail="Discord account not found.")
    eos_id = account.get("eos_id")
    if not eos_id:
        raise HTTPException(status_code=409, detail="No ARK player is linked to this account.")
    gone = set((await accounts_guild_membership(db)).not_in_guild)
    if discord_user_id not in gone:
        raise HTTPException(status_code=409, detail="This user is still in the Discord server.")

    rows = (await plugin_db.execute(
        text(
            "SELECT pt.targeting_team, pt.tribe_name, "
            "COALESCE(s.display_name, pt.server_key), pt.last_login, "
            "EXISTS(SELECT 1 FROM ARKM_decay_pending d "
            "       WHERE d.targeting_team = pt.targeting_team) "
            "FROM ARKM_player_tribes pt "
            "LEFT JOIN ARKM_servers s ON s.server_key = pt.server_key "
            f"WHERE pt.eos_id = :e AND {_CURRENT_TEAM_SQL} "
            "ORDER BY pt.last_login DESC"
        ),
        {"e": eos_id},
    )).fetchall()

    tribes: dict[int, _PurgeTribeRead] = {}
    for team, tribe_name, server, last_login, pending in rows:
        tribe = tribes.setdefault(team, _PurgeTribeRead(
            targeting_team=team, tribe_name=tribe_name or None, servers=[],
            last_login=str(last_login) if last_login else None, pending=bool(pending),
        ))
        tribe.servers.append(server)

    if tribes:
        gone_eos = {
            r[1] for r in (await db.execute(text(
                "SELECT discord_user_id, eos_id FROM arkmaniagest_discord_accounts "
                "WHERE eos_id IS NOT NULL"
            ))).fetchall() if str(r[0]) in gone
        }
        others = (await plugin_db.execute(
            text(
                "SELECT DISTINCT pt.targeting_team, pt.eos_id, "
                f"{resolved_name_sql('p.Giocatore', 'h.player_name')} "
                "FROM ARKM_player_tribes pt "
                "LEFT JOIN Players p ON p.EOS_Id = pt.eos_id "
                "LEFT JOIN ARKM_players h ON h.eos_id = pt.eos_id "
                "WHERE pt.targeting_team IN :teams AND pt.eos_id <> :e "
                f"AND {_CURRENT_TEAM_SQL}"
            ).bindparams(bindparam("teams", expanding=True)),
            {"teams": list(tribes), "e": eos_id},
        )).fetchall()
        for team, other_eos, name in others:
            if other_eos not in gone_eos:
                tribes[team].blocked_by.append(name or other_eos)

    online = (await plugin_db.execute(
        text("SELECT 1 FROM ARKM_sessions WHERE eos_id = :e LIMIT 1"), {"e": eos_id},
    )).first() is not None
    return _PurgePreviewRead(eos_id=eos_id, online=online, tribes=list(tribes.values()))


@router.get(
    "/accounts/{discord_user_id}/purge",
    response_model=_PurgePreviewRead,
    dependencies=[Depends(require_admin)],
)
async def preview_gone_player_purge(
    discord_user_id: str,
    db: AsyncSession = Depends(get_db),
    plugin_db: AsyncSession = Depends(get_plugin_db),
):
    """What POST on the same path can queue, and which tribes it refuses."""
    return await _gone_player_tribes(db, plugin_db, discord_user_id)


@router.post("/accounts/{discord_user_id}/purge")
async def queue_gone_player_purge(
    discord_user_id: str,
    body: _PurgeRequest,
    request: Request,
    admin: dict = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
    plugin_db: AsyncSession = Depends(get_plugin_db),
):
    """
    Queue the player's tribes in ``ARKM_decay_pending``; the DecayManager
    purge destroys them.  Every check of the preview runs again here.  A
    login of any member before the purge takes the tribe out of the queue.
    """
    preview = await _gone_player_tribes(db, plugin_db, discord_user_id)
    if preview.online:
        raise HTTPException(status_code=409, detail="The player is online right now.")
    wanted = set(body.targeting_teams)
    queued = [
        tr.targeting_team for tr in preview.tribes
        if tr.targeting_team in wanted and not tr.blocked_by
    ]
    if not queued:
        raise HTTPException(status_code=409, detail="No tribe of this player can be purged.")
    for team in queued:
        await schedule_tribe_purge(team, reason="manual", db=plugin_db)
    await audit_event(db, action="discord.purge_queue", username=admin["sub"],
                      detail=f"discord {discord_user_id} eos {preview.eos_id} teams {queued}",
                      request=request)
    return {"queued": queued}


def _require_bot_ready() -> tuple[str, str]:
    """
    Return (bot_token, guild_id) once the bot side is fully configured.

    Raises 409 with a list of the missing .env keys so the admin UI can
    point the operator at the exact fix (503 would read as "panel down").
    """
    cfg = get_discord_config()
    if not cfg.has_bot:
        missing = ", ".join(cfg.missing_for_bot()) or "DISCORD_BOT_TOKEN, DISCORD_GUILD_ID"
        raise HTTPException(
            status_code=409,
            detail=f"Discord bot not configured. Missing env keys: {missing}",
        )
    return cfg.bot_token, cfg.guild_id


def _wrap_discord_call(coro_factory):
    """
    Run a Discord API helper and translate :class:`DiscordAPIError` into
    a FastAPI HTTPException carrying Discord's own message.

    We re-raise 400/404/409/429 as-is (semantically meaningful for the UI)
    and flatten everything else to 502 ("upstream error") so the panel
    doesn't falsely advertise a 500 on the panel itself.  Discord's 401/403
    reject the BOT, not the panel user: forwarding them would read as a
    panel auth failure and log the admin out.
    """
    async def _runner():
        try:
            return await coro_factory()
        except dc_client.DiscordAPIError as exc:
            status = exc.status if exc.status in (400, 404, 409, 429) else 502
            detail = str(exc)
            if exc.status == 401:
                detail = f"Discord rejected the bot token (check DISCORD_BOT_TOKEN). {detail}"
            raise HTTPException(status_code=status, detail=detail) from None
    return _runner


# ── Pydantic shapes ──────────────────────────────────────────────────────────

class _GuildInfo(BaseModel):
    id:                   str
    name:                 str
    icon:                 Optional[str] = None
    owner_id:             Optional[str] = None
    approximate_member_count:  Optional[int] = None
    approximate_presence_count: Optional[int] = None


class _GuildRole(BaseModel):
    id:        str
    name:      str
    color:     int = 0
    position:  int = 0
    hoist:     bool = False
    managed:   bool = False
    mentionable: bool = False


class _GuildMember(BaseModel):
    user_id:      str
    username:     Optional[str] = None
    global_name:  Optional[str] = None
    avatar:       Optional[str] = None
    nick:         Optional[str] = None
    roles:        list[str] = []
    joined_at:    Optional[str] = None


class _BanRequest(BaseModel):
    reason:                 Optional[str] = None
    delete_message_seconds: int = 0


class _DmRequest(BaseModel):
    content: str


# ── Guild snapshot ───────────────────────────────────────────────────────────

@router.get(
    "/guild/info",
    response_model=_GuildInfo,
    dependencies=[Depends(require_admin)],
)
async def get_guild_info():
    """Top-of-page banner data for the Settings -> Discord 'Guild' tab."""
    bot_token, guild_id = _require_bot_ready()
    data = await _wrap_discord_call(
        lambda: dc_client.get_guild(bot_token=bot_token, guild_id=guild_id)
    )()
    return _GuildInfo(
        id   = data["id"],
        name = data.get("name") or "",
        icon = data.get("icon"),
        owner_id = data.get("owner_id"),
        approximate_member_count   = data.get("approximate_member_count"),
        approximate_presence_count = data.get("approximate_presence_count"),
    )


@router.get(
    "/guild/roles",
    response_model=list[_GuildRole],
    dependencies=[Depends(require_admin)],
)
async def list_guild_roles_endpoint():
    """List every role in the configured guild, sorted by position desc."""
    bot_token, guild_id = _require_bot_ready()
    data = await _wrap_discord_call(
        lambda: dc_client.list_guild_roles(bot_token=bot_token, guild_id=guild_id)
    )()
    out = [
        _GuildRole(
            id          = r["id"],
            name        = r.get("name") or "",
            color       = int(r.get("color") or 0),
            position    = int(r.get("position") or 0),
            hoist       = bool(r.get("hoist") or False),
            managed     = bool(r.get("managed") or False),
            mentionable = bool(r.get("mentionable") or False),
        )
        for r in (data or [])
    ]
    # Highest position first -- matches Discord's own role list ordering.
    out.sort(key=lambda r: r.position, reverse=True)
    return out


@router.get(
    "/guild/members",
    response_model=list[_GuildMember],
    dependencies=[Depends(require_admin)],
)
async def list_guild_members_endpoint(
    limit: int = 100,
    after: Optional[str] = None,
):
    """
    Paginated guild member list.  The admin UI walks pages by passing
    ``after=<last_user_id>`` until the response is shorter than ``limit``.

    Discord caps ``limit`` at 1000 per call.  Requires the GUILD_MEMBERS
    privileged intent enabled on the application; absence of the intent
    surfaces here as a 403 from Discord (we forward the message verbatim).
    """
    bot_token, guild_id = _require_bot_ready()
    data = await _wrap_discord_call(
        lambda: dc_client.list_guild_members(
            bot_token=bot_token, guild_id=guild_id,
            limit=limit, after=after,
        )
    )()
    out: list[_GuildMember] = []
    for m in (data or []):
        u = m.get("user") or {}
        out.append(_GuildMember(
            user_id     = u.get("id") or "",
            username    = u.get("username"),
            global_name = u.get("global_name"),
            avatar      = u.get("avatar"),
            nick        = m.get("nick"),
            roles       = list(m.get("roles") or []),
            joined_at   = m.get("joined_at"),
        ))
    return out


# ── Member moderation ────────────────────────────────────────────────────────

@router.put(
    "/guild/members/{user_id}/roles/{role_id}",
    status_code=204,
    dependencies=[Depends(require_admin)],
)
async def assign_role_endpoint(user_id: str, role_id: str):
    """Add a role to a guild member (admin manual override)."""
    bot_token, guild_id = _require_bot_ready()
    await _wrap_discord_call(
        lambda: dc_client.add_guild_member_role(
            bot_token=bot_token, guild_id=guild_id,
            user_id=user_id, role_id=role_id,
        )
    )()
    return None


@router.delete(
    "/guild/members/{user_id}/roles/{role_id}",
    status_code=204,
    dependencies=[Depends(require_admin)],
)
async def remove_role_endpoint(user_id: str, role_id: str):
    """Remove a role from a guild member."""
    bot_token, guild_id = _require_bot_ready()
    await _wrap_discord_call(
        lambda: dc_client.remove_guild_member_role(
            bot_token=bot_token, guild_id=guild_id,
            user_id=user_id, role_id=role_id,
        )
    )()
    return None


@router.delete(
    "/guild/members/{user_id}",
    status_code=204,
    dependencies=[Depends(require_admin)],
)
async def kick_member_endpoint(user_id: str):
    """Kick a member (they can re-join via an invite)."""
    bot_token, guild_id = _require_bot_ready()
    await _wrap_discord_call(
        lambda: dc_client.remove_guild_member(
            bot_token=bot_token, guild_id=guild_id, user_id=user_id,
        )
    )()
    return None


@router.put(
    "/guild/bans/{user_id}",
    status_code=204,
    dependencies=[Depends(require_admin)],
)
async def ban_member_endpoint(user_id: str, body: _BanRequest):
    """Ban a member (audit-log reason via X-Audit-Log-Reason)."""
    bot_token, guild_id = _require_bot_ready()
    await _wrap_discord_call(
        lambda: dc_client.create_guild_ban(
            bot_token=bot_token, guild_id=guild_id, user_id=user_id,
            reason=body.reason,
            delete_message_seconds=body.delete_message_seconds,
        )
    )()
    return None


@router.delete(
    "/guild/bans/{user_id}",
    status_code=204,
    dependencies=[Depends(require_admin)],
)
async def unban_member_endpoint(user_id: str):
    """Lift an existing ban so the user can rejoin via invite."""
    bot_token, guild_id = _require_bot_ready()
    await _wrap_discord_call(
        lambda: dc_client.remove_guild_ban(
            bot_token=bot_token, guild_id=guild_id, user_id=user_id,
        )
    )()
    return None


# ── DM ───────────────────────────────────────────────────────────────────────

# ── VIP sync (Phase 4) ───────────────────────────────────────────────────────

@router.post(
    "/sync-vip",
    response_model=VipSyncReport,
    dependencies=[Depends(require_admin)],
)
async def sync_vip_endpoint(
    db:        AsyncSession = Depends(get_db),
    plugin_db: AsyncSession = Depends(get_plugin_db),
):
    """
    Reconcile the Discord VIP role with the panel/plugin DB (manual run).

    Direction is fixed: ARK plugin DB is authoritative.  The endpoint
    walks every linked discord_account, computes 'should be VIP' from
    the Players row (permanent OR active timed entry for the 'VIP'
    permission group), and pushes the diff into Discord by adding /
    removing the role.  Discord-side members who carry the role but
    are NOT in our linked-accounts set are observed only -- never
    stripped, the operator gets the list back to act on manually.

    Requires both bot credentials AND a configured DISCORD_VIP_ROLE_ID.
    A 409 with the missing key list is returned otherwise so the admin
    UI can render the actual fix.
    """
    bot_token, guild_id = _require_bot_ready()
    vip_role_id = (server_settings.DISCORD_VIP_ROLE_ID or "").strip()
    if not vip_role_id:
        raise HTTPException(
            status_code=409,
            detail=(
                "Discord VIP sync not configured.  Set DISCORD_VIP_ROLE_ID "
                "in .env (the Discord snowflake of the VIP role) and "
                "restart the service."
            ),
        )
    return await sync_vip_role(
        db=db, plugin_db=plugin_db,
        bot_token=bot_token, guild_id=guild_id, vip_role_id=vip_role_id,
    )


# ── Generic Discord-role -> ARK-group mapping CRUD (Phase 7+) ────────────────
#
# Sister of the VIP sync but driven by N rows configured from the panel
# instead of a single env var.  Coexists with VIP sync (which keeps
# DISCORD_VIP_ROLE_ID + the dedicated /sync-vip route).

class _RoleMappingRead(BaseModel):
    id:                int
    discord_role_id:   str
    discord_role_name: Optional[str] = None
    ark_group_name:    str
    is_active:         bool
    priority:          int
    notes:             Optional[str] = None
    created_at:        Optional[str] = None
    updated_at:        Optional[str] = None


class _RoleMappingCreate(BaseModel):
    discord_role_id:   str
    discord_role_name: Optional[str] = None
    ark_group_name:    str
    is_active:         bool = True
    priority:          int  = 0
    notes:             Optional[str] = None


class _RoleMappingUpdate(BaseModel):
    discord_role_id:   Optional[str] = None
    discord_role_name: Optional[str] = None
    ark_group_name:    Optional[str] = None
    is_active:         Optional[bool] = None
    priority:          Optional[int]  = None
    notes:             Optional[str] = None


def _check_ark_group_name(group: str) -> None:
    """
    Reject names Players.PermissionGroups can't hold as one entry: the
    CSV splits on ',' (';' separates TimedPermissionGroups fields), so
    such a rule would be re-added on every sync and never revoked.
    """
    if any(c in group for c in ",;") or any(ord(c) < 32 for c in group):
        raise HTTPException(
            status_code=422,
            detail="ark_group_name cannot contain ',', ';' or control characters.",
        )
    if len(group) > 64:
        raise HTTPException(status_code=422, detail="ark_group_name is limited to 64 characters.")


def _serialize_role_mapping(m: DiscordRoleMap) -> _RoleMappingRead:
    return _RoleMappingRead(
        id                = m.id,
        discord_role_id   = str(m.discord_role_id or ""),
        discord_role_name = m.discord_role_name,
        ark_group_name    = m.ark_group_name or "",
        is_active         = bool(m.is_active),
        priority          = int(m.priority or 0),
        notes             = m.notes,
        created_at        = m.created_at.isoformat() if m.created_at else None,
        updated_at        = m.updated_at.isoformat() if m.updated_at else None,
    )


@router.get(
    "/role-mappings",
    response_model=list[_RoleMappingRead],
    dependencies=[Depends(require_admin)],
)
async def list_role_mappings(db: AsyncSession = Depends(get_db)):
    """List every Discord role -> ARK group mapping (rows with ark_group_name set)."""
    res = await db.execute(
        select(DiscordRoleMap)
        .where(DiscordRoleMap.ark_group_name.is_not(None))
        .order_by(DiscordRoleMap.priority.desc(), DiscordRoleMap.id.asc())
    )
    return [_serialize_role_mapping(r) for r in res.scalars().all()]


@router.post(
    "/role-mappings",
    response_model=_RoleMappingRead,
    dependencies=[Depends(require_admin)],
)
async def create_role_mapping(body: _RoleMappingCreate, db: AsyncSession = Depends(get_db)):
    """Insert a new Discord role -> ARK group mapping."""
    cfg = get_discord_config()
    role_id = (body.discord_role_id or "").strip()
    group   = (body.ark_group_name  or "").strip()
    if not role_id or not group:
        raise HTTPException(status_code=422, detail="discord_role_id and ark_group_name are required.")
    _check_ark_group_name(group)
    row = DiscordRoleMap(
        discord_role_id   = role_id,
        discord_role_name = (body.discord_role_name or "").strip() or None,
        ark_group_name    = group,
        discord_guild_id  = cfg.guild_id or "",
        is_active         = bool(body.is_active),
        priority          = int(body.priority or 0),
        notes             = body.notes,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return _serialize_role_mapping(row)


@router.put(
    "/role-mappings/{mapping_id}",
    response_model=_RoleMappingRead,
    dependencies=[Depends(require_admin)],
)
async def update_role_mapping(
    mapping_id: int,
    body: _RoleMappingUpdate,
    db: AsyncSession = Depends(get_db),
):
    """Patch one or more fields of an existing role mapping."""
    row = await db.scalar(select(DiscordRoleMap).where(DiscordRoleMap.id == mapping_id))
    if not row:
        raise HTTPException(status_code=404, detail="Role mapping not found.")
    if body.discord_role_id is not None:
        v = body.discord_role_id.strip()
        if not v:
            raise HTTPException(status_code=422, detail="discord_role_id cannot be empty.")
        row.discord_role_id = v
        # The role id belongs to the guild configured now: the sync only
        # applies rules bound to that guild.
        row.discord_guild_id = get_discord_config().guild_id or ""
    if body.discord_role_name is not None:
        row.discord_role_name = body.discord_role_name.strip() or None
    if body.ark_group_name is not None:
        v = body.ark_group_name.strip()
        if not v:
            raise HTTPException(status_code=422, detail="ark_group_name cannot be empty.")
        _check_ark_group_name(v)
        row.ark_group_name = v
    if body.is_active is not None:
        row.is_active = bool(body.is_active)
    if body.priority is not None:
        row.priority = int(body.priority)
    if body.notes is not None:
        row.notes = body.notes
    await db.commit()
    await db.refresh(row)
    return _serialize_role_mapping(row)


@router.delete(
    "/role-mappings/{mapping_id}",
    status_code=204,
    dependencies=[Depends(require_admin)],
)
async def delete_role_mapping(mapping_id: int, db: AsyncSession = Depends(get_db)):
    """Hard-delete a role mapping (history is not preserved)."""
    row = await db.scalar(select(DiscordRoleMap).where(DiscordRoleMap.id == mapping_id))
    if not row:
        raise HTTPException(status_code=404, detail="Role mapping not found.")
    await db.delete(row)
    await db.commit()
    return None


@router.post(
    "/sync-roles",
    response_model=RoleSyncReport,
    dependencies=[Depends(require_admin)],
)
async def sync_roles_endpoint(
    db:        AsyncSession = Depends(get_db),
    plugin_db: AsyncSession = Depends(get_plugin_db),
):
    """
    Apply every active row in arkmaniagest_discord_role_map.  Direction
    is fixed Discord -> ARK plugin DB.  See app.discord.sync_roles for
    the algorithm details.

    409s with a missing-keys list when bot creds are not configured.
    """
    bot_token, guild_id = _require_bot_ready()
    return await _wrap_discord_call(
        lambda: sync_role_mappings(
            db=db, plugin_db=plugin_db,
            bot_token=bot_token, guild_id=guild_id,
        )
    )()


@router.post(
    "/dm/{user_id}",
    dependencies=[Depends(require_admin)],
)
async def dm_user_endpoint(user_id: str, body: _DmRequest):
    """
    Open a DM channel with a user and post a message.

    Discord caches DM channels per recipient -- repeated calls hit the
    same channel id.  Content is capped at the Discord 2000-char hard
    limit (we trim instead of erroring; the operator's intent is clearly
    to deliver the message).
    """
    bot_token, _ = _require_bot_ready()
    content = (body.content or "").strip()
    if not content:
        raise HTTPException(status_code=422, detail="content is required.")
    content = content[:2000]
    channel = await _wrap_discord_call(
        lambda: dc_client.create_dm_channel(bot_token=bot_token, recipient_id=user_id)
    )()
    msg = await _wrap_discord_call(
        lambda: dc_client.send_message(
            bot_token=bot_token, channel_id=channel["id"], content=content,
        )
    )()
    return {
        "channel_id": channel["id"],
        "message_id": msg.get("id"),
    }
