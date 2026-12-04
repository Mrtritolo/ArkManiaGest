"""
Async SQLAlchemy engines and session factories for the two ArkManiaGest
databases:

* **panel**   — data owned by ArkManiaGest itself (users, SSH machines,
  settings, server instances, MariaDB instances, action log, container cache).
  Tables: ``arkmaniagest_*`` and ``ARKM_*`` reserved for panel data
  (``ARKM_server_instances``, ``ARKM_instance_actions``,
  ``ARKM_mariadb_instances``).

* **plugin** — data owned by the ArkMania game plugins (``ARKM_config``,
  ``ARKM_bans``, ``ARKM_rare_dinos``, ``ARKM_players``, ``ARKM_lb_*``,
  ``ARKM_decay_*``, etc.) plus the native ARK tables (``Players``,
  ``ArkShopPlayers``, ``PermissionGroups``, ``TribePermissions``).

Connection URLs are built from environment variables via
:mod:`app.core.config`.  When no ``PLUGIN_DB_*`` variables are set the
plugin engine transparently points to the same DSN as the panel engine,
so legacy single-database installations keep working unchanged.
"""
from fastapi import Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase

# Module-level singletons — initialised by init_engine() / init_plugin_engine()
_engine = None
_async_session = None

_plugin_engine = None
_plugin_async_session = None


class Base(DeclarativeBase):
    """Declarative base shared by all ORM models."""
    pass


# =============================================================================
#  Panel DB
# =============================================================================

def init_engine(
    database_url: str = None,
    pool_size: int = 10,
    max_overflow: int = 20,
    debug: bool = False,
) -> None:
    """
    Create the async SQLAlchemy engine and session factory for the panel DB.

    If *database_url* is not supplied, the URL is read from
    :attr:`~app.core.config.ServerSettings.database_url`.

    Args:
        database_url: SQLAlchemy async connection string.
        pool_size:    Number of persistent connections in the pool.
        max_overflow: Extra connections allowed beyond *pool_size*.
        debug:        When True, SQL statements are echoed to stdout.
    """
    global _engine, _async_session

    if not database_url:
        from app.core.config import server_settings
        database_url = server_settings.database_url

    _engine = create_async_engine(
        database_url,
        pool_size=pool_size,
        max_overflow=max_overflow,
        pool_pre_ping=True,   # reconnect on stale connections
        pool_recycle=1800,    # recycle connections every 30 min (MariaDB wait_timeout safety)
        echo=debug,
    )
    _async_session = async_sessionmaker(
        _engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )


