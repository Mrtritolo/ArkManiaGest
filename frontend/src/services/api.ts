/**
 * api.ts — Axios-based HTTP client for the ArkManiaGest FastAPI backend.
 *
 * All backend communication goes through the named API objects exported from
 * this module (e.g. {@link authApi}, {@link machinesApi}, {@link playersApi}).
 * Each object groups endpoints by domain, mirroring the backend router structure.
 *
 * Authentication:
 *   The JWT token is persisted in `sessionStorage` (key
 *   `arkmaniagest.authToken`) and mirrored in the module-level
 *   {@link _authToken} variable -- NEVER in `localStorage`, to keep the
 *   XSS-exposure window scoped to the lifetime of an open tab.  Use
 *   {@link setAuthToken} / {@link getAuthToken} to manage the token lifecycle.
 *
 * Error handling:
 *   - 401 on a panel-JWT endpoint → token is cleared and {@link _onAuthError}
 *     callback is invoked (triggers redirect to login in App.tsx).  A 401
 *     from a Discord-cookie endpoint never logs the panel user out.
 *   - All other errors (5xx included) are left for individual callers to
 *     handle.
 */

import axios from "axios";
import type {
  AppSettings,
  AppSettingsUpdate,
  DualDatabaseConfig,
  DatabaseTestRequest,
  DatabaseTestResult,
  VersionCheckResult,
  SSHMachine,
  SSHMachineCreate,
  SSHMachineUpdate,
  SSHTestResult,
  SFMachine,
  SFContainer,
  SFCluster,
  SFImportPreview,
  SFImportRequest,
  PlayerListItem,
  PlayerFull,
  PlayersStats,
  PlayerMapResult,
  PermissionGroupItem,
  AuthUser,
  LoginResponse,
  ServerInstance,
  ServerInstanceCreate,
  ServerInstanceUpdate,
  InstanceActionResult,
  InstanceAction,
  InstanceActionKind,
  InstanceActionStatus,
  ClusterSyncHealth,
  HardeningReport,
  HardeningApplyRequest,
} from "../types";

// ---------------------------------------------------------------------------
// Base URL
// ---------------------------------------------------------------------------

/**
 * The API is always addressed same-origin: Nginx proxies it in production and
 * the Vite dev server proxies it in development (see vite.config.ts).  Going
 * straight to localhost:8000 in dev made every request cross-origin, so the
 * disc_session cookie was never sent and the player dashboard and marketplace
 * could not be exercised locally.
 */
const API_BASE = import.meta.env.VITE_API_URL || "/api/v1";

const api = axios.create({
  baseURL: API_BASE,
  timeout: 30_000,
  headers: { "Content-Type": "application/json" },
});

// Same origin/host as `api` but rooted ABOVE /api/v1, for endpoints that
// the backend exposes outside the versioned prefix (currently /health).
const API_ROOT = API_BASE.replace(/\/api\/v1\/?$/, "");
const rootApi = axios.create({
  baseURL: API_ROOT || "/",
  timeout: 10_000,
});

// ---------------------------------------------------------------------------
// Token management
// ---------------------------------------------------------------------------
//
// The JWT is kept in sessionStorage (NOT localStorage) and mirrored in a
// module-level variable.  sessionStorage survives F5 inside the same tab
// -- which the old in-memory-only approach did not, and which forced the
// operator back to the login page on every single page reload.  It does
// NOT survive closing the tab, so the attack surface is still narrower
// than localStorage: an attacker who lands an XSS on the panel only gets
// the token while the tab is open anyway.
//
// The proper long-term fix is an httpOnly cookie issued by the backend,
// but that needs a CSRF token on every mutating request which is a much
// bigger change; sessionStorage is the pragmatic middle ground.

const _AUTH_TOKEN_KEY = "arkmaniagest.authToken";

function _loadToken(): string | null {
  try {
    return window.sessionStorage.getItem(_AUTH_TOKEN_KEY);
  } catch {
    // Sandbox / privacy mode: sessionStorage may throw.  Fall back to memory.
    return null;
  }
}

function _storeToken(token: string | null): void {
  try {
    if (token) {
      window.sessionStorage.setItem(_AUTH_TOKEN_KEY, token);
    } else {
      window.sessionStorage.removeItem(_AUTH_TOKEN_KEY);
    }
  } catch {
    /* sessionStorage unavailable -- we still have the in-memory copy. */
  }
}

let _authToken: string | null = _loadToken();
/** Callback invoked when a panel-JWT 401 response clears the token. */
let _onAuthError: (() => void) | null = null;

/** Store the JWT after a successful login. */
export function setAuthToken(token: string | null): void {
  _authToken = token;
  _storeToken(token);
}

/** Read the current JWT (e.g. to inspect expiry in tests). */
export function getAuthToken(): string | null {
  return _authToken;
}

/**
 * Register a callback that is invoked when the user's panel session expires.
 * Typically used to redirect to the login page.
 */
export function setOnAuthError(callback: () => void): void {
  _onAuthError = callback;
}

// ---------------------------------------------------------------------------
// Interceptors
// ---------------------------------------------------------------------------

/** Attach the JWT to every outgoing request. */
api.interceptors.request.use((config) => {
  if (_authToken) {
    config.headers.Authorization = `Bearer ${_authToken}`;
  }
  return config;
});

/**
 * Response interceptor: handles panel session expiry.
 *
 * Only a 401 from a panel-JWT endpoint is handled here.  All other error
 * statuses are passed through to the individual call-site handlers so pages
 * can display context-specific messages.
 */
api.interceptors.response.use(
  (response) => response,
  (error) => {
    const status: number | undefined = error.response?.status;
    const url: string = error.config?.url ?? "";

    // FastAPI returns `detail: string` for HTTPException raises, but for
    // Pydantic validation failures it returns
    //     detail: [{ type, loc, msg, input }, ...]
    // Page-level handlers across the codebase do
    //     setError(err.response.data.detail)
    // which then tries to render an object directly into JSX -- React
    // explodes with the unhelpful Minified-Error #31.  Coerce arrays /
    // objects into a readable single-line string here so every page is
    // safe regardless of what FastAPI happened to return.
    const data = error.response?.data;
    if (data && data.detail !== undefined && typeof data.detail !== "string") {
      const raw = data.detail;
      let coerced = "";
      if (Array.isArray(raw)) {
        coerced = raw
          .map((it) =>
            it && typeof it === "object" && "msg" in it
              ? String((it as { msg: unknown }).msg)
              : JSON.stringify(it),
          )
          .join("; ");
      } else {
        try { coerced = JSON.stringify(raw); }
        catch { coerced = String(raw); }
      }
      data.detail = coerced;
    }

    // Log non-2xx errors in development for easier debugging
    if (status && status >= 400) {
      console.warn(
        `[API ${status}] ${error.config?.method?.toUpperCase()} ${url}:`,
        error.response?.data?.detail ?? error.message
      );
    }

    // 401 on a protected endpoint = expired / invalid token → force re-login.
    // Some endpoints are EXEMPT because they probe an OPTIONAL credential and
    // a 401 there does NOT mean the panel JWT is broken:
    //   * /auth/login         -- the user is trying to authenticate; a
    //                            wrong-password 401 must surface to the
    //                            caller, not redirect them to /login again.
    //   * /auth/me            -- App.tsx boot probe: a 401 here means the
    //                            stored token is expired and App.tsx will
    //                            already wipe + fall through to the Discord
    //                            probe.  Letting the global handler ALSO
    //                            fire racing setAuthState callbacks creates
    //                            a flash of "login" between probe attempts.
    //   * Discord-cookie endpoints (/me/*, /market/*, /shop/*,
    //     /auth/discord/*) -- they authenticate the disc_session cookie,
    //     which can be absent or expired while the panel JWT is fine (an
    //     admin who never signed in with Discord opening the Marketplace).
    //     A 401 there is a "no Discord session" signal, not a panel-JWT
    //     failure.  /market/admin/* and /shop/admin/* are panel-JWT routes
    //     and stay subject to the forced logout.
    const isExemptFrom401 =
      url.includes("/auth/login")
      || /\/auth\/me(\?|$)/.test(url)
      || /^\/(me\/|market\/(?!admin\/)|shop\/(?!admin\/)|auth\/discord\/)/.test(url);
    if (status === 401 && _authToken && !isExemptFrom401) {
      console.warn("[AUTH] Token expired or invalid — redirecting to login.");
      _authToken = null;
      _onAuthError?.();
    }

    // No 5xx handling here: the backend answers 503 only when the panel
    // database is unavailable, which a fresh login cannot fix.  Wiping the
    // token hid the real error behind the login screen, so callers show it.

    return Promise.reject(error);
  }
);

// ---------------------------------------------------------------------------
// Auth
// ---------------------------------------------------------------------------

/** Endpoints for login and current-user operations. */
export const authApi = {
  /** Authenticate with username/password and receive a JWT. */
  login: (username: string, password: string) =>
    api.post<LoginResponse>("/auth/login", { username, password }),

  /** Return the profile of the currently authenticated user. */
  me: () => api.get<AuthUser>("/auth/me"),

  /** Change the current user's own password. */
  changePassword: (old_password: string, new_password: string) =>
    api.put("/auth/me/password", { old_password, new_password }),

  /**
   * Begin the Discord OAuth flow.  Returns the upstream authorize URL the
   * browser should be redirected to.  `withCredentials` is required so the
   * backend can set the short-lived state cookie that protects the callback.
   */
  discordStart: (nextPath: string) =>
    api.get<{ authorize_url: string }>(
      `/auth/discord/start?next_path=${encodeURIComponent(nextPath)}`,
      { withCredentials: true },
    ),
};

// ---------------------------------------------------------------------------
// System / liveness
// ---------------------------------------------------------------------------

/** Endpoints exposed by the backend at the bare origin (outside /api/v1). */
export const systemApi = {
  /** Liveness probe -- returns { version, db_ready, plugin_db_ready, pid }. */
  health: () =>
    rootApi.get<{
      version: string;
      db_ready: boolean;
      plugin_db_ready: boolean;
      pid?: number;
    }>("/health"),
};

// ---------------------------------------------------------------------------
// User management (admin only)
// ---------------------------------------------------------------------------

/** CRUD operations on application user accounts. */
export const usersApi = {
  list: () => api.get<AuthUser[]>("/users"),
  create: (data: {
    username: string;
    password: string;
    display_name: string;
    role: string;
  }) => api.post<AuthUser>("/users", data),
  update: (
    id: number,
    data: { display_name?: string; role?: string; active?: boolean; password?: string }
  ) => api.put<AuthUser>(`/users/${id}`, data),
  delete: (id: number) => api.delete(`/users/${id}`),
};

// ---------------------------------------------------------------------------
// App settings & setup
// ---------------------------------------------------------------------------

/** Application-level configuration and first-run setup. */
export const settingsApi = {
  /** Check whether the app has been configured (at least one user exists). */
  status: () =>
    api.get<{ configured: boolean; users_count: number; db_connected: boolean }>(
      "/settings/status"
    ),

  /** First-run setup: create the initial admin user and basic settings. */
  setup: (data: {
    admin_username: string;
    admin_password: string;
    admin_display_name?: string;
    app_name?: string;
    log_level?: string;
  }) => api.post("/settings/setup", data),

  get: () => api.get<AppSettings>("/settings/app-settings"),
  update: (data: AppSettingsUpdate) =>
    api.put<AppSettings>("/settings/app-settings", data),

  /**
   * Ask the backend to query GitHub for the latest release and compare it
   * against the running version.  Pass `force=true` to bypass the 1-hour
   * server-side cache (useful for the manual "Check now" button).
   */
  checkVersion: (force = false) =>
    api.get<VersionCheckResult>("/settings/version-check", {
      params: force ? { force: true } : undefined,
    }),
};

// ---------------------------------------------------------------------------
// Database configuration
// ---------------------------------------------------------------------------

/** Read-only access to DB config and connectivity testing. */
export const databaseApi = {
  /** Returns config for both panel and plugin databases. */
  get: () => api.get<DualDatabaseConfig>("/settings/database"),
  test: (data: DatabaseTestRequest) =>
    api.post<DatabaseTestResult>("/settings/database/test", data),
  /** Tests the panel DB with the credentials currently in .env. */
  testCurrent: () => api.post<DatabaseTestResult>("/settings/database/test-current"),
  /** Tests the plugin DB with the credentials currently in .env. */
  testPlugin: () => api.post<DatabaseTestResult>("/settings/database/test-plugin"),
};

// ---------------------------------------------------------------------------
// SSH machines
// ---------------------------------------------------------------------------

