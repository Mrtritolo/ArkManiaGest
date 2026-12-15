"""
api/routes/ARKM_decay.py — Tribe decay management.

Reads from the ``ARKM_tribe_decay``, ``ARKM_decay_pending``, and
``ARKM_decay_log`` tables (all populated by the ArkMania plugin) and,
for the destructive RCON endpoints (``run-purge`` / ``purge-tribe``),
also reaches into the panel DB to enumerate the registered ARK server
instances.

The plugin (ARKM-DecayManager / Commands.cpp:315) registers
``ARKM.DM.Purge`` as a console + RCON command -- the panel triggers
it via :func:`app.ssh.pok_executor.exec_rcon`, which goes through
``docker exec`` rather than raw RCON TCP so we don't need an extra
network channel.
"""
import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import bindparam, text

from app.core.auth import require_admin, require_operator
from app.core.store import (
    get_all_instances_async,
    get_machine_async,
)
from app.db.session import get_db, get_plugin_db
from app.ssh.pok_executor import exec_rcon
from app.services.player_names import resolved_name_sql

router = APIRouter()


# ── Helpers shared by the RCON-driven endpoints ──────────────────────────────

# The literal RCON command string registered by the plugin.  Single source
# of truth -- if the plugin ever renames it (`ARKM.DM.PurgeAll`, etc.),
# updating here covers both /run-purge and /purge-tribe.
_RCON_PURGE_CMD = "ARKM.DM.Purge"
# Start of the plugin's reply when the purge stopped on a DB error before
# destroying anything (DecayManager 6.0.0+). The RCON call itself succeeds,
# so without reading the reply the panel would report it as done.
_PURGE_ABORTED = "Purge abortita"


def _purge_summary(results: list[dict]) -> dict:
    """Per-instance counters; an aborted purge is neither ok nor delivered-failed."""
    aborted = sum(1 for r in results if r.get("aborted"))
    return {
        "instances_total":   len(results),
        "instances_ok":      sum(1 for r in results
                                 if r.get("status") == "success" and not r.get("aborted")),
        "instances_failed":  sum(1 for r in results if r.get("status") in ("failed", "skipped")),
        "instances_aborted": aborted,
    }


# Maps with a recent heartbeat.  ARKM_servers also keeps retired maps: a queue
# row for one of those is never consumed, and any queued tribe blocks /purge-tribe.
_LIVE_SERVERS_SQL = (
    "SELECT server_key FROM ARKM_servers "
    "WHERE last_heartbeat > NOW() - INTERVAL 30 DAY"
)


async def _drop_finished_tribes(db: AsyncSession) -> int:
    """
    After a cluster-wide purge, drop what the plugin leaves behind: queue rows
    of retired maps, and expired tribes that own nothing.  The plugin removes a
    tribe only when it destroyed something of it, so an empty one stays listed
    as expired forever.

    The plugin's scan queues every expired tribe that still owns something, so
    expired for hours and not queued means empty.  Both state rows go, as in
    the plugin's own purge: if an actor was missed, the next scan flags it as
    orphaned.

    shortcut: 4 hours is two scans at the default DecayManager.ScanIntervalHours;
    read the setting if it is ever raised.
    """
    live = [r[0] for r in (await db.execute(text(_LIVE_SERVERS_SQL))).fetchall()]
    if live:
        await db.execute(
            text("DELETE FROM ARKM_decay_pending WHERE server_key NOT IN :live")
            .bindparams(bindparam("live", expanding=True)),
            {"live": live},
        )
    teams = [r[0] for r in (await db.execute(text(
        "SELECT d.targeting_team FROM ARKM_tribe_decay d "
        "LEFT JOIN ARKM_decay_pending p ON p.targeting_team = d.targeting_team "
        "WHERE d.expire_time < NOW() - INTERVAL 4 HOUR AND p.targeting_team IS NULL"
    ))).fetchall()]
    if teams:
        for table in ("ARKM_tribe_decay", "ARKM_player_tribes"):
            await db.execute(
                text(f"DELETE FROM {table} WHERE targeting_team IN :teams")
                .bindparams(bindparam("teams", expanding=True)),
                {"teams": teams},
            )
    await db.commit()
    return len(teams)


async def _dispatch_purge_to_instances(
    panel_db: AsyncSession,
    *,
    instance_id_filter: Optional[int] = None,
    user: Optional[dict] = None,
) -> list[dict]:
    """
    Enumerate active server instances (optionally filtered to one) and
    run ``ARKM.DM.Purge`` on each.

    Returns a per-instance summary list with stdout/stderr tails so the UI
    can show what each server reported.  Failures don't abort the loop --
    a dead container shouldn't prevent the purge running on the rest of
    the cluster.
    """
    instances = await get_all_instances_async(panel_db, active_only=True)
    if instance_id_filter is not None:
        instances = [i for i in instances if i["id"] == instance_id_filter]
    if not instances:
        raise HTTPException(
            status_code=404,
            detail=(
                "No active ARK server instances registered in the panel.  "
                "Add one under /instances first."
            ),
        )

    results: list[dict] = []
    for inst in instances:
        machine = await get_machine_async(panel_db, inst["machine_id"])
        if not machine:
            results.append({
                "instance_id":   inst["id"],
                "instance_name": inst.get("name"),
                "status":        "skipped",
                "message":       f"Machine {inst['machine_id']} not found.",
            })
            continue
        try:
            r = await exec_rcon(
                panel_db,
                instance=inst,
                machine=machine,
                user=user,
                rcon_cmd=_RCON_PURGE_CMD,
            )
            results.append({
                "instance_id":   inst["id"],
                "instance_name": inst["name"],
                "status":        r.status,        # "success" | "failed"
                "aborted":       _PURGE_ABORTED in (r.stdout or ""),
                "exit_code":     r.exit_code,
                "duration_ms":   r.duration_ms,
                "stdout_tail":   (r.stdout or "")[-2000:],
                "stderr_tail":   (r.stderr or "")[-2000:],
            })
        except Exception as exc:
            results.append({
                "instance_id":   inst["id"],
                "instance_name": inst.get("name"),
                "status":        "failed",
                "message":       f"{type(exc).__name__}: {exc}",
            })
    return results