async def create_app_tables() -> None:
    """
    Create panel-owned tables that do not yet exist.

    Only the tables defined in :mod:`app.db.models.app` are created — the
    ARK plugin ORM models in :mod:`app.db.models.ark` share the same
    ``Base`` but live in the plugin database and must NEVER be created by
    ArkManiaGest (they are owned by the game plugins).
    """
    global _engine
    if _engine is None:
        return

    # Import panel models so that they register themselves with Base.metadata.
    # Import ark models too so their ``__table__`` objects are available for
    # the exclusion filter below (guards against accidental leakage if a
    # future create_all call uses the full metadata).
    from app.db.models import app as app_models  # noqa: F401
    from app.db.models import ark as ark_models  # noqa: F401

    panel_tables = [
        mapper.__table__
        for name, mapper in vars(app_models).items()
        if isinstance(mapper, type)
        and hasattr(mapper, "__table__")
        and mapper.__module__ == app_models.__name__
    ]

    # A failed in-place step (no ALTER privilege, FK errno 150, metadata
    # lock timeout) is collected instead of aborting, so it does not skip
    # the unrelated steps after it, and raised once at the end so the
    # lifespan handler reports it in /health instead of the first query
    # failing with "Unknown column".
    failures: list[str] = []

    async with _engine.begin() as conn:
        await conn.run_sync(
            lambda sync_conn: Base.metadata.create_all(sync_conn, tables=panel_tables)
        )
        # Idempotent in-place migrations.  SQLAlchemy create_all() never
        # ALTERs an existing table, so any column we add to an
        # already-created model needs an explicit ALTER here -- guarded
        # by INFORMATION_SCHEMA so re-runs are no-ops.
        await _add_column_if_missing(
            conn,
            table="arkmaniagest_discord_accounts",
            column="app_user_id",
            ddl=(
                "ALTER TABLE arkmaniagest_discord_accounts "
                "ADD COLUMN app_user_id INT NULL, "
                "ADD UNIQUE KEY uq_discord_app_user (app_user_id), "
                "ADD CONSTRAINT fk_discord_app_user "
                "  FOREIGN KEY (app_user_id) "
                "  REFERENCES arkmaniagest_users(id) ON DELETE SET NULL"
            ),
            failures=failures,
        )

        # Phase 7+: DiscordRoleMap originally carried only app_role_name
        # (panel-side mapping, never wired up).  Add the ARK-side column
        # the new sync engine actually uses, and demote app_role_name
        # to NULL-able so newly-inserted rows don't have to populate
        # both sides.
        await _add_column_if_missing(
            conn,
            table="arkmaniagest_discord_role_map",
            column="ark_group_name",
            ddl=(
                "ALTER TABLE arkmaniagest_discord_role_map "
                "ADD COLUMN ark_group_name VARCHAR(64) NULL, "
                "ADD INDEX ix_role_map_ark_group (ark_group_name)"
            ),
            failures=failures,
        )
        # In-place relax of app_role_name NOT NULL -> NULL.  Skipped
        # silently when the column is already nullable (re-runs).
        await _relax_column_to_null(
            conn,
            table="arkmaniagest_discord_role_map",
            column="app_role_name",
            new_type="VARCHAR(64) NULL",
            failures=failures,
        )

        # Migration 002 mirror: arkmaniagest_machines.os_type / wsl_distro.
        # The columns are defined on the SSHMachine ORM model, but
        # create_all() never ALTERs an existing table, so older installs
        # upgrading via update-panel.{sh,ps1} would crash on the first
        # SSH-machine query unless the operator manually applied
        # deploy/migrations/002_ssh_machines_os_type.sql.  Mirror the
        # ALTERs here so the upgrade is idempotent without operator action.
        await _add_column_if_missing(
            conn,
            table="arkmaniagest_machines",
            column="os_type",
            ddl=(
                "ALTER TABLE arkmaniagest_machines "
                "ADD COLUMN os_type VARCHAR(16) NOT NULL DEFAULT 'linux' "
                "AFTER ark_plugins_path"
            ),
            failures=failures,
        )
        await _add_column_if_missing(
            conn,
            table="arkmaniagest_machines",
            column="wsl_distro",
            ddl=(
                "ALTER TABLE arkmaniagest_machines "
                "ADD COLUMN wsl_distro VARCHAR(64) NULL DEFAULT 'Ubuntu' "
                "AFTER os_type"
            ),
            failures=failures,
        )

        # Migration 005 mirror: native-Windows runtime.  Same reasoning as
        # the 002 mirror above -- create_all() never ALTERs an existing
        # table, so an install upgrading through update-panel.{sh,ps1}
        # would break on the first machine query without these.
        await _add_column_if_missing(
            conn,
            table="arkmaniagest_machines",
            column="runtime",
            ddl=(
                "ALTER TABLE arkmaniagest_machines "
                "ADD COLUMN runtime VARCHAR(16) NOT NULL DEFAULT 'pok' "
                "AFTER wsl_distro"
            ),
            failures=failures,
        )
        await _add_column_if_missing(
            conn,
            table="arkmaniagest_machines",
            column="cluster_dir",
            ddl=(
                "ALTER TABLE arkmaniagest_machines "
                "ADD COLUMN cluster_dir VARCHAR(512) NULL AFTER runtime"
            ),
            failures=failures,
        )
        await _add_column_if_missing(
            conn,
            table="arkmaniagest_machines",
            column="cluster_sync_mode",
            ddl=(
                "ALTER TABLE arkmaniagest_machines "
                "ADD COLUMN cluster_sync_mode VARCHAR(16) NOT NULL "
                "DEFAULT 'none' AFTER cluster_dir"
            ),
            failures=failures,
        )
        await _add_column_if_missing(
            conn,
            table="ARKM_server_instances",
            column="install_dir",
            ddl=(
                "ALTER TABLE ARKM_server_instances "
                "ADD COLUMN install_dir VARCHAR(512) NULL AFTER instance_dir"
            ),
            failures=failures,
        )
        await _add_column_if_missing(
            conn,
            table="ARKM_server_instances",
            column="service_name",
            ddl=(
                "ALTER TABLE ARKM_server_instances "
                "ADD COLUMN service_name VARCHAR(128) NULL AFTER install_dir"
            ),
            failures=failures,
        )
        # A native instance has no container, no image and no POK base dir.
        for _col, _type in (
            ("container_name", "VARCHAR(128) NULL"),
            ("image",          "VARCHAR(128) NULL"),
            ("pok_base_dir",   "VARCHAR(512) NULL"),
        ):
            await _relax_column_to_null(
                conn,
                table="ARKM_server_instances",
                column=_col,
                new_type=_type,
                failures=failures,
            )

        # Migration 006 mirror: the retention purge and the action list
        # filter / sort on started_at.  create_all() never adds an index
        # to an existing table.
        await _add_index_if_missing(
            conn,
            table="ARKM_instance_actions",
            column="started_at",
            ddl=(
                "CREATE INDEX ix_ARKM_instance_actions_started_at "
                "ON ARKM_instance_actions (started_at)"
            ),
            failures=failures,
        )

        # One-shot migration: legacy single-JSON-blob blueprint storage
        # at arkmaniagest_settings.key='plugin.blueprints_db' moves into
        # the new per-row ARKM_blueprints table.  Idempotent -- runs
        # only when the table is empty AND the legacy blob exists.
        await _migrate_blueprints_blob_to_rows(conn)

    if failures:
        raise RuntimeError("In-place migrations failed: " + "; ".join(failures))