/** CRUD operations and connectivity testing for SSH machine records. */
export const machinesApi = {
  list: (activeOnly = false) =>
    api.get<SSHMachine[]>("/machines", { params: { active_only: activeOnly } }),
  get: (id: number) => api.get<SSHMachine>(`/machines/${id}`),
  create: (data: SSHMachineCreate) => api.post<SSHMachine>("/machines", data),
  update: (id: number, data: SSHMachineUpdate) =>
    api.put<SSHMachine>(`/machines/${id}`, data),
  delete: (id: number) => api.delete(`/machines/${id}`),
  duplicate: (id: number) => api.post<SSHMachine>(`/machines/${id}/duplicate`),
  // Above the backend's 30 s SSH connect timeout, so an unreachable host
  // comes back with the real reason instead of axios' own timeout.
  test: (id: number) => api.post<SSHTestResult>(`/machines/${id}/test`, undefined, { timeout: 60_000 }),
  count: () =>
    api.get<{ total: number; active: number; online: number }>("/machines/count"),
};

// ---------------------------------------------------------------------------
// Server instances (ARK game server Docker containers managed via POK-manager)
// ---------------------------------------------------------------------------

/**
 * Windows hardening for native hosts.
 *
 * The control catalogue lives in deploy/windows-native/harden.ps1; the panel
 * uploads that exact file before each run, so the UI and the command line can
 * never disagree about what a control means.
 */
export const hardeningApi = {
  // Both run harden.ps1 over SSH, which walks the firewall rules several
  // times: minutes, not seconds, on a host with many rules.
  /** Read-only: nothing on the host is changed. */
  audit: (machineId: number) =>
    api.get<HardeningReport>(`/machines/${machineId}/hardening`, { timeout: LIFECYCLE_TIMEOUT }),
  /** Admin only. Returns a fresh audit: every fix is re-checked after it runs. */
  apply: (machineId: number, body: HardeningApplyRequest) =>
    api.post<HardeningReport>(`/machines/${machineId}/hardening/apply`, body, { timeout: LIFECYCLE_TIMEOUT }),
};

/**
 * Cluster directory health.
 *
 * Read-only diagnostics: the panel never performs the replication itself
 * (Syncthing / DFS-R / an SMB share do), it only reports whether the hosts of
 * a cluster still agree on the directory ARK writes transfers into.
 */
export const clusterSyncApi = {
  list: () => api.get<ClusterSyncHealth[]>("/cluster-sync"),
};

// Lifecycle actions answer only when the remote command exits: a POK stop
// waits for the world save plus the graceful-shutdown grace period (210 s by
// default), well past axios' 30 s default.  With the default the call was
// reported as failed while the host was still working, inviting a second
// click that queued a duplicate action.
const LIFECYCLE_TIMEOUT = 10 * 60 * 1000;

export const serverInstancesApi = {
  list: (params?: { machine_id?: number; active_only?: boolean }) =>
    api.get<ServerInstance[]>("/servers", { params }),
  get: (id: number) => api.get<ServerInstance>(`/servers/${id}`),
  create: (data: ServerInstanceCreate) =>
    api.post<ServerInstance>("/servers", data),
  update: (id: number, data: ServerInstanceUpdate) =>
    api.put<ServerInstance>(`/servers/${id}`, data),
  // purge_on_host runs a stop on the host before the row is removed.
  delete: (id: number, purgeOnHost = false) =>
    api.delete(`/servers/${id}`, {
      params: { purge_on_host: purgeOnHost },
      timeout: purgeOnHost ? LIFECYCLE_TIMEOUT : undefined,
    }),

  // Lifecycle actions (all return an InstanceActionResult)
  start:   (id: number) =>
    api.post<InstanceActionResult>(`/servers/${id}/start`, undefined, { timeout: LIFECYCLE_TIMEOUT }),
  stop:    (id: number) =>
    api.post<InstanceActionResult>(`/servers/${id}/stop`, undefined, { timeout: LIFECYCLE_TIMEOUT }),
  // `minutes` is the in-game countdown. POK broadcasts it inside the
  // container; native hosts schedule it in the panel and return immediately
  // with { scheduled: true }, so the caller must not assume an action result.
  restart: (id: number, minutes?: number) =>
    api.post<InstanceActionResult | { scheduled: true; minutes: number; detail: string }>(
      `/servers/${id}/restart`,
      undefined,
      {
        timeout: LIFECYCLE_TIMEOUT,
        params: minutes === undefined ? undefined : { minutes },
      },
    ),
  // Cancels a countdown restart scheduled on a native host. POK countdowns
  // run inside the container and cannot be called back.
  cancelRestart: (id: number) =>
    api.delete<{ cancelled: boolean; detail: string }>(`/servers/${id}/restart`),
  // Native-Windows hosts only: builds the instance directory, junctions,
  // WinSW service and firewall rule. POK hosts create the container on
  // first start and reject this call.
  provision: (id: number) =>
    api.post<InstanceActionResult>(`/servers/${id}/provision`, undefined, { timeout: LIFECYCLE_TIMEOUT }),
  // POK update pulls the latest ASA build from Steam; it can run for
  // 10+ minutes, well past axios' 30s default, so we bump the per-call
  // timeout to 30 minutes.  The backend caps the host command with
  // SSH_EXEC_TIMEOUT.
  update_: (id: number) =>
    api.post<InstanceActionResult>(
      `/servers/${id}/update`,
      null,
      { timeout: 30 * 60 * 1000 },
    ),
  backup:  (id: number) =>
    api.post<InstanceActionResult>(`/servers/${id}/backup`, undefined, { timeout: LIFECYCLE_TIMEOUT }),
  // The backend gives the probe 120 s on the host, plus the SSH connect.
  status:  (id: number) =>
    api.post<InstanceActionResult>(`/servers/${id}/status`, undefined, { timeout: 180_000 }),
  rcon:    (id: number, command: string) =>
    api.post<InstanceActionResult>(`/servers/${id}/rcon`, { command }),

  // Per-instance action log (most recent first)
  actions: (id: number, params?: { limit?: number; offset?: number }) =>
    api.get<InstanceAction[]>(`/servers/${id}/actions`, { params }),

  // Promote a scanned-but-unregistered container into a real ARKM_server_instances row.
  importFromContainer: (data: ImportFromContainerRequest) =>
    api.post<ServerInstance>("/servers/import-from-container", data),
};

/** Body for serverInstancesApi.importFromContainer. */
export interface ImportFromContainerRequest {
  machine_id:      number;
  container_name:  string;
  admin_password:  string;
  server_password?: string | null;
  display_name?:    string;
  map_name?:        string;
  game_port?:       number;
  rcon_port?:       number;
}

// ---------------------------------------------------------------------------
// Instance action log (global view with filters)
// ---------------------------------------------------------------------------

export const instanceActionsApi = {
  list: (params?: {
    instance_id?: number;
    machine_id?: number;
    action?: InstanceActionKind;
    status?: InstanceActionStatus;
    limit?: number;
    offset?: number;
  }) => api.get<InstanceAction[]>("/instance-actions", { params }),
};

// ---------------------------------------------------------------------------
// In-panel self-update (Settings > General > "Install update" button)
// ---------------------------------------------------------------------------

export interface SystemUpdatePreflight {
  sudo_authorised: boolean;
  script_present:  boolean;
  repo_configured: boolean;
  repo:            string;
  can_self_update: boolean;
  hint:            string;
}

export interface SystemUpdateStatus {
  state:          "idle" | "downloading" | "verifying" | "running" | "success" | "failed";
  target_version: string | null;
  started_at:     string | null;
  finished_at:    string | null;
  message:        string | null;
  progress_pct:   number | null;
  log_tail:       string | null;
}

export const systemUpdateApi = {
  preflight: () =>
    api.get<SystemUpdatePreflight>("/system-update/preflight"),
  install:   () =>
    api.post<Omit<SystemUpdateStatus, "log_tail" | "started_at" | "finished_at">>(
      "/system-update/install",
      null,
      { timeout: 60_000 },   // download can take a minute on slow links
    ),
  status:    () =>
    api.get<SystemUpdateStatus>("/system-update/status"),
};

// ---------------------------------------------------------------------------
// ServerForge
// ---------------------------------------------------------------------------

/** ServerForge API proxy endpoints for container / cluster management. */
export const sfApi = {
  getConfig: () =>
    api.get<{ has_token: boolean; base_url: string }>("/sf/config"),
  updateConfig: (token: string, base_url?: string) =>
    api.put("/sf/config", { token, base_url }),
  testToken: () =>
    api.post<{ success: boolean; message: string }>("/sf/config/test"),

  machines: () =>
    api.get<{ success: boolean; data: SFMachine[]; total_count: number }>("/sf/machines"),

  containers: () =>
    api.get<{ success: boolean; data: SFContainer[]; total_count: number }>("/sf/containers"),
  startContainer: (id: number) => api.post(`/sf/containers/${id}/start`),
  stopContainer: (id: number) => api.post(`/sf/containers/${id}/stop`),
  restartContainer: (id: number) => api.post(`/sf/containers/${id}/restart`),

  clusters: () =>
    api.get<{ success: boolean; data: SFCluster[]; total_count: number }>("/sf/clusters"),

  previewImport: () =>
    api.get<{ machines: SFImportPreview[]; total: number }>("/sf/machines/preview-import"),
  importMachine: (data: SFImportRequest) => api.post("/sf/machines/import", data),
};

// ---------------------------------------------------------------------------
// Players
// ---------------------------------------------------------------------------

/** Single ambiguous-EOS row in a SyncNamesResponse.ambiguous list. */
export interface SyncNamesAmbiguousCandidate {
  name:        string;
  source_path: string;
  file_id:     string;
  machine_id:  number;
}
export interface SyncNamesAmbiguousEntry {
  player_id:    number;
  eos_id:       string;
  current_name: string | null;
  candidates:   SyncNamesAmbiguousCandidate[];
}

/** A single .arkprofile that the parser couldn't read a name out of. */
export interface SyncNamesNoNameEntry {
  file_id:     string;
  eos_id:      string | null;
  source:      string;
  machine_id:  number;
}

/** A profile with a name, but the EOS isn't in the DB. */
export interface SyncNamesUnmatchedEntry {
  file_id:     string;
  eos_id:      string | null;
  player_name: string;
  source:      string;
}

/** A container eligible for the name sync / character copy. */
export interface SyncContainer {
  machine_id:      number;
  machine_name:    string;
  container_name:  string;
  map_name:        string | null;
  server_name:     string | null;
  saved_arks_path: string;
  profile_count:   number;
}

/** Full response of POST /players/sync-names. */
export interface SyncNamesResponse {
  success:                   boolean;
  total_profiles_scanned:    number;
  matched:                   number;
  updated:                   number;
  ambiguous:                 SyncNamesAmbiguousEntry[];
  no_name_extracted:         SyncNamesNoNameEntry[];
  no_name_extracted_total:   number;
  not_matched:               SyncNamesUnmatchedEntry[];
  not_matched_total:         number;
  errors:                    string[];
}

