"""
api/routes/players.py — Player management endpoints.

Provides CRUD operations over the ARK game database (Players, ArkShopPlayers,
PermissionGroups, TribePermissions) as well as SSH-based operations for syncing
player names from .arkprofile binary files and copying character saves between maps.

Route ordering note:
    FastAPI matches routes in declaration order.  All named sub-paths
    (e.g. /stats, /sync-containers) MUST be declared before the parameterised
    /{player_id} route to prevent interception.
"""

import asyncio
import posixpath
from contextlib import ExitStack
import re
import shlex
from typing import Callable, List, Optional
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, or_, update, text

from app.core.audit import audit_event
from app.core.auth import require_admin, require_operator
from app.db.session import get_db, get_plugin_db
from app.db.models.ark import Player, ArkShopPlayer, PermissionGroup, TribePermission
from app.core.store import get_machine_sync, get_containers_map_sync
from app.ssh.manager import SSHManager
from app.ssh.profile_parser import scan_and_match_profiles, scan_and_match_tribes
from app.services.player_names import pick_profile_name
from app.schemas.players import (
    PlayerFull, PlayerListItem, PlayerUpdate, PlayerPointsUpdate, PlayerPointsAdd,
    PermissionGroupRead, PermissionGroupUpdate, TribePermissionRead, PlayersStats,
    CopyCharacterRequest, CopyCharacterResponse,
)
from app.ssh.player_transfer import (
    find_player_maps_on_machine, copy_player_profile,
    find_container_in_map, resolve_map_directory,
)

router = APIRouter()


# ── Input guards for values that reach remote shell commands ──────────────────
# An EOS id, a map directory name and a profile path all end up inside
# find / test / base64 commands run over SSH.  They are whitelisted here so
# quotes, `$`, backticks, glob characters and `..` never reach a host.

# 32 hex chars for EOS; kept a little wider for other platform ids.
_EOS_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")
# One path segment under SavedArks: a map directory or a profile filename.
_SAVE_SEGMENT_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")


def _clean_eos_id(eos_id: str) -> str:
    """Return *eos_id* stripped, or raise 422 unless it is a plain id."""
    eos_clean = (eos_id or "").strip()
    if not eos_clean:
        raise HTTPException(status_code=422, detail="eos_id is required.")
    if not _EOS_ID_RE.fullmatch(eos_clean):
        raise HTTPException(status_code=422, detail="eos_id contains invalid characters.")
    return eos_clean


def _profile_path_in_container(container: dict, profile_path: str) -> str:
    """
    Return *profile_path* normalised, or raise 422 unless it names a
    ``.arkprofile`` inside *container*'s SavedArks directory.

    The path comes from the request body and is read on the host, so it
    must not point at any other file.
    """
    saved_arks = (container.get("paths") or {}).get("saved_arks")
    path = posixpath.normpath(profile_path or "")
    root = posixpath.normpath(saved_arks) if saved_arks else ""
    rel = path[len(root) + 1:] if root and path.startswith(root + "/") else ""
    parts = rel.split("/") if rel else []
    if not (
        1 <= len(parts) <= 3
        and all(_SAVE_SEGMENT_RE.fullmatch(p) for p in parts)
        and parts[-1].endswith(".arkprofile")
    ):
        raise HTTPException(
            status_code=422,
            detail=(
                "source_profile_path must be a .arkprofile file inside the "
                "source container's SavedArks directory."
            ),
        )
    return path


def _scan_machine_sync(
    machine_id: int,
    saved_paths: list[str],
    scan: Callable[[SSHManager, list[str]], list[dict]],
) -> tuple[list[dict], Optional[str]]:
    """
    Run *scan* over SSH on one machine.  Blocking: call via
    ``asyncio.to_thread`` so a long cluster scan does not stall the loop.

    Returns ``(results, error)``; the error is reported instead of raised
    so the caller carries on with the other machines.
    """
    machine = get_machine_sync(machine_id)
    if not machine:
        return [], f"Machine {machine_id} not found in database."
    try:
        with SSHManager(
            host=machine["hostname"],
            username=machine["ssh_user"],
            password=machine.get("ssh_password"),
            key_path=machine.get("ssh_key_path"),
            port=machine.get("ssh_port", 22),
        ) as ssh:
            return scan(ssh, saved_paths), None
    except Exception as exc:
        return [], f"SSH {machine['hostname']}: {exc}"


# ── Permission Groups ─────────────────────────────────────────────────────────
# These must be declared before /{player_id} to avoid route interception.

@router.get("/permissions/groups", response_model=List[PermissionGroupRead])
async def list_permission_groups(db: AsyncSession = Depends(get_plugin_db)):
    """Return all permission groups sorted by name."""
    result = await db.execute(
        select(PermissionGroup).order_by(PermissionGroup.GroupName)
    )
    groups = result.scalars().all()
    return [
        PermissionGroupRead(
            id=g.Id,
            group_name=g.GroupName,
            permissions=g.Permissions or "",
        )
        for g in groups
    ]


@router.put("/permissions/groups/{group_id}", dependencies=[Depends(require_operator)])
async def update_permission_group(
    group_id: int,
    data: PermissionGroupUpdate,
    db: AsyncSession = Depends(get_plugin_db),
):
    """Update the permissions string for a specific group."""
    result = await db.execute(
        select(PermissionGroup).where(PermissionGroup.Id == group_id)
    )
    group = result.scalar_one_or_none()
    if not group:
        raise HTTPException(status_code=404, detail="Permission group not found.")
    if data.permissions is not None:
        group.Permissions = data.permissions
    return {"success": True, "group_name": group.GroupName}


# ── Aggregate statistics ──────────────────────────────────────────────────────

@router.get("/stats", response_model=PlayersStats)
async def players_stats(db: AsyncSession = Depends(get_plugin_db)):
    """
    Return aggregate statistics about registered players and the shop economy.

    Only players whose EOS_Id exists in both the Players and ArkShopPlayers
    tables are counted for shop-related statistics (no orphan records).
    """
    total = (await db.execute(select(func.count(Player.Id)))).scalar() or 0

    shop_stats = await db.execute(
        select(
            func.count(ArkShopPlayer.Id),
            func.coalesce(func.sum(ArkShopPlayer.Points), 0),
            func.coalesce(func.sum(ArkShopPlayer.TotalSpent), 0),
        ).where(ArkShopPlayer.EosId.in_(select(Player.EOS_Id)))
    )
    shop_row = shop_stats.one()
    perm_count = (await db.execute(select(func.count(PermissionGroup.Id)))).scalar() or 0

    return PlayersStats(
        total_players=total,
        players_with_points=shop_row[0] or 0,
        total_points_in_circulation=shop_row[1] or 0,
        total_spent=shop_row[2] or 0,
        permission_groups_count=perm_count,
    )


# ── Player list ───────────────────────────────────────────────────────────────