async def _run_ddl(conn, ddl: str, *, label: str, failures: list[str]) -> None:
    """
    Run one in-place migration statement.  A failure is appended to
    *failures* instead of raised, so the caller can run its remaining
    steps and report every failure at the end.
    """
    from sqlalchemy import text as _sql_text
    try:
        await conn.execute(_sql_text(ddl))
    except Exception as exc:  # noqa: BLE001
        failures.append(f"{label}: {getattr(exc, 'orig', exc)}")


async def _relax_column_to_null(
    conn, *, table: str, column: str, new_type: str, failures: list[str],
) -> None:
    """
    Relax a column's nullability via MODIFY COLUMN, but only when the
    column is currently NOT NULL.  Re-runs are no-ops.

    `new_type` is the full type+nullability spec (e.g. ``"VARCHAR(64) NULL"``);
    we don't try to introspect the existing type since we already know what
    we want it to become.
    """
    from sqlalchemy import text as _sql_text
    is_nullable = await conn.execute(
        _sql_text(
            "SELECT IS_NULLABLE FROM information_schema.columns "
            "WHERE table_schema = DATABASE() "
            "  AND table_name   = :t "
            "  AND column_name  = :c "
            "LIMIT 1"
        ),
        {"t": table, "c": column},
    )
    row = is_nullable.first()
    if row is None or row[0] == "YES":
        # Column missing (handled elsewhere) or already nullable -- no-op.
        return
    await _run_ddl(
        conn,
        f"ALTER TABLE {table} MODIFY COLUMN {column} {new_type}",
        label=f"relax {table}.{column}",
        failures=failures,
    )


async def _add_index_if_missing(
    conn, *, table: str, column: str, ddl: str, failures: list[str],
) -> None:
    """Run *ddl* only when no index on *table* starts with *column*."""
    from sqlalchemy import text as _sql_text
    res = await conn.execute(
        _sql_text(
            "SELECT 1 FROM information_schema.statistics "
            "WHERE table_schema = DATABASE() "
            "  AND table_name   = :t "
            "  AND column_name  = :c "
            "  AND seq_in_index = 1 "
            "LIMIT 1"
        ),
        {"t": table, "c": column},
    )
    if res.scalar() is None:
        await _run_ddl(
            conn, ddl, label=f"index {table}.{column}", failures=failures,
        )