# NOTE: routes use "" (no trailing slash) to be consistent with
# redirect_slashes=False set in main.py.

@router.get("")
async def get_decay_overview(db: AsyncSession = Depends(get_plugin_db)):
    """
    Return aggregate decay statistics.

    Counts tribes by status (expired / expiring within 3 days / safe) plus
    the number of pending-purge entries and recent purge log entries.
    """
    stats_result = await db.execute(
        text(
            "SELECT "
            "  COUNT(*) AS total, "
            "  SUM(CASE WHEN expire_time < NOW() THEN 1 ELSE 0 END) AS expired, "
            "  SUM(CASE WHEN expire_time >= NOW() "
            "           AND expire_time < DATE_ADD(NOW(), INTERVAL 3 DAY) "
            "      THEN 1 ELSE 0 END) AS expiring_soon, "
            "  SUM(CASE WHEN expire_time >= DATE_ADD(NOW(), INTERVAL 3 DAY) "
            "      THEN 1 ELSE 0 END) AS safe "
            "FROM ARKM_tribe_decay"
        )
    )
    s = stats_result.fetchone()
    stats = {
        "total":         s[0] or 0,
        "expired":       s[1] or 0,
        "expiring_soon": s[2] or 0,
        "safe":          s[3] or 0,
    }

    pending_result = await db.execute(
        text("SELECT COUNT(*) FROM ARKM_decay_pending")
    )
    stats["pending"] = pending_result.scalar() or 0

    log_result = await db.execute(
        text(
            "SELECT COUNT(*) FROM ARKM_decay_log "
            "WHERE purged_at > DATE_SUB(NOW(), INTERVAL 7 DAY)"
        )
    )
    stats["purged_last_7d"] = log_result.scalar() or 0

    return stats


# DecayManager settings shown per map, with the plugin's own defaults
# (ARKM-DecayManager/src/Config.cpp): a key missing from ARKM_config means
# the default, so the panel must apply the same one to show what really runs.
_MAP_SWITCHES = {
    "enabled":         ("decaymanager.enabled", False),
    "auto_purge":      ("decay.autopurgeenabled", False),
    "tier_decay":      ("decay.tierdecayenabled", False),
    "unclaimed_dinos": ("decaymanager.unclaimeddinocleanup", False),
}
_UNCLAIMED_HOURS = ("decaymanager.unclaimeddinomaxhours", 48.0)
_DEFAULT_DAYS = ("decaymanager.defaultdecaydays", 7)
_PROTECT_ONLINE = ("decaymanager.protectonlineplayers", True)
_GROUP_RULES = "decaymanager.grouprules"


def _cfg_bool(raw: Optional[str], default: bool) -> bool:
    """Same spellings as ConfigDB::GetBool; anything else falls back to the default."""
    v = (raw or "").strip().lower()
    if v in ("true", "1", "yes", "on"):
        return True
    if v in ("false", "0", "no", "off"):
        return False
    return default


def _cfg_number(raw: Optional[str], default: float) -> float:
    try:
        return float(raw) if raw not in (None, "") else default
    except ValueError:
        return default


@router.get("/maps")
async def get_decay_maps(db: AsyncSession = Depends(get_plugin_db)):
    """
    What DecayManager does on each map: the effective switches (server
    override, else the cluster-wide ``'*'`` row, else the plugin default),
    the tribes queued and purged there, and the rules shared by every map.

    Lists every server that sent a heartbeat in the last 30 days, so a map
    the panel has no instance for still shows up.
    """
    servers = (await db.execute(text(
        "SELECT server_key, display_name, map_name, "
        "       (is_online = 1 AND last_heartbeat > NOW() - INTERVAL 5 MINUTE), "
        "       last_heartbeat "
        "FROM ARKM_servers "
        "WHERE last_heartbeat > NOW() - INTERVAL 30 DAY "
        "ORDER BY display_name"
    ))).fetchall()

    # ConfigDB matches keys case-insensitively (utf8mb4_general_ci): so does this.
    cfg: dict[tuple[str, str], str] = {}
    for sk, key, value in (await db.execute(text(
        "SELECT server_key, config_key, config_value FROM ARKM_config "
        "WHERE config_key LIKE 'DecayManager.%' OR config_key LIKE 'Decay.%'"
    ))).fetchall():
        cfg[(sk, key.lower())] = value

    def effective(sk: str, key: str) -> Optional[str]:
        return cfg.get((sk, key), cfg.get(("*", key)))

    pending = dict((await db.execute(text(
        "SELECT server_key, COUNT(*) FROM ARKM_decay_pending GROUP BY server_key"
    ))).fetchall())
    purged = dict((await db.execute(text(
        "SELECT server_key, COUNT(*) FROM ARKM_decay_log "
        "WHERE purged_at > DATE_SUB(NOW(), INTERVAL 7 DAY) GROUP BY server_key"
    ))).fetchall())

    maps = []
    for sk, display_name, map_name, online, heartbeat in servers:
        row = {
            "server_key":     sk,
            "display_name":   display_name or sk,
            "map_name":       map_name,
            "online":         bool(online),
            "last_heartbeat": heartbeat.isoformat() if heartbeat else None,
            "unclaimed_dino_hours": _cfg_number(effective(sk, _UNCLAIMED_HOURS[0]),
                                                _UNCLAIMED_HOURS[1]),
            # A server-specific row for any shown key: the map differs from the rest.
            "has_override":   any((sk, k) in cfg for k, _ in _MAP_SWITCHES.values())
                              or (sk, _UNCLAIMED_HOURS[0]) in cfg,
            "pending":        pending.get(sk, 0),
            "purged_last_7d": purged.get(sk, 0),
        }
        for name, (key, default) in _MAP_SWITCHES.items():
            row[name] = _cfg_bool(effective(sk, key), default)
        # With Enabled off the plugin's tick returns before any of the others runs.
        for name in ("auto_purge", "tier_decay", "unclaimed_dinos"):
            row[name] = row[name] and row["enabled"]
        maps.append(row)

    # Tribe expiry is cluster-wide (ARKM_tribe_decay has no server column),
    # so the rules come from the '*' rows only.
    try:
        rules = json.loads(cfg.get(("*", _GROUP_RULES)) or "[]")
    except ValueError:
        rules = []
    return {
        "maps": maps,
        "rules": {
            "default_days":   int(_cfg_number(cfg.get(("*", _DEFAULT_DAYS[0])), _DEFAULT_DAYS[1])),
            "protect_online": _cfg_bool(cfg.get(("*", _PROTECT_ONLINE[0])), _PROTECT_ONLINE[1]),
            "groups": [
                {"group": str(r.get("Group", "")), "days": int(_cfg_number(str(r.get("DecayDays", "")), 0))}
                for r in rules if isinstance(r, dict)
            ],
        },
    }