@router.get("", response_model=List[PlayerListItem])
async def list_players(
    search: Optional[str] = Query(None, description="Search by name, EOS_Id or tribe name"),
    group: Optional[str] = Query(None, description="Filter by permission group"),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_plugin_db),
):
    """
    Return a paginated list of players with optional search and group filters.

    Enriches each row with tribe information and the player's last logout
    timestamp from auxiliary tracking tables (``ARKM_players``,
    ``ARKM_player_tribes``, ``ARKM_tribe_decay``).
    """
    # Base query: left-join Players with ArkShopPlayers
    query = (
        select(
            Player.Id, Player.EOS_Id, Player.Giocatore,
            Player.PermissionGroups, Player.TimedPermissionGroups,
            ArkShopPlayer.Points, ArkShopPlayer.TotalSpent,
        )
        .outerjoin(ArkShopPlayer, Player.EOS_Id == ArkShopPlayer.EosId)
    )

    if search:
        like = f"%{search}%"
        # Also match players whose tribe_name contains the search term
        tribe_eos_result = await db.execute(
            text("SELECT DISTINCT eos_id FROM ARKM_player_tribes WHERE tribe_name LIKE :q"),
            {"q": like},
        )
        tribe_eos_ids = {r[0] for r in tribe_eos_result.fetchall()}
        if tribe_eos_ids:
            query = query.where(
                or_(
                    Player.Giocatore.ilike(like),
                    Player.EOS_Id.ilike(like),
                    Player.EOS_Id.in_(tribe_eos_ids),
                )
            )
        else:
            query = query.where(
                or_(
                    Player.Giocatore.ilike(like),
                    Player.EOS_Id.ilike(like),
                )
            )

    if group:
        query = query.where(
            or_(
                Player.PermissionGroups.ilike(f"%{group}%"),
                Player.TimedPermissionGroups.ilike(f"%{group}%"),
            )
        )

    query = query.order_by(Player.Id.desc()).limit(limit).offset(offset)
    result = await db.execute(query)
    rows = result.all()

    # Enrich with tribe and last-login data from auxiliary tables
    eos_ids = [r.EOS_Id for r in rows]
    login_map: dict[str, datetime] = {}
    tribe_id_map: dict[str, int] = {}      # eos_id → targeting_team
    tribe_pt_name_map: dict[str, str] = {} # eos_id → tribe_name (from player_tribes)
    tribe_name_map: dict[int, str] = {}    # targeting_team → tribe name (from decay)

    if eos_ids:
        placeholders = ",".join(f":e{i}" for i in range(len(eos_ids)))
        params = {f"e{i}": eid for i, eid in enumerate(eos_ids)}

        # Last logout from player history
        history_rows = (await db.execute(
            text(f"SELECT eos_id, last_logout FROM ARKM_players WHERE eos_id IN ({placeholders})"),
            params,
        )).fetchall()
        for hr in history_rows:
            if hr[1]:
                login_map[hr[0]] = hr[1]

        # Most recent tribe membership per player (includes tribe_name)
        tribe_rows = (await db.execute(
            text(
                f"SELECT eos_id, targeting_team, tribe_name, last_login "
                f"FROM ARKM_player_tribes WHERE eos_id IN ({placeholders}) "
                f"ORDER BY last_login DESC"
            ),
            params,
        )).fetchall()
        for tr in tribe_rows:
            if tr[0] not in tribe_id_map:
                tribe_id_map[tr[0]] = tr[1]
                # Keep the tribe name from the most recent login entry
                if tr[2] and tr[2].strip():
                    tribe_pt_name_map[tr[0]] = tr[2].strip()

        # Tribe display names from decay table (fallback for empty player_tribes names)
        tribe_ids = list(set(tribe_id_map.values()))
        if tribe_ids:
            t_placeholders = ",".join(f":t{i}" for i in range(len(tribe_ids)))
            t_params = {f"t{i}": tid for i, tid in enumerate(tribe_ids)}
            decay_rows = (await db.execute(
                text(
                    f"SELECT targeting_team, tribe_name "
                    f"FROM ARKM_tribe_decay WHERE targeting_team IN ({t_placeholders})"
                ),
                t_params,
            )).fetchall()
            for dr in decay_rows:
                if dr[1] and dr[1].strip():
                    tribe_name_map[dr[0]] = dr[1].strip()

    items = []
    for r in rows:
        # Tribe name resolution: player_tribes (freshest) -> tribe_decay (fallback)
        t_name = tribe_pt_name_map.get(r.EOS_Id)
        if not t_name and r.EOS_Id in tribe_id_map:
            t_name = tribe_name_map.get(tribe_id_map[r.EOS_Id])

        items.append(PlayerListItem(
            id=r.Id,
            eos_id=r.EOS_Id,
            name=r.Giocatore,
            permission_groups=r.PermissionGroups or "",
            timed_permission_groups=r.TimedPermissionGroups or "",
            points=r.Points,
            total_spent=r.TotalSpent,
            tribe_name=t_name,
            last_login=login_map.get(r.EOS_Id),
        ))
    return items


@router.get("/sync-containers")
def list_sync_containers():
    """
    Return all containers that have a known SavedArks path and are therefore
    eligible for the player-name sync operation.
    """
    containers_map = get_containers_map_sync()
    if not containers_map or not containers_map.get("machines"):
        return {"containers": []}

    eligible = []
    for mid, mdata in containers_map["machines"].items():
        for container in mdata.get("containers", []):
            saved_arks_path = container.get("paths", {}).get("saved_arks")
            if saved_arks_path:
                eligible.append({
                    "machine_id": int(mid),
                    "machine_name": mdata.get("machine_name", ""),
                    "container_name": container["name"],
                    "map_name": container.get("map_name"),
                    "server_name": container.get("server_name"),
                    "saved_arks_path": saved_arks_path,
                    "profile_count": container.get("profile_count", 0),
                })

    return {"containers": eligible}


# ── Player map search and character copy ──────────────────────────────────────

@router.get("/find-maps")
def find_player_maps(
    eos_id: str = Query(..., description="EOS_Id of the player to search for"),
    machine_id: Optional[int] = Query(None, description="Restrict search to a single machine"),
    debug: bool = Query(False, description="Include diagnostic information in the response"),
):
    """
    Search all scanned containers for a player's .arkprofile file.

    For each container that has a SavedArks path, the endpoint connects via SSH
    and checks whether ``{eos_id}.arkprofile`` exists in each map subdirectory.
    When found, the character name is extracted from the binary file.

    Returns a list of :class:`~app.schemas.players.PlayerMapResult` entries
    describing every map where the player's profile was located.

    Plain ``def``: the SSH work is blocking, so FastAPI runs it in its
    threadpool instead of on the event loop.
    """
    eos_id = _clean_eos_id(eos_id)
    containers_map = get_containers_map_sync()
    if not containers_map or not containers_map.get("machines"):
        raise HTTPException(
            status_code=404,
            detail="No containers scanned. Run a container scan first.",
        )

    all_maps: List[dict] = []
    all_debug: List[dict] = []
    errors: List[str] = []

    for mid, mdata in containers_map["machines"].items():
        if machine_id is not None and int(mid) != machine_id:
            continue

        containers = mdata.get("containers", [])
        if not any(c.get("paths", {}).get("saved_arks") for c in containers):
            continue

        machine = get_machine_sync(int(mid))
        if not machine:
            errors.append(f"Machine {mid} not found in database.")
            continue

        try:
            with SSHManager(
                host=machine["hostname"],
                username=machine["ssh_user"],
                password=machine.get("ssh_password"),
                key_path=machine.get("ssh_key_path"),
                port=machine.get("ssh_port", 22),
            ) as ssh:
                found, dbg = find_player_maps_on_machine(
                    ssh=ssh,
                    eos_id=eos_id,
                    machine_id=int(mid),
                    machine_name=mdata.get("machine_name", ""),
                    hostname=mdata.get("hostname", ""),
                    containers=containers,
                    debug=debug,
                )
                all_maps.extend(found)
                all_debug.extend(dbg)
        except Exception as exc:
            errors.append(f"SSH {machine['hostname']}: {exc}")

    response: dict = {
        "eos_id": eos_id,
        "maps": all_maps,
        "total": len(all_maps),
        "errors": errors,
    }
    if debug:
        response["debug"] = all_debug
    return response