async def _migrate_blueprints_blob_to_rows(conn) -> None:
    """
    Lift the legacy `plugin.blueprints_db` JSON blob into one row per
    blueprint inside ``ARKM_blueprints``.

    Idempotent guard: skipped when ``ARKM_blueprints`` already has rows
    (so re-runs after the migration are no-ops).  After the migration
    succeeds, the original `plugin.blueprints_db` row is replaced with
    a slim `plugin.blueprints_meta` blob holding only ``last_sync`` /
    ``sources`` / ``version`` so the legacy structure cannot drift away
    from the table.
    """
    import hashlib
    import json
    from sqlalchemy import text as _sql_text

    # 0. Idempotent label rebrand.  Older releases used the verbose
    # "dododex-github" / "beacon:<file>" labels; the operator UI now shows
    # "base" / "<file>".  Re-runs are no-ops because the WHERE clauses
    # exclude already-renamed rows.
    try:
        await conn.execute(_sql_text(
            "UPDATE ARKM_blueprints SET source = 'base' WHERE source = 'dododex-github'"
        ))
        await conn.execute(_sql_text(
            "UPDATE ARKM_blueprints SET source = SUBSTRING(source, 8) "
            "WHERE source LIKE 'beacon:%'"
        ))
    except Exception:
        # Table doesn't exist yet on a fresh install -- create_all() above
        # will materialise it before we reach the migration below.
        pass

    # 1. Bail if the new table is missing or already populated.
    try:
        existing = await conn.execute(
            _sql_text("SELECT COUNT(*) FROM ARKM_blueprints")
        )
    except Exception:
        return
    if (existing.scalar() or 0) > 0:
        return

    # 2. Read the legacy blob.
    legacy = await conn.execute(_sql_text(
        "SELECT value FROM arkmaniagest_settings WHERE `key` = 'plugin.blueprints_db'"
    ))
    row = legacy.first()
    if row is None or not row[0]:
        return
    try:
        blob = json.loads(row[0])
    except (ValueError, TypeError):
        return
    blueprints = blob.get("blueprints") or []
    if not blueprints:
        return

    # 3. Bulk insert.  De-dup at insert time on blueprint_hash to keep
    #    the migration tolerant of duplicates inside the legacy array.
    seen: set[str] = set()
    rows: list[dict] = []
    for bp in blueprints:
        path = (bp.get("blueprint") or "").strip()
        if not path:
            continue
        norm = path.strip().lower()
        h = hashlib.sha256(norm.encode("utf-8")).hexdigest()
        if h in seen:
            continue
        seen.add(h)
        # Rebrand legacy source labels to the slimmer scheme used by the
        # current API (dododex-github -> base; beacon:<file> -> <file>).
        src_in = bp.get("source")
        if src_in == "dododex-github":
            src_in = "base"
        elif isinstance(src_in, str) and src_in.startswith("beacon:"):
            src_in = src_in[len("beacon:"):]
        rows.append({
            "h":   h,
            "bp":  path,
            "n":   (bp.get("name") or "")[:255] or path[:255],
            "c":   (bp.get("category") or None),
            "t":   (bp.get("type") or None),
            "g":   bp.get("gfi"),
            "s":   src_in,
            "cl":  bp.get("class"),
            "d":   bp.get("description"),
            "e":   (bp.get("id") or None),
        })

    # MySQL/MariaDB chunked executemany via SQLAlchemy's parameter binding.
    BATCH = 500
    for i in range(0, len(rows), BATCH):
        chunk = rows[i:i + BATCH]
        await conn.execute(
            _sql_text(
                "INSERT IGNORE INTO ARKM_blueprints "
                "(blueprint_hash, blueprint, name, category, type, gfi, "
                " source, class_name, description, ext_id) "
                "VALUES (:h, :bp, :n, :c, :t, :g, :s, :cl, :d, :e)"
            ),
            chunk,
        )

    # 4. Replace the legacy blob with a slim meta-only blob.
    meta = {
        "last_sync": blob.get("last_sync"),
        "sources":   blob.get("sources") or [],
        "version":   blob.get("version") or 0,
    }
    await conn.execute(
        _sql_text(
            "INSERT INTO arkmaniagest_settings (`key`, `value`, `encrypted`, `description`) "
            "VALUES ('plugin.blueprints_meta', :v, 0, 'Blueprints metadata (rows live in ARKM_blueprints)') "
            "ON DUPLICATE KEY UPDATE `value` = VALUES(`value`)"
        ),
        {"v": json.dumps(meta, ensure_ascii=False)},
    )
    await conn.execute(_sql_text(
        "DELETE FROM arkmaniagest_settings WHERE `key` = 'plugin.blueprints_db'"
    ))