@router.get("/tribes")
async def list_decay_tribes(
    status: Optional[str] = Query(
        None, description="expired | expiring | safe | all"
    ),
    search: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=500),
    db: AsyncSession = Depends(get_plugin_db),
):
    """
    List tribes with their decay status.

    Args:
        status: Filter by decay status (expired / expiring / safe).
        search: Substring match against tribe name or player name/EOS-ID.
                Note: ``targeting_team`` is an INT column so it is excluded
                from LIKE matching; use exact numeric search elsewhere.
        limit:  Maximum rows returned (capped at 500).
    """
    where: list[str] = []
    params: dict = {"lim": limit}

    if status == "expired":
        where.append("d.expire_time < NOW()")
    elif status == "expiring":
        where.append(
            "d.expire_time >= NOW() "
            "AND d.expire_time < DATE_ADD(NOW(), INTERVAL 3 DAY)"
        )
    elif status == "safe":
        where.append("d.expire_time >= DATE_ADD(NOW(), INTERVAL 3 DAY)")

    if search:
        # targeting_team is INT — LIKE on INT requires an implicit cast and
        # is semantically incorrect; use separate equality check instead.
        where.append(
            "(d.tribe_name LIKE :q "
            "OR d.last_refresh_name LIKE :q "
            "OR d.last_refresh_eos LIKE :q "
            "OR p.Giocatore LIKE :q "
            "OR h.player_name LIKE :q)"
        )
        params["q"] = f"%{search}%"

    where_clause = "WHERE " + " AND ".join(where) if where else ""

    # Column indices:
    # 0=targeting_team  1=expire_time       2=last_refresh_eos
    # 3=tribe_name      4=last_refresh_name 5=last_refresh_group
    # 6=last_refresh_days 7=last_refresh_time 8=hours_left  9=player_name
    # 10=status_label
    #
    # The label is computed in SQL with the same boundaries as the status
    # filter above and the overview counts.  Deriving it from hours_left
    # did not work: TIMESTAMPDIFF truncates toward zero, so a tribe that
    # expired 40 minutes ago read 0 hours and was labelled "expiring".
    result = await db.execute(
        text(
            f"SELECT d.targeting_team, d.expire_time, d.last_refresh_eos, "
            f"d.tribe_name, d.last_refresh_name, "
            f"d.last_refresh_group, d.last_refresh_days, "
            f"d.last_refresh_time, "
            f"TIMESTAMPDIFF(HOUR, NOW(), d.expire_time) AS hours_left, "
            f"{resolved_name_sql('p.Giocatore', 'h.player_name')} AS player_name, "
            f"CASE WHEN d.expire_time < NOW() THEN 'expired' "
            f"     WHEN d.expire_time < DATE_ADD(NOW(), INTERVAL 3 DAY) THEN 'expiring' "
            f"     ELSE 'safe' END AS status_label "
            f"FROM ARKM_tribe_decay d "
            f"LEFT JOIN Players p ON d.last_refresh_eos = p.EOS_Id "
            f"LEFT JOIN ARKM_players h ON d.last_refresh_eos = h.eos_id "
            f"{where_clause} "
            f"ORDER BY d.expire_time ASC LIMIT :lim"
        ),
        params,
    )

    tribes = []
    for r in result.fetchall():
        hours_left = r[8] or 0
        status_label = r[10]

        # Tribe name: use d.tribe_name (real name), not d.last_refresh_name (player name)
        raw_tribe = (r[3] or "").strip()
        tribes.append({
            "targeting_team":     r[0],
            "expire_time":        str(r[1]) if r[1] else None,
            "last_refresh_eos":   r[2],
            "tribe_name":         raw_tribe or None,
            "player_name":        r[9] or None,
            "last_refresh_group": r[5],
            "last_refresh_days":  r[6],
            "last_refresh_time":  str(r[7]) if r[7] else None,
            "hours_left":         hours_left,
            "status":             status_label,
        })

    return {"tribes": tribes, "count": len(tribes)}


