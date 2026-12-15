"""
Server configuration loaded from environment variables / .env file.

Bootstrap parameters (host, port, CORS, debug mode) and sensitive credentials
(database, JWT secret, encryption key) are all read from .env.
The .env file is never committed to version control.
"""
import secrets
from pydantic import field_validator
from pydantic_settings import BaseSettings
from typing import List
from urllib.parse import quote

from app.core.env_writer import get_env_file_path, update_env_file

# Single source of truth for the backend version string.  It used to be
# duplicated as a literal in main.py (twice) and as the fallback of the
# app_version setting, which is how the panel kept advertising 3.5.5 long
# after 3.5.5 shipped.  Bump this and frontend/package.json together.
APP_VERSION: str = "4.24.0"


class ServerSettings(BaseSettings):
    """
    Application settings.

    Values are read (in priority order) from:
      1. Real environment variables
      2. The .env file in the backend directory
      3. The defaults defined here

    Sensitive fields (DB_PASSWORD, JWT_SECRET, FIELD_ENCRYPTION_KEY) must be
    present in .env before the application starts, or will be auto-generated
    by :meth:`ensure_secrets` on first run.

    Development setup
    -----------------
    Add ``DEBUG=True`` to your local .env file to enable SQL echo, relaxed
    rate limits, and the /docs and /redoc endpoints.  Production deployments
    must NOT set DEBUG=True.
    """

    # --- Server ---
    API_HOST: str = "0.0.0.0"
    API_PORT: int = 8000
    # Default is False (safe for production).  Set DEBUG=True in .env for dev.
    DEBUG: bool = False
    # The installers write the real panel origin; never default to a
    # specific deployment's domain here.
    CORS_ORIGINS: List[str] = ["http://localhost:5173"]

    # --- Panel database (required — from .env) ---
    # Stores ArkManiaGest's own data: users, SSH machines, settings, server
    # instances, MariaDB instances, action log, scanned container cache.
    DB_HOST: str = "localhost"
    DB_PORT: int = 3306
    DB_NAME: str = "arkmaniagest"
    DB_USER: str = "root"
    DB_PASSWORD: str = ""

    # --- Plugin database (optional — from .env) ---
    # Stores the game plugin data: ARKM_config / bans / rare_dinos /
    # transfer_rules / decay / leaderboard / players / sessions / event_log
    # and the native ARK tables (Players, ArkShopPlayers, PermissionGroups,
    # TribePermissions).  If any PLUGIN_DB_* is left empty the corresponding
    # panel DB_* value is used, so legacy single-database setups keep working.
    PLUGIN_DB_HOST: str = ""
    PLUGIN_DB_PORT: int = 0
    PLUGIN_DB_NAME: str = ""
    PLUGIN_DB_USER: str = ""
    PLUGIN_DB_PASSWORD: str = ""

    # --- Security (required — from .env) ---
    JWT_SECRET: str = ""           # 64 hex chars; auto-generated if empty
    FIELD_ENCRYPTION_KEY: str = "" # 64 hex chars (AES-256); auto-generated if empty

    # --- Public API (optional) ---
    # IMPORTANT: leave the defaults empty.  When empty, the protected
    # endpoints in `app.api.routes.public` reject every request (the
    # `hmac.compare_digest` guards bail on falsy expected values), so a
    # forgotten override in .env never silently exposes a publicly known
    # secret.  `ensure_secrets()` auto-generates one on first boot if
    # missing, mirroring the JWT_SECRET / FIELD_ENCRYPTION_KEY flow.
    PUBLIC_API_KEY: str = ""
    CRON_SECRET: str = ""
    # Comma-separated origins allowed to call /api/v1/public/* endpoints.
    # When empty, only localhost origins and PUBLIC_SERVER_IPS are accepted.
    PUBLIC_ALLOWED_ORIGINS: str = ""
    # Comma-separated server IPs allowed to make unauthenticated server-side
    # requests (e.g. cron jobs).  Localhost is always included.
    PUBLIC_SERVER_IPS: str = ""

    # --- Optional ---
    ALLOWED_IPS: str = ""
    # SSH connect timeout (s).
    SSH_TIMEOUT: int = 30
    # Ceiling for one remote command (s), above the longest legitimate one
    # (a first POK -update downloading the whole ASA build).  A command still
    # running then is cut off and its action fails; raise it for slow links.
    SSH_EXEC_TIMEOUT: int = 2 * 60 * 60
    # GDPR/NIS2 data-retention horizon (days) for panel-owned history
    # tables (arkmaniagest_audit_log, ARKM_instance_actions).  Rows older
    # than this are purged daily by app/services/retention.py.  Set to 0
    # to disable automatic purging.
    DATA_RETENTION_DAYS: int = 365
    # Native-Windows memory watchdog (app/services/native_watchdog.py).
    # Windows has no cgroup, so on native hosts mem_limit_mb cannot be
    # enforced -- it is only measured.  When this is False the watchdog
    # still polls and logs breaches but never restarts anything, which is
    # how you size the thresholds before letting it act.
    NATIVE_WATCHDOG_ENABLED: bool = False
    # Comma-separated IPs trusted to set X-Forwarded-For / X-Real-IP
    # (e.g. your reverse-proxy / load-balancer addresses).  When the
    # panel is bound directly to the public interface, leave this empty;
    # 127.0.0.1 / ::1 are always trusted regardless of this value.
    TRUSTED_PROXY_IPS: str = ""

    # --- Update checker ---
    # GitHub repository in "owner/repo" format.  The GET /settings/version-check
    # endpoint queries https://api.github.com/repos/<GITHUB_REPO>/releases/latest
    # to report whether a newer release is available.
    GITHUB_REPO: str = "Mrtritolo/ArkManiaGest"
    # Optional personal access token — only used to lift GitHub's anonymous
    # rate limit from 60 to 5000 requests per hour.  Leave empty for public
    # repos; the check still works unauthenticated.
    GITHUB_TOKEN: str = ""

    # --- Discord integration ------------------------------------------
    # See docs/DISCORD_INTEGRATION.md for the full rollout plan.
    # All these are optional: when CLIENT_ID + CLIENT_SECRET are blank,
    # the /auth/discord/* and /discord/* endpoints return HTTP 503 with
    # a "Discord not configured" hint instead of crashing.
    #
    # Where to find each value (Discord Developer Portal):
    #   * DISCORD_CLIENT_ID     — General Information -> Application ID
    #                             (public; used in OAuth URLs)
    #   * DISCORD_CLIENT_SECRET — OAuth2 -> Client Secret  (PRIVATE)
    #   * DISCORD_BOT_TOKEN     — Bot tab -> Token         (PRIVATE)
    #   * DISCORD_PUBLIC_KEY    — General Information -> Public Key
    #                             (public; only needed for HTTP-based
    #                              Interactions / slash commands)
    #   * DISCORD_GUILD_ID      — Discord client (Developer Mode on),
    #                             right-click the server -> Copy Server ID
    #   * DISCORD_REDIRECT_URI  — OAuth2 -> Redirects; must EXACTLY match
    #                             the value the panel sends.  Example:
    #                             https://your-panel.example.com/auth/discord/callback
    DISCORD_CLIENT_ID:     str = ""
    DISCORD_CLIENT_SECRET: str = ""
    DISCORD_BOT_TOKEN:     str = ""
    DISCORD_PUBLIC_KEY:    str = ""
    DISCORD_GUILD_ID:      str = ""
    DISCORD_REDIRECT_URI:  str = ""

    # --- Discord -> panel role bootstrap (whitelist) ------------------
    # Comma-separated lists of Discord user IDs that automatically get
    # an AppUser provisioned with the matching panel role on their
    # first Discord OAuth login.  Provides a way to bootstrap admin
    # access without first having an admin/password account on the
    # panel itself; superseded by the proper role-mapping CRUD landing
    # in Phase 4 (still useful as a last-resort failsafe even after).
    #
    # Example:
    #   DISCORD_ADMIN_USER_IDS=123456789012345678,234567890123456789
    DISCORD_ADMIN_USER_IDS:    str = ""
    DISCORD_OPERATOR_USER_IDS: str = ""
    DISCORD_VIEWER_USER_IDS:   str = ""

    # --- Discord VIP role to mirror onto the ARK 'VIP' permission group -
    # Set this to the snowflake ID of the Discord role that represents
    # 'VIP' on your server (right-click the role on Discord with Developer
    # Mode on -> Copy Role ID).  Leave empty to disable the manual
    # POST /api/v1/discord/sync-vip endpoint.
    #
    # Direction is panel -> Discord (ARK plugin DB is authoritative): a
    # player gets the Discord role iff they have 'VIP' in either
    # PermissionGroups (permanent) OR an active TimedPermissionGroups
    # entry.  Discord-side strangers (have role, no link) are reported
    # but never touched.
    DISCORD_VIP_ROLE_ID:       str = ""

    class Config:
        # Absolute path, the same file ensure_secrets() and env_writer write
        # to.  A CWD-relative ".env" loaded nothing when the process started
        # outside backend/, and ensure_secrets() then replaced the real keys.
        env_file = str(get_env_file_path())
        env_file_encoding = "utf-8"
        case_sensitive = True
        # An installed .env keeps the keys of removed settings (SF_*): the
        # default, "forbid", would stop the backend from starting.
        extra = "ignore"

    # ------------------------------------------------------------------
    # Input coercion
    # ------------------------------------------------------------------
    # Our installers write a single .env with every known key, emitting
    # empty strings for values the user did not provide (e.g. an unused
    # PLUGIN_DB_PORT or SSH_TIMEOUT).  Pydantic v2 would otherwise refuse
    # to parse "" into an int -- turn that into the field default instead
    # of crashing the service at boot.
    @field_validator(
        "API_PORT",
        "DB_PORT",
        "PLUGIN_DB_PORT",
        "SSH_TIMEOUT",
        "SSH_EXEC_TIMEOUT",
        mode="before",
    )
    @classmethod
    def _empty_int_to_default(cls, v, info):
        if isinstance(v, str) and v.strip() == "":
            default = cls.model_fields[info.field_name].default
            return default if default is not None else 0
        return v

    @field_validator("DEBUG", mode="before")
    @classmethod
    def _empty_bool_to_default(cls, v):
        # Same idea for DEBUG: accept empty string, treat as "not set".
        if isinstance(v, str) and v.strip() == "":
            return False
        return v

    # Credentials are percent-encoded: a raw '@', '/', ':' or '%' in a
    # password breaks the URL.  quote, not quote_plus: SQLAlchemy decodes
    # them with unquote, which would keep a '+' from quote_plus as a space.

    @property
    def database_url(self) -> str:
        """Async SQLAlchemy connection string for the panel DB (aiomysql driver)."""
        return (
            f"mysql+aiomysql://{quote(self.DB_USER, safe='')}:{quote(self.DB_PASSWORD, safe='')}"
            f"@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}"
        )

    @property
    def database_url_sync(self) -> str:
        """Synchronous SQLAlchemy connection string for the panel DB (pymysql driver)."""
        return (
            f"mysql+pymysql://{quote(self.DB_USER, safe='')}:{quote(self.DB_PASSWORD, safe='')}"
            f"@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}"
        )

    # --- Plugin DB resolvers (fall back to panel DB if empty) -----------------

    @property
    def plugin_db_host(self) -> str:
        return self.PLUGIN_DB_HOST or self.DB_HOST

    @property
    def plugin_db_port(self) -> int:
        return self.PLUGIN_DB_PORT or self.DB_PORT

    @property
    def plugin_db_name(self) -> str:
        return self.PLUGIN_DB_NAME or self.DB_NAME

    @property
    def plugin_db_user(self) -> str:
        return self.PLUGIN_DB_USER or self.DB_USER

    @property
    def plugin_db_password(self) -> str:
        return self.PLUGIN_DB_PASSWORD or self.DB_PASSWORD

    @property
    def plugin_db_is_separate(self) -> bool:
        """True when the plugin DB points to a distinct host+db from the panel DB."""
        return (
            (self.plugin_db_host, self.plugin_db_port, self.plugin_db_name)
            != (self.DB_HOST, self.DB_PORT, self.DB_NAME)
        )

    @property
    def plugin_database_url(self) -> str:
        """Async SQLAlchemy connection string for the plugin DB."""
        return (
            f"mysql+aiomysql://{quote(self.plugin_db_user, safe='')}"
            f":{quote(self.plugin_db_password, safe='')}"
            f"@{self.plugin_db_host}:{self.plugin_db_port}/{self.plugin_db_name}"
        )

    def ensure_secrets(self) -> bool:
        """
        Generate JWT_SECRET, FIELD_ENCRYPTION_KEY, PUBLIC_API_KEY and
        CRON_SECRET if they are missing, then persist the new values to .env.

        Returns:
            True if .env was modified, False if every secret already existed.
        """
        generated: list[str] = []

        if not self.JWT_SECRET:
            self.JWT_SECRET = secrets.token_hex(32)
            generated.append("JWT_SECRET")

        if not self.FIELD_ENCRYPTION_KEY:
            self.FIELD_ENCRYPTION_KEY = secrets.token_hex(32)
            generated.append("FIELD_ENCRYPTION_KEY")

        if not self.PUBLIC_API_KEY:
            self.PUBLIC_API_KEY = "ark_pub_" + secrets.token_hex(16)
            generated.append("PUBLIC_API_KEY")

        if not self.CRON_SECRET:
            self.CRON_SECRET = "ark_cron_" + secrets.token_hex(16)
            generated.append("CRON_SECRET")

        if generated:
            self._write_secrets_to_env(generated)

        return bool(generated)

    def _write_secrets_to_env(self, keys: list[str]) -> None:
        """
        Persist the freshly generated *keys* to .env.

        Only missing or empty lines are filled in.  A key that already has a
        value in the file was not loaded (an empty environment variable
        shadows it, or the process read another file), and overwriting it
        would destroy the real FIELD_ENCRYPTION_KEY and with it every
        ``*_enc`` column, so refuse to start instead.
        """
        env_path = get_env_file_path()
        updates = {key: getattr(self, key) for key in keys}

        if not env_path.exists():
            env_path.write_text(
                "".join(f"{k}={v}\n" for k, v in updates.items()),
                encoding="utf-8",
            )
            env_path.chmod(0o600)
            return

        for line in env_path.read_text(encoding="utf-8").splitlines():
            key, sep, value = line.partition("=")
            if sep and key.strip() in updates and value.strip().strip("\"'"):
                raise RuntimeError(
                    f"{key.strip()} is set in {env_path} but was not loaded; "
                    "refusing to replace it with a newly generated value."
                )

        update_env_file(updates, path=env_path)


# Module-level singleton — imported everywhere
server_settings = ServerSettings()