/** Player management: list, points, permissions, name sync, character copy. */
export const playersApi = {
  list: (params?: {
    search?: string;
    group?: string;
    limit?: number;
    offset?: number;
  }) => api.get<PlayerListItem[]>("/players", { params }),

  stats: () => api.get<PlayersStats>("/players/stats"),

  get: (id: number) => api.get<PlayerFull>(`/players/${id}`),

  update: (
    id: number,
    data: { name?: string; permission_groups?: string; timed_permission_groups?: string }
  ) => api.put(`/players/${id}`, data),

  setPoints: (id: number, points: number) =>
    api.put(`/players/${id}/points`, { points }),

  addPoints: (id: number, amount: number) =>
    api.post(`/players/${id}/points/add`, { amount }),

  permissionGroups: () =>
    api.get<PermissionGroupItem[]>("/players/permissions/groups"),

  updatePermissionGroup: (id: number, permissions: string) =>
    api.put(`/players/permissions/groups/${id}`, { permissions }),

  /**
   * Sync player character names from .arkprofile binary files via SSH.
   *
   * @param machineId    - Restrict to a single machine (omit for all machines).
   * @param containerName - Restrict to a specific container (omit for all containers).
   */
  syncNames: (machineId?: number, containerName?: string) => {
    const params: Record<string, unknown> = {};
    if (machineId) params.machine_id = machineId;
    if (containerName) params.container_name = containerName;
    // One remote parser run per .arkprofile, machine after machine: minutes
    // on a large cluster.  Just under nginx's 30-minute /api/ limit, so the
    // panel gets the real answer instead of giving up while the scan runs.
    return api.post<SyncNamesResponse>("/players/sync-names", null, { params, timeout: 25 * 60 * 1000 });
  },

  /**
   * Apply the admin's choice for the ``ambiguous`` players returned by
   * syncNames -- one chosen_name per player_id.  Used by the multi-character
   * picker modal in PlayersPage.
   */
  resolveAmbiguousNames: (resolutions: Array<{ player_id: number; chosen_name: string }>) =>
    api.post<{
      success:   boolean;
      requested: number;
      applied:   number;
      skipped:   number;
      not_found: number[];
    }>("/players/sync-names/resolve", { resolutions }),

  /**
   * Insert orphan EOS rows (from sync-names not_matched) into Players.
   * Each entry needs eos_id; player_name is optional but recommended.
   */
  importFromProfiles: (
    players: Array<{ eos_id: string; player_name?: string | null }>,
    default_groups: string = "Default,",
  ) => api.post<{
    success:          boolean;
    requested:        number;
    inserted:         number;
    skipped_existing: number;
    errors:           string[];
  }>("/players/import-from-profiles", { players, default_groups }),

  /**
   * Preview every .arkprofile file across the cluster for a given EOS.
   * Used by the 'Wipe character cluster-wide' modal as the confirmation
   * step BEFORE the destructive DELETE call.
   */
  // This and the wipe below open one SSH session per container, one after
  // another: a host that is down costs the 30 s connect timeout per container.
  listCharacterFiles: (eos_id: string) =>
    api.get<{
      eos_id:      string;
      total_files: number;
      files:       Array<{ path: string; container: string; machine_id: number }>;
      errors:      string[];
    }>(`/players/${eos_id}/character-files`, { timeout: LIFECYCLE_TIMEOUT }),

  /**
   * Wipe every .arkprofile for an EOS across the cluster (cluster-wide
   * character delete).  Destructive: the player respawns as a brand-new
   * character on next login.  The matching Players row is removed too
   * (`db_row_removed`); the ArkShopPlayers row is kept.
   */
  deleteCharacterFiles: (eos_id: string) =>
    api.delete<{
      eos_id:          string;
      total_deleted:   number;
      deleted:         Array<{ path: string; container: string; machine_id: number }>;
      db_row_removed:  boolean;
      errors:          string[];
    }>(`/players/${eos_id}/character-files`, { timeout: LIFECYCLE_TIMEOUT }),

  /** Clear the cluster character name Login.BlockMultiCharacter checks. */
  resetRegisteredCharacter: (eos_id: string) =>
    api.delete<{ eos_id: string; reset: boolean }>(`/players/${eos_id}/registered-character`),

  /**
   * Extend (or grant) the same timed permission group across a batch of
   * players in one call.  Server-side semantics:
   *
   *   * Player already has the group -> expiry := max(current, now)
   *                                              + duration_seconds
   *   * Player does NOT have it      -> entry created with
   *                                     now + duration_seconds
   *
   * Other timed-permission entries are never touched.
   */
  bulkAddTimedPerm: (data: {
    player_ids:        number[];
    group:             string;
    duration_seconds:  number;        // delta to add to current expiry
    flag?:             string;
  }) =>
    api.post<{
      success:           boolean;
      requested:         number;
      updated:           number;       // = extended + added
      extended:          number;       // had the group already
      added:             number;       // did NOT have the group
      missing_ids:       number[];
      group:             string;
      duration_seconds:  number;
    }>("/players/bulk-add-timed-perm", { flag: "0", ...data }),

  /**
   * Align expiry dates inside a family of related timed permissions.
   * Per player: every ACTIVE entry whose group is in `groups` is bumped
   * to the latest active timestamp in the family.  Expired entries are
   * never modified; players with 0 or 1 active family members are
   * counted under `skipped_players`.
   */
  bulkAlignTimedPerms: (data: {
    player_ids: number[];
    groups:     string[];
  }) =>
    api.post<{
      success:          boolean;
      requested:        number;
      aligned_players:  number;
      aligned_entries:  number;
      skipped_players:  number;
      missing_ids:      number[];
      family:           string[];
    }>("/players/bulk-align-timed-perms", data),

  /**
   * Sibling of syncNames: scans .arktribe binary files instead of
   * .arkprofile and writes the discovered tribe display names into
   * ARKM_player_tribes + ARKM_tribe_decay (matched by targeting_team).
   */
  syncTribes: (machineId?: number, containerName?: string) => {
    const params: Record<string, unknown> = {};
    if (machineId) params.machine_id = machineId;
    if (containerName) params.container_name = containerName;
    // One remote parser run per .arktribe, machine after machine, like
    // sync-names: same budget, just under nginx's 30-minute /api/ limit.
    return api.post<{
      success:                     boolean;
      total_files_scanned:         number;
      matched:                     number;
      player_tribes_rows_updated:  number;
      tribe_decay_rows_updated:    number;
      not_named:                   Array<{file_id: string; tribe_id: number | null; source: string}>;
      not_named_total:             number;
      errors:                      string[];
    }>("/players/sync-tribes", null, { params, timeout: 25 * 60 * 1000 });
  },

  /** Return containers eligible for the name sync operation. */
  syncContainers: () => api.get<{ containers: SyncContainer[] }>("/players/sync-containers"),

  /**
   * Find all maps where a player's .arkprofile exists.
   *
   * @param eosId     - Player's EOS_Id.
   * @param machineId - Restrict to a single machine (omit for all).
   */
  findPlayerMaps: (eosId: string, machineId?: number) => {
    const params: Record<string, unknown> = { eos_id: eosId, debug: true };
    if (machineId) params.machine_id = machineId;
    return api.get<{
      eos_id: string;
      maps:   PlayerMapResult[];
      total:  number;
      /** One entry per machine whose SSH scan failed; the rest still ran. */
      errors: string[];
      /** Per-container diagnostics: present only because we pass debug=true. */
      debug?: Record<string, unknown>[];
    }>("/players/find-maps", { params, timeout: 120_000 });
  },

  /** Copy a player's .arkprofile from one map/machine to another. */
  copyCharacter: (data: {
    source_machine_id: number;
    source_container: string;
    source_profile_path: string;
    dest_machine_id: number;
    dest_container: string;
    dest_map_name: string;
    backup?: boolean;
  }) => api.post<{
    success:     boolean;
    source_path: string;
    filename:    string;
    dest_path:   string;
    /** Copy of the file that was there before, when `backup` was asked for. */
    backup_path: string | null;
    overwritten: boolean;
    size:        number;
  }>("/players/copy-character", data, { timeout: 120_000 }),
};

// ---------------------------------------------------------------------------
// Blueprints
// ---------------------------------------------------------------------------

/**
 * One row of the blueprint catalogue.
 *
 * Mirrors `_row_to_bp` in backend/app/api/routes/blueprints.py; `class` is
 * reserved in TS as a variable name but is perfectly fine as a key.
 *
 * This used to be `unknown[]`, and that unknown spread: on its own it caused
 * 109 of the frontend's 126 type errors, almost all of them in ArkShopPage.
 */
export interface BlueprintRow {
  id:          number | string;
  name:        string;
  blueprint:   string;
  category:    string | null;
  type:        string | null;
  gfi:         string | null;
  source:      string | null;
  class:       string | null;
  description: string | null;
  ext_id:      string | null;
}

export const blueprintsApi = {
  status: () =>
    api.get<{
      has_data: boolean;
      total_blueprints: number;
      last_sync: string | null;
      sources: string[];
      version: number;
    }>("/blueprints/status"),
  testConnection: () => api.get("/blueprints/test-connection"),
  sync: () =>
    api.post<{
      success: boolean;
      total_blueprints: number;
      items_count: number;
      dinos_count: number;
      commands_count: number;
      sources: string[];
      errors: string[];
    }>("/blueprints/sync", null, { timeout: 120_000 }),

  /**
   * Upload a `.beacondata` export from Beacon (https://usebeacon.app)
   * and replace the local blueprint DB with its contents.
   *
   * Beacon's catalog is maintained actively and covers every ASA creature
   * the stale Dododex mirror is missing (Maeguana, Helminth, ...), plus
   * any mods the operator has loaded in Beacon.  Recommended way to
   * populate the DB on fresh installs.
   */
  importBeacondata: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return api.post<{
      success: boolean;
      total_blueprints: number;
      items_count: number;
      dinos_count: number;
      commands_count: number;
      sources: string[];
      errors: string[];
    }>("/blueprints/import-beacondata", fd, {
      // The parse walks ~60MB of JSON -- give the server plenty of time.
      timeout: 180_000,
      headers: { "Content-Type": "multipart/form-data" },
    });
  },
  list: (params?: {
    search?: string;
    category?: string;
    type?: string;
    source?: string;
    scope?: "official_plus_s";
    limit?: number;
    offset?: number;
  }) => api.get<{ items: BlueprintRow[]; total: number }>("/blueprints", { params }),
  categories: () =>
    api.get<{ categories: { name: string; count: number }[] }>("/blueprints/categories"),
  types: () =>
    api.get<{ types: { name: string; count: number }[] }>("/blueprints/types"),
  sources: () =>
    api.get<{ sources: { name: string; count: number }[] }>("/blueprints/sources"),

  // Bulk deletion
  clear: () =>
    api.delete<{ success: boolean; removed: number }>("/blueprints"),
  pruneNonOfficial: () =>
    api.delete<{ success: boolean; removed: number; kept: number; before: number }>(
      "/blueprints/non-official",
    ),
  deleteBySource: (source: string) =>
    api.delete<{ success: boolean; removed: number; source: string }>(
      "/blueprints/by-source", { params: { source } },
    ),
  deleteByFilter: (filter: { search?: string; category?: string; type?: string; source?: string }) =>
    api.delete<{ success: boolean; removed: number; filter: Record<string, string | null> }>(
      "/blueprints/by-filter", { params: filter },
    ),
  deleteOne: (id: number) =>
    api.delete<{ success: boolean; id: number }>(`/blueprints/${id}`),

  // Category management
  allCategories: () =>
    api.get<{ categories: string[] }>("/blueprints/categories/list"),
  updateCategory: (bpId: number, category: string) =>
    api.put(`/blueprints/${bpId}/category`, { category }),
  bulkUpdateCategory: (ids: number[], category: string) =>
    api.put<{ success: boolean; updated: number; category: string }>(
      "/blueprints/bulk-category", { ids, category },
    ),

  // Import / Export
  exportAll: () =>
    api.get<unknown[]>("/blueprints/export"),
  importBlueprints: (blueprints: unknown[], mode: "merge" | "replace" = "merge") =>
    api.post<{ success: boolean; added: number; updated: number; skipped: number; total: number }>(
      "/blueprints/import", { blueprints, mode }
    ),
};

// ---------------------------------------------------------------------------
// Containers
// ---------------------------------------------------------------------------

export const containersApi = {
  // A dozen or more SSH round trips per container, including `find` walks
  // over the ASA install tree.
  scanMachine: (machineId: number) =>
    api.post(`/containers/machines/${machineId}/scan`, undefined, { timeout: 180_000 }),
  getMachineContainers: (machineId: number) =>
    api.get(`/containers/machines/${machineId}/containers`),
  /**
   * Every container of the persisted scan map, across all machines.  Reads
   * the cached scan only, no SSH.
   *
   * Answers `{ containers: DiscoveredContainer[]; last_scan: string | null;
   * total: number }` and STILL RETURNS `any`, because typing it breaks
   * GameConfigPage (verified: two errors, both in files this pass does not
   * own):
   *   - useGameConfig.ts filters with a `(c: Record<string, unknown>)`
   *     callback; an interface has no implicit index signature, so
   *     DiscoveredContainer is not assignable to it (TS2769).
   *   - gameConfigModel.ts `Container.map_name?: string` cannot take the
   *     scanner's `string | null` (TS2345) — and null is real: scanner.py:95
   *     initialises `"map_name": None` and leaves it when no map dir or save
   *     file is found.
   * Widen `Container.map_name` to `string | null` and change that callback to
   * `(c: DiscoveredContainer)`, then type this call and drop the defensive
   * cast in useInstancesData.ts.
   */
  getAllContainers: () => api.get("/containers/containers"),
  rescanContainer: (machineId: number, containerName: string) =>
    api.post(`/containers/machines/${machineId}/containers/${containerName}/rescan`, undefined, { timeout: 180_000 }),
  readFile: (machineId: number, containerName: string, pathKey: string) =>
    api.get(
      `/containers/machines/${machineId}/containers/${containerName}/file`,
      { params: { path_key: pathKey } }
    ),
  writeFile: (
    machineId: number,
    containerName: string,
    pathKey: string,
    content: string,
    backup = true
  ) =>
    api.post(
      `/containers/machines/${machineId}/containers/${containerName}/file`,
      { content, backup },
      { params: { path_key: pathKey } }
    ),
  browse: (machineId: number, containerName: string, subPath = "") =>
    api.get(
      `/containers/machines/${machineId}/containers/${containerName}/browse`,
      { params: { sub_path: subPath } }
    ),
};

// ---------------------------------------------------------------------------
// ArkShop
// ---------------------------------------------------------------------------