@router.get("/pending")
async def list_pending(db: AsyncSession = Depends(get_plugin_db)):
    """List tribes flagged as pending purge, with structure and dino counts."""
    result = await db.execute(
        text(
            "SELECT p.targeting_team, p.server_key, p.reason, "
            "p.structure_count, p.dino_count, p.flagged_at, "
            "s.display_name, d.tribe_name, d.last_refresh_group, "
            "d.expire_time, "
            f"{resolved_name_sql('pl.Giocatore', 'h.player_name')} AS player_name, "
            # Most recent login of ANY member, across every map. On
            # 2026-08-26 four tribes of active players sat in this list
            # with nothing on screen to give them away -- this column is
            # the guard-rail against repeating that purge.
            "(SELECT MAX(pt.last_login) FROM ARKM_player_tribes pt "
            " WHERE pt.targeting_team = p.targeting_team) AS last_member_login "
            "FROM ARKM_decay_pending p "
            "LEFT JOIN ARKM_servers s ON p.server_key = s.server_key "
            "LEFT JOIN ARKM_tribe_decay d ON p.targeting_team = d.targeting_team "
            "LEFT JOIN Players pl ON d.last_refresh_eos = pl.EOS_Id "
            "LEFT JOIN ARKM_players h ON d.last_refresh_eos = h.eos_id "
            "ORDER BY p.structure_count DESC, p.flagged_at DESC"
        )
    )
    items = []
    for r in result.fetchall():
        raw_tribe = (r[7] or "").strip()
        items.append({
            "targeting_team":     r[0],
            "server_key":         r[1],
            "reason":             r[2],
            "structure_count":    r[3],
            "dino_count":         r[4],
            "flagged_at":         str(r[5]) if r[5] else None,
            "server_name":        r[6] or r[1].split("_")[0],
            "tribe_name":         raw_tribe or None,
            "player_name":        r[10] or None,
            "last_refresh_group": r[8] or None,
            "expire_time":        str(r[9]) if r[9] else None,
            "last_member_login":  str(r[11]) if r[11] else None,
        })
    return {"pending": items, "count": len(items)}


@router.get("/pending/{targeting_team}/detail")
async def pending_scan_detail(
    targeting_team: int,
    server_key: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_plugin_db),
):
    """
    Per-object snapshot of a pending tribe, captured by the plugin's last
    scan (``ARKM_scan_detail``, DecayManager 5.3.0+): class, display name,
    owner and world coordinates of every structure/dino that a purge would
    destroy.  Lets the operator verify a base visually (or teleport to it
    with ``cheat TPCoords``) BEFORE running the purge -- ``purge_detail``
    only exists after the destruction has already happened.
    """
    where = ["targeting_team = :t"]
    params: dict = {"t": targeting_team}
    if server_key:
        where.append("server_key = :sk")
        params["sk"] = server_key
    result = await db.execute(
        text(
            "SELECT actor_type, class_name, display_name, custom_name, "
            "owner_name, pos_x, pos_y, pos_z, dino_level, reason, "
            "server_key, map_name, scanned_at, actor_name, targeting_team "
            f"FROM ARKM_scan_detail WHERE {' AND '.join(where)} "
            "ORDER BY actor_type, class_name "
            "LIMIT 4000"
        ),
        params,
    )
    items = []
    for r in result.fetchall():
        items.append({
            "actor_type":   r[0],
            "class_name":   r[1],
            "display_name": r[2] or None,
            "custom_name":  r[3] or None,
            "owner_name":   r[4] or None,
            "pos_x":        float(r[5]),
            "pos_y":        float(r[6]),
            "pos_z":        float(r[7]),
            "dino_level":   r[8],
            "reason":       r[9],
            "server_key":   r[10],
            "map_name":     r[11],
            "scanned_at":   str(r[12]) if r[12] else None,
            "actor_name":   r[13] or None,
            "targeting_team": r[14],
        })
    # The plugin caps the snapshot at 4000 objects per scan and logs the
    # overflow server-side; hitting the cap here means the list is almost
    # certainly incomplete. Surface it so the UI can show a banner instead
    # of letting a truncated list pass for a complete one.
    return {"detail": items, "count": len(items), "truncated": len(items) >= 4000}


@router.get("/log")
async def list_decay_log(
    limit: int = Query(50, ge=1, le=200),
    server_key: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_plugin_db),
):
    """Return the most recent tribe purge log entries."""
    where = ""
    params: dict = {"lim": limit}
    if server_key:
        where = "WHERE l.server_key = :sk"
        params["sk"] = server_key

    result = await db.execute(
        text(
            f"SELECT l.id, l.targeting_team, l.server_key, l.map_name, l.reason, "
            f"l.structures_destroyed, l.dinos_destroyed, l.purged_by, l.purged_at "
            f"FROM ARKM_decay_log l {where} "
            f"ORDER BY l.purged_at DESC LIMIT :lim"
        ),
        params,
    )
    items = [
        {
            "id":                   r[0],
            "targeting_team":       r[1],
            "server_key":           r[2],
            "map_name":             r[3],
            "reason":               r[4],
            "structures_destroyed": r[5],
            "dinos_destroyed":      r[6],
            "purged_by":            r[7],
            "purged_at":            str(r[8]) if r[8] else None,
        }
        for r in result.fetchall()
    ]
    return {"log": items, "count": len(items)}