async def _add_column_if_missing(
    conn, *, table: str, column: str, ddl: str, failures: list[str],
) -> None:
    """
    Run *ddl* only when *table* exists and *column* does not yet exist on it.

    Used to push tiny in-place migrations on top of create_all().  Pure
    DDL guarded by INFORMATION_SCHEMA so the function is safe to call
    on every boot.  A missing table is a no-op: plugin-owned tables such
    as ``ARKM_shop_orders`` may not have been created by their plugin yet.
    """
    from sqlalchemy import text as _sql_text
    res = await conn.execute(
        _sql_text(
            "SELECT "
            "  (SELECT COUNT(*) FROM information_schema.tables "
            "    WHERE table_schema = DATABASE() AND table_name = :t), "
            "  (SELECT COUNT(*) FROM information_schema.columns "
            "    WHERE table_schema = DATABASE() AND table_name = :t "
            "      AND column_name = :c)"
        ),
        {"t": table, "c": column},
    )
    has_table, has_column = res.first()
    if has_table and not has_column:
        await _run_ddl(
            conn, ddl, label=f"add {table}.{column}", failures=failures,
        )


def _before_response(dependency):
    """
    ``Depends(dependency)`` whose code after ``yield`` (commit / rollback /
    close) runs before the response is sent.

    Since FastAPI 0.118 a yield dependency ends after the response by
    default, so a handler relying on the dependency's commit would answer
    200 before COMMIT ran: a failed commit was lost after the client had
    been told it succeeded, and the UI's immediate refresh could read the
    old row.  ``scope="function"`` (FastAPI 0.121+) restores the ordering.

    Older FastAPI rejects the keyword and the fallback below keeps that
    version's own default, so the guarantee is only as strong as the
    installed version:

    * up to 0.117  -- the dependency already ended before the response;
    * 0.118-0.120  -- no ``scope`` yet, so the fallback SILENTLY keeps the
      after-response ordering this function exists to undo;
    * 0.121+       -- ``scope="function"``, the intended behaviour.

    requirements.txt therefore floors FastAPI at 0.121.  An upgrade that
    skips the dependency step (``server-update.sh ... SKIP``) leaves the
    weaker guarantee in place without any error.
    """
    try:
        return Depends(dependency, scope="function")
    except TypeError:
        return Depends(dependency)


async def _panel_session():
    """Session against the panel DB, committed on success, rolled back on error."""
    # The lifespan handler creates the engine only when DB_PASSWORD is set.
    # Without it the panel runs in limited mode: refuse the request instead
    # of connecting with an empty password.
    if _async_session is None:
        raise HTTPException(
            status_code=503,
            detail="Panel database not configured. Check your .env file.",
        )

    async with _async_session() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


async def get_db(
    session: AsyncSession = _before_response(_panel_session),
) -> AsyncSession:
    """
    FastAPI dependency: a request-scoped session against the **panel** DB.

    Commits the transaction when the handler returns and rolls back on any
    exception, both before the response is sent (see
    :func:`_before_response`).

    Raises:
        HTTPException 503: Panel database is not configured.
    """
    return session


# Alias kept for clarity at call-sites that want to be explicit.
get_panel_db = get_db


async def close_engine() -> None:
    """Dispose the panel engine and reset the module-level singletons."""
    global _engine, _async_session
    if _engine:
        await _engine.dispose()
        _engine = None
        _async_session = None


# =============================================================================
#  Plugin DB
# =============================================================================

def init_plugin_engine(
    database_url: str = None,
    pool_size: int = 10,
    max_overflow: int = 20,
    debug: bool = False,
) -> None:
    """
    Create the async SQLAlchemy engine and session factory for the plugin DB.

    When ``PLUGIN_DB_*`` variables are empty in .env, the URL resolves to the
    panel DSN, so route handlers using :func:`get_plugin_db` keep working on
    single-database deployments.

    Args:
        database_url: SQLAlchemy async connection string.
        pool_size:    Number of persistent connections in the pool.
        max_overflow: Extra connections allowed beyond *pool_size*.
        debug:        When True, SQL statements are echoed to stdout.
    """
    global _plugin_engine, _plugin_async_session

    if not database_url:
        from app.core.config import server_settings
        database_url = server_settings.plugin_database_url

    _plugin_engine = create_async_engine(
        database_url,
        pool_size=pool_size,
        max_overflow=max_overflow,
        pool_pre_ping=True,
        pool_recycle=1800,
        echo=debug,
    )
    _plugin_async_session = async_sessionmaker(
        _plugin_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )


async def _plugin_session():
    """Session against the plugin DB, committed on success, rolled back on error."""
    # Created by the lifespan handler together with the panel engine; see
    # _panel_session for why there is no lazy initialisation here.
    if _plugin_async_session is None:
        raise HTTPException(
            status_code=503,
            detail="Plugin database not configured. Check your .env file.",
        )

    async with _plugin_async_session() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


async def get_plugin_db(
    session: AsyncSession = _before_response(_plugin_session),
) -> AsyncSession:
    """
    FastAPI dependency: a request-scoped session against the **plugin** DB.

    Behaves exactly like :func:`get_db` but returns a session bound to
    :data:`_plugin_engine`.  Used by routes that only read/write the game
    plugin tables (``ARKM_bans``, ``ARKM_rare_dinos``, ``ARKM_lb_*``, etc.).

    Raises:
        HTTPException 503: Plugin database is not configured.
    """
    return session


async def create_marketplace_tables() -> None:
    """
    Create the ARKM_market_* tables in the PLUGIN database if missing.

    These tables are panel-owned at boot (we create them) but written
    by both plugin and panel at runtime; see
    docs/MARKETPLACE_API_CONTRACT.md for the strict ownership matrix.

    Idempotent: re-runs are no-ops thanks to ``CREATE TABLE IF NOT EXISTS``.
    """
    global _plugin_engine
    if _plugin_engine is None:
        return

    from sqlalchemy import text as _t

    # Same contract as create_app_tables(): collect in-place DDL failures,
    # raise them once every step has run.
    failures: list[str] = []

    async with _plugin_engine.begin() as conn:
        await conn.execute(_t(
            "CREATE TABLE IF NOT EXISTS ARKM_market_items ("
            "  id            BIGINT       PRIMARY KEY AUTO_INCREMENT,"
            "  owner_eos_id  VARCHAR(64)  NOT NULL,"
            "  owner_name    VARCHAR(64),"
            "  buyer_eos_id  VARCHAR(64),"
            "  buyer_name    VARCHAR(64),"
            "  blueprint     VARCHAR(512) NOT NULL,"
            "  quantity      INT          NOT NULL DEFAULT 1,"
            "  quality       INT          NOT NULL DEFAULT 0,"
            "  is_blueprint  TINYINT(1)   NOT NULL DEFAULT 0,"
            "  durability    FLOAT        NOT NULL DEFAULT 0,"
            "  rating        FLOAT        NOT NULL DEFAULT 0,"
            "  item_data     LONGBLOB     NOT NULL,"
            "  item_hash     CHAR(64)     NOT NULL UNIQUE,"
            "  price         BIGINT       NOT NULL DEFAULT 0,"
            "  status        ENUM('draft','listed','sold','claimed','cancelled') "
            "                NOT NULL DEFAULT 'draft',"
            "  listed_at     TIMESTAMP    NULL,"
            "  sold_at       TIMESTAMP    NULL,"
            "  claimed_at    TIMESTAMP    NULL,"
            "  created_at    TIMESTAMP    DEFAULT CURRENT_TIMESTAMP,"
            "  updated_at    TIMESTAMP    DEFAULT CURRENT_TIMESTAMP "
            "                ON UPDATE CURRENT_TIMESTAMP,"
            "  INDEX ix_status (status),"
            "  INDEX ix_owner (owner_eos_id),"
            "  INDEX ix_buyer (buyer_eos_id),"
            "  INDEX ix_blueprint (blueprint(128))"
            ") ENGINE=InnoDB"
        ))
        # ARKM_market_wallets non si crea piu': tutti gli shop (mercato
        # giocatori incluso) usano i punti ArkShop (ArkShopPlayers.Points).
        # La tabella eventualmente presente sui DB esistenti resta, vuota.
        await conn.execute(_t(
            "CREATE TABLE IF NOT EXISTS ARKM_market_transactions ("
            "  id            BIGINT       PRIMARY KEY AUTO_INCREMENT,"
            "  item_id       BIGINT       NOT NULL,"
            "  buyer_eos_id  VARCHAR(64)  NOT NULL,"
            "  seller_eos_id VARCHAR(64)  NOT NULL,"
            "  price         BIGINT       NOT NULL,"
            "  blueprint     VARCHAR(512),"
            "  quantity      INT          NOT NULL DEFAULT 1,"
            "  created_at    TIMESTAMP    DEFAULT CURRENT_TIMESTAMP,"
            "  INDEX ix_buyer  (buyer_eos_id),"
            "  INDEX ix_seller (seller_eos_id),"
            "  INDEX ix_item   (item_id)"
            ") ENGINE=InnoDB"
        ))
        await conn.execute(_t(
            "CREATE TABLE IF NOT EXISTS ARKM_market_audit ("
            "  id           BIGINT       PRIMARY KEY AUTO_INCREMENT,"
            "  actor_eos_id VARCHAR(64),"
            "  action       VARCHAR(32)  NOT NULL,"
            "  item_id      BIGINT,"
            "  amount       BIGINT,"
            "  detail       VARCHAR(512),"
            "  created_at   TIMESTAMP    DEFAULT CURRENT_TIMESTAMP,"
            "  INDEX ix_actor (actor_eos_id),"
            "  INDEX ix_item  (item_id)"
            ") ENGINE=InnoDB"
        ))

        # ARKM_shop_orders la crea ARKM-Marketplace, non noi: qui si aggiunge
        # SOLO la colonna che il pannello scrive, e solo se la tabella c'e'
        # gia'. Senza questa guardia, un pannello aggiornato prima del plugin
        # farebbe fallire la INSERT dell'ordine DOPO aver scalato i punti —
        # cioe' il giocatore paga e non riceve. Il caso non e' teorico: il
        # deploy dei due repository e' indipendente.
        # A missing table (no server has started the plugin yet) is a no-op
        # inside the helper: the plugin creates it with the column already.
        await _add_column_if_missing(
            conn, table="ARKM_shop_orders", column="gene_species",
            ddl="ALTER TABLE ARKM_shop_orders "
                "ADD COLUMN gene_species VARCHAR(512) NOT NULL DEFAULT ''",
            failures=failures,
        )

        # Vetrina web dello shop. Vive qui e non nel plugin perche' e' il
        # pannello a deciderne il contenuto: il plugin legge solo gli ordini
        # che ne derivano (ARKM_shop_orders, creata da ARKM-Marketplace).
        await conn.execute(_t(
            "CREATE TABLE IF NOT EXISTS ARKM_web_shop_items ("
            "  item_key     VARCHAR(128) PRIMARY KEY,"
            "  label        VARCHAR(128) NOT NULL DEFAULT '',"
            "  kind         ENUM('item','dino') NOT NULL DEFAULT 'item',"
            "  category     VARCHAR(64)  NOT NULL DEFAULT '',"
            "  blueprint    VARCHAR(512) NOT NULL DEFAULT '',"
            "  quantity     INT          NOT NULL DEFAULT 1,"
            "  quality      INT          NOT NULL DEFAULT 0,"
            "  is_blueprint TINYINT(1)   NOT NULL DEFAULT 0,"
            "  dino_level   INT          NOT NULL DEFAULT 1,"
            "  price        BIGINT       NOT NULL DEFAULT 0,"
            "  enabled      TINYINT(1)   NOT NULL DEFAULT 1,"
            "  items_json   TEXT         NULL,"

            "  updated_at   TIMESTAMP    DEFAULT CURRENT_TIMESTAMP"
            "               ON UPDATE CURRENT_TIMESTAMP,"
            "  INDEX ix_kind (kind, enabled)"
            ") ENGINE=InnoDB"
        ))
        # CREATE TABLE IF NOT EXISTS non aggiunge colonne a una tabella che
        # esiste gia': una installazione che ha visto la versione precedente
        # resterebbe senza items_json e il catalogo non si importerebbe.
        # Guarded on INFORMATION_SCHEMA, so a real ALTER failure is reported
        # instead of being mistaken for "the column is already there".
        await _add_column_if_missing(
            conn, table="ARKM_web_shop_items", column="items_json",
            ddl="ALTER TABLE ARKM_web_shop_items ADD COLUMN items_json TEXT NULL",
            failures=failures,
        )

    if failures:
        raise RuntimeError("In-place migrations failed: " + "; ".join(failures))


async def close_plugin_engine() -> None:
    """Dispose the plugin engine and reset the module-level singletons."""
    global _plugin_engine, _plugin_async_session
    if _plugin_engine:
        await _plugin_engine.dispose()
        _plugin_engine = None
        _plugin_async_session = None