/** One line inside `Items[]`: an item to deliver, or a command. */
export interface ArkShopLine extends Record<string, unknown> {
  Blueprint?:      string;
  Amount?:         number;
  Quality?:        number;
  ForceBlueprint?: boolean;
  Command?:        string;
  DisplayAs?:      string;
  ExecuteAsAdmin?: boolean;
}

/**
 * One ArkShop config entry as the panel returns it: the block key plus its
 * fields, which vary by entry type (item, dino, beacon, command...) and have
 * no single shape.
 *
 * `key` is the only guaranteed field. Typing it explicitly is what matters:
 * the ArkShop editor passes it to `updateShopItem(key, ...)`, and while the
 * whole row was `{}` that argument arrived untyped.
 */
export interface ArkShopEntry extends Record<string, unknown> {
  key:             string;
  Title?:          string;
  Description?:    string;
  Type?:           string;
  Price?:          number;
  Permissions?:    string;
  Items?:          ArkShopLine[];
  // Dino entries: blueprint and level sit at the top, not inside Items.
  Blueprint?:      string;
  Level?:          number;
  Amount?:         number;
  Quality?:        number;
  ForceBlueprint?: boolean;
  // Kits only.
  DefaultAmount?:  number;
  MaxLevel?:       number;
  OnlyFromSpawn?:  boolean;
}

/**
 * The `General` block of the ArkShop config.
 *
 * Mirrors BasePlugin/ArkShop/config.json. The index signature covers the
 * keys ArkShop adds from one version to the next: the editor shows them
 * anyway, and without the index every new key would be a compile error
 * instead of one more row in the form.
 */
export interface ArkShopGeneral extends Record<string, unknown> {
  CryoLimitedTime?:               boolean;
  DbPathOverride?:                string;
  DefaultKit?:                    string;
  GiveDinosInCryopods?:           boolean;
  ItemsPerPage?:                  number;
  PreventUseCarried?:             boolean;
  PreventUseHandcuffed?:          boolean;
  PreventUseNoglin?:              boolean;
  PreventUseUnconscious?:         boolean;
  ShopDisplayTime?:               number;
  ShopTextSize?:                  number;
  UseOriginalTradeCommandWithUI?: boolean;
  Discord?: {
    Enabled?:    boolean;
    SenderName?: string;
    URL?:        string;
  };
  TimedPointsReward?: {
    Enabled?:                 boolean;
    Interval?:                number;
    AlwaysSendNotifications?: boolean;
    StackRewards?:            boolean;
    Groups?:                  Record<string, unknown>;
  };
}

/** The `Messages` block: 56 keys, all strings. */
export type ArkShopMessages = Record<string, string>;

/** One entry of a plugin's version history. */
export interface PluginVersionRow {
  id:         number;
  label:      string;
  created_at: string;
  sections:   number;
  source:     string | null;
  shop_items: number;
  kits:       number;
}

/** An ARK container as the panel sees it, for pulling the config. */
export interface ArkServerRow {
  machine_id:     number;
  machine_name:   string;
  hostname:       string;
  container_name: string;
  server_name:    string;
  map_name:       string;
  config_path:    string | null;
  plugin_folder:  string;
}

/** Outcome of the config deploy on ONE container. */
export interface PluginDeployResult {
  container:   string;
  machine:     string;
  map_name:    string;
  success:     boolean;
  message:     string;
  status:      string;
  backup_path: string | null;
}

/** Summary of the deploy across all containers. */
export interface PluginPushSummary {
  success:         boolean;
  version:         string;
  total:           number;
  deployed:        number;
  skipped_running: number;
  failed:          number;
  results:         PluginDeployResult[];
}

/** The `Mysql` block of the ArkShop config. */
export interface ArkShopMysql extends Record<string, unknown> {
  UseMysql?:   boolean;
  MysqlHost?:  string;
  MysqlPort?:  number;
  MysqlDB?:    string;
  MysqlUser?:  string;
  MysqlPass?:  string;
}

export const arkshopApi = {
  servers: () =>
    api.get<{ servers: ArkServerRow[]; total: number }>("/arkshop/servers"),
  pull: (machineId: number, containerName: string) =>
    api.post("/arkshop/pull", null, {
      params: { machine_id: machineId, container_name: containerName },
      timeout: 60_000,
    }),
  deploy: (
    versionId?: number,
    machineId?: number,
    containerName?: string,
    force?: boolean
  ) => {
    const params: Record<string, unknown> = {};
    if (versionId != null) params.version_id = versionId;
    if (machineId != null) params.machine_id = machineId;
    if (containerName) params.container_name = containerName;
    if (force) params.force = true;
    return api.post<PluginPushSummary>("/arkshop/deploy", null, { params, timeout: 120_000 });
  },
  listVersions: () =>
    api.get<{ versions: PluginVersionRow[]; total: number }>("/arkshop/versions"),
  saveVersion: (label: string) => api.post("/arkshop/versions", { label }),
  restoreVersion: (id: number) => api.post(`/arkshop/versions/${id}/restore`),
  deleteVersion: (id: number) => api.delete(`/arkshop/versions/${id}`),
  getConfig: () => api.get("/arkshop/config"),
  configStatus: () => api.get("/arkshop/config/status"),
  uploadConfig: (config: unknown) => api.post("/arkshop/config", { config }),
  deleteConfig: () => api.delete("/arkshop/config"),
  exportConfig: () => api.get("/arkshop/config/export"),
  getMysql: () => api.get<ArkShopMysql>("/arkshop/mysql"),
  updateMysql: (mysql: unknown) => api.put("/arkshop/mysql", { mysql }),
  getGeneral: () => api.get<ArkShopGeneral>("/arkshop/general"),
  updateGeneral: (general: unknown) => api.put("/arkshop/general", { general }),
  listShopItems: () => api.get<ArkShopEntry[]>("/arkshop/shop-items"),
  updateShopItem: (key: string, item: unknown) =>
    api.put("/arkshop/shop-items", { key, item }),
  deleteShopItem: (key: string) => api.delete(`/arkshop/shop-items/${encodeURIComponent(key)}`),
  listKits: () => api.get<ArkShopEntry[]>("/arkshop/kits"),
  updateKit: (key: string, kit: unknown) => api.put("/arkshop/kits", { key, kit }),
  deleteKit: (key: string) => api.delete(`/arkshop/kits/${encodeURIComponent(key)}`),
  listSellItems: () => api.get<ArkShopEntry[]>("/arkshop/sell-items"),
  updateSellItem: (key: string, item: unknown) =>
    api.put("/arkshop/sell-items", { key, item }),
  deleteSellItem: (key: string) => api.delete(`/arkshop/sell-items/${encodeURIComponent(key)}`),
  getMessages: () => api.get<ArkShopMessages>("/arkshop/messages"),
  updateMessages: (messages: unknown) => api.put("/arkshop/messages", { messages }),
};

// ---------------------------------------------------------------------------
// ArkMania plugin configuration
// ---------------------------------------------------------------------------

/** One row of `ARKM_servers`, as GET /arkmania/servers returns it. */
export interface ArkmaniaServer {
  server_key:     string;
  display_name:   string;
  map_name:       string;
  game_mode:      string;
  server_type:    string;
  cluster_group:  string;
  max_players:    number;
  /** Written by the plugin's heartbeat, not by the panel. */
  is_online:      boolean;
  player_count:   number;
  last_heartbeat: string | null;
}

/**
 * Body of PUT /arkmania/servers/{server_key}.
 *
 * Only the six display columns the route knows how to SET: `server_key` is
 * the path, and is_online / player_count / last_heartbeat belong to the
 * plugin's heartbeat, so they are not editable here.
 */
export interface ArkmaniaServerUpdate {
  display_name?:  string;
  map_name?:      string;
  game_mode?:     string;
  server_type?:   string;
  cluster_group?: string;
  max_players?:   number;
}

/** One live session in GET /arkmania/online (ARKM_sessions + names). */
export interface OnlinePlayer {
  eos_id:         string;
  server_key:     string;
  login_time:     string | null;
  last_heartbeat: string | null;
  ip_address:     string | null;
  player_name:    string | null;
  server_name:    string;
  map_name:       string;
  /** Minutes since login; null when the session has no login_time. */
  duration_min:   number | null;
}

/** Per-server tile of GET /arkmania/online: registry state + live sessions. */
export interface OnlineServerStat {
  server_key:    string;
  display_name:  string;
  map_name:      string;
  is_online:     boolean;
  player_count:  number;
  max_players:   number;
  session_count: number;
}

/** One row of `ARKM_event_log`, as GET /arkmania/events returns it. */
export interface ArkmaniaEvent {
  id:           number;
  event_type:   string;
  eos_id:       string | null;
  player_name:  string | null;
  server_key:   string;
  details:      string;
  event_time:   string | null;
  discord_sent: boolean;
}

/** One bucket of GET /arkmania/events/stats, counted per event type. */
export interface ArkmaniaEventStat {
  event_type: string;
  count:      number;
  latest:     string | null;
}

export const arkmaniaApi = {
  listModules: () => api.get("/arkmania/modules"),
  getModule: (module: string, serverKey = "*") =>
    api.get(`/arkmania/modules/${module}`, { params: { server_key: serverKey } }),
  updateModule: (
    module: string,
    serverKey: string,
    items: { config_key: string; config_value: string; description?: string }[]
  ) => api.put(`/arkmania/modules/${module}`, { server_key: serverKey, items }),

  getConfig: (key: string, serverKey = "*") =>
    api.get("/arkmania/config", { params: { key, server_key: serverKey } }),
  setConfig: (data: {
    config_key: string;
    config_value: string;
    description?: string;
    server_key?: string;
  }) => api.put("/arkmania/config", data),
  addConfig: (data: {
    config_key: string;
    config_value: string;
    description?: string;
    server_key?: string;
  }) => api.post("/arkmania/config", data),
  deleteConfigOverride: (key: string, serverKey: string) =>
    api.delete("/arkmania/config", { params: { key, server_key: serverKey } }),

  listServers: () => api.get<{ servers: ArkmaniaServer[] }>("/arkmania/servers"),
  createServer: (data: {
    server_key: string; display_name: string; map_name: string;
    game_mode?: string; server_type?: string; cluster_group?: string; max_players?: number;
  }) => api.post("/arkmania/servers", data),
  updateServer: (serverKey: string, data: ArkmaniaServerUpdate) =>
    api.put<{ updated: boolean; server_key: string }>(
      `/arkmania/servers/${encodeURIComponent(serverKey)}`, data),
  deleteServer: (serverKey: string) =>
    api.delete(`/arkmania/servers/${encodeURIComponent(serverKey)}`),
  getServerOverrides: (serverKey: string) =>
    api.get(`/arkmania/servers/${encodeURIComponent(serverKey)}/overrides`),

  search: (q: string) => api.get("/arkmania/search", { params: { q } }),
  getOnlinePlayers: (serverKey?: string) =>
    api.get<{
      players:        OnlinePlayer[];
      total_online:   number;
      servers:        OnlineServerStat[];
      servers_online: number;
    }>("/arkmania/online", {
      params: serverKey ? { server_key: serverKey } : {},
    }),
  getPermissionGroups: () => api.get("/arkmania/permission-groups"),

  // Event log
  getEvents: (params?: {
    event_type?: string; server_key?: string; search?: string;
    limit?: number; offset?: number;
  }) => api.get<{
    events: ArkmaniaEvent[];
    /** Rows matching the filters, before limit/offset. */
    total:  number;
    limit:  number;
    offset: number;
  }>("/arkmania/events", { params }),
  getEventStats: () =>
    api.get<{ stats: ArkmaniaEventStat[]; total: number }>("/arkmania/events/stats"),
  purgeEvents: (keepDays: number, eventType?: string) =>
    api.delete("/arkmania/events", { params: { keep_days: keepDays, ...(eventType ? { event_type: eventType } : {}) } }),
};

// ---------------------------------------------------------------------------
// ArkMania — Decay
// ---------------------------------------------------------------------------

/** One layer of the player-map snapshot, as the plugin labels it. */
export type ActorLayer = "structure" | "dino" | "player"
/** Scan scope accepted by ARKM.DM.PlayerScan (plugin 5.6.0+). */
export type ScanKind = "all" | "structures" | "dinos" | "players"

/** Web catalogue entry (items and dinos imported from ArkShop). */
export interface WebShopItem {
  key: string; label: string; kind: "item" | "dino"; category: string
  blueprint: string; quantity: number; quality: number
  is_blueprint: boolean; dino_level: number; price: number
  /** How many lines make up the entry: an armour set has five. */
  line_count: number
  /** The lines themselves, for the bundle detail view. */
  lines: WebShopLine[]
}
export interface WebShopLine {
  blueprint: string; amount: number; quality: number; is_blueprint: boolean
}
/** Genetic trait published by the GeneShop plugin. */
export interface WebShopGene {
  key: string; label: string; category: string; description: string
  prices: Record<string, number>
}
/** A species selectable for a gene: only the plugin needs it, to derive the
 *  DinoEntry it writes into the scanner. */