# ── Single-tribe purge management ────────────────────────────────────────────
#
# The plugin's `DM.Purge` sweep destroys every tribe currently listed in
# ARKM_decay_pending; the panel just manages that table.  Two endpoints:
#
#   POST   /pending/{targeting_team}  -> queue the tribe (one row per active
#                                        server, so the sweep on every map
#                                        in the cluster catches it)
#   DELETE /pending/{targeting_team}  -> wipe the tribe's pending rows
#                                        across all servers (cancel)
#
# The plugin's own `AdminPurgeExpired()` does extra bookkeeping
# (ARKM_purge_detail, ARKM_decay_log) AS THE ACTORS GET DESTROYED -- we
# explicitly do NOT touch those tables here.  We just stage the
# work; the in-game scheduler executes it.
#
# Both need require_operator: staging decides which tribe the next sweep
# destroys, and cancelling can shield one from a reviewed purge, so neither
# belongs to the read-only viewer role.  They stay below admin on purpose
# (see DecayPage): only the RCON endpoints further down destroy anything.

@router.post(
    "/pending/{targeting_team}",
    status_code=201,
    dependencies=[Depends(require_operator)],
)
async def schedule_tribe_purge(
    targeting_team: int,
    reason: str = Query(
        default="manual",
        description="Free-form tag stored in ARKM_decay_pending.reason "
                    "(typically 'manual', 'expired', 'orphaned').",
    ),
    db: AsyncSession = Depends(get_plugin_db),
):
    """
    Schedule a single tribe for destruction on every active server.

    Inserts one ``ARKM_decay_pending`` row per live ``ARKM_servers`` entry
    (the plugin's purge sweep walks per-map actors, so each map needs its
    own pending row).  Existing rows for that ``(targeting_team,
    server_key)`` pair are left untouched -- the INSERT IGNORE pattern
    keeps the call idempotent.
    """
    # 1. Pull the current cluster server list -- the plugin only acts on
    #    servers that have a matching ARKM_servers entry.
    servers_res = await db.execute(text(_LIVE_SERVERS_SQL))
    server_keys = [r[0] for r in servers_res.fetchall() if r[0]]
    if not server_keys:
        raise HTTPException(
            status_code=409,
            detail="No map sent a heartbeat in the last 30 days; nothing to schedule.",
        )

    inserted = 0
    for sk in server_keys:
        # INSERT IGNORE so re-clicking the button is harmless.  We seed
        # structure_count + dino_count to 0 -- the plugin's sweep will
        # recompute them from the actual actor count when it runs.
        res = await db.execute(
            text(
                "INSERT IGNORE INTO ARKM_decay_pending "
                "(targeting_team, server_key, reason, "
                " structure_count, dino_count, flagged_at) "
                "VALUES (:t, :sk, :r, 0, 0, NOW())"
            ),
            {"t": targeting_team, "sk": sk, "r": reason[:64]},
        )
        inserted += res.rowcount or 0

    await db.commit()
    return {
        "targeting_team": targeting_team,
        "scheduled_on":   server_keys,
        "rows_inserted":  inserted,
        "reason":         reason,
    }


@router.delete("/pending/{targeting_team}", dependencies=[Depends(require_operator)])
async def cancel_tribe_purge(
    targeting_team: int,
    server_key: Optional[str] = Query(
        default=None,
        description="Limit the cancel to a single server.  Omit to cancel "
                    "the pending purge across every server in the cluster.",
    ),
    db: AsyncSession = Depends(get_plugin_db),
):
    """
    Remove a tribe from ``ARKM_decay_pending`` so the plugin's next purge
    sweep skips it.  The tribe stays in ``ARKM_tribe_decay`` (its decay
    timer keeps ticking).  Re-add by POSTing the same path.
    """
    where:  list[str] = ["targeting_team = :t"]
    params: dict      = {"t": targeting_team}
    if server_key:
        where.append("server_key = :sk")
        params["sk"] = server_key

    res = await db.execute(
        text(f"DELETE FROM ARKM_decay_pending WHERE {' AND '.join(where)}"),
        params,
    )
    await db.commit()
    return {
        "targeting_team": targeting_team,
        "server_key":     server_key,
        "rows_deleted":   res.rowcount or 0,
    }


# ── Direct DM.Purge invocation via RCON ──────────────────────────────────────
#
# These endpoints actually destroy in-game actors (via the plugin) -- the
# previous /pending POST + DELETE only stage / unstage the queue.  Both
# are admin-only; the existing route-level dependency in api/routes/__init__.py
# only enforces 'viewer', so we add an explicit Depends(require_admin)
# here.

@router.post("/run-purge", dependencies=[Depends(require_admin)])
async def run_dm_purge(
    instance_id: Optional[int] = Query(
        default=None, ge=1,
        description=(
            "When set, only that single ARK instance receives the RCON "
            "purge command.  Omit to dispatch to every active instance."
        ),
    ),
    panel_db: AsyncSession = Depends(get_db),
    plugin_db: AsyncSession = Depends(get_plugin_db),
    user: dict = Depends(require_admin),
):
    """
    Send ``ARKM.DM.Purge`` over RCON to one or every active ARK instance.

    The plugin's ``DM_PurgeRcon`` handler then iterates ``ARKM_decay_pending``
    on each contacted server and destroys actors + writes
    ``ARKM_decay_log`` / ``ARKM_purge_detail`` rows itself -- the panel
    just kicks off the sweep.

    Returns a per-instance result list with stdout / stderr tails so the
    UI can display whether each server actually executed the command.
    """
    results = await _dispatch_purge_to_instances(
        panel_db,
        instance_id_filter=instance_id,
        user=user,
    )
    summary = _purge_summary(results)
    dropped = 0
    if instance_id is None and summary["instances_ok"] == summary["instances_total"] > 0:
        dropped = await _drop_finished_tribes(plugin_db)
    return {**summary, "empty_tribes_dropped": dropped, "results": results}