@router.post(
    "/copy-character",
    response_model=CopyCharacterResponse,
    dependencies=[Depends(require_operator)],
)
def copy_character(data: CopyCharacterRequest):
    """
    Copy a player's .arkprofile from a source map to a destination map.

    Supports cross-machine transfers (different SSH connections for source and
    destination). Automatically creates a timestamped backup of the destination
    file when *backup* is True (default).

    The profile is transferred as raw bytes via base64 to avoid binary corruption
    in the SSH stream.

    Plain ``def``: the SSH work is blocking, so FastAPI runs it in its
    threadpool instead of on the event loop.
    """
    if not _SAVE_SEGMENT_RE.fullmatch(data.dest_map_name or ""):
        raise HTTPException(status_code=422, detail="dest_map_name contains invalid characters.")

    containers_map = get_containers_map_sync()
    if not containers_map or not containers_map.get("machines"):
        raise HTTPException(status_code=404, detail="No containers scanned.")

    _, source_container = find_container_in_map(
        containers_map, data.source_machine_id, data.source_container
    )
    if not source_container:
        raise HTTPException(
            status_code=404,
            detail=f"Source container '{data.source_container}' not found. Run a scan first.",
        )
    source_profile_path = _profile_path_in_container(source_container, data.source_profile_path)

    source_machine = get_machine_sync(data.source_machine_id)
    if not source_machine:
        raise HTTPException(status_code=404, detail="Source machine not found.")

    dest_machine = get_machine_sync(data.dest_machine_id)
    if not dest_machine:
        raise HTTPException(status_code=404, detail="Destination machine not found.")

    _, dest_container = find_container_in_map(
        containers_map, data.dest_machine_id, data.dest_container
    )
    if not dest_container:
        raise HTTPException(
            status_code=404,
            detail=f"Destination container '{data.dest_container}' not found. Run a scan first.",
        )

    same_machine = data.source_machine_id == data.dest_machine_id

    try:
        # The stack closes every session it opened, including the source one
        # when the destination connect fails: that path used to leave it open.
        with ExitStack() as sessions:
            source_ssh = sessions.enter_context(SSHManager(
                host=source_machine["hostname"],
                username=source_machine["ssh_user"],
                password=source_machine.get("ssh_password"),
                key_path=source_machine.get("ssh_key_path"),
                port=source_machine.get("ssh_port", 22),
            ))
            dest_ssh = source_ssh if same_machine else sessions.enter_context(SSHManager(
                host=dest_machine["hostname"],
                username=dest_machine["ssh_user"],
                password=dest_machine.get("ssh_password"),
                key_path=dest_machine.get("ssh_key_path"),
                port=dest_machine.get("ssh_port", 22),
            ))

            dest_map_dir = resolve_map_directory(dest_ssh, dest_container, data.dest_map_name)
            if not dest_map_dir:
                raise HTTPException(
                    status_code=404,
                    detail=(
                        f"Destination map '{data.dest_map_name}' not found "
                        f"in container '{data.dest_container}'."
                    ),
                )

            copy_result = copy_player_profile(
                source_ssh=source_ssh,
                dest_ssh=dest_ssh,
                source_profile_path=source_profile_path,
                dest_map_dir=dest_map_dir,
                backup=data.backup,
            )
            return CopyCharacterResponse(**copy_result)

    except HTTPException:
        raise
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Copy failed: {exc}") from exc


# ── Tribe permissions ─────────────────────────────────────────────────────────

@router.get("/tribes", response_model=List[TribePermissionRead])
async def list_tribe_permissions(db: AsyncSession = Depends(get_plugin_db)):
    """Return all tribe permission entries ordered by tribe ID."""
    result = await db.execute(
        select(TribePermission).order_by(TribePermission.TribeId)
    )
    tribes = result.scalars().all()
    return [
        TribePermissionRead(
            id=t.Id,
            tribe_id=t.TribeId,
            permission_groups=t.PermissionGroups or "",
            timed_permission_groups=t.TimedPermissionGroups or "",
        )
        for t in tribes
    ]


# ── Single player detail ──────────────────────────────────────────────────────
# IMPORTANT: this parameterised route must remain AFTER all named sub-paths.

@router.get("/{player_id}", response_model=PlayerFull)
async def get_player(player_id: int, db: AsyncSession = Depends(get_plugin_db)):
    """
    Return the full profile of a single player by database ID.

    Joins Players with ArkShopPlayers and enriches the response with tribe
    information and last-login timestamp from the auxiliary tracking tables.
    """
    result = await db.execute(select(Player).where(Player.Id == player_id))
    player = result.scalar_one_or_none()
    if not player:
        raise HTTPException(status_code=404, detail="Player not found.")

    # Shop data
    shop_result = await db.execute(
        select(ArkShopPlayer).where(ArkShopPlayer.EosId == player.EOS_Id)
    )
    shop = shop_result.scalar_one_or_none()

    # Last logout from player history
    history_result = await db.execute(
        text("SELECT last_logout, character_name FROM ARKM_players WHERE eos_id = :eos LIMIT 1"),
        {"eos": player.EOS_Id},
    )
    history_row = history_result.fetchone()

    # Most recent tribe membership (includes tribe_name)
    tribe_result = await db.execute(
        text(
            "SELECT targeting_team, tribe_name, last_login FROM ARKM_player_tribes "
            "WHERE eos_id = :eos ORDER BY last_login DESC LIMIT 1"
        ),
        {"eos": player.EOS_Id},
    )
    tribe_row = tribe_result.fetchone()

    # Tribe name resolution: player_tribes (freshest) -> tribe_decay (fallback)
    tribe_name: Optional[str] = None
    tribe_id: Optional[int] = None
    if tribe_row:
        tribe_id = tribe_row[0]
        # Primary source: tribe_name directly from player_tribes
        if tribe_row[1] and tribe_row[1].strip():
            tribe_name = tribe_row[1].strip()
        else:
            # Fallback: tribe_name from the decay table
            decay_result = await db.execute(
                text("SELECT tribe_name FROM ARKM_tribe_decay WHERE targeting_team = :tid LIMIT 1"),
                {"tid": tribe_id},
            )
            decay_row = decay_result.fetchone()
            if decay_row and decay_row[0] and decay_row[0].strip():
                tribe_name = decay_row[0].strip()

    # Last login: prefer player_history, fall back to tribe login timestamp
    last_login = None
    if history_row and history_row[0]:
        last_login = history_row[0]
    elif tribe_row and tribe_row[2]:
        last_login = tribe_row[2]

    return PlayerFull(
        id=player.Id,
        eos_id=player.EOS_Id,
        name=player.Giocatore,
        permission_groups=player.PermissionGroups or "",
        timed_permission_groups=player.TimedPermissionGroups or "",
        points=shop.Points if shop else None,
        total_spent=shop.TotalSpent if shop else None,
        kits=shop.Kits if shop else None,
        tribe_name=tribe_name,
        tribe_id=tribe_id,
        last_login=last_login,
        registered_character=(history_row[1] or None) if history_row else None,
    )


# ── Player update operations ──────────────────────────────────────────────────

@router.put("/{player_id}", dependencies=[Depends(require_operator)])
async def update_player(
    player_id: int,
    data: PlayerUpdate,
    db: AsyncSession = Depends(get_plugin_db),
):
    """Update name or permission strings for a player."""
    result = await db.execute(select(Player).where(Player.Id == player_id))
    player = result.scalar_one_or_none()
    if not player:
        raise HTTPException(status_code=404, detail="Player not found.")

    updates = data.model_dump(exclude_unset=True)
    if "name" in updates:
        player.Giocatore = updates["name"]
    if "permission_groups" in updates:
        player.PermissionGroups = updates["permission_groups"]
    if "timed_permission_groups" in updates:
        player.TimedPermissionGroups = updates["timed_permission_groups"]

    return {"success": True, "message": f"Player {player.EOS_Id} updated."}


