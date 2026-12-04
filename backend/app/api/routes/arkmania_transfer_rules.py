"""
api/routes/arkmania_transfer_rules.py — cluster transfer policy.

ARKM-TransferManager reads two ``ARKM_config`` keys (``server_key='*'``)
when a server starts:

    ServerRules.TypeRules             JSON list of
                                      {"From": "PvE", "To": "PvP", "Level": "survivor_only"}
    ServerRules.DefaultTransferLevel  level for pairs no rule matches

``From`` / ``To`` are ``ARKM_servers.server_type`` values (compared exactly)
or ``"*"`` for any type; the most specific rule wins.  Levels:

    full               — character, inventory and dinos
    survivor_inventory — character and inventory
    survivor_only      — character only (the inventory is stripped)
    blocked            — transfer denied

The old ``ARKM_transfer_rules`` table (per server pair) is read by no plugin.
"""
import json

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text

from app.core.auth import require_operator
from app.db.session import get_plugin_db

router = APIRouter()

LEVELS: tuple[str, ...] = ("full", "survivor_inventory", "survivor_only", "blocked")
RULES_KEY = "ServerRules.TypeRules"
DEFAULT_KEY = "ServerRules.DefaultTransferLevel"


class TypeRule(BaseModel):
    """One rule: transfers from a server type to another one get ``level``."""
    source: str = Field(min_length=1, max_length=20)
    dest:   str = Field(min_length=1, max_length=20)
    level:  str


class TransferPolicy(BaseModel):
    """The whole policy: every save rewrites both config keys."""
    rules:         list[TypeRule]
    default_level: str


# NOTE: routes use "" (no trailing slash) to be consistent with
# redirect_slashes=False set in main.py.

@router.get("")
async def get_policy(db: AsyncSession = Depends(get_plugin_db)):
    """Return the global rules, the default level, the known server types and
    the servers whose own override of these keys wins over the global one."""
    keys = {"r": RULES_KEY, "d": DEFAULT_KEY}
    rows = dict((await db.execute(
        text(
            "SELECT config_key, config_value FROM ARKM_config "
            "WHERE server_key = '*' AND config_key IN (:r, :d)"
        ),
        keys,
    )).fetchall())

    # Same tolerance as the plugin: an unparseable value means no rules.
    try:
        raw = json.loads(rows.get(RULES_KEY) or "[]")
    except ValueError:
        raw = []
    rules = [
        {"source": r.get("From", "*"), "dest": r.get("To", "*"), "level": r.get("Level", "full")}
        for r in (raw if isinstance(raw, list) else [])
        if isinstance(r, dict)
    ]

    types = [r[0] for r in (await db.execute(text(
        "SELECT DISTINCT server_type FROM ARKM_servers "
        "WHERE server_type <> '' ORDER BY server_type"
    ))).fetchall()]

    overridden_on = [r[0] for r in (await db.execute(
        text(
            "SELECT DISTINCT server_key FROM ARKM_config "
            "WHERE server_key <> '*' AND config_key IN (:r, :d) ORDER BY server_key"
        ),
        keys,
    )).fetchall()]

    return {
        "rules":         rules,
        "default_level": rows.get(DEFAULT_KEY) or "full",
        "levels":        list(LEVELS),
        "server_types":  types,
        "overridden_on": overridden_on,
    }


@router.put("", dependencies=[Depends(require_operator)])
async def save_policy(body: TransferPolicy, db: AsyncSession = Depends(get_plugin_db)):
    """
    Replace the global rules and default level.

    Raises:
        HTTPException 400: Unknown level, or the same source/destination pair twice.
    """
    if body.default_level not in LEVELS:
        raise HTTPException(status_code=400, detail=f"Unknown level '{body.default_level}'")
    seen: set[tuple[str, str]] = set()
    for r in body.rules:
        if r.level not in LEVELS:
            raise HTTPException(status_code=400, detail=f"Unknown level '{r.level}'")
        # The plugin takes the first match, so a second rule would be dead.
        if (r.source, r.dest) in seen:
            raise HTTPException(status_code=400, detail=f"Duplicate rule {r.source} -> {r.dest}")
        seen.add((r.source, r.dest))

    rules_json = json.dumps([{"From": r.source, "To": r.dest, "Level": r.level} for r in body.rules])
    for key, value in ((RULES_KEY, rules_json), (DEFAULT_KEY, body.default_level)):
        await db.execute(
            text(
                "INSERT INTO ARKM_config (server_key, config_key, config_value) "
                "VALUES ('*', :k, :v) ON DUPLICATE KEY UPDATE config_value = :v"
            ),
            {"k": key, "v": value},
        )
    # Transaction committed by get_plugin_db dependency on success.
    return {"saved": True, "rules": len(body.rules)}