@router.post("/purge-tribe/{targeting_team}", dependencies=[Depends(require_admin)])
async def purge_single_tribe(
    targeting_team: int,
    plugin_db: AsyncSession = Depends(get_plugin_db),
    panel_db:  AsyncSession = Depends(get_db),
    user:      dict          = Depends(require_admin),
):
    """
    Schedule a single tribe and immediately fire ``ARKM.DM.Purge``.

    Convenience endpoint that runs the equivalent of:

        POST /pending/{targeting_team}     (insert per-server queue rows)
        POST /run-purge                    (RCON sweep on every instance)

    in a single round-trip.  Returns the queue insertion count plus the
    per-instance RCON result so the operator can confirm both phases ran.

    Raises:
        HTTPException 409: Other tribes are already pending.  ``ARKM.DM.Purge``
            is queue-wide, so firing it would destroy them as well.
    """
    # Phase 0: refuse when anything else is queued.  The sweep destroys
    # EVERY tribe in ARKM_decay_pending, including ones the plugin's scan
    # auto-flagged and nobody has reviewed yet, while the confirm dialog
    # for this endpoint names only this tribe.
    others_res = await plugin_db.execute(
        text(
            "SELECT DISTINCT targeting_team FROM ARKM_decay_pending "
            "WHERE targeting_team <> :t ORDER BY targeting_team LIMIT 11"
        ),
        {"t": targeting_team},
    )
    others = [r[0] for r in others_res.fetchall()]
    if others:
        listed = ", ".join(f"#{team}" for team in others[:10])
        if len(others) > 10:
            listed += ", ..."
        raise HTTPException(
            status_code=409,
            detail=(
                f"Other tribes are pending purge ({listed}). ARKM.DM.Purge "
                "destroys every pending tribe, so purging this one now would "
                "destroy those too. Cancel them from the Pending tab first, "
                "or review the whole queue and use Run DM.Purge."
            ),
        )

    # Phase 1: schedule on every server known to the plugin DB.
    server_rows = await plugin_db.execute(text(_LIVE_SERVERS_SQL))
    server_keys = [r[0] for r in server_rows.fetchall() if r[0]]
    if not server_keys:
        raise HTTPException(
            status_code=409,
            detail="No map sent a heartbeat in the last 30 days; nothing to schedule.",
        )

    inserted = 0
    for sk in server_keys:
        res = await plugin_db.execute(
            text(
                "INSERT IGNORE INTO ARKM_decay_pending "
                "(targeting_team, server_key, reason, "
                " structure_count, dino_count, flagged_at) "
                "VALUES (:t, :sk, :r, 0, 0, NOW())"
            ),
            {"t": targeting_team, "sk": sk, "r": "manual"},
        )
        inserted += res.rowcount or 0
    await plugin_db.commit()

    # Phase 2: RCON sweep on every live ARK instance.
    rcon_results = await _dispatch_purge_to_instances(panel_db, user=user)

    return {
        "targeting_team":  targeting_team,
        "scheduled_on":    server_keys,
        "rows_inserted":   inserted,
        **_purge_summary(rcon_results),
        "results":         rcon_results,
    }

# ── Player map (scan mirato + azioni chirurgiche, plugin 5.4.0+) ─────────────

from pydantic import BaseModel


async def _rcon_to_instance(
    panel_db: AsyncSession, instance_id: int, cmd: str, user: dict
) -> dict:
    """Run one RCON command on one registered instance and return the reply."""
    instances = await get_all_instances_async(panel_db, active_only=True)
    inst = next((i for i in instances if i["id"] == instance_id), None)
    if not inst:
        raise HTTPException(status_code=404, detail=f"Instance {instance_id} not found or inactive.")
    machine = await get_machine_async(panel_db, inst["machine_id"])
    if not machine:
        raise HTTPException(status_code=404, detail=f"Machine {inst['machine_id']} not found.")
    r = await exec_rcon(panel_db, instance=inst, machine=machine, user=user, rcon_cmd=cmd)
    return {
        "instance_id":   inst["id"],
        "instance_name": inst["name"],
        "status":        r.status,
        "reply":         (r.stdout or "").strip()[-2000:],
        "stderr":        (r.stderr or "").strip()[-500:] or None,
    }


SCAN_KINDS = ("all", "structures", "dinos", "players")


class PlayerScanRequest(BaseModel):
    eos_id: str
    instance_id: int
    kind: str = "all"


@router.post("/player-scan", dependencies=[Depends(require_admin)])
async def player_scan_run(
    data: PlayerScanRequest,
    panel_db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_admin),
):
    """
    Ask the plugin on one instance to snapshot a player's tribe on that map
    (``ARKM.DM.PlayerScan``): structures, dinos and characters with world
    coordinates, written to ``ARKM_player_scan``. Read the rows back with
    ``GET /player-scan/{eos_id}``.

    ``kind`` narrows the sweep to one layer (plugin 5.6.0+). The plugin then
    wipes only that layer's rows, so refreshing dinos leaves the structure
    snapshot intact — worth it on a big base, where the structure sweep is
    the slow part.
    """
    if data.kind not in SCAN_KINDS:
        raise HTTPException(
            status_code=422, detail=f"kind must be one of {', '.join(SCAN_KINDS)}.")
    return await _rcon_to_instance(
        panel_db, data.instance_id,
        f"ARKM.DM.PlayerScan {data.eos_id} {data.kind}", user)