# ── Bulk timed-permission grant ──────────────────────────────────────────────
#
# Same on-disk format as the single-player editor:
#   `<flag>;<unix_ts>;<group>,<flag>;<unix_ts>;<group>,...`
# (entries comma-separated, fields semicolon-separated within an entry).

class _BulkTimedPermRequest(BaseModel):
    """Body for :func:`bulk_add_timed_perm`."""

    player_ids:       list[int] = Field(..., min_length=1, max_length=2000)
    group:            str       = Field(..., min_length=1, max_length=64)
    # Delta to ADD to the player's current expiry for *group*.  Bulk
    # semantics: if the player already has the group, the new expiry is
    # max(current_ts, now) + duration_seconds (i.e. we never shorten an
    # entry; an already-expired entry is extended from "now").
    # If the player does NOT have the group yet, the entry is created
    # with expiry = now + duration_seconds.
    duration_seconds: int       = Field(..., ge=60, le=10 * 365 * 24 * 3600)
    flag:             str       = Field(default="0", max_length=8)


def _extend_timed_perm(
    raw: str,
    *,
    group: str,
    flag: str,
    delta_seconds: int,
    now_ts: int,
) -> tuple[str, int, int]:
    """
    Parse the existing ``TimedPermissionGroups`` string, ADD ``delta_seconds``
    to the entry for *group* (creating it when missing), and re-serialise.

    Returns ``(serialised, previous_ts, new_ts)`` so the caller can report
    the before/after expiry per player.

    Format quirks:
      * Empty / whitespace-only flag fields are normalised to ``"0"``.
      * Entries that fail to parse are kept verbatim so we never silently
        drop unrelated permissions during a bulk grant.
      * For an already-expired entry (or one with ts=0), the extension
        starts from ``now_ts`` -- we never want a "+7 days" click to
        actually move the expiry into the past because the existing one
        was years old.
    """
    entries: list[tuple[str, str, str]] = []
    previous_ts = 0
    new_ts      = 0
    found       = False
    for chunk in (raw or "").split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        parts = chunk.split(";")
        if len(parts) >= 3 and parts[2].strip():
            f = (parts[0] or "0").strip() or "0"
            t = parts[1].strip()
            g = parts[2].strip()
            if g == group:
                try:
                    previous_ts = int(t) if t else 0
                except ValueError:
                    previous_ts = 0
                # Never let a stale (already expired) entry shorten the
                # extension -- start the +delta clock from "now" if the
                # current ts is in the past.
                base = max(previous_ts, now_ts)
                new_ts = base + delta_seconds
                entries.append((flag, str(new_ts), g))
                found = True
            else:
                entries.append((f, t, g))
        else:
            entries.append((chunk, "", ""))
    if not found:
        new_ts = now_ts + delta_seconds
        entries.append((flag, str(new_ts), group))
    return (
        ",".join(
            f"{f};{t};{g}" if g else f
            for (f, t, g) in entries
        ),
        previous_ts,
        new_ts,
    )


@router.post("/bulk-add-timed-perm", dependencies=[Depends(require_operator)])
async def bulk_add_timed_perm(
    body: _BulkTimedPermRequest,
    db: AsyncSession = Depends(get_plugin_db),
):
    """
    Extend (or grant) the same timed permission to a batch of players.

    Per-player rules:
      * Player already has *group*  ->  expiry := max(current, now) + delta
      * Player does NOT have *group* ->  expiry := now + delta
        and the entry is appended.

    Other timed-permission entries on each player are left untouched.

    Returns:
      * ``updated``    -- count of players whose row got rewritten
      * ``extended``   -- subset of ``updated`` where the group already
                          existed (extension case)
      * ``added``      -- subset of ``updated`` where the group was new
      * ``missing_ids`` -- player ids from the request that don't exist
                           in the DB so the UI can flag stale selections
    """
    rows = await db.execute(
        select(Player).where(Player.Id.in_(body.player_ids))
    )
    found_players = list(rows.scalars().all())

    found_ids = {p.Id for p in found_players}
    missing   = [pid for pid in body.player_ids if pid not in found_ids]

    now_ts  = int(datetime.now().timestamp())
    extended = 0
    added    = 0
    for player in found_players:
        new_value, prev_ts, _new_ts = _extend_timed_perm(
            player.TimedPermissionGroups or "",
            group=body.group,
            flag=body.flag,
            delta_seconds=body.duration_seconds,
            now_ts=now_ts,
        )
        player.TimedPermissionGroups = new_value
        if prev_ts > 0:
            extended += 1
        else:
            added += 1

    await db.commit()
    return {
        "success":         True,
        "requested":       len(body.player_ids),
        "updated":         extended + added,
        "extended":        extended,
        "added":           added,
        "missing_ids":     missing,
        "group":           body.group,
        "duration_seconds": body.duration_seconds,
    }


# ── Bulk timed-perm alignment ────────────────────────────────────────────────
#
# Given a "family" of related timed-permission groups (e.g. VIP, Dead,
# Decadimento), align the expiry of every ACTIVE entry in the family to
# the latest active timestamp present.  Entries that are already expired
# are left untouched (their owner's grant has lapsed and aligning them
# would silently revive a past status).
#
# Per-player examples (now = today):
#
#   A) Dead 26/04/26, VIP 31/12/26
#      -> Dead := 31/12/26                     (aligned UP to VIP)
#
#   B) Dead = expired, VIP 12/12/26, Decay 31/01/27
#      -> Dead untouched, VIP := 31/01/27      (aligned UP to Decay)
#
#   C) Decay 24/04/26, VIP 31/01/27
#      -> Decay := 31/01/27                    (aligned UP to VIP)
#
# Players with 0 or 1 active family entries are skipped (nothing to
# align); the response surfaces a "skipped" count for those.

class _BulkAlignTimedPermRequest(BaseModel):
    """Body for :func:`bulk_align_timed_perms`."""

    player_ids: list[int] = Field(..., min_length=1, max_length=2000)
    # The family of group names to align together.  Match is exact and
    # case-sensitive on the in-DB group string (typically capitalised:
    # "VIP", "Dead", "Decadimento").
    groups:     list[str] = Field(..., min_length=2, max_length=20)


def _align_timed_perm_family(
    raw: str,
    *,
    family: set[str],
    now_ts: int,
) -> tuple[str, int, int, int]:
    """
    Parse the existing ``TimedPermissionGroups`` string, find every
    ACTIVE entry whose group name is in *family*, set them all to the
    max active timestamp in the family, and re-serialise.

    Returns ``(serialised, family_active_count, aligned_count, max_ts)``.

    Edge cases:
      * Fewer than 2 active family members -> nothing to align; the
        original string is returned untouched and ``aligned_count = 0``.
      * Already-expired entries (ts <= now) are NEVER modified.
      * Entries outside *family* are also never modified.
    """
    # Pass 1: parse + identify active family entries.
    parsed: list[dict] = []
    for chunk in (raw or "").split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        parts = chunk.split(";")
        if len(parts) >= 3 and parts[2].strip():
            f = (parts[0] or "0").strip() or "0"
            try:
                ts = int(parts[1].strip()) if parts[1].strip() else 0
            except ValueError:
                ts = 0
            g = parts[2].strip()
            parsed.append({
                "flag": f, "ts": ts, "group": g,
                "in_family_active": (g in family) and (ts > now_ts),
            })
        else:
            parsed.append({"_raw": chunk})

    family_active = [p for p in parsed if p.get("in_family_active")]
    if len(family_active) < 2:
        # Nothing to align.
        return raw or "", len(family_active), 0, 0

    max_ts  = max(p["ts"] for p in family_active)
    aligned = 0
    for p in parsed:
        if p.get("in_family_active") and p["ts"] != max_ts:
            p["ts"] = max_ts
            aligned += 1

    out_parts: list[str] = []
    for p in parsed:
        if "_raw" in p:
            out_parts.append(p["_raw"])
        else:
            out_parts.append(f"{p['flag']};{p['ts']};{p['group']}")
    return ",".join(out_parts), len(family_active), aligned, max_ts