export interface WebShopGeneDino {
  label: string; blueprint: string
}
export interface WebShopOrder {
  id: number; source: string; item_key: string; kind: string
  blueprint: string; quantity: number; gene_trait: string; gene_tier: number
  price: number; status: string; server_key: string
  last_error: string | null; created_at: string | null; claimed_at: string | null
}
/** A pending order in the admin order queue (any player). */
export interface WebShopAdminOrder {
  id: number; eos_id: string; player_name: string; item_key: string; kind: string
  quantity: number; gene_trait: string; gene_tier: number; price: number
  attempts: number; last_error: string | null; server_key: string | null
  created_at: string | null
}
/** Add-on config of the egg / embryo shops (from ARKM_config, namespaces
 *  WebShop.Egg.* / WebShop.Embryo.*). The base price is PER SPECIES, from
 *  the admin price list (WebShopForgePrice); the egg hatches at the fixed
 *  egg_level with wild stats rolled by the server. */
export interface WebShopForgeConfig {
  enabled: boolean
  egg_level: number
  price_per_color: number
  price_gender_choice: number
  max_traits: number
}
/** Per-species row of the admin price list for the egg/embryo shops. */
export interface WebShopForgePrice {
  blueprint: string; label: string
  egg_price: number; embryo_price: number
  egg_enabled: boolean; embryo_enabled: boolean
}
/** One cell of the gene price matrix (category x tier), admin. */
export interface WebShopGenePriceEntry {
  category: string; tier: number; price: number
}
/** Trait category with the fallback costs published by the plugin. */
export interface WebShopGeneCategory {
  category: string; fallback: Record<string, number>; traits: number
}
/** Forge parameters of an egg/embryo purchase (the item's Egg* fields;
 *  arrays indexed on the 12 ARK stat slots, traits in the form Name[0..2]). */
export interface WebShopForgeParams {
  stats: number[]; muts: number[]; colors: number[]
  traits: string[]; gender: number
}

/**
 * Web shop: buy here, collect in game with /ritiro.
 *
 * Kept apart from marketApi because it is a shop, not a player-to-player
 * market: the server is the seller, the points are ArkShop's and there are
 * no player sellers.
 */
export const webShopApi = {
  catalog: (kind?: "item" | "dino" | "gene" | "egg" | "embryo") =>
    api.get<{ items: WebShopItem[]; genes: WebShopGene[];
              gene_dinos: WebShopGeneDino[];
              egg_shop: WebShopForgeConfig | null;
              embryo_shop: WebShopForgeConfig | null;
              forge_prices: WebShopForgePrice[] }>(
      "/shop/catalog", { params: kind ? { kind } : undefined }),

  /** Pricing state for the admin "Prices" tab. */
  adminPrices: () =>
    api.get<{ gene_categories: WebShopGeneCategory[];
              gene_matrix: WebShopGenePriceEntry[];
              forge_prices: WebShopForgePrice[] }>("/shop/admin/prices"),
  /** Replace the gene price matrix (missing cell = plugin fallback). */
  saveGenePrices: (entries: WebShopGenePriceEntry[]) =>
    api.put<{ ok: boolean; cells: number }>("/shop/admin/gene-prices", entries),
  /** Replace the per-species price list of the egg/embryo shops. */
  saveForgePrices: (rows: WebShopForgePrice[]) =>
    api.put<{ ok: boolean; rows: number }>("/shop/admin/forge-prices", rows),
  buy: (kind: "item" | "dino" | "gene" | "egg" | "embryo", key: string,
        quantity = 1, geneTier = 1, geneSpecies = "",
        forge?: WebShopForgeParams) =>
    api.post<{ status: string; orders: number; spent: number }>(
      "/shop/buy", {
        kind, key, quantity, gene_tier: geneTier,
        gene_species: geneSpecies,
        ...(forge ? {
          egg_stats: forge.stats, egg_muts: forge.muts,
          egg_colors: forge.colors, egg_traits: forge.traits,
          egg_gender: forge.gender,
        } : {}),
      }),
  orders: () =>
    api.get<{ orders: WebShopOrder[]; pending: number }>("/shop/orders"),
  /** Pending orders of every player, failed deliveries first. */
  adminOrders: () =>
    api.get<{ orders: WebShopAdminOrder[] }>("/shop/admin/orders"),
  /** Cancel a pending order and give its points back (operator). */
  refundOrder: (id: number) =>
    api.post<{ refunded: boolean; points: number }>(`/shop/admin/orders/${id}/refund`),
  importArkshop: () =>
    api.post<{ imported: number; skipped: Record<string, number> }>(
      "/shop/admin/import-arkshop", {}, { timeout: 120_000 }),
  updateEntry: (key: string, data: { price?: number; enabled?: boolean; label?: string }) =>
    api.put(`/shop/admin/catalog/${encodeURIComponent(key)}`, data),
}

/**
 * What every per-instance decay command answers with.
 *
 * These endpoints reply 200 even when SSH or RCON failed: `status` is
 * `"failed"` and the reason is in `stderr`, so callers must read the body
 * instead of trusting the HTTP status.
 */
export interface RconCommandResult {
  instance_id:   number;
  instance_name: string | null;
  /** "success" | "failed", as the SSH/RCON bridge reports it. */
  status:        string;
  /** Last 2000 chars of the plugin's reply. */
  reply:         string;
  stderr:        string | null;
}

/** Tribe counters of GET /arkmania/decay, by decay status. */
export interface DecayOverview {
  total:          number;
  expired:        number;
  /** Expiring within 3 days. */
  expiring_soon:  number;
  safe:           number;
  pending:        number;
  purged_last_7d: number;
}

/** One row of `ARKM_tribe_decay`, as GET /arkmania/decay/tribes returns it. */
export interface DecayTribeRow {
  targeting_team:     number;
  expire_time:        string | null;
  last_refresh_eos:   string;
  tribe_name:         string | null;
  player_name:        string | null;
  last_refresh_group: string;
  last_refresh_days:  number;
  last_refresh_time:  string | null;
  /** Negative once the tribe has expired. */
  hours_left:         number;
  /** "expired" | "expiring" | "safe", computed by the same SQL as the filter. */
  status:             string;
}

/** One queued purge (`ARKM_decay_pending`) with its tribe's context. */
export interface DecayPendingRow {
  targeting_team:     number;
  server_key:         string;
  reason:             string;
  structure_count:    number;
  dino_count:         number;
  flagged_at:         string | null;
  server_name:        string;
  tribe_name:         string | null;
  player_name:        string | null;
  last_refresh_group: string | null;
  expire_time:        string | null;
  /** Newest login of ANY member, across every map: the anti-mistake column. */
  last_member_login:  string | null;
}

/** One object of the plugin's last scan (`ARKM_scan_detail`). */
export interface DecayScanDetailRow {
  actor_type:     string;
  class_name:     string;
  display_name:   string | null;
  custom_name:    string | null;
  owner_name:     string | null;
  pos_x:          number;
  pos_y:          number;
  pos_z:          number;
  dino_level:     number;
  reason:         string;
  server_key:     string;
  map_name:       string;
  scanned_at:     string | null;
  actor_name:     string | null;
  targeting_team: number;
}

/** One purge already carried out (`ARKM_decay_log`). */
export interface DecayLogRow {
  id:                   number;
  targeting_team:       number;
  server_key:           string;
  map_name:             string;
  reason:               string;
  structures_destroyed: number;
  dinos_destroyed:      number;
  purged_by:            string;
  purged_at:            string | null;
}

/** What DecayManager does on one map: effective settings plus its queue and purges. */
export interface DecayMapRow {
  server_key:           string;
  display_name:         string;
  map_name:             string;
  online:               boolean;
  last_heartbeat:       string | null;
  enabled:              boolean;
  auto_purge:           boolean;
  tier_decay:           boolean;
  unclaimed_dinos:      boolean;
  unclaimed_dino_hours: number;
  /** The map has its own value for one of the settings above. */
  has_override:         boolean;
  pending:              number;
  purged_last_7d:       number;
}

/** Tribe expiry rules: cluster-wide, the same on every map. */
export interface DecayRules {
  default_days:   number;
  protect_online: boolean;
  groups:         { group: string; days: number }[];
}

export const arkDecayApi = {
  overview: () => api.get<DecayOverview>("/arkmania/decay"),
  maps: () => api.get<{ maps: DecayMapRow[]; rules: DecayRules }>("/arkmania/decay/maps"),
  tribes: (params?: { status?: string; search?: string; limit?: number }) =>
    api.get<{ tribes: DecayTribeRow[]; count: number }>(
      "/arkmania/decay/tribes", { params }),
  pending: () =>
    api.get<{ pending: DecayPendingRow[]; count: number }>("/arkmania/decay/pending"),

  /**
   * Per-object snapshot of a pending tribe from the plugin's last scan
   * (ARKM_scan_detail, DecayManager 5.3.0+): names, owners and world
   * coordinates of everything a purge would destroy. Lets the admin
   * verify the base visually before pulling the trigger.
   */
  pendingDetail: (targetingTeam: number, serverKey?: string) =>
    api.get<{
      detail: DecayScanDetailRow[];
      count:  number;
      /** The plugin caps a scan at 4000 objects: the list is then partial. */
      truncated: boolean;
    }>(`/arkmania/decay/pending/${targetingTeam}/detail`, {
      params: serverKey ? { server_key: serverKey } : undefined,
    }),
  log: (params?: { limit?: number; server_key?: string }) =>
    api.get<{ log: DecayLogRow[]; count: number }>("/arkmania/decay/log", { params }),

  /**
   * Player-map suite (plugin 5.4.0+): targeted scan of one player's tribe
   * on one map, then surgical destroy/kill actions. Everything goes
   * through the plugin's RCON commands; the panel never touches actors.
   */
  playerScanRun: (eosId: string, instanceId: number, kind: ScanKind = "all") =>
    api.post<RconCommandResult>(
      "/arkmania/decay/player-scan",
      { eos_id: eosId, instance_id: instanceId, kind },
      { timeout: 120_000 }),
  playerScanRows: (eosId: string, serverKey?: string, actorType?: ActorLayer) =>
    api.get(`/arkmania/decay/player-scan/${eosId}`, {
      params: {
        ...(serverKey ? { server_key: serverKey } : {}),
        ...(actorType ? { actor_type: actorType } : {}),
      },
    }),
  destroyRadius: (data: {
    instance_id: number; targeting_team: number;
    x: number; y: number; z: number; radius_m: number;
    kind: "structures" | "dinos" | "all";
  }) =>
    api.post<RconCommandResult>(
      "/arkmania/decay/destroy-radius", data, { timeout: 120_000 }),
  /** Single-object destruction by actor instance name (plugin 5.5.0+). */
  destroyActor: (instanceId: number, targetingTeam: number, actorName: string) =>
    api.post<RconCommandResult>(
      "/arkmania/decay/destroy-actor",
      { instance_id: instanceId, targeting_team: targetingTeam, actor_name: actorName },
      { timeout: 60_000 }),

  /** Per-map plugin commands: one instance, one command. */
  scanInstance: (instanceId: number) =>
    api.post<RconCommandResult>(
      "/arkmania/decay/scan", { instance_id: instanceId }, { timeout: 180_000 }),
  purgeInstance: (instanceId: number) =>
    api.post<RconCommandResult>(
      "/arkmania/decay/purge-instance", { instance_id: instanceId }, { timeout: 300_000 }),
  reloadInstance: (instanceId: number) =>
    api.post<RconCommandResult>(
      "/arkmania/decay/reload", { instance_id: instanceId }, { timeout: 60_000 }),
  cleanupUnclaimed: (instanceId: number) =>
    api.post<RconCommandResult>(
      "/arkmania/decay/cleanup-unclaimed", { instance_id: instanceId }, { timeout: 180_000 }),
  removeStructures: (instanceId: number, targetingTeam: number) =>
    api.post<RconCommandResult>("/arkmania/decay/remove-structures",
      { instance_id: instanceId, targeting_team: targetingTeam }, { timeout: 180_000 }),
  removeDinos: (instanceId: number, targetingTeam: number) =>
    api.post<RconCommandResult>("/arkmania/decay/remove-dinos",
      { instance_id: instanceId, targeting_team: targetingTeam }, { timeout: 180_000 }),
  tribeInfo: (targetingTeam: number, instanceId: number) =>
    api.get<RconCommandResult>(`/arkmania/decay/tribe-info/${targetingTeam}`,
      { params: { instance_id: instanceId } }),
  setExpiry: (instanceId: number, targetingTeam: number, days: number) =>
    api.post<RconCommandResult>("/arkmania/decay/set-expiry",
      { instance_id: instanceId, targeting_team: targetingTeam, days }, { timeout: 60_000 }),

  /** Per-map GPS calibration published by the plugin (5.7.0+). */
  mapCalibration: () =>
    api.get<{ maps: Array<{
      map_name: string; server_key: string
      lat_origin: number; lat_scale: number
      lon_origin: number; lon_scale: number
      updated_at: string | null
    }> }>("/arkmania/decay/map-calibration"),

  /**
   * Cached topographic image for a map, as a blob.
   *
   * Fetched through axios rather than pointed at from an <image> tag: the
   * decay router is JWT-protected, and a bare src attribute carries no
   * Authorization header. Callers wrap the result in an object URL and
   * revoke it when done. Rejects with 404 when the map has no image.
   */
  mapImage: (mapName: string) =>
    api.get<Blob>(`/arkmania/decay/map-image/${encodeURIComponent(mapName)}`,
      { responseType: "blob", timeout: 60_000 }),

  killPlayer: (eosId: string, instanceId: number) =>
    api.post<RconCommandResult>(
      "/arkmania/decay/kill-player", { eos_id: eosId, instance_id: instanceId },
      { timeout: 60_000 }),

  /**
   * Schedule a tribe for destruction on every active server in the cluster.
   * The plugin's next purge sweep destroys the actors and logs them.
   */
  schedulePurge: (targetingTeam: number, reason: string = "manual") =>
    api.post<{
      targeting_team: number;
      scheduled_on:   string[];
      rows_inserted:  number;
      reason:         string;
    }>(
      `/arkmania/decay/pending/${targetingTeam}`,
      null,
      { params: { reason } },
    ),

  /**
   * Cancel a queued purge (DELETE rows from ARKM_decay_pending).  Pass a
   * server_key to limit the cancel to one server; omit to cancel the
   * pending entries everywhere.
   */
  cancelPurge: (targetingTeam: number, serverKey?: string) =>
    api.delete<{
      targeting_team: number;
      server_key:     string | null;
      rows_deleted:   number;
    }>(`/arkmania/decay/pending/${targetingTeam}`, {
      params: serverKey ? { server_key: serverKey } : undefined,
    }),

  /**
   * Send `ARKM.DM.Purge` over RCON to every active ARK instance (or the
   * single one identified by `instanceId`).  The plugin then walks
   * ARKM_decay_pending on each contacted server and destroys the
   * corresponding actors.
   */
  runPurge: (instanceId?: number) =>
    api.post<{
      instances_total:  number;
      instances_ok:     number;
      instances_failed: number;
      /** Reached, but the plugin replied "Purge abortita" (DB error, nothing destroyed). */
      instances_aborted: number;
      results:          Array<{
        instance_id:   number;
        instance_name: string | null;
        status:        string;
        aborted?:      boolean;
        exit_code?:    number;
        duration_ms?:  number;
        stdout_tail?:  string;
        stderr_tail?:  string;
        message?:      string;
      }>;
    }>(
      "/arkmania/decay/run-purge",
      null,
      { params: instanceId ? { instance_id: instanceId } : undefined, timeout: 120_000 },
    ),

  /** Schedule a single tribe AND immediately fire DM.Purge cluster-wide. */
  purgeTribe: (targetingTeam: number) =>
    api.post<{
      targeting_team:   number;
      scheduled_on:     string[];
      rows_inserted:    number;
      instances_total:  number;
      instances_ok:     number;
      instances_failed: number;
      /** Reached, but the plugin replied "Purge abortita" (DB error, nothing destroyed). */
      instances_aborted: number;
      results:          Array<{
        instance_id:   number;
        instance_name: string | null;
        status:        string;
        aborted?:      boolean;
        exit_code?:    number;
        message?:      string;
      }>;
    }>(`/arkmania/decay/purge-tribe/${targetingTeam}`, null, { timeout: 120_000 }),
};