@router.get("/player-scan/{eos_id}")
async def player_scan_rows(
    eos_id: str,
    server_key: Optional[str] = Query(None),
    actor_type: Optional[str] = Query(
        None, description="structure | dino | player — one layer only"),
    db: AsyncSession = Depends(get_plugin_db),
):
    """Rows of the player's latest scans (all maps unless server_key given)."""
    where = ["eos_id = :e"]
    params: dict = {"e": eos_id}
    if server_key:
        where.append("server_key = :sk")
        params["sk"] = server_key
    if actor_type:
        if actor_type not in ("structure", "dino", "player"):
            raise HTTPException(status_code=422, detail="Invalid actor_type.")
        where.append("actor_type = :at")
        params["at"] = actor_type
    result = await db.execute(
        text(
            "SELECT targeting_team, server_key, map_name, actor_type, "
            "class_name, display_name, custom_name, owner_name, "
            "pos_x, pos_y, pos_z, dino_level, is_online, scanned_at, actor_name "
            f"FROM ARKM_player_scan WHERE {' AND '.join(where)} "
            "ORDER BY scanned_at DESC, actor_type LIMIT 4000"
        ),
        params,
    )
    items = []
    for r in result.fetchall():
        items.append({
            "targeting_team": r[0],
            "server_key":     r[1],
            "map_name":       r[2],
            "actor_type":     r[3],
            "class_name":     r[4],
            "display_name":   r[5] or None,
            "custom_name":    r[6] or None,
            "owner_name":     r[7] or None,
            "pos_x":          float(r[8]),
            "pos_y":          float(r[9]),
            "pos_z":          float(r[10]),
            "dino_level":     r[11],
            "is_online":      bool(r[12]),
            "scanned_at":     str(r[13]) if r[13] else None,
            "actor_name":     r[14] or None,
        })
    return {"rows": items, "count": len(items), "truncated": len(items) >= 4000}


class DestroyRadiusRequest(BaseModel):
    instance_id: int
    targeting_team: int
    x: float
    y: float
    z: float
    radius_m: float
    kind: str = "all"   # structures | dinos | all


@router.post("/destroy-radius", dependencies=[Depends(require_admin)])
async def destroy_radius(
    data: DestroyRadiusRequest,
    panel_db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_admin),
):
    """
    Surgical destruction: every actor of ONE tribe within a radius of a
    point on that map (``ARKM.DM.DestroyRadius``). The plugin logs to
    decay_log/purge_detail with cryo blobs, so destroyed dinos remain
    restorable like purged ones. Radius is clamped server-side to 1..2000 m.
    """
    if data.kind not in ("structures", "dinos", "all"):
        raise HTTPException(status_code=422, detail="kind must be structures|dinos|all")
    cmd = (f"ARKM.DM.DestroyRadius {data.targeting_team} "
           f"{data.x:.0f} {data.y:.0f} {data.z:.0f} {data.radius_m:.0f} {data.kind}")
    return await _rcon_to_instance(panel_db, data.instance_id, cmd, user)


class KillPlayerRequest(BaseModel):
    eos_id: str
    instance_id: int


@router.post("/kill-player", dependencies=[Depends(require_admin)])
async def kill_player(
    data: KillPlayerRequest,
    panel_db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_admin),
):
    """
    Kill an ONLINE player's character (``ARKM.DM.KillPlayer``: normal death
    with body and item cache). The plugin refuses offline players with an
    explicit message -- remove offline bodies with /destroy-radius.
    """
    return await _rcon_to_instance(
        panel_db, data.instance_id, f"ARKM.DM.KillPlayer {data.eos_id}", user)

# ── Targeted plugin commands (plugin 5.5.0+) ────────────────────────────────
#
# Everything below drives ONE instance with ONE plugin command, instead of
# fanning out across the cluster the way /run-purge does. Same RCON bridge,
# same admin gate; the plugin keeps enforcing its own guards (team > 10000,
# radius clamp, membership checks), so the panel never has to.


class DestroyActorRequest(BaseModel):
    instance_id: int
    targeting_team: int
    actor_name: str


@router.post("/destroy-actor", dependencies=[Depends(require_admin)])
async def destroy_actor(
    data: DestroyActorRequest,
    panel_db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_admin),
):
    """
    Destroy ONE object by its actor instance name (``ARKM.DM.DestroyActor``).

    The name comes from a scan snapshot (``actor_name``). A radius of 1 m
    would still catch neighbours — foundations sit ~3 m apart and penned
    dinos far closer — so this is the only truly single-object action.
    Dinos are captured with their cryo blob first, so they stay restorable.
    """
    if not data.actor_name.strip():
        raise HTTPException(status_code=422, detail="actor_name is required.")
    cmd = f"ARKM.DM.DestroyActor {data.targeting_team} {data.actor_name.strip()}"
    return await _rcon_to_instance(panel_db, data.instance_id, cmd, user)


class InstanceOnlyRequest(BaseModel):
    instance_id: int


@router.post("/scan", dependencies=[Depends(require_admin)])
async def run_scan(
    data: InstanceOnlyRequest,
    panel_db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_admin),
):
    """
    Run the decay scan on ONE map (``ARKM.DM.Scan``): flags expired and
    orphaned tribes into ``ARKM_decay_pending`` and refreshes the
    ``ARKM_scan_detail`` snapshot. Destroys nothing.
    """
    return await _rcon_to_instance(panel_db, data.instance_id, "ARKM.DM.Scan", user)


@router.post("/purge-instance", dependencies=[Depends(require_admin)])
async def purge_one_instance(
    data: InstanceOnlyRequest,
    panel_db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_admin),
):
    """
    Purge the pending tribes of ONE map only (``ARKM.DM.Purge``), instead of
    the cluster-wide fan-out of ``/run-purge``. Destructive: review the
    pending list, with its last-login column, before calling this.
    """
    res = await _rcon_to_instance(panel_db, data.instance_id, _RCON_PURGE_CMD, user)
    if _PURGE_ABORTED in res["reply"]:
        # Shown as an error by the map command bar, not as a green reply.
        res["status"], res["stderr"] = "failed", res["reply"]
    return res