@router.post("/bulk-align-timed-perms", dependencies=[Depends(require_operator)])
async def bulk_align_timed_perms(
    body: _BulkAlignTimedPermRequest,
    db: AsyncSession = Depends(get_plugin_db),
):
    """
    Align expiry dates inside a family of related timed permissions.

    For every selected player:
      * If the player has 2+ ACTIVE entries among ``body.groups``, every
        such entry is bumped to the maximum active timestamp in the
        family.
      * Players with 0 or 1 active family entries are counted under
        ``skipped`` -- nothing to align.

    Expired entries (ts <= now) and entries outside the family are
    NEVER modified.  Single transaction; commit at the end.
    """
    rows = await db.execute(
        select(Player).where(Player.Id.in_(body.player_ids))
    )
    found_players = list(rows.scalars().all())
    found_ids = {p.Id for p in found_players}
    missing   = [pid for pid in body.player_ids if pid not in found_ids]

    family = {g.strip() for g in body.groups if g.strip()}
    now_ts = int(datetime.now().timestamp())

    aligned_players  = 0
    aligned_entries  = 0
    skipped_players  = 0
    for player in found_players:
        new_value, fam_count, aligned_n, _max_ts = _align_timed_perm_family(
            player.TimedPermissionGroups or "",
            family=family,
            now_ts=now_ts,
        )
        if aligned_n > 0:
            player.TimedPermissionGroups = new_value
            aligned_players  += 1
            aligned_entries  += aligned_n
        else:
            skipped_players += 1

    await db.commit()
    return {
        "success":          True,
        "requested":        len(body.player_ids),
        "aligned_players":  aligned_players,
        "aligned_entries":  aligned_entries,
        "skipped_players":  skipped_players,
        "missing_ids":      missing,
        "family":           sorted(family),
    }


@router.put("/{player_id}/points", dependencies=[Depends(require_operator)])
async def set_player_points(
    player_id: int,
    data: PlayerPointsUpdate,
    db: AsyncSession = Depends(get_plugin_db),
):
    """
    Set a player's shop points to an absolute value.

    Creates an ArkShopPlayers record if one does not yet exist for this player.
    """
    result = await db.execute(select(Player).where(Player.Id == player_id))
    player = result.scalar_one_or_none()
    if not player:
        raise HTTPException(status_code=404, detail="Player not found.")

    shop_result = await db.execute(
        select(ArkShopPlayer).where(ArkShopPlayer.EosId == player.EOS_Id)
    )
    shop = shop_result.scalar_one_or_none()
    if shop:
        shop.Points = data.points
    else:
        db.add(ArkShopPlayer(EosId=player.EOS_Id, Points=data.points, Kits="", TotalSpent=0))

    return {"success": True, "points": data.points, "eos_id": player.EOS_Id}


@router.post("/{player_id}/points/add", dependencies=[Depends(require_operator)])
async def add_player_points(
    player_id: int,
    data: PlayerPointsAdd,
    db: AsyncSession = Depends(get_plugin_db),
):
    """
    Add or subtract shop points from a player (relative delta).

    The resulting balance is clamped to a minimum of zero to prevent negative
    point totals.

    Args (body):
        amount: Positive to add, negative to subtract.
    """
    result = await db.execute(select(Player).where(Player.Id == player_id))
    player = result.scalar_one_or_none()
    if not player:
        raise HTTPException(status_code=404, detail="Player not found.")

    # Apply the delta in SQL: the ArkShop plugin writes Points too (purchases,
    # timed rewards), so a read-then-write here would overwrite its changes.
    res = await db.execute(
        update(ArkShopPlayer)
        .where(ArkShopPlayer.EosId == player.EOS_Id)
        .values(Points=func.greatest(0, func.coalesce(ArkShopPlayer.Points, 0) + data.amount))
        .execution_options(synchronize_session=False)
    )
    if res.rowcount:
        new_points = await db.scalar(
            select(ArkShopPlayer.Points).where(ArkShopPlayer.EosId == player.EOS_Id)
        )
    else:
        new_points = max(0, data.amount)
        db.add(ArkShopPlayer(EosId=player.EOS_Id, Points=new_points, Kits="", TotalSpent=0))

    return {"success": True, "points": new_points, "delta": data.amount, "eos_id": player.EOS_Id}


# ── Name synchronisation from .arkprofile files ───────────────────────────────