// ---------------------------------------------------------------------------
// ArkMania — Bans
// ---------------------------------------------------------------------------

/** One row of `ARKM_bans`. */
export interface BanItem {
  id:          number;
  eos_id:      string;
  player_name: string | null;
  reason:      string;
  /** Panel username taken from the JWT, never from the client. */
  banned_by:   string;
  ban_time:    string | null;
  /** Null on a permanent ban. */
  expire_time: string | null;
  is_active:   boolean;
  unbanned_by: string | null;
  unban_time:  string | null;
}

export interface BansListResponse {
  /** Filtered and capped by `limit`. */
  bans:         BanItem[];
  /** Unfiltered counts: the list above cannot give the totals. */
  active_count: number;
  total_count:  number;
}

export const arkBansApi = {
  list: (params?: { active_only?: boolean; search?: string; limit?: number }) =>
    api.get<BansListResponse>("/arkmania/bans", { params }),
  get: (id: number) => api.get<BanItem>(`/arkmania/bans/${id}`),
  create: (data: {
    eos_id: string;
    player_name?: string;
    reason?: string;
    expire_time?: string;
  }) => api.post<{ created: boolean; eos_id: string }>("/arkmania/bans", data),
  // banned_by / unbanned_by are recorded server side from the JWT.
  unban: (id: number) =>
    api.put<{ unbanned: boolean; ban_id: number }>(`/arkmania/bans/${id}/unban`),
};

// ---------------------------------------------------------------------------
// ArkMania — Rare Dinos
// ---------------------------------------------------------------------------

/**
 * One entry of the rare-dino pool (`ARKM_rare_dinos`).
 *
 * Every stat bound is a wild-level override: `-1` means "leave this stat to
 * the game", which is why they are plain numbers and never null.
 */
export interface RareDinoRow {
  id:          number;
  /** `'*'` for every map. */
  map_name:    string;
  dino_bp:     string;
  enabled:     boolean;
  health_min:  number;  health_max:  number;
  stamina_min: number;  stamina_max: number;
  oxygen_min:  number;  oxygen_max:  number;
  food_min:    number;  food_max:    number;
  weight_min:  number;  weight_max:  number;
  melee_min:   number;  melee_max:   number;
  speed_min:   number;  speed_max:   number;
  extra:       string | null;
  /** Derived server side from the blueprint path, for display only. */
  display_name: string;
}

export const arkRareDinosApi = {
  list: (params?: { map_name?: string; enabled_only?: boolean }) =>
    api.get<{ dinos: RareDinoRow[]; count: number }>("/arkmania/rare-dinos", { params }),
  create: (data: unknown) => api.post("/arkmania/rare-dinos", data),
  update: (id: number, data: unknown) =>
    api.put(`/arkmania/rare-dinos/${id}`, data),
  delete: (id: number) => api.delete(`/arkmania/rare-dinos/${id}`),
  bulkUpdate: (dinos: unknown[], replaceAll = false) =>
    api.post("/arkmania/rare-dinos/bulk", dinos, {
      params: { replace_all: replaceAll },
    }),
  spawns: (params?: {
    limit?: number;
    event_type?: string;
    server_key?: string;
  }) => api.get("/arkmania/rare-dinos/spawns", { params }),
  /**
   * Truncate the spawn / kill event log table (ARKM_rare_spawns).
   * Does NOT touch the configured rare-dino pool (ARKM_rare_dinos).
   */
  clearSpawns: (params?: { server_key?: string; older_than_days?: number }) =>
    api.delete<{ deleted: number; scope: string }>(
      "/arkmania/rare-dinos/spawns",
      { params },
    ),
  generate: (params: {
    count?: number;
    map_name?: string;
    stat_preset?: string;
    exclude_existing?: boolean;
  }) => api.post<{
    generated: Record<string, unknown>[];
    count: number;
    available_dinos: number;
    excluded_existing: number;
  }>("/arkmania/rare-dinos/generate", params),
};

// ---------------------------------------------------------------------------
// ArkMania — Transfer Rules
// ---------------------------------------------------------------------------

/** One ServerRules.TypeRules entry: server types or '*', and a plugin level name. */
export interface TransferTypeRule {
  source: string;
  dest:   string;
  level:  string;
}

/** GET /arkmania/transfer-rules: the '*' rows of ServerRules.TypeRules + DefaultTransferLevel. */
export interface TransferPolicy {
  rules:         TransferTypeRule[];
  default_level: string;
  levels:        string[];
  server_types:  string[];
  /** Servers with their own override of these keys, which wins there. */
  overridden_on: string[];
}

export const arkTransferRulesApi = {
  get: () => api.get<TransferPolicy>("/arkmania/transfer-rules"),
  /** Replaces the whole policy. */
  save: (data: { rules: TransferTypeRule[]; default_level: string }) =>
    api.put<{ saved: boolean; rules: number }>("/arkmania/transfer-rules", data),
};

// ---------------------------------------------------------------------------
// ArkMania — Leaderboard
// ---------------------------------------------------------------------------

/** Cluster-wide totals of GET /arkmania/leaderboard. */
export interface LeaderboardOverview {
  total_players:          number;
  total_points:           number;
  total_kills_wild:       number;
  total_kills_enemy_dino: number;
  total_kills_player:     number;
  total_tames:            number;
  total_crafts:           number;
  total_deaths:           number;
  total_events:           number;
}

/** One ranked player (`ARKM_lb_scores`); `rank` is derived from the offset. */
export interface LeaderboardScoreRow {
  rank:              number;
  eos_id:            string;
  player_name:       string;
  server_type:       string;
  total_points:      number;
  kills_wild:        number;
  kills_enemy_dino:  number;
  kills_player:      number;
  tames:             number;
  crafts:            number;
  structs_destroyed: number;
  deaths:            number;
  last_event:        string | null;
}

/** One scoring event (`ARKM_lb_events`). */
export interface LeaderboardEventRow {
  id:           number;
  eos_id:       string;
  player_name:  string;
  event_type:   number;
  /** English label the backend derives from event_type; pages localise it. */
  event_label:  string;
  points:       number;
  target_class: string | null;
  target_name:  string | null;
  target_level: number;
  target_team:  number;
  server_key:   string;
  server_type:  string;
  created_at:   string | null;
}

export const arkLeaderboardApi = {
  overview: () => api.get<LeaderboardOverview>("/arkmania/leaderboard"),
  scores: (params?: {
    server_type?: string;
    sort_by?: string;
    limit?: number;
    offset?: number;
    search?: string;
  }) => api.get<{ scores: LeaderboardScoreRow[]; total: number }>(
    "/arkmania/leaderboard/scores", { params }),
  events: (params?: {
    server_type?: string;
    event_type?: number;
    eos_id?: string;
    limit?: number;
  }) => api.get<{ events: LeaderboardEventRow[]; count: number }>(
    "/arkmania/leaderboard/events", { params }),
  player: (eosId: string) => api.get(`/arkmania/leaderboard/player/${eosId}`),
  /**
   * Truncate the leaderboard tables (`ARKM_lb_scores` + `ARKM_lb_events`)
   * for a given server_type, or for everything when omitted.
   */
  clear: (server_type?: string) =>
    api.delete<{
      scores_deleted: number;
      events_deleted: number;
      scope:          string;
    }>("/arkmania/leaderboard/scores", {
      params: server_type ? { server_type } : undefined,
    }),
};

// ---------------------------------------------------------------------------
// Game config (INI editor)
// ---------------------------------------------------------------------------

export const gameConfigApi = {
  getDefinitions: () => api.get("/game-config/definitions"),
  loadConfig: (machineId: number, containerName: string) =>
    api.get(
      `/game-config/machines/${machineId}/containers/${containerName}/config`,
      { timeout: 60_000 }
    ),
  saveConfig: (machineId: number, containerName: string, data: unknown) =>
    api.post(
      `/game-config/machines/${machineId}/containers/${containerName}/config`,
      data,
      { timeout: 60_000 }
    ),
  saveRaw: (machineId: number, containerName: string, data: unknown) =>
    api.post(
      `/game-config/machines/${machineId}/containers/${containerName}/config/raw`,
      data,
      { timeout: 60_000 }
    ),
  saveStacks: (machineId: number, containerName: string, data: unknown) =>
    api.post(
      `/game-config/machines/${machineId}/containers/${containerName}/config/stacks`,
      data,
      { timeout: 60_000 }
    ),
  saveCrafting: (machineId: number, containerName: string, data: unknown) =>
    api.post(
      `/game-config/machines/${machineId}/containers/${containerName}/config/crafting`,
      data,
      { timeout: 60_000 }
    ),
  saveNpcReplacements: (machineId: number, containerName: string, data: unknown) =>
    api.post(
      `/game-config/machines/${machineId}/containers/${containerName}/config/npc-replacements`,
      data,
      { timeout: 60_000 }
    ),
  saveOverrideRaw: (machineId: number, containerName: string, data: unknown) =>
    api.post(
      `/game-config/machines/${machineId}/containers/${containerName}/config/override-raw`,
      data,
      { timeout: 60_000 }
    ),
};