@router.post("/reload", dependencies=[Depends(require_admin)])
async def reload_config(
    data: InstanceOnlyRequest,
    panel_db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_admin),
):
    """Re-read the DecayManager config from the DB (``ARKM.DM.Reload``)."""
    return await _rcon_to_instance(panel_db, data.instance_id, "ARKM.DM.Reload", user)


@router.post("/cleanup-unclaimed", dependencies=[Depends(require_admin)])
async def cleanup_unclaimed(
    data: InstanceOnlyRequest,
    panel_db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_admin),
):
    """
    Destroy unclaimed dinos past the grace period on one map
    (``ARKM.DM.CleanUnclaimed``). These are usually unclaimed newborns.
    """
    return await _rcon_to_instance(
        panel_db, data.instance_id, "ARKM.DM.CleanUnclaimed", user)


class TribeActionRequest(BaseModel):
    instance_id: int
    targeting_team: int


@router.post("/remove-structures", dependencies=[Depends(require_admin)])
async def remove_tribe_structures(
    data: TribeActionRequest,
    panel_db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_admin),
):
    """Destroy every structure of one tribe on one map (``ARKM.DM.RemoveStruct``)."""
    return await _rcon_to_instance(
        panel_db, data.instance_id,
        f"ARKM.DM.RemoveStruct {data.targeting_team}", user)


@router.post("/remove-dinos", dependencies=[Depends(require_admin)])
async def remove_tribe_dinos(
    data: TribeActionRequest,
    panel_db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_admin),
):
    """Destroy every dino of one tribe on one map (``ARKM.DM.RemoveDinos``)."""
    return await _rcon_to_instance(
        panel_db, data.instance_id,
        f"ARKM.DM.RemoveDinos {data.targeting_team}", user)


@router.get("/tribe-info/{targeting_team}")
async def tribe_info(
    targeting_team: int,
    instance_id: int = Query(...),
    panel_db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_admin),
):
    """Live decay state of one tribe as the plugin sees it (``ARKM.DM.TribeInfo``)."""
    return await _rcon_to_instance(
        panel_db, instance_id, f"ARKM.DM.TribeInfo {targeting_team}", user)


class SetExpiryRequest(BaseModel):
    instance_id: int
    targeting_team: int
    days: int


@router.post("/set-expiry", dependencies=[Depends(require_admin)])
async def set_expiry(
    data: SetExpiryRequest,
    panel_db: AsyncSession = Depends(get_db),
    user: dict = Depends(require_admin),
):
    """
    Grant a tribe N more days before it decays (``ARKM.DM.SetExpiry``).

    Note the plugin recomputes expiry from the tribe's most entitled member
    at each member login, so this is an override that a later login can
    move — use it to buy time, not as a permanent exemption.
    """
    if not (0 <= data.days <= 3650):
        raise HTTPException(status_code=422, detail="days must be between 0 and 3650.")
    cmd = f"ARKM.DM.SetExpiry {data.targeting_team} {data.days}"
    return await _rcon_to_instance(panel_db, data.instance_id, cmd, user)

# ── Map background images ────────────────────────────────────────────────────

@router.get("/map-image/{map_name}")
async def map_image(map_name: str):
    """
    Serve the topographic image for a map, cached locally on first request.

    Fetched once from ark.wiki.gg and kept on disk: the wiki rate-limits per
    IP and some maps are several MB, so hotlinking it on every page load
    would be both fragile and impolite. Unknown or unavailable maps return
    404 and the player map simply renders without a background.
    """
    from fastapi.responses import FileResponse
    from app.services.map_images import get_map_image, is_supported

    if not is_supported(map_name):
        raise HTTPException(
            status_code=404,
            detail=f"No known wiki image for map '{map_name}'.")
    path = await get_map_image(map_name)
    if path is None:
        raise HTTPException(
            status_code=404,
            detail=f"Map image for '{map_name}' is not available right now.")
    return FileResponse(
        path,
        media_type="image/jpeg",
        # Immutable content: the wiki image for a released map does not
        # change, so let the browser keep it for a day.
        headers={"Cache-Control": "public, max-age=86400"},
    )

@router.get("/map-calibration")
async def map_calibration(db: AsyncSession = Depends(get_plugin_db)):
    """
    Per-map GPS calibration as the game itself reports it (plugin 5.7.0+).

    The plugin reads ``APrimalWorldSettings`` at BeginPlay and publishes
    origin/scale for its map, so the panel does not have to carry a
    hand-copied table — and mod maps, which no reference table covers, are
    calibrated too. Maps that leave the fields at zero publish nothing and
    fall back to the client-side defaults.

    Field semantics (verified live in ARKM-RareDino::WorldToGPS): origin is
    the world-unit coordinate of the GPS-zero corner, and ``scale * 10`` is
    the number of world units per GPS degree.
    """
    result = await db.execute(text(
        "SELECT map_name, server_key, lat_origin, lat_scale, "
        "lon_origin, lon_scale, updated_at FROM ARKM_map_calibration"))
    return {"maps": [
        {
            "map_name":   r[0],
            "server_key": r[1],
            "lat_origin": float(r[2]),
            "lat_scale":  float(r[3]),
            "lon_origin": float(r[4]),
            "lon_scale":  float(r[5]),
            "updated_at": str(r[6]) if r[6] else None,
        }
        for r in result.fetchall()
    ]}