@router.post("/sync-names", dependencies=[Depends(require_operator)])
async def sync_player_names_from_profiles(
    machine_id: Optional[int] = Query(None, description="Restrict sync to a single machine"),
    container_name: Optional[str] = Query(None, description="Restrict sync to a single container"),
    db: AsyncSession = Depends(get_plugin_db),
):
    """
    Scan .arkprofile binary files on remote servers, extract player names,
    and update the ``Giocatore`` column in the Players table.

    Matching strategy (tried in order):
      1. EOS_Id extracted from the binary file content.
      2. The .arkprofile filename (which equals the internal ARK player GUID).
      3. Substring match between the extracted EOS_Id and the DB EOS_Id.

    Per-EOS resolution (one character per map, names may all differ): the
    newest profile with a real character name wins; when every character
    still has the game's default name, the account name, and only then the
    default itself -- neither of those two replaces a real name already in
    the DB.  See :func:`app.services.player_names.pick_profile_name`.

    'ambiguous' is always empty: multiple distinct names are resolved by
    file mtime rather than by asking the admin.  The field and
    POST /players/sync-names/resolve are kept for compatibility.

    Returns:
      success / total_profiles_scanned / matched / updated /
      ambiguous (always empty -- kept for response-shape compatibility) /
      no_name_extracted (parser failed to read a name from the file --
        previously dropped silently, now surfaced) /
      not_matched (parsed name but EOS unknown to DB) /
      errors
    """
    containers_map = await asyncio.to_thread(get_containers_map_sync)
    if not containers_map or not containers_map.get("machines"):
        raise HTTPException(
            status_code=404,
            detail="No containers scanned. Run a container scan first.",
        )

    # Build the list of SavedArks paths to scan, grouped by machine
    machines_to_scan: dict[int, list[str]] = {}
    for mid, mdata in containers_map["machines"].items():
        if machine_id is not None and int(mid) != machine_id:
            continue
        saved_paths = [
            container.get("paths", {}).get("saved_arks")
            for container in mdata.get("containers", [])
            if (not container_name or container["name"] == container_name)
            and container.get("paths", {}).get("saved_arks")
        ]
        if saved_paths:
            machines_to_scan[int(mid)] = saved_paths

    if not machines_to_scan:
        raise HTTPException(
            status_code=404,
            detail="No SavedArks paths found in the scanned containers.",
        )

    total_profiles = 0
    no_name_extracted: list[dict] = []  # binary parser couldn't pull a name
    not_matched: list[dict] = []        # parsed name but EOS unknown to DB
    errors: list[str] = []

    # Scan before touching the plugin DB, so no pooled connection sits idle
    # in a transaction for the whole walk.
    scanned: list[tuple[int, dict]] = []
    for mid, saved_paths in machines_to_scan.items():
        profiles, scan_error = await asyncio.to_thread(
            _scan_machine_sync, mid, saved_paths, scan_and_match_profiles
        )
        if scan_error:
            errors.append(scan_error)
            continue
        scanned.extend((mid, prof) for prof in profiles)

    # Load the full EOS_Id → player_id mapping once to avoid per-profile queries
    all_players_result = await db.execute(
        select(Player.Id, Player.EOS_Id, Player.Giocatore)
    )
    eos_map: dict[str, dict] = {
        p.EOS_Id.lower(): {"id": p.Id, "eos_id": p.EOS_Id, "current_name": p.Giocatore}
        for p in all_players_result.all()
        if p.EOS_Id
    }

    # Group ALL successful profile parses by the resolved DB Player.Id, so we
    # can detect multi-character cases (one EOS -> N distinct names from N
    # different .arkprofile files across the cluster).
    by_player: dict[int, list[dict]] = {}
    # Profiles of EOS ids with no Players row, by filename (= EOS).
    unmatched_by_file: dict[str, list[dict]] = {}

    for mid, prof in scanned:
        total_profiles += 1
        player_name = prof.get("player_name")
        profile_eos_id: Optional[str] = prof.get("eos_id")
        file_id_lower = prof["file_id"].lower()

        if not player_name:
            # Surface to the admin instead of silently dropping.  The
            # previous version dropped these profiles entirely which
            # made it impossible to know the parser had failed.
            no_name_extracted.append({
                "file_id":    prof["file_id"],
                "eos_id":     profile_eos_id,
                "source":     prof.get("source_path", ""),
                "machine_id": mid,
            })
            continue

        # Match 1: EOS_Id extracted from the binary file
        player_data = eos_map.get(profile_eos_id.lower()) if profile_eos_id else None

        # Match 2: filename as EOS_Id fallback
        if not player_data:
            player_data = eos_map.get(file_id_lower)

        # Match 3: substring containment match
        if not player_data and profile_eos_id:
            eos_lower = profile_eos_id.lower()
            for db_eos, pdata in eos_map.items():
                if eos_lower in db_eos or db_eos in eos_lower:
                    player_data = pdata
                    break

        if not player_data:
            unmatched_by_file.setdefault(file_id_lower, []).append(prof)
            not_matched.append({
                "file_id":    prof["file_id"],
                "eos_id":     profile_eos_id,
                "player_name":None,   # picked below, across the EOS's profiles
                "source":     prof.get("source_path", ""),
            })
            continue

        by_player.setdefault(player_data["id"], []).append({**prof, "_db": player_data})

    # Import-missing writes this name to the new Players row, and keeps the
    # first entry per EOS: give every entry the name an update would pick.
    for entry in not_matched:
        entry["player_name"] = pick_profile_name(unmatched_by_file[entry["file_id"].lower()], None)

    # ── Per-player resolution: see pick_profile_name ────────────────────

    matched   = 0
    updated   = 0
    # Never populated any more (names are resolved by mtime); the key stays
    # in the response so the frontend contract is unchanged.
    ambiguous: list[dict] = []

    for pid, candidates in by_player.items():
        matched += len(candidates)
        current_name = candidates[0]["_db"].get("current_name")

        # A player legitimately owns one character per map, each with its own
        # name, so several .arkprofile files for the same EOS with different
        # names is the normal case -- not an anomaly.  'ambiguous' stays empty
        # and is kept only for response-shape compatibility.
        name = pick_profile_name(candidates, current_name)
        if name and name != current_name:
            await db.execute(
                update(Player)
                .where(Player.Id == pid)
                .values(Giocatore=name)
            )
            updated += 1

    await db.commit()

    return {
        "success":                 True,
        "total_profiles_scanned":  total_profiles,
        "matched":                 matched,
        "updated":                 updated,
        "ambiguous":               ambiguous,
        "no_name_extracted":       no_name_extracted[:50],
        "no_name_extracted_total": len(no_name_extracted),
        "not_matched":             not_matched[:50],
        "not_matched_total":       len(not_matched),
        "errors":                  errors,
    }


# ── Resolve admin's choice for an ambiguous EOS -> name binding ──────────────

class _SyncNameResolution(BaseModel):
    """One entry in the body of POST /players/sync-names/resolve."""
    player_id:    int
    chosen_name:  str


class _SyncNameResolveRequest(BaseModel):
    resolutions: list[_SyncNameResolution]


@router.post("/sync-names/resolve", dependencies=[Depends(require_operator)])
async def resolve_ambiguous_player_names(
    body: _SyncNameResolveRequest,
    db:   AsyncSession = Depends(get_plugin_db),
):
    """
    Apply the admin's per-player choice for the ``ambiguous`` list returned
    by ``POST /players/sync-names``.

    Each entry must reference a real ``Player.Id``; ``chosen_name`` is
    written verbatim to ``Players.Giocatore``.  Skips no-op writes (chosen
    name already matches DB).

    Returns counts: requested / applied / skipped / not_found.
    """
    requested = len(body.resolutions)
    applied   = 0
    skipped   = 0
    not_found_ids: list[int] = []

    for r in body.resolutions:
        chosen = (r.chosen_name or "").strip()
        if not chosen:
            skipped += 1
            continue
        existing = await db.scalar(select(Player).where(Player.Id == r.player_id))
        if not existing:
            not_found_ids.append(r.player_id)
            continue
        if existing.Giocatore == chosen:
            skipped += 1
            continue
        await db.execute(
            update(Player)
            .where(Player.Id == r.player_id)
            .values(Giocatore=chosen)
        )
        applied += 1

    await db.commit()
    return {
        "success":   True,
        "requested": requested,
        "applied":   applied,
        "skipped":   skipped,
        "not_found": not_found_ids,
    }


# ── Import orphan EOS rows from the not_matched list ─────────────────────────

class _PlayerImportEntry(BaseModel):
    """One profile to insert into the Players table."""
    eos_id:      str
    player_name: Optional[str] = None


class _PlayersImportRequest(BaseModel):
    players: list[_PlayerImportEntry]
    # Default permission group(s) -- the plugin treats trailing comma as
    # part of the format, so we keep "Default," verbatim.
    default_groups: str = "Default,"


@router.post("/import-from-profiles", dependencies=[Depends(require_operator)])
async def import_players_from_profiles(
    body: _PlayersImportRequest,
    db:   AsyncSession = Depends(get_plugin_db),
):
    """
    Insert orphan EOS rows discovered by ``/sync-names`` (the
    ``not_matched`` list) into the ``Players`` table.

    Use case: players whose ``.arkprofile`` files exist on the cluster
    but who were never registered by the Permissions plugin -- typically
    because the plugin was missing/disabled when they first joined, or
    they disconnected too fast for the insert to fire.

    Per entry:
      * EOS already in DB -> skipped (no double-insert)
      * EOS missing       -> inserted with PermissionGroups = default_groups
                             (default: 'Default,'), Giocatore = player_name

    Returns: requested / inserted / skipped_existing / errors.
    """
    requested = len(body.players)
    if not body.players:
        return {"success": True, "requested": 0, "inserted": 0,
                "skipped_existing": 0, "errors": []}

    # Pre-load existing EOS to skip dup inserts (case-insensitive compare)
    existing_rows = await db.execute(select(Player.EOS_Id))
    existing_lower: set[str] = {r[0].lower() for r in existing_rows.all() if r[0]}

    inserted = 0
    skipped  = 0
    errors:  list[str] = []
    seen_in_batch: set[str] = set()  # de-dupe within the same request

    for entry in body.players:
        eos = (entry.eos_id or "").strip()
        if not eos:
            skipped += 1
            continue
        eos_lower = eos.lower()
        if eos_lower in existing_lower or eos_lower in seen_in_batch:
            skipped += 1
            continue
        seen_in_batch.add(eos_lower)
        name = (entry.player_name or "").strip() or None
        try:
            db.add(Player(
                EOS_Id                = eos,
                Giocatore             = name,
                PermissionGroups      = body.default_groups,
                TimedPermissionGroups = "",
            ))
            inserted += 1
        except Exception as exc:
            errors.append(f"{eos}: {exc}")

    # Flush instead of commit: get_plugin_db owns the transaction boundary
    # and will commit on success / rollback on exception (see db/session.py).
    # Manually committing here AND letting the dependency commit afterwards
    # produced a double-commit; the previous `try/rollback/return success=False`
    # additionally masked real failures by returning HTTP 200 while leaving
    # the dependency to commit a session it had already rolled back.
    try:
        await db.flush()
    except Exception as exc:
        await db.rollback()
        return {
            "success":          False,
            "requested":        requested,
            "inserted":         0,
            "skipped_existing": skipped,
            "errors":           [f"flush failed: {exc}"],
        }

    return {
        "success":          True,
        "requested":        requested,
        "inserted":         inserted,
        "skipped_existing": skipped,
        "errors":           errors,
    }