// ---------------------------------------------------------------------------
// Discord (admin only — Phase 3)
// ---------------------------------------------------------------------------
//
// Mirrors `backend/app/api/routes/discord.py`.  All endpoints are gated by
// `Depends(require_admin)` server-side; the sidebar already hides the page
// for non-admin operators so the UI never reaches these calls.

/** /api/v1/discord/config response. */
export interface DiscordConfigStatus {
  client_id:           string;
  public_key:          string;
  guild_id:            string;
  redirect_uri:        string;
  has_client_secret:   boolean;
  has_bot_token:       boolean;
  oauth_ready:         boolean;
  bot_ready:           boolean;
  missing_for_oauth:   string[];
  missing_for_bot:     string[];
  admin_user_ids:      string[];
  operator_user_ids:   string[];
  viewer_user_ids:     string[];
  vip_role_id:         string;
  vip_sync_ready:      boolean;
}

/** Single per-player action row in a VipSyncReport. */
export interface VipSyncAction {
  discord_user_id: string;
  eos_id:          string;
  player_name:     string | null;
  action:          "assigned" | "removed" | "noop" | "error";
  detail:          string | null;
}

/** /api/v1/discord/sync-vip response (Phase 4 manual VIP reconciliation). */
export interface VipSyncReport {
  started_at_iso:    string;
  finished_at_iso:   string;
  duration_seconds:  number;
  role_id:           string;
  guild_id:          string;
  linked_total:      number;
  assigned_count:    number;
  removed_count:     number;
  noop_count:        number;
  error_count:       number;
  unmapped_with_vip: string[];
  // False when the guild member walk failed or hit its page cap:
  // unmapped_with_vip is then partial.
  member_scan_complete: boolean;
  member_scan_error:    string | null;
  actions:           VipSyncAction[];
}

/** Single row from /api/v1/discord/accounts. */
export interface DiscordAccount {
  discord_user_id:     string;
  discord_username:    string | null;
  discord_global_name: string | null;
  discord_avatar:      string | null;
  eos_id:              string | null;
  app_user_id:         number | null;
  app_user_username:   string | null;
  app_user_role:       string | null;
  linked_at:           string | null;
  last_sync_at:        string | null;
}

/** /api/v1/discord/accounts/guild-membership */
export interface DiscordAccountsMembership {
  /** Known accounts whose user is no longer in the guild. */
  not_in_guild: string[];
}

/** Single hit from /api/v1/discord/players/search?q= */
export interface DiscordPlayerSearchHit {
  eos_id:     string;
  name:       string | null;
  tribe_name: string | null;
}

export interface DiscordGuildInfo {
  id:                          string;
  name:                        string;
  icon:                        string | null;
  owner_id:                    string | null;
  approximate_member_count:    number | null;
  approximate_presence_count:  number | null;
}

export interface DiscordGuildRole {
  id:          string;
  name:        string;
  color:       number;
  position:    number;
  hoist:       boolean;
  managed:     boolean;
  mentionable: boolean;
}

export interface DiscordGuildMember {
  user_id:     string;
  username:    string | null;
  global_name: string | null;
  avatar:      string | null;
  nick:        string | null;
  roles:       string[];
  joined_at:   string | null;
}

/** Body shape for PUT /discord/config.  All fields optional. */
export interface DiscordConfigUpdate {
  client_id?:         string;
  client_secret?:     string;       // null/absent = keep, "" = clear, value = set
  bot_token?:         string;       // same semantics
  public_key?:        string;
  guild_id?:          string;
  redirect_uri?:      string;
  vip_role_id?:       string;
  admin_user_ids?:    string[];
  operator_user_ids?: string[];
  viewer_user_ids?:   string[];
}

export interface DiscordConfigUpdateResponse {
  updated_keys:     string[];
  restart_required: boolean;
  restart_hint:     string;
}

export const discordApi = {
  // -- Diagnostic + accounts --------------------------------------------------
  config:   () => api.get<DiscordConfigStatus>("/discord/config"),
  /**
   * Update the editable subset of DISCORD_* keys in the backend's .env
   * file.  Returns the list of keys actually touched + a restart hint
   * (the new values are NOT live until the service restarts).
   */
  updateConfig: (body: DiscordConfigUpdate) =>
    api.put<DiscordConfigUpdateResponse>("/discord/config", body),
  accounts: () => api.get<DiscordAccount[]>("/discord/accounts"),
  /**
   * Which known accounts left the guild.  Needs the bot; walks the guild
   * member list, so a large guild takes longer than the default timeout.
   */
  accountsMembership: () =>
    api.get<DiscordAccountsMembership>("/discord/accounts/guild-membership", {
      timeout: 120_000,
    }),
  /** Delete a known Discord identity with its links (admin). */
  deleteAccount: (discord_user_id: string) =>
    api.delete(`/discord/accounts/${discord_user_id}`),

  // -- Player search + EOS link ----------------------------------------------
  searchPlayers: (q: string, limit = 25) =>
    api.get<DiscordPlayerSearchHit[]>("/discord/players/search", {
      params: { q, limit },
    }),
  linkEos: (discord_user_id: string, eos_id: string) =>
    api.post<DiscordAccount>(
      `/discord/link-eos/${discord_user_id}`,
      { eos_id },
    ),
  unlinkEos: (discord_user_id: string) =>
    api.delete<DiscordAccount>(`/discord/link-eos/${discord_user_id}`),

  // -- AppUser link (already shipped in Phase 2; surfaced here for the UI) ---
  linkAppUser: (
    discord_user_id: string,
    body: { app_user_id?: number; app_user_username?: string },
  ) => api.post<DiscordAccount>(`/discord/link-app-user/${discord_user_id}`, body),
  unlinkAppUser: (discord_user_id: string) =>
    api.delete<DiscordAccount>(`/discord/link-app-user/${discord_user_id}`),

  // -- Bot guild operations --------------------------------------------------
  guildInfo:    () => api.get<DiscordGuildInfo>("/discord/guild/info"),
  guildRoles:   () => api.get<DiscordGuildRole[]>("/discord/guild/roles"),
  guildMembers: (params?: { limit?: number; after?: string }) =>
    api.get<DiscordGuildMember[]>("/discord/guild/members", { params }),

  assignRole: (user_id: string, role_id: string) =>
    api.put(`/discord/guild/members/${user_id}/roles/${role_id}`),
  removeRole: (user_id: string, role_id: string) =>
    api.delete(`/discord/guild/members/${user_id}/roles/${role_id}`),

  kickMember: (user_id: string) =>
    api.delete(`/discord/guild/members/${user_id}`),
  banMember:  (
    user_id: string,
    body: { reason?: string; delete_message_seconds?: number } = {},
  ) => api.put(`/discord/guild/bans/${user_id}`, body),
  unbanMember: (user_id: string) =>
    api.delete(`/discord/guild/bans/${user_id}`),

  dmUser: (user_id: string, content: string) =>
    api.post<{ channel_id: string; message_id: string | null }>(
      `/discord/dm/${user_id}`,
      { content },
    ),

  // -- VIP sync (Phase 4) ---------------------------------------------------
  /**
   * Manual VIP-role reconciliation.  Compares the panel/plugin DB's VIP
   * status with the Discord role state for every linked discord_account
   * and applies the diff.  Long-running for large guilds (one Discord
   * call per linked player) -- the UI shows a spinner while it walks.
   */
  syncVip: () => api.post<VipSyncReport>("/discord/sync-vip", undefined, {
    timeout: 300_000,
  }),

  // -- Generic role mapping CRUD + sync (Phase 7+) -------------------------
  listRoleMappings:   () =>
    api.get<RoleMapping[]>("/discord/role-mappings"),
  createRoleMapping:  (body: RoleMappingCreate) =>
    api.post<RoleMapping>("/discord/role-mappings", body),
  updateRoleMapping:  (id: number, body: Partial<RoleMappingCreate>) =>
    api.put<RoleMapping>(`/discord/role-mappings/${id}`, body),
  deleteRoleMapping:  (id: number) =>
    api.delete(`/discord/role-mappings/${id}`),
  /**
   * Generic Discord-role -> ARK-group reconciliation.  Walks every
   * active row in arkmaniagest_discord_role_map.  Same long-running
   * shape as syncVip().
   */
  syncRoles: () => api.post<RoleSyncReport>("/discord/sync-roles", undefined, {
    timeout: 300_000,
  }),
};

// ── Role-mapping types (Phase 7+) ───────────────────────────────────────────

export interface RoleMapping {
  id:                number;
  discord_role_id:   string;
  discord_role_name: string | null;
  ark_group_name:    string;
  is_active:         boolean;
  priority:          number;
  notes:             string | null;
  created_at:        string | null;
  updated_at:        string | null;
}

export interface RoleMappingCreate {
  discord_role_id:   string;
  discord_role_name?: string | null;
  ark_group_name:    string;
  is_active?:        boolean;
  priority?:         number;
  notes?:            string | null;
}

export interface RoleSyncAction {
  discord_user_id: string;
  eos_id:          string;
  player_name:     string | null;
  groups_added:    string[];
  groups_removed:  string[];
  detail:          string | null;
  error:           boolean;
}

export interface RoleSyncReport {
  started_at_iso:    string;
  finished_at_iso:   string;
  duration_seconds:  number;
  rules_total:       number;
  rules_active:      number;
  linked_total:      number;
  players_changed:   number;
  players_unchanged: number;
  error_count:       number;
  actions:           RoleSyncAction[];
}

// ---------------------------------------------------------------------------
// Player dashboard (Phase 6) -- /api/v1/me/* via the disc_session cookie
// ---------------------------------------------------------------------------
//
// These endpoints are NOT JWT-authenticated.  The disc_session cookie set
// by the Phase-2 OAuth callback identifies the Discord user; the backend
// then resolves the linked EOS_Id via discord_accounts.  Cookies travel
// automatically with same-origin requests, so we just call the endpoints.

export interface DashboardCharacter {
  eos_id:     string;
  name:       string | null;
  tribe_id:   number | null;
  tribe_name: string | null;
  last_login: string | null;
  permission_groups:        string[];
  timed_permission_groups:  Array<{ group: string; expires_at_iso: string | null; expired: boolean }>;
}

export interface DashboardShop {
  points:      number;
  total_spent: number;
  kits_raw:    string | null;
}

/**
 * Decay state of the player's tribe on ONE map.  Decay is per map: the
 * tribe on Ragnarok is a different targeting_team, with its own name and
 * its own timer, from the one on The Island.
 */
export interface DashboardDecayMap {
  server_key:          string | null;
  server_name:         string | null;
  map_name:            string | null;
  tribe_id:            number | null;
  tribe_name:          string | null;
  expire_at:           string | null;
  hours_left:          number | null;     // negative when expired
  status:              "safe" | "expiring" | "expired" | null;
  scheduled_for_purge: boolean;
  last_refresh_at:     string | null;
  last_refresh_name:   string | null;
  last_refresh_days:   number | null;
}

export interface DashboardDecay {
  has_tribe: boolean;
  /** Soonest deadline first; maps with no timer yet come last. */
  maps:      DashboardDecayMap[];
}

export interface DashboardDiscord {
  discord_user_id:     string;
  discord_username:    string | null;
  discord_global_name: string | null;
  discord_avatar:      string | null;
}

// ── Phase 7 enrichments ─────────────────────────────────────────────────────

export interface DashboardPresence {
  online_now:        boolean;
  server_key:        string | null;
  server_name:       string | null;
  map_name:          string | null;
  login_time_iso:    string | null;
  duration_minutes:  number | null;
}

export interface DashboardServerPulse {
  servers_online:        number;
  servers_total:         number;
  players_online_total:  number;
}

export interface DashboardLeaderboardScoreRow {
  server_type:        string | null;
  rank:               number | null;
  total_players:      number | null;
  total_points:       number;
  kills_wild:         number;
  kills_enemy_dino:   number;
  kills_player:       number;
  tames:              number;
  crafts:             number;
  structs_destroyed:  number;
  deaths:             number;
  last_event_iso:     string | null;
}

export interface DashboardLeaderboard {
  has_scores: boolean;
  scores:     DashboardLeaderboardScoreRow[];
}

export interface DashboardTribeMember {
  eos_id:           string;
  name:             string | null;
  is_self:          boolean;
  online_now:       boolean;
  last_login_iso:   string | null;
}

export interface DashboardTribe {
  has_tribe:   boolean;
  tribe_id:    number | null;
  tribe_name:  string | null;
  members:     DashboardTribeMember[];
}

export interface DashboardRareDinoEvent {
  id:           number;
  event_type:   string;
  dino_name:    string | null;
  dino_level:   number | null;
  server_key:   string | null;
  event_at_iso: string | null;
}