# ── Cluster-wide character file wipe (per EOS) ───────────────────────────────

@router.get("/{eos_id}/character-files")
def list_character_files_for_eos(
    eos_id: str,
):
    """
    Preview which ``.arkprofile`` files exist for *eos_id* across every
    container's SavedArks directory.  Read-only; pair with the DELETE
    endpoint below for the actual wipe.

    Plain ``def``: the SSH work is blocking, so FastAPI runs it in its
    threadpool instead of on the event loop.

    Returns: { eos_id, total_files, files: [{path, container, machine_id}] }
    """
    containers_map = get_containers_map_sync()
    if not containers_map or not containers_map.get("machines"):
        raise HTTPException(
            status_code=404,
            detail="No containers scanned. Run a container scan first.",
        )

    eos_clean = _clean_eos_id(eos_id)

    found: list[dict] = []
    errors: list[str] = []

    # Build per-machine target list as in /sync-names so we touch every
    # container that has a SavedArks path declared.
    for mid_str, mdata in containers_map["machines"].items():
        mid = int(mid_str)
        machine = get_machine_sync(mid)
        if not machine:
            errors.append(f"Machine {mid} not found in DB.")
            continue
        for container in mdata.get("containers", []):
            saved = container.get("paths", {}).get("saved_arks")
            if not saved:
                continue
            try:
                with SSHManager(
                    host=machine["hostname"],
                    username=machine["ssh_user"],
                    password=machine.get("ssh_password"),
                    key_path=machine.get("ssh_key_path"),
                    port=machine.get("ssh_port", 22),
                ) as ssh:
                    out, _, code = ssh.execute(
                        f"find {shlex.quote(saved)} -maxdepth 3 "
                        f"-name {shlex.quote(eos_clean + '.arkprofile')} -type f 2>/dev/null"
                    )
                    if code == 0 and out.strip():
                        for p in (l.strip() for l in out.strip().splitlines() if l.strip()):
                            found.append({
                                "path":       p,
                                "container":  container["name"],
                                "machine_id": mid,
                            })
            except Exception as exc:
                errors.append(f"SSH {machine['hostname']}/{container.get('name')}: {exc}")

    return {
        "eos_id":      eos_clean,
        "total_files": len(found),
        "files":       found,
        "errors":      errors,
    }


def _delete_character_files_sync(
    containers_map: dict,
    eos_clean: str,
) -> tuple[list[dict], list[str]]:
    """
    SSH half of :func:`delete_character_files_for_eos`.  Blocking: call via
    ``asyncio.to_thread``.  *eos_clean* must already be validated.

    Returns ``(deleted, errors)``.
    """
    deleted: list[dict] = []
    errors:  list[str] = []

    for mid_str, mdata in containers_map["machines"].items():
        mid = int(mid_str)
        machine = get_machine_sync(mid)
        if not machine:
            errors.append(f"Machine {mid} not found in DB.")
            continue
        for container in mdata.get("containers", []):
            saved = container.get("paths", {}).get("saved_arks")
            if not saved:
                continue
            try:
                with SSHManager(
                    host=machine["hostname"],
                    username=machine["ssh_user"],
                    password=machine.get("ssh_password"),
                    key_path=machine.get("ssh_key_path"),
                    port=machine.get("ssh_port", 22),
                ) as ssh:
                    # First find which files exist (so we can report precisely)
                    out, _, code = ssh.execute(
                        f"find {shlex.quote(saved)} -maxdepth 3 "
                        f"-name {shlex.quote(eos_clean + '.arkprofile')} -type f 2>/dev/null"
                    )
                    if code != 0 or not out.strip():
                        continue
                    for p in (l.strip() for l in out.strip().splitlines() if l.strip()):
                        rm_out, rm_err, rm_code = ssh.execute(f"rm -f {shlex.quote(p)}")
                        if rm_code == 0:
                            deleted.append({
                                "path":       p,
                                "container":  container["name"],
                                "machine_id": mid,
                            })
                        else:
                            errors.append(f"rm failed on {p}: {rm_err.strip() or rm_out.strip() or 'exit '+str(rm_code)}")
            except Exception as exc:
                errors.append(f"SSH {machine['hostname']}/{container.get('name')}: {exc}")

    return deleted, errors


@router.delete("/{eos_id}/character-files", dependencies=[Depends(require_admin)])
async def delete_character_files_for_eos(
    eos_id: str,
    request: Request,
    delete_shop: bool = Query(
        False, description="Also delete the ArkShopPlayers row (points and kits)."),
    db: AsyncSession = Depends(get_plugin_db),
    panel_db: AsyncSession = Depends(get_db),
    admin: dict = Depends(require_admin),
):
    """
    Wipe every ``<eos_id>.arkprofile`` file across every container's
    SavedArks directory AND drop the matching ``Players`` row from the
    plugin DB.

    Destructive!  After this:
      * The player's character is gone from every map of the cluster.
      * Their next login spawns them as a brand-new character.
      * Their permissions / "Giocatore" name in the ``Players`` table
        are removed -- the row is recreated by the Permissions plugin
        at next login with the default group.

    The ``ArkShopPlayers`` row is kept unless *delete_shop* is set: shop
    points usually survive a character wipe.  The Discord accounts page sets
    it, for players who left the guild; the points go in the audit log.

    Returns: { eos_id, total_deleted, deleted: [...], db_row_removed,
    shop_points_removed, errors: [...] }
    """
    containers_map = await asyncio.to_thread(get_containers_map_sync)
    if not containers_map or not containers_map.get("machines"):
        raise HTTPException(
            status_code=404,
            detail="No containers scanned. Run a container scan first.",
        )

    # Whitelisted, not blacklisted: a glob such as "[0-9a-f]..." in the
    # find -name filter would otherwise match, and delete, every character
    # on the cluster.
    eos_clean = _clean_eos_id(eos_id)

    deleted, errors = await asyncio.to_thread(
        _delete_character_files_sync, containers_map, eos_clean
    )

    # Remove the matching Players row so wiping a character also clears
    # the in-DB profile (permissions, Giocatore display name).  Done
    # AFTER the file wipe so we don't drop the row on a partial failure
    # that left files behind on disk.
    db_row_removed = False
    try:
        res = await db.execute(
            text("DELETE FROM Players WHERE EOS_Id = :eos"),
            {"eos": eos_clean},
        )
        db_row_removed = (res.rowcount or 0) > 0
    except Exception as exc:                                       # noqa: BLE001
        errors.append(f"DELETE Players row failed: {type(exc).__name__}: {exc}")

    # None when no ArkShopPlayers row was deleted.
    shop_points_removed: Optional[int] = None
    if delete_shop:
        try:
            points = (await db.execute(
                text("SELECT Points FROM ArkShopPlayers WHERE EosId = :eos FOR UPDATE"),
                {"eos": eos_clean},
            )).first()
            if points is not None:
                await db.execute(
                    text("DELETE FROM ArkShopPlayers WHERE EosId = :eos"),
                    {"eos": eos_clean},
                )
                shop_points_removed = int(points[0] or 0)
        except Exception as exc:                                   # noqa: BLE001
            errors.append(f"DELETE ArkShopPlayers row failed: {type(exc).__name__}: {exc}")

    # The new survivor will have another name: with Login.BlockMultiCharacter
    # on, the old registered name would kick it on every join.
    try:
        await db.execute(
            text("UPDATE ARKM_players SET character_name = '' WHERE eos_id = :eos"),
            {"eos": eos_clean},
        )
    except Exception as exc:                                       # noqa: BLE001
        errors.append(f"Reset of ARKM_players.character_name failed: {type(exc).__name__}: {exc}")

    if delete_shop:
        await audit_event(
            panel_db, action="player.wipe_with_shop", username=admin["sub"],
            detail=f"eos {eos_clean}: {len(deleted)} files, shop points {shop_points_removed}",
            request=request)

    return {
        "eos_id":          eos_clean,
        "total_deleted":   len(deleted),
        "deleted":         deleted,
        "db_row_removed":  db_row_removed,
        "shop_points_removed": shop_points_removed,
        "errors":          errors,
    }


@router.delete("/{eos_id}/registered-character", dependencies=[Depends(require_operator)])
async def reset_registered_character(eos_id: str, db: AsyncSession = Depends(get_plugin_db)):
    """
    Clear ``ARKM_players.character_name`` for one EOS.

    ARKM-Login (``Login.BlockMultiCharacter``) accepts one survivor name per
    EOS on the whole cluster and kicks a survivor with another name; the next
    login registers the name of the survivor the player joins with.
    """
    eos_clean = _clean_eos_id(eos_id)
    res = await db.execute(
        text("UPDATE ARKM_players SET character_name = '' WHERE eos_id = :eos"),
        {"eos": eos_clean},
    )
    # Transaction committed by get_plugin_db dependency on success.
    return {"eos_id": eos_clean, "reset": (res.rowcount or 0) > 0}


@router.post("/sync-tribes", dependencies=[Depends(require_operator)])
async def sync_tribe_names_from_files(
    machine_id: Optional[int] = Query(None, description="Restrict sync to a single machine"),
    container_name: Optional[str] = Query(None, description="Restrict sync to a single container"),
    db: AsyncSession = Depends(get_plugin_db),
):
    """
    Scan ``.arktribe`` binary files on remote servers, extract tribe names,
    and update the ``tribe_name`` column in both ``ARKM_player_tribes`` and
    ``ARKM_tribe_decay`` for the matching ``targeting_team``.

    Works exactly like ``/sync-names`` but for tribes:
    1. Walks each scanned container's ``saved_arks`` directory looking for
       ``*.arktribe`` files (one per tribe).
    2. The filename IS the in-game ``targeting_team`` (tribe id), so the
       match against the DB is direct.  We additionally extract the tribe
       display name from the binary via :mod:`ark_parse_tribe`.
    3. UPDATEs both tribe-tracking tables in a single transaction so the
       /players list and the decay manager pick up the fresh names on the
       next read without a second round-trip.

    Returns a per-table update count plus the list of tribes for which
    the binary parser couldn't recover a name (usually means the file is
    truncated or the tribe was never named in-game).
    """
    containers_map = await asyncio.to_thread(get_containers_map_sync)
    if not containers_map or not containers_map.get("machines"):
        raise HTTPException(
            status_code=404,
            detail="No containers scanned. Run a container scan first.",
        )

    # Build the list of SavedArks paths to scan, grouped by machine
    machines_to_scan: dict[int, list[str]] = {}
    for mid, mdata in containers_map["machines"].items():
        if machine_id is not None and int(mid) != machine_id:
            continue
        saved_paths = [
            container.get("paths", {}).get("saved_arks")
            for container in mdata.get("containers", [])
            if (not container_name or container["name"] == container_name)
            and container.get("paths", {}).get("saved_arks")
        ]
        if saved_paths:
            machines_to_scan[int(mid)] = saved_paths

    if not machines_to_scan:
        raise HTTPException(
            status_code=404,
            detail="No SavedArks paths found in the scanned containers.",
        )

    # Pre-load the set of (targeting_team, current_name) we already know
    # from the DB so we can skip pointless UPDATEs when the tribe name
    # hasn't actually changed.  Two source tables to consider; merge the
    # union into one map (player_tribes wins on conflict).
    pt_rows = await db.execute(
        text("SELECT DISTINCT targeting_team, tribe_name FROM ARKM_player_tribes")
    )
    decay_rows = await db.execute(
        text("SELECT targeting_team, tribe_name FROM ARKM_tribe_decay")
    )
    current_names: dict[int, str] = {}
    for r in decay_rows.fetchall():
        if r[0] is not None:
            current_names[r[0]] = (r[1] or "").strip()
    for r in pt_rows.fetchall():
        if r[0] is not None:
            # player_tribes is the more authoritative source -- overwrite.
            current_names[r[0]] = (r[1] or "").strip()

    total_files: int = 0
    matched:     int = 0
    not_in_db:   int = 0
    already_current: int = 0
    updates_pt:  int = 0
    updates_decay: int = 0
    not_named: list[dict] = []
    errors:    list[str]  = []

    for mid, saved_paths in machines_to_scan.items():
        tribes, scan_error = await asyncio.to_thread(
            _scan_machine_sync, mid, saved_paths, scan_and_match_tribes
        )
        if scan_error:
            errors.append(scan_error)
            continue

        for tribe in tribes:
            total_files += 1
            tribe_name: Optional[str] = tribe.get("tribe_name")
            tribe_id:   Optional[int] = tribe.get("tribe_id")

            if not tribe_name:
                not_named.append({
                    "file_id":   tribe["file_id"],
                    "tribe_id":  tribe_id,
                    "source":    tribe.get("source_path", ""),
                })
                continue
            if tribe_id is None:
                # Filename wasn't a number AND the binary parser couldn't
                # find an id either -- nothing we can match against the DB.
                not_named.append({
                    "file_id":   tribe["file_id"],
                    "tribe_id":  None,
                    "source":    tribe.get("source_path", ""),
                })
                continue

            if tribe_id not in current_names:
                # SavedArks keeps .arktribe files for tribes the plugin
                # tables never knew or no longer track (disbanded, wiped,
                # transferred away).  They used to be counted as 'matched'
                # and fire two UPDATEs that always hit zero rows, which made
                # a scan that changed nothing look like it had worked.
                not_in_db += 1
                continue

            matched += 1
            if current_names[tribe_id] == tribe_name:
                # Already up to date in both tables.
                already_current += 1
                continue

            res_pt = await db.execute(
                text(
                    "UPDATE ARKM_player_tribes SET tribe_name = :n "
                    "WHERE targeting_team = :t"
                ),
                {"n": tribe_name, "t": tribe_id},
            )
            res_dc = await db.execute(
                text(
                    "UPDATE ARKM_tribe_decay SET tribe_name = :n "
                    "WHERE targeting_team = :t"
                ),
                {"n": tribe_name, "t": tribe_id},
            )
            updates_pt    += res_pt.rowcount or 0
            updates_decay += res_dc.rowcount or 0
            current_names[tribe_id] = tribe_name

    await db.commit()

    return {
        "success":            True,
        "total_files_scanned": total_files,
        "matched":            matched,
        "not_in_db":          not_in_db,
        "already_current":    already_current,
        "player_tribes_rows_updated": updates_pt,
        "tribe_decay_rows_updated":   updates_decay,
        "not_named":          not_named[:20],
        "not_named_total":    len(not_named),
        "errors":             errors,
    }