export interface DashboardRareDinos {
  kills_30d:  number;
  tames_30d:  number;
  recent:     DashboardRareDinoEvent[];
}

export interface DashboardActivityEvent {
  source:    "event_log" | "lb_event";
  kind:      string;
  points:    number | null;
  detail:    string | null;
  when_iso:  string | null;
  server_key:string | null;
}

export interface DashboardActivity {
  items: DashboardActivityEvent[];
}

export interface DashboardHome {
  id:          number;
  name:        string;
  x:           number | null;
  y:           number | null;
  z:           number | null;
  created_iso: string | null;
}

/**
 * The homes saved on one map.  `lat_*`/`lon_*` are the world settings the
 * game publishes for that map (`ARKM_map_calibration`); feed them to
 * `calibFromWorldSettings` to turn the stored world units into the GPS
 * lat/lon a player reads off the implant.  Null when the map publishes
 * nothing -- fall back to `DEFAULT_CALIBRATION`.
 */
export interface DashboardHomeGroup {
  server_key:  string | null;
  server_name: string | null;
  map_name:    string | null;
  lat_origin:  number | null;
  lat_scale:   number | null;
  lon_origin:  number | null;
  lon_scale:   number | null;
  entries:     DashboardHome[];
}

export interface DashboardHomes {
  groups: DashboardHomeGroup[];
  /** Raw `PlayerMap.MapCalibration` value; parse with `parseCalibOverrides`. */
  calibration_overrides: string | null;
}

export interface DashboardResponse {
  discord:     DashboardDiscord;
  character:   DashboardCharacter;
  shop:        DashboardShop;
  decay:       DashboardDecay;
  presence:    DashboardPresence;
  server_pulse:DashboardServerPulse;
  leaderboard: DashboardLeaderboard;
  tribe:       DashboardTribe;
  rare_dinos:  DashboardRareDinos;
  activity:    DashboardActivity;
  homes:       DashboardHomes;
}

/**
 * One self-service request (kick / rename) queued from the dashboard.
 * Rows live in the plugin DB and are processed by ARKM-Login on the
 * game servers; `status` moves pending -> done / rejected / expired /
 * superseded and `result` carries the plugin's outcome detail.
 */
export interface PlayerRequestRow {
  id:           number;
  action:       "kick" | "rename" | string;
  payload:      string;
  status:       string;
  result:       string;
  requested_at: string | null;
  processed_at: string | null;
}

export const meApi = {
  /**
   * Pull the combined character + shop + decay snapshot for the player
   * bound to the current Discord session.  Throws 401 when the
   * disc_session cookie is missing/expired, 403 when the Discord identity
   * has no linked EOS yet, 404 when the linked EOS is not present in the
   * live plugin DB.
   */
  dashboard: () => api.get<DashboardResponse>("/me/dashboard"),

  /**
   * Delete one of the caller's own saved teleport homes.  The backend
   * scopes the DELETE by the session's EOS id, so an id belonging to
   * another player answers 404 rather than deleting anything.
   */
  deleteHome: (homeId: number) =>
    api.delete<{ ok: boolean }>(`/me/homes/${homeId}`),

  /** Last 10 self-service requests of the caller, newest first. */
  requests: () => api.get<PlayerRequestRow[]>("/me/requests"),

  /**
   * Queue a kick of the caller's own character (stuck / ghost-session
   * recovery).  409 when not online, when a kick is already pending, or
   * when the ARKM-Login plugin on the servers predates the feature.
   */
  requestKick: () => api.post<{ ok: boolean }>("/me/requests/kick"),

  /**
   * Queue a character rename.  Authoritative validation (name filters +
   * cluster-wide uniqueness) runs in the plugin when the request is
   * applied — a rejection shows up in the request status.
   */
  requestRename: (newName: string) =>
    api.post<{ ok: boolean }>("/me/requests/rename", { new_name: newName }),

  /**
   * GDPR Art. 20 -- export every piece of personal data the panel stores
   * for the current Discord session, as JSON.  Works for unlinked
   * identities too (no EOS link required).
   */
  privacyExport: () => api.get<Record<string, unknown>>("/me/privacy/export"),

  /**
   * GDPR Art. 17 -- erase the Discord identity stored by the panel
   * (profile, encrypted OAuth tokens, player link) and clear the
   * session cookie.  The caller should reload to the login page after.
   */
  privacyDeleteAccount: () => api.delete<{ ok: boolean }>("/me/privacy/account"),
};

// ---------------------------------------------------------------------------
// Discord OAuth session (Phase 2 + 6)
// ---------------------------------------------------------------------------

export interface DiscordMeResponse {
  discord_user_id:     string;
  discord_username:    string | null;
  discord_global_name: string | null;
  discord_avatar:      string | null;
  eos_id:              string | null;
  linked_at:           string | null;
}

/** Discord-session-cookie probe and logout. */
export const discordAuthApi = {
  /** GET /auth/discord/me -- returns the Discord identity for this browser tab, or 401. */
  me:     () => api.get<DiscordMeResponse>("/auth/discord/me"),
  /** POST /auth/discord/logout -- clears the disc_session cookie server-side. */
  logout: () => api.post("/auth/discord/logout"),
};

// ---------------------------------------------------------------------------
// Marketplace (Phase 8) -- /api/v1/market/*
// ---------------------------------------------------------------------------
//
// Mixed-auth: browse / wallet / buy work via the disc_session cookie
// (player view); admin can pass `?for_eos=...` on the read endpoints.

export interface MarketDinoCard {
  species:      string | null;
  level:        number | null;
  display_name: string | null;
  stats:        string | null;     // e.g. "35,13,24,20,33,8,"
  gender:       string | null;     // "MALE" | "FEMALE"
  blueprint:    string | null;     // dino BP path (different from item BP)
  colors:       string[] | null;
}

export interface MarketListedItem {
  id:           number;
  blueprint:    string;
  quantity:     number;
  quality:      number;
  is_blueprint: boolean;
  durability:   number;
  rating:       number;
  price:        number;
  owner_eos_id: string;
  owner_name:   string | null;
  listed_at:    string | null;
  dino:         MarketDinoCard | null;
}

export interface MarketListedResponse {
  total: number;
  items: MarketListedItem[];
}

export interface MarketWallet {
  eos_id:  string;
  balance: number;
}

export interface MarketMyItem {
  id:           number;
  role:         "owner" | "buyer";
  blueprint:    string;
  quantity:     number;
  quality:      number;
  price:        number;
  status:       "draft" | "listed" | "sold" | "claimed";
  owner_eos_id: string;
  owner_name:   string | null;
  buyer_eos_id: string | null;
  buyer_name:   string | null;
  created_at:   string | null;
  listed_at:    string | null;
  sold_at:      string | null;
  claimed_at:   string | null;
  dino:         MarketDinoCard | null;
}

export interface MarketTransaction {
  id:               number;
  role:             "buyer" | "seller";
  item_id:          number;
  blueprint:        string | null;
  quantity:         number;
  price:            number;
  counterpart_eos:  string;
  counterpart_name: string | null;
  created_at:       string | null;
}

export interface MarketBuyResult {
  ok:             boolean;
  transaction_id: number;
  item_id:        number;
  price:          number;
  new_balance:    number;
}

export const marketApi = {
  /**
   * Browse listed items.  Public to any authenticated caller; query
   * params support pagination, blueprint search, seller filter, price
   * range, and sort.
   */
  listed: (params?: {
    limit?:     number;
    offset?:    number;
    blueprint?: string;
    seller?:    string;
    min_price?: number;
    max_price?: number;
    sort?:      "newest" | "price_asc" | "price_desc";
  }) => api.get<MarketListedResponse>("/market/listed", { params }),

  /** Wallet balance for the current player (auto-creates row at 0). */
  myWallet: (forEos?: string) => api.get<MarketWallet>("/market/me/wallet", {
    params: forEos ? { for_eos: forEos } : undefined,
  }),

  /** Items I own (every status) + items queued for me. */
  myItems: (forEos?: string) => api.get<MarketMyItem[]>("/market/me/items", {
    params: forEos ? { for_eos: forEos } : undefined,
  }),

  /** Last 100 transactions where I'm buyer or seller. */
  myTransactions: (forEos?: string) =>
    api.get<{ transactions: MarketTransaction[] }>("/market/me/transactions", {
      params: forEos ? { for_eos: forEos } : undefined,
    }),

  /** Owner: set price + flip from draft to listed. */
  listForSale: (itemId: number, price: number) =>
    api.post<MarketMyItem>(`/market/list/${itemId}`, { price }),

  /** Owner: cancel a listing (item returns via /compra). */
  cancel: (itemId: number) =>
    api.post<{ ok: boolean; item_id: number; hint: string }>(`/market/cancel/${itemId}`),

  /** Buy a listed item (atomic; debits wallet, credits seller). */
  buy: (itemId: number) =>
    api.post<MarketBuyResult>(`/market/buy/${itemId}`),

  // -- Admin --------------------------------------------------------------
  adminCredit: (body: { eos_id: string; amount: number; reason?: string }) =>
    api.post<{ ok: boolean; eos_id: string; new_balance: number }>(
      "/market/admin/wallet/credit", body,
    ),
  adminAudit: (params?: {
    limit?:   number;
    offset?:  number;
    actor?:   string;
    action?:  string;
    item_id?: number;
  }) => api.get<{
    items: Array<{
      id:           number;
      actor_eos_id: string | null;
      action:       string;
      item_id:      number | null;
      amount:       number | null;
      detail:       string | null;
      created_at:   string | null;
    }>
  }>("/market/admin/audit", { params }),
};

// ---------------------------------------------------------------------------
// SQL Console (admin only)
// ---------------------------------------------------------------------------

export type SqlDatabaseTarget = "panel" | "plugin";

/** Result of POST /sql/execute; a failed statement still answers 200. */
export interface SqlQueryResult {
  success:           boolean;
  query:             string;
  /** Empty for DML/DDL, which produce no result set. */
  columns:           string[];
  rows:              unknown[][];
  /** Rows returned (SELECT) or affected (DML). */
  row_count:         number;
  /** True when the server stopped at its cap (1000 rows / 8M chars). */
  truncated:         boolean;
  execution_time_ms: number;
  message:           string;
  error:             string | null;
}

/** One table of GET /sql/tables (from information_schema.TABLES). */
export interface SqlTableInfo {
  name:         string;
  engine:       string | null;
  /** InnoDB's estimate, not an exact count. */
  row_count:    number | null;
  data_size_kb: number | null;
  comment:      string | null;
}

/** One column of GET /sql/tables/{name}/schema. */
export interface SqlColumnInfo {
  name:           string;
  data_type:      string;
  is_nullable:    boolean;
  column_default: string | null;
  column_key:     string | null;
  extra:          string | null;
  comment:        string | null;
}

/**
 * The console must outlive the statement it sent.
 *
 * The backend caps a statement at 30 s (`_QUERY_TIMEOUT_SECONDS`) and spends
 * up to 10 s connecting before that clock even starts, so the shared 30 s
 * axios timeout raced it: a write that took ~29 s was committed server side
 * (autocommit) while the client aborted, and the operator re-ran a statement
 * that had already succeeded.  60 s clears both.
 */
const SQL_EXECUTE_TIMEOUT = 60_000;

/** Direct SQL query execution against one of the configured MariaDB databases. */
export const sqlConsoleApi = {
  /** Execute an arbitrary SQL query (SELECT, INSERT, UPDATE, DDL, etc.). */
  execute: (query: string, database: SqlDatabaseTarget = "panel") =>
    api.post<SqlQueryResult>("/sql/execute", { query, database },
      { timeout: SQL_EXECUTE_TIMEOUT }),

  /** List all tables in the target database with size information. */
  tables: (database: SqlDatabaseTarget = "panel") =>
    api.get<SqlTableInfo[]>("/sql/tables", { params: { database } }),

  /** Return column-level metadata for a specific table. */
  tableSchema: (tableName: string, database: SqlDatabaseTarget = "panel") =>
    api.get<SqlColumnInfo[]>(`/sql/tables/${tableName}/schema`, { params: { database } }),
};

// ─────────────────────────────────────────────────────────────────────────────
//  Audit log (NIS2 security trail, admin only)
// ─────────────────────────────────────────────────────────────────────────────

export interface AuditEntry {
  id: number;
  username: string | null;
  action: string;
  detail: string | null;
  ip_address: string | null;
  created_at: string | null;
}

export interface AuditPage {
  items: AuditEntry[];
  total: number;
}

export const auditApi = {
  /** Paginated audit entries, newest first, with optional filters. */
  list: (params: {
    action?: string;
    username?: string;
    limit?: number;
    offset?: number;
  } = {}) => api.get<AuditPage>("/audit", { params }),
};

export default api;
