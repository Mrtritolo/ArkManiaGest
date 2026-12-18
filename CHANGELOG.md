# Changelog

All notable changes to ArkManiaGest are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
and the project adheres to [Semantic Versioning](https://semver.org/).

---

## [4.26.1] - 2026-12-18

### Fixed

- **The player detail no longer shows "Survivor" as the registered character.**
  ARKM-Login read the character name mid-spawn, when the game still shows its
  default name, so most players were registered as "Survivor". A default name
  now reads as not registered, as ARKM-Login 6.2.3 treats it.

## [4.26.0] - 2026-12-18

### Added

- **Instance status follows the hosts on its own.** Every two minutes the panel
  probes every active instance, one SSH session per machine, and updates the
  status of the ones that changed. A server that came back without the panel
  (host reboot, Docker or Windows service restart after a crash, POK-manager run
  by hand) no longer stays "stopped" on the instances page, and the native
  memory watchdog now sees it. Instances with an action in progress are skipped,
  and an unreadable probe leaves the status as it was.

## [4.25.0] - 2026-12-15

### Changed

- **Deleting a character now deletes the player**, from the players page and
  from the Discord accounts alike: with the `.arkprofile` files go the rows in
  `Players`, `ArkShopPlayers`, `ARKM_players` and `ARKM_player_tribes`, and the
  link from the Discord account. Bans, mutes and the market, order and event
  history are kept. It works with no file left too.
- The rows are deleted only when every file was: otherwise the player stays in
  the list and the operation can be repeated.

## [4.24.2] - 2026-12-15

### Fixed

- **On/off switches sit next to their own label.** The switch was pushed to the
  far end of its column, against the next label, so the last one of a row looked
  like it had none (plugin configuration, server settings).

## [4.24.1] - 2026-12-15

### Changed

- **Discord accounts: deleting the character of a player who left also deletes
  the `ArkShopPlayers` row** (points and kits), even when no file is left. The
  points removed go in the audit log. The players page still keeps the row.

### Fixed

- **Decay: expired tribes with nothing left on the maps stayed listed forever.**
  After a purge that succeeded on every map, the panel drops the tribes expired
  for over 4 hours that the scan never queued.
- **Decay: tribes were queued on retired maps too.** No server ever consumed
  those rows, and they kept the "Now" button disabled. Tribes are now queued
  only on maps with a heartbeat in the last 30 days; the purge removes the rest.

## [4.24.0] - 2026-12-15

### Added

- **Discord accounts: clean up players who left.** On the row of an account
  marked "Left the server" with a linked player, two new buttons (admin):
  - **Purge tribes** queues the player's current tribe on each map in
    `ARKM_decay_pending`; the next DecayManager purge destroys it. A tribe
    with another member who is still in the guild, or has no linked Discord,
    is listed but never queued. The server checks again that the user left
    and is not online, and records the action in the audit log. New
    endpoints `GET` and `POST /discord/accounts/{id}/purge`.
  - **Delete character files** opens the same preview and typed confirmation
    as the players page.

### Removed

- **What was left of ServerForge**: the import on the SSH machines page, the
  `/sf` endpoints, the `SF_TOKEN` / `SF_BASE_URL` settings and the API docs.
  Machines already imported are kept.

## [4.23.0] - 2026-12-15

### Removed

- **ServerForge page and its menu entry.** The game servers no longer run
  under ServerForge, whose API reports both machines offline and every
  container stopped. The dashboard "Servers online" tile now opens the
  server registry. The machine import and the `/sf` endpoints are unchanged.

## [4.22.0] - 2026-12-15

### Added

- **Online players: Discord column.** Each connected player shows the same
  Discord chip as the players list; clicking it opens the direct-message
  dialog. Admins only, like the list: the linked accounts endpoint is
  admin-only, so for other roles the column is not shown.

## [4.21.0] - 2026-12-11

### Added

- **Container scan: servers run by ASAManager.** Besides
  `/gameadmin/containers`, the machine scan now also reads `/srv/asa/<name>/`
  (game root in the directory itself, Docker container named after it), so a
  server such as Dragontopia can be imported as an instance like any other.

## [4.20.0] - 2026-12-11

### Added

- **Decay: what runs on each map.** A "Decay per map" card lists every server
  the plugin knows (`ARKM_servers`, seen in the last 30 days) with its
  effective DecayManager settings -- tribe decay, auto purge, structure decay,
  unclaimed dino cleanup and its grace hours -- resolved as the plugin does
  (map override, else the `'*'` row, else the plugin default), plus the
  tribes queued and purged there in the last 7 days. A map with its own
  setting is labelled, and so is one with no panel instance, which the
  per-map commands need: a server outside `/gameadmin/containers` (such as
  Dragontopia) now shows up instead of being missing. The tribe expiry rules
  shared by every map (default days, group rules, online protection) are
  spelled out under the table. New endpoint `GET /arkmania/decay/maps`.

## [4.19.0] - 2026-12-05

### Added

- **Market: order queue with refunds.** A new "Order queue" tab, for panel
  users, lists the server shop orders of every player still waiting for
  `/ritiro`, failed deliveries first with their attempts and last error.
  An operator can refund one: the order becomes `refunded` and its price
  goes back to the player's ArkShop points. The row is locked while it is
  refunded, so the plugin cannot deliver it at the same time, and every
  refund is written to the audit log (`shop.order_refund`). The price on the
  row is pro-rata after a partial delivery (plugin 6.0.0), so a refund never
  pays back more than what is still owed.

### Fixed

- **Decay: an aborted purge is no longer reported as done.** When the
  plugin stops a purge on a database error (6.0.0: nothing destroyed, the
  tribes stay pending), its reply starts with "Purge abortita". The panel
  only counted the RCON calls that reached the server; "Run the purge" and
  "Purge now" now show an error with the number of servers that aborted,
  and the single-map purge shows the reply as an error.

---

## [4.18.0] - 2026-12-04

Alignment with the ARKM plugin suite 6.0.0.

### Changed

- **Transfer Rules edits what the plugin reads.** The page wrote
  `ARKM_transfer_rules`, a table no plugin reads, so its rules never applied.
  It now edits the global `ServerRules.TypeRules` and
  `ServerRules.DefaultTransferLevel` keys of `ARKM_config`: rules by server
  type (or any type), the default level, a note that the plugin reads them at
  server start, and a warning for servers with their own override.
- **Decay: "Cancel" on a pending purge works on every server.** It cancelled
  one map's row only, while scheduling queues the tribe on all of them. The
  dialog now says that a still-expired tribe is queued again by the next scan
  (Extend saves it) and that the purge runs from "Run the purge" or from the
  automatic purge when `Decay.AutoPurgeEnabled` is on.

### Added

- **Plugin config: per-server overrides can be removed.** In a server view
  the editor lists the keys that override the global value, each with
  "Back to global".
- **Players: the cluster character name.** The detail panel shows the
  survivor name `Login.BlockMultiCharacter` accepts for the player and can
  clear it. The cluster-wide character wipe clears it too, so the new
  survivor is not kicked.

### Fixed

- **Bans:** a new ban deactivates the player's other active bans and Unban
  works per player, like the plugin; two active rows kept a player out after
  an unban.
- **Leaderboard wipe** also clears `ARKM_lb_tribe_scores`, the totals the
  in-game tribe ranking reads; event types 8-14 get a label.
- **Plugin config:** keys with a lowercase module prefix (`decay.*` next to
  `Decay.*`) no longer make the module's save fail with 400, and an empty
  `[]` / `{}` value gets the validated JSON editor.
- **Market:** the hints name the real in-game commands (`/compra`, `/vendi`,
  `/vendibox`) instead of `/market claim` and `/market upload`; the
  marketplace contract doc is the plugin's current copy.

## [4.17.0] - 2026-11-02

### Added

- **Discord settings: accounts that left the server are flagged.** The
  Accounts tab checks every known Discord account against the guild member
  list and marks the ones no longer in it ("Left the server"), with a count
  above the table. The check needs the bot and the GUILD_MEMBERS intent;
  without them a warning says why and the table works as before.
- **Discord settings: delete a Discord account.** Every row of the Accounts
  tab has a delete action. It removes the stored identity with its OAuth
  tokens and its player and panel-user links, plus the auto-created
  `discord:<id>` panel user (the same scope as the self-service GDPR
  erasure); a panel user created by hand is only unlinked. The tokens are
  revoked at Discord on a best-effort basis and the delete is audited
  (`discord.account_delete`). The person can sign in with Discord again
  later as a new, unlinked account.

## [4.16.7] - 2026-10-30

### Fixed

- **SSH commands that wrote a lot to stderr hung until the 2-hour cap.**
  stdout was read to the end before stderr, and both share the channel's
  2 MB window, so a command that filled it with stderr first blocked
  forever. Both streams are now drained at the same time.
- **Sync names held a plugin-DB transaction open for the whole scan.** It
  read the Players table before walking every host over SSH, so one
  connection sat idle in a transaction for minutes and a server-side idle
  timeout lost the whole result. It now scans first, like the nightly job.
  A Players row with an empty EOS id no longer swallows unmatched profiles
  or, when NULL, fails the request.
- **Sync tribes gave up after 120 s** with axios' raw timeout text while
  the backend kept working. It now gets the same 25 minutes as Sync names,
  and a client timeout says the sync is still running.
- **Editing a player with an over-long name or permission string** answered
  500 (or, on a non-strict server, cut the last permission entry). It is a
  422 now, checked against the Players column sizes.
- **Discord settings: Refresh** blanked the tab, which threw away a
  half-typed role-mapping row and its last sync report. The tab stays on
  screen and the role mappings and guild roles reload in place.
- **Server instances imported from a container** always started as
  "stopped": the import read a status the scanner never sets.
- **Blueprints:** the "Other" category and the "item" type listed rows
  with no category or type that the filter could not select; options and
  filters now agree.
- **Public API:** a site backend listed in `PUBLIC_SERVER_IPS` shared one
  30 requests/minute budget among all its visitors. It is now limited by
  the panel-wide per-IP limit only.
- **Leaderboard API:** `total` counted players instead of rows, so it was
  short whenever a player had scores in both modes.
- **Instance action log:** the user id was never recorded (the token
  carries only the username). A user deleted while an action of theirs
  runs is recorded as no user instead of failing the action.
- **Backup:** the option files holding the DB passwords are removed even
  when the run is interrupted.

## [4.16.6] - 2026-10-29

### Fixed

- **The nightly backup never saved the plugin database.** MariaDB 11.4 and
  later clients require TLS by default and refuse a server without it.
  `backup.sh` threw the error away, so every run logged "partial backup"
  and shipped the panel database alone. `backup.sh` and `restore.sh` now
  connect without TLS, the way the panel itself does, and a failed dump
  prints the client's error in the backup log.

## [4.16.5] - 2026-10-29

### Fixed

- **The status probe marked running servers as missing.** It turned every
  Docker failure into `not-found`: a socket that denies the SSH user, a
  daemon that is down, Docker not installed. The instance was then stored
  as `missing`, and the action logged as a success. Only Docker's "No such
  object/container" means not-found now, not "no such file", which is also
  what a stopped daemon's missing socket says. Permission denied is retried
  with `sudo -n docker`, the way POK-manager runs Docker unless told
  otherwise. Any other failure fails the action with Docker's message and
  leaves the status alone. Warnings on stderr (sudo, Docker config) no
  longer spoil the state that is read back.
- **The container scan took "unreadable" for "empty".** When
  `/gameadmin/containers` (the only layout the scan reads) could not be
  listed, the scan reported success with 0 containers and replaced the
  stored map with an empty one. An unreadable directory is now an error
  that leaves the stored data alone. A directory that does not exist still
  clears it, since there is nothing left to point at. Hosts without that
  layout (POK, Windows) are reported as skipped with the reason, not as
  scanned, and Scan all no longer counts them as failures.
- **Copying a character to an unreachable host left an SSH session open.**
  The source session was closed only once both sides had connected, so
  every failed copy to a down or misconfigured destination left one open.
- **Players page.**
  - "Search maps" stayed busy, and ignored clicks, for the next player
    while the previous player's sweep ran.
  - After a cluster-wide character wipe, the player stayed in the list and
    in the panel, where every action answered 404. The list and counters
    reload now, and the panel closes when the Players row went with the
    files.
- **Server list: Enter on the Cancel button saved the row.** Enter saves
  an inline edit only from a text field now.

## [4.16.4] - 2026-10-29

### Fixed

- **Slow host operations were reported as failed while they kept running.**
  Several calls that do SSH work on the backend used axios' 30-second
  default: Hardening audit and apply, the character-file preview and wipe,
  the per-machine container scan (also behind Instances → Scan all), the
  container rescan and the instance status probe. The UI showed a timeout
  while the host finished the job, which invited a second click. They now
  wait as long as the work can take (3 to 10 minutes). Machine Test waits
  60 s, and the backend gives its `echo` 15 s on top of the 30 s connect
  timeout, so a dead or stuck host reports the real reason. Name sync waits
  up to 25 minutes, just under nginx's limit. If the panel still gives up
  first, it says the sync is still running on the server instead of
  reporting a failure that invites a second scan.
- **Retry buttons that did nothing, and errors that never cleared.**
  - ArkMania Config: when the module list failed, Retry only re-ran the
    module loader, which had no module to load. Retry now reloads whatever
    failed, the lists or the module, and never discards unsaved edits. A
    successful module load no longer hides that the server or
    permission-group list failed.
  - Rare dinos: a successful reload clears the error. A failed spawn-table
    clear shows a toast instead of an alert whose Retry reloaded the dino
    pool.
  - Event log: a successful reload clears the red banner. A failed purge
    shows a toast, so a reload can no longer clear it as if it had worked.
  - Market, Orders tab: Refresh and Retry report a failure instead of
    swallowing it (the background refresh stays quiet), and a successful
    refresh clears it.
- **Failures that looked like empty data.**
  - ArkShop: a shop, kit or sell list that failed to load showed as empty,
    or kept its rows from before a restore, which could then be saved back
    over the restored config. The list is now emptied and its tab says it
    failed, with Retry. New entries wait until it loads, because the
    duplicate-key check needs the stored keys.
  - Players: the KPI tiles stayed in their loading state forever when the
    stats call failed. They now read "not available".
  - Import missing players: an import the backend rolled back
    (`success: false`) was reported as done and emptied the list. It is
    reported as failed now, and on per-row errors the list stays for a
    retry.
- **Decay "Purge now" failed on almost every row.** Since 4.16.0 the backend
  refuses a per-tribe purge with 409 while other tribes are pending, because
  `ARKM.DM.Purge` would destroy them too, and on a live cluster the queue is
  rarely empty. The button is now unavailable in that case, and its tooltip
  says why.

## [4.16.3] - 2026-10-29

### Fixed

- **A host action could hang forever and take the panel down with it.**
  Remote commands ran with standard input left open and with no time limit.
  When the docker socket permissions looked wrong, POK-manager asked
  `[Y/n]` and waited for an answer that never came. The request hung, its
  worker thread stayed blocked for the life of the process, and the action
  row stayed `running`. Standard input is now always closed, so `read`
  gets an empty answer. POK's "directory has changed" prompt is the one
  where that is not harmless: POK saves the "no" for good, so the action
  is marked failed with the steps to answer it by hand. A command still
  running after `SSH_EXEC_TIMEOUT` (new `.env` setting, default 2 hours;
  2 minutes for the status probe) is cut off and the action fails, keeping
  what it printed. A 30-second keepalive notices a link that dies
  mid-command.
- **A few long SSH actions made login and other pages stop responding.**
  Every blocking call (SSH sessions, store reads, password hashing) ran on
  asyncio's default thread pool, which has 6 threads on a 2-vCPU host.
  Some hung or long host actions were enough to queue login behind them,
  while `/health` stayed green, so the health cron never restarted the
  panel. The pool now has 64 threads.
- **Actions interrupted by a restart stayed "running" forever.** The
  action row and the instance status are written only once the host
  command returns. A panel restart in between (self-update, the health cron,
  a crash) left the row `running` and the instance `starting` / `stopping` /
  `updating`. At boot, such rows are now closed as `failed` with a note, and
  the instances go to `error` until a status probe says otherwise.
- **A fresh install could not start.** SQLAlchemy 2.1 no longer installs
  `greenlet` unless asked to, and `sqlalchemy.ext.asyncio` cannot be
  imported without it. `requirements.txt` now asks for
  `sqlalchemy[asyncio]`. On upgrade, `server-update.sh` sees the changed
  requirements and reinstalls them.

## [4.16.2] - 2026-10-29

### Fixed

- **Players were renamed "Survivor" across the panel.** The name sync (the
  Players page button and the 04:30 cron) wrote the name of the most
  recently written `.arkprofile` to `Players.Giocatore`, and a character
  nobody has renamed carries the game's default name. One fresh character on
  another map was enough to replace a player's real name everywhere, and the
  cron did it again every night. The sync now takes the newest profile with
  a real character name. If every character still has a default name
  (`Survivor`, `Human`, `Umano`, `Humain`, `Человек`), it takes the account
  name, so the parser now reports the character name and `PlayerName`
  separately: a character named after the account is still a character
  name. Neither fallback replaces a real name already stored. Import-missing
  picks across all of an orphan's profiles the same way. The next sync
  repairs the rows already overwritten.
- **Several pages showed the name the plugin stored on the row instead of
  the player's name.** Online players and the Dashboard preferred
  `ARKM_players.player_name` over `Players.Giocatore`, the opposite of the
  Decay page. Leaderboard (admin and public), event log, bans, rare-dino
  kills, marketplace owner/buyer and the decay card of the player dashboard
  showed the plugin's copy as it was. They all show `Players.Giocatore` now
  (Decay already did), and fall back to the stored copy when it is empty or
  still a default name, which covers players a sync can no longer repair
  because they have no `.arkprofile` left. Searching the leaderboard, event
  log and bans also matches it.

## [4.16.1] - 2026-10-02

### Fixed

- **The public `/rare-dinos` endpoint returned rare dinos that were long
  gone.** A spawn counted as alive until a later KILLED, TAMED or DESPAWN
  event, but ARKM-RareDino keeps its active rares in memory, so a server
  restart or crash never logs the DESPAWN. On 2026-10-02 the endpoint
  returned 91 rares, some 7 days old, on maps that hold at most 5. A spawn
  now also has to be younger than the server's `RareDino.DespawnMinutes`
  (the server row overrides `'*'`, default 120, `0` means never) plus a
  5-minute grace, measured against the database's own `NOW()` because
  `event_time` is a naive local DATETIME. CLEAR events (`/puliscirari`) now
  end a spawn too.

## [4.16.0] - 2026-09-18

Audit of the whole repository, the fixes it produced, and a full UI refactor
onto a new design system.

### Changed — read before upgrading

- **Roles are enforced server side.** `viewer` is read-only, `operator` runs
  game operations, `admin` owns infrastructure, credentials and irreversible
  wipes. Until now the routers only required `viewer`, so a read-only account
  could ban players, stage decay purges, rewrite plugin and INI config, push
  ArkShop config to live servers, wipe the leaderboard, the event log and the
  blueprint catalogue, and read back SSH and ASA passwords. Accounts that
  relied on that will now get a 403: give them `operator`, or `admin` for
  machines, ServerForge settings, the SQL console, user management and the
  bulk wipes.
- **"Not configured" is 409, not 503, and upstream failures are 502.** A 503
  told the SPA the panel was down and logged the admin out; a Discord token
  rejection was forwarded as a 401 and did the same. The frontend only signs
  out on a 401 from a panel-JWT request now.
- **A demoted or deactivated admin loses access immediately.** Role checks read
  the stored role instead of the one frozen into the 24h JWT.
- **`ban` records the panel user.** `banned_by` / `unbanned_by` are taken from
  the JWT; the client-supplied field (default "Admin") is gone.
- **Native Windows instances must be re-provisioned** to pick up the corrected
  launch arguments, and a `"` in a map name, session name or password is now
  rejected with a 422 instead of silently truncating the command line.
- **Windows hosts:** the WinSW service definition is written as `WinSW.xml`.
  A host provisioned before this never had a service registered at all.
- **Release bundles keep `deploy/windows-native/harden.ps1`**, which the panel
  uploads at runtime. Installs made from an older bundle failed hardening with
  "script not found".

- **The nginx vhost is not updated by any update path.** After deploying,
  run `sudo bash /opt/arkmaniagest/deploy/render-nginx.sh` once: this release
  raises `proxy_read_timeout` on `/api/` from 120s to 1800s (long start /
  stop / update calls otherwise die with a 504 while the operation keeps
  running on the game host) and answers rate limiting with 429 instead of
  503, which the SPA reads as "panel down" and signs the admin out.
- **Deploy this release with `deploy/update-panel.{sh,ps1}`, not the in-UI
  updater.** The in-UI button runs the copy of `server-update.sh` already on
  the host, which is replaced by the update itself, so the first click would
  run the old script and skip the frontend dependency install. The button is
  correct again from the next release.

### Fixed

- Command injection on every game host through `eos_id`, container names and
  base paths, reachable by any logged-in account (`players`, `containers`,
  `scanner`, `player_transfer`).
- Stored XSS in the ban dialog (player name) and the blueprint import dialog
  (file name).
- "Purge tribe now" fired the queue-wide purge and destroyed every other
  pending tribe.
- The character wipe's blacklist matched as a glob, so one deletion could
  remove every character on the cluster.
- Session commits ran after the response was sent: a failed COMMIT was
  reported as success, and the UI's refetch could read the old row.
- INI saves dropped repeated sections, override lines their parser could not
  read, and crafting resources; an unreadable file was rewritten as empty.
- The SQL console audited only the first statement of a batch and nothing at
  all when a later one failed, and returned unbounded result sets.
- Points and market flows: a rolled-back purchase told the player they had
  been charged, crossing purchases could deadlock, and `/market/listed`
  exposed every seller's EOS id.
- Discord role sync stripped every managed group from users past the member
  walk's cap.
- Login timing and messages no longer reveal whether an account exists;
  bcrypt, SSH scans and plugin queries no longer block the event loop.
- The installer prefixed every password it collected with a newline, left
  secrets in `/tmp` and reported success after a failed setup call.
- Frontend: opening the Marketplace or the Discord tab could log the admin
  out; a late response could fill another player's panel and the next save
  wrote it back; typing in the market lost focus after one character.

### Added

- Design system "Ops Console": tokens for both themes (every text pair
  measured at 4.5:1, non-text at 3:1), 29 primitives and 4 hooks in
  `frontend/src/components/ui`, documented in
  `design-system/arkmaniagest/MASTER.md`, with `/uikit.html` rendering every
  primitive in every state.
- Self-hosted fonts (`@fontsource-variable`): no visitor IP reaches a font CDN
  and the nginx CSP no longer allows one.
- Pages load one chunk each: the entry bundle went from 880 kB to ~330 kB.
- Audit-log retention index and `deploy/migrations/006`.

## [4.15.0] - 2026-08-30

### Added

- **Native-Windows runtime.** Machines gain a `runtime` selector:
  `pok` (POK-manager + Docker, the ASA Windows binaries under Proton in
  a Linux container — on Linux directly or on Windows through WSL) or
  `native` (`ArkAscendedServer.exe` / `AsaApiLoader.exe` supervised by
  WinSW straight on Windows, with no Docker, WSL or Proton). Lifecycle,
  status, update and backup dispatch on it; the routes are unchanged,
  the branch lives in the executor. New `app/ssh/windows_native.py`
  holds every PowerShell builder as a pure function.
- **Shared installation with junctions on native hosts.** One SteamCMD
  tree per host serves every instance: `ShooterGame/Content` and
  `Engine` are NTFS junctions, only `ShooterGame/Binaries` is copied
  per instance because AsaApi writes its logs and loads its plugins
  from there. Roughly 20 GB saved per additional instance.
- **`deploy/windows-native/bootstrap.ps1`.** Idempotent host
  provisioning: SteamCMD, the shared ASA install, the MSVC 2019
  redistributable AsaApi requires, WinSW, the cluster directory, long
  path support, a Defender exclusion, and optionally Syncthing.
- **Windows hardening, script and panel.**
  `deploy/windows-native/harden.ps1` carries 22 controls across firewall,
  SSH, Windows services, network protocols, accounts and platform: it
  shrinks the inbound surface to the game ports plus administration,
  moves the ARK services off SYSTEM onto a restricted local account, and
  removes the standing footguns (SMBv1, LLMNR, NetBIOS, Print Spooler,
  Remote Registry, unprotected LSA). Audit is the default; `-Apply`
  fixes, and every fix is re-checked afterwards rather than trusted.
  `GET /machines/{id}/hardening` and `POST .../hardening/apply` (admin
  only) drive the same file: the panel uploads the copy that ships with
  it before each run, so the UI and the command line cannot drift. A
  `Hardening` page groups the controls by category with per-control
  selection.

  Lockout safety is layered, because applying this over the connection
  that administers the host is exactly how people lose a server. The
  five controls that can sever access are tagged `lockout` and are
  never applied without an explicit opt-in; on top of that
  `fw.default_deny` refuses to run unless an inbound SSH allow rule
  already exists, `ssh.no_password_auth` refuses unless a usable
  administrator key is installed, and the firewall rules default their
  allow-list to the address the current session came from.

  `svc.ark_least_privilege` deliberately does not restart the services
  it reconfigures: a running ARK server only writes its world on a
  graceful shutdown, so the new logon takes effect at the next restart
  from the panel instead of costing players their session.

- **Cluster sync page.** A `Cluster sync` entry renders the verdict per
  cluster and, per host, the directory ARK actually writes to, its file
  count, size and last write, plus whether a Syncthing daemon is
  covering that exact directory. Device IDs are shown with a copy
  button so pairing a new host does not need a shell. The probe also
  reports the specific misconfiguration that hides the problem:
  replicating one level off the cluster path.
- **Memory watchdog for native instances.** Docker enforces
  `mem_limit_mb` with a cgroup; Windows offers no equivalent a service
  can be launched under, so a leaking instance would grow until the
  whole host swapped. `app/services/native_watchdog.py` polls resident
  memory instead, and restarts an instance only after three consecutive
  samples above its threshold plus a 10% margin, at most one instance
  per pass. Off by default (`NATIVE_WATCHDOG_ENABLED`): when off it
  still polls and logs breaches, which is how you size the thresholds
  before letting it act.
- **Countdown restarts on native hosts.** POK broadcasts its countdown
  from inside the container; natively the panel owns the timer, so
  `POST /servers/{id}/restart?minutes=N` schedules a background task
  that announces the 30/15/10/5/3/1 minute marks over RCON and only
  then saves, exits and restarts. The request returns immediately, and
  `DELETE /servers/{id}/restart` cancels a pending countdown.
- **Provision action.** `POST /servers/{id}/provision` (and its button
  on the instances page, shown only for native instances) builds the
  instance tree, junctions, WinSW service and firewall rule. POK hosts
  reject it rather than silently doing nothing.
- **Cluster directory health.** `GET /cluster-sync` fingerprints the
  cluster directory on every host that runs part of a cluster and
  reports `ok` / `drift` / `stale` / `unknown`. ARK cluster transfers
  are files on disk, so when replication breaks nothing errors —
  uploads keep succeeding on the origin and silently never arrive.
  Machines gain `cluster_dir` and `cluster_sync_mode`. The panel does
  not replicate anything itself; it reports when the hosts stop
  agreeing.

- **Player dashboard: decay is now shown per map.** A cluster player has a
  separate tribe -- own name, own timer -- on every map they have played,
  and the card showed whichever one they happened to log into last. It now
  lists one block per map with the map name, the tribe name on that map, the
  absolute expiry date next to the countdown, the last refresh, and the purge
  flag. `/me/dashboard` returns `decay.maps[]`, soonest deadline first.
- **Player dashboard: one home card per map.** Saved `/sethome` points were a
  flat cluster-wide list; the limit is per map, so the map is now the card.
  Each home shows its position as the in-game GPS lat/lon rather than raw
  world units, converted with the same calibration chain the admin map page
  uses (operator override, then the world settings the game publishes, then
  the built-in table for official maps). A map with no calibration at all
  says so and shows honest world units instead of a plausible wrong GPS.

### Changed

- **RCON is spoken by the panel, over the SSH connection.** Instead of
  `docker exec` into the container to run POK-manager's
  `rcon_interface.sh` (or gorcon as a fallback), the backend now
  implements Source RCON in `app/ssh/rcon.py` and tunnels it through a
  `direct-tcpip` channel on the SSH transport it already holds. One
  implementation for both runtimes, no host-side binary to deploy, and
  the instance's RCON port never has to leave loopback. The password no
  longer reaches any command line.
- Docker-only instance columns (`container_name`, `image`,
  `pok_base_dir`) are now nullable; `install_dir` and `service_name`
  added for native instances. Migration
  `005_windows_native_runtime.sql`, mirrored in-place at boot.
- The instances page shows the WinSW service name where a native
  instance has no container name, and the update action refuses to run
  SteamCMD while any instance sharing the installation is still up --
  on Windows those files are locked, so the update would fail halfway
  and leave a partially rewritten tree.

- **Micro-labels are sentence case.** The letter-spaced small caps were the
  last of the previous identity: 18 stylesheet rules and 58 inline styles on
  labels, section titles and table headers now read as normal text, with the
  wide tracking gone (it existed to make caps legible and frays a lowercase
  word). Chips, badges, status pills and avatar initials keep their caps --
  they render raw API values (`running`, `item`) or a single letter, and
  lowercasing those would be wrong, not consistent.

- **The frontend type-checks clean.** `tsc --noEmit` went from 126 errors to
  zero, with no `any` and no `@ts-ignore`: every one was an API response left
  untyped, and each fix is the shape the backend actually returns
  (`BlueprintRow`, `ArkShopEntry`, `ArkShopGeneral`, `ArkShopMysql`,
  `ArkShopMessages`, `PluginVersionRow`, `PluginPushSummary`,
  `PluginDeployResult`, `ArkServerRow`, `SyncContainer`). `blueprintsApi.list`
  alone, typed `unknown[]`, accounted for a third of them.
- **Fixed: the ArkShop version table's Items and Kits columns were always
  empty.** `GET /<plugin>/versions` never returned `shop_items` or `kits`;
  the frontend typed those rows as a bag of unknowns, so nothing complained
  and the cells just rendered blank. The endpoint now counts them from the
  stored config, generically -- a plugin with no such section reports zero.
- Removed the `backdrop-filter` declarations left inert by the restyle
  (`--glass-blur` was 0): no visual effect, but each one still forced a
  compositing layer.

- **Accessibility pass over the whole panel.** Seven findings from a full
  review, all measured rather than eyeballed:
  - The 273 colour literals in the pages were theme-blind, so every status
    colour failed contrast on the light theme (1.79-3.45:1 against 4.5:1 AA).
    They are now tokens, and the tints they build are `color-mix()` instead
    of an alpha suffix concatenated onto a hex string -- which is what forced
    the hex-to-hex mapping in the first place. Dark rust also moved
    #d1614a -> #dd7460, which was 4.27:1 on its own tint.
  - Fourteen hand-rolled modals had no `role="dialog"`, no `aria-modal`, no
    focus trap, no focus restore and no Escape (handled once in the whole
    app). New `useModalA11y` hook, applied to all of them.
  - `<html lang>` was pinned to `it` on a bilingual app; it now follows the
    active language.
  - The focus ring was `--accent-glow` at 10% alpha: 1.17:1 against the
    background, where WCAG 1.4.11 asks 3:1. New `--focus-ring` token, plus a
    global `:focus-visible` rule -- the stylesheet removed the outline on 17
    field selectors and defined no replacement for buttons or links.
  - 105 icon-only buttons carry `aria-label` (was 7). `title` does supply an
    accessible name, but it is not announced reliably, never appears on
    touch, and lags behind on hover.
  - 31 inline border radii were still above the 4/6px scale the restyle set
    in CSS only.
  - Added a skip link: every page change meant tabbing the whole sidebar
    before reaching content.

- **Restyle: OrcaCtl's structure, ARK's colours.** The layout language is
  taken from orcactl.io -- solid panels instead of frosted glass, 4/6px
  corners instead of 11/18, one type family (Archivo + JetBrains Mono)
  instead of three, a filled primary button, no neon glow. Its palette is
  not: the panel is fern green and bark brown, with gradients kept inside
  the family (green -> olive -> amber are adjacent, so they ramp without
  going grey in the middle). Both themes redone; the light one is parchment,
  not clinical white. Variable *names* are unchanged, so every component
  inherited the new theme without being rewritten, and the 273 hardcoded
  colour literals across the pages were remapped hex-to-hex -- not to
  `var()`, because half the dashboard builds its tints by concatenating an
  alpha suffix onto the colour string.
- Fixed: a "readability" block at the foot of the stylesheet silently reset
  `--radius` to 11px, overriding the token layer at the top. Text size and
  sidebar width from that block are kept -- those are legibility decisions,
  not style ones.
- Fixed: links had never been styled and fell back to the browser's default
  blue.

- **Shop catalogue is categorised.** The catalogue had no categories: the
  ArkShop import wrote the *Permissions* string into `category`, so the
  subtitle under 52 of 55 tiles read "WL". Entries are now classified into
  six categories -- Bosses & Arenas, Armor, Dinos & Taming, Resources &
  Ingredients, Tools, Structures -- curated per item key in
  `SHOP_CATEGORIES` (web_shop.py), because the contents decide and the
  titles lie: "S.O.S Taming" ships a crossbow but is a taming kit. The shop
  grid is split into sections with a category filter row; an unmapped entry
  lands in "Other", which is visible and is the cue to add a line.
  `category` is now refreshed on re-import -- it was missing from the
  ON DUPLICATE KEY UPDATE list, so existing rows would have kept the old
  value forever. Applying it to a live install needs one click on
  "Importa" in the Shop tab.

- **Shop thumbnails are static files.** They used to be resolved at render
  time through a chain of guessed wiki page names; painting the catalogue
  fired ~50 concurrent requests at ark.wiki.gg, which answered 429 and left
  half the shop without a picture, and a dozen entries had no wiki page under
  any derivable name anyway (`[BOSS] Red-Handed` lives at *Lost King*). The
  new `deploy/maintainer/fetch-shop-thumbs.py` resolves and downloads all 53
  entries once, serially, with backoff, into
  `frontend/public/shop-thumbs/<item key>.png`. The runtime chain stays as a
  fallback for entries added after the last run.
- Dashboard time labels ("2h fa", "tra 3g", "scaduto da 4g 2h") went through
  i18n; they were hardcoded Italian and an EN player saw them untranslated.
  Same for the tribe roster's "(tu)" and the leaderboard rank line.

### Fixed

- **Every action on a Windows/WSL host was double-wrapped.** Each
  `exec_*` helper already wraps its command through the platform
  adapter, and `run_action` wrapped it a second time, producing
  `wsl.exe -- bash -c 'wsl.exe -- bash -c ...'`. Harmless on Linux,
  where the wrap is a no-op, which is why it went unnoticed. The
  command is now passed through verbatim, as its docstring always
  claimed.
- **The machines API silently dropped `runtime`, `cluster_dir` and
  `cluster_sync_mode`.** The columns and the form existed, but the
  Pydantic schema, `_machine_to_read` and both the INSERT and the
  update allow-list did not carry them, so a host could never actually
  be switched to the native runtime through the UI.
- **`SSHManager` had no `close()`, so every action leaked its
  connection.** `_run_remote_sync` called `ssh.close()` inside a bare
  `except`, so the `AttributeError` was swallowed and the session was
  never torn down. Added as an alias of `disconnect()`.
- **Shop thumbnails blanked out by wiki throttling.** `_fetch_from_wiki`
  treated every non-200 as "the wiki has no such image", so a throttled
  burst (429) or a 5xx wrote a 24h negative-cache marker over items that
  do have pictures. Rendering a full catalogue fires dozens of fetches at
  once, which is exactly when the wiki throttles. Transient failures now
  raise `TransientWikiError` and leave no marker, so the next render
  retries. Genuine 404/410 still negative-cache as before.
- **Item names that don't match their blueprint class.** Added wiki-name
  overrides for the Metal/Flak armour pieces (`Metal Boots` ->
  `Flak Boots`, and the other four), `Hazard Suit Helmet` ->
  `Hazard Suit Hat`, `Scuba Helmet Goggles` -> `SCUBA Mask`, and
  `Base X Small` -> `Basic Kibble`.

## [4.14.0] - 2026-08-30

### Changed

- **One currency everywhere: ArkShop points.** The player-to-player
  market now debits the buyer and credits the seller directly in
  `ArkShopPlayers.Points` — the same points the server shop, gene shop,
  egg forge and the in-game commands use. The separate
  `ARKM_market_wallets` ledger is retired (it never held a nonzero
  balance): no longer created nor read, the wallet endpoint and the
  admin credit endpoint now operate on ArkShop points, and the page
  header shows the single balance. The short-lived `/shop/points`
  endpoint and the dual-chip UI from 4.13.1 are gone; the purchase
  modal reads the one balance for every flow. Contract doc updated in
  both repositories.

## [4.13.1] - 2026-08-30

### Fixed

- **Purchase modal showed the wrong currency (always 0).** The panel
  handles two distinct balances: the player-market wallet
  (`ARKM_market_wallets`, filled by selling items) and the ArkShop
  points (`ArkShopPlayers.Points`) that the server shop, gene shop and
  egg forge actually charge. The modal always displayed the former.
  A new `GET /shop/points` endpoint exposes the ArkShop balance; each
  buy flow now hands the modal its own currency, and the page header
  shows both balances as labeled chips (shop / market) with tooltips.

## [4.13.0] - 2026-08-30

### Added

- **Dedicated purchase-confirmation modal.** Buying anywhere on the
  Market page (player market, server shop, gene shop, egg/embryo forge)
  now opens a panel-styled modal instead of the browser confirm: it
  shows the price, the current point balance and the balance after the
  purchase, refuses the purchase outright when points are short, and
  closes on backdrop click.

## [4.12.2] - 2026-08-30

### Changed

- Shop grids (items and genes) moved from 4 to 3 columns and thumbnails
  grew to 72 px: wider cards give the images room to read.

## [4.12.1] - 2026-08-30

### Fixed

- **Shop cards: bigger thumbnails and far fewer missing ones.** The
  entry image now walks a candidate chain (boss name, first pack line,
  entry blueprint, then the label itself) before falling back to the
  type icon, and the thumb grew from 44 to 64 px with a proportionally
  sized fallback icon.
- **Prices tab tables no longer clip.** The gene matrix lost its fixed
  max width (the Traits column was cut off) and the price inputs are
  wide enough for six-digit values.

## [4.12.0] - 2026-08-29

### Added

- **Admin price management tab on the Market page.** Two panel-owned
  price lists (new tables, migration 004): a **gene price matrix** by
  category and tier — it overrides the uniform costs the plugin
  republishes into `ARKM_gene_traits` at every boot, with empty cells
  falling back to the plugin price — and a **per-species price list**
  for the egg/embryo shops (price and enable flag per shop, per
  species).

### Changed

- **Egg/embryo shop pricing model** (supersedes the 4.11.0 parametric
  one before it ever shipped): the price is now per species from the
  admin list, the egg hatches at a **fixed level** (default 224,
  `WebShop.<Shop>.EggLevel`) and the wild stat points are **rolled
  server-side at purchase**, distributed randomly like a wild dino —
  one independent roll per egg. Colors, gender and gene traits stay as
  priced add-ons; trait prices follow the admin gene matrix everywhere
  (gene shop, egg forge).

## [4.11.0] - 2026-08-29

### Added

- **Fertilized-egg and embryo shops.** The Market page gains a forge tab
  where players configure a fertilized egg (or an embryo, for gestating
  species) — species, wild stat points, applied mutations, colors,
  gender and gene traits — and buy it with ArkShop points. Prices and
  limits are driven by `ARKM_config` (`WebShop.Egg.*` /
  `WebShop.Embryo.*`, editable from the Config Editor); trait prices
  reuse the gene-shop price list. The price is always recomputed
  server-side. Delivery happens in game via `/ritiro`
  (ARKM-Marketplace ≥ 7.5.0: the plugin derives the species' egg or
  embryo item from the dino class itself); the panel refuses the
  purchase with a clean 503 while the game servers are not updated,
  before any points are charged.

## [4.10.1] - 2026-08-29

### Fixed

- **Gene-shop species picker listed non-creatures.** The species list
  came straight from `ARKM_blueprints WHERE type='dino'`, and the type
  classifier tags anything under a `Dinos/` path as a dino — eggs,
  costumes, chibis included. The picker now applies the same
  official/S-variant creature filter as the rare-dino picker, plus a
  `Character_BP` path requirement that only real creature blueprints
  satisfy.

## [4.10.0] - 2026-08-29

### Added

- **Gene species in the web-shop buy flow.** Buying a gene trait now
  lets the player pick the dino species the trait reads as coming from;
  the choice is stored in the new `ARKM_shop_orders.gene_species`
  column (added guarded, only when the plugin-owned table exists) and
  the species list comes from the panel's own blueprint catalog — no
  hand-maintained list. An unresolvable path degrades to a scanner
  without species, never a failed sale.
- **Character tools on the player dashboard.** Players can now queue a
  **self-kick** of their own character (stuck / ghost-session recovery,
  only while online) and a **character rename** from the web dashboard.
  Requests land in `ARKM_player_requests` (plugin DB) and are validated
  and executed by ARKM-Login ≥ 7.4.0 on the game servers — within
  seconds while the player is online, or at the next login for renames;
  the card shows each request's status (queued / done / rejected).
  A panel deployed before the plugin answers 503 with a clear hint.
- **Server shop cards on a fixed 4-column grid** (items and genes tabs).

### Removed

- **Dead-code cleanup from an over-engineering audit** (~1,300 lines,
  8 dependencies). Backend: the never-wired MariaDB-instances feature
  (schema, ORM model, store helpers), the unused raw-SSH router
  (`/ssh/test-connection`, `/ssh/execute`, `/ssh/upload`) and the SCP
  upload/download methods with the `scp` dependency, three debug
  endpoints, the dead generated endpoints of the plugin config editor
  (`/config/reset`, `/section/*`, `/license`, …) with the
  `create_plugin_router` factory flattened into a plain module, and the
  unused `alembic`/`pyyaml`/`pytest`/`pytest-asyncio` requirements.
  Frontend: the legacy Tailwind/PostCSS pipeline (no component ever used
  it), ~90 verified-dead CSS selectors (−352 lines in index.css), five
  byte-identical `extractError` copies and eight date-format
  re-implementations consolidated into `src/utils/`, plus assorted dead
  exports (`sshApi`, `serversApi`, unused types).

## [4.9.0] - 2026-08-27

### Added

- **Saved teleport homes on the player dashboard.** The homes a player set
  with ARKM-Teleport now appear on their own dashboard — name, server, map
  and coordinates — and can be deleted from there. The delete is scoped by
  `eos_id` as well as `id`, so a guessed number cannot erase someone
  else's home; a row that is not yours answers 404 exactly like one that
  does not exist. No cache to invalidate: the plugin reads `ARKM_homes` on
  every `/home`, so the deletion takes effect in game immediately, even
  for a player who is online.

---

## [4.8.0] - 2026-08-27

### Changed

- **Bigger, roomier UI.** The panel was tuned tight: 10-11px labels, 8px
  corners, 26-34px controls, rows packed together. Dense is right for an
  admin panel, but this was below the point where density still helps.
  The root font size now drives everything — pages write their sizes in
  `rem`, so one number scales all of them together and keeps the ratios
  between title, body and label intact. Corners, control heights, card
  padding and the type hierarchy were raised to match: page titles are
  27px instead of 21px, stat values 30px, buttons comfortably past the
  24px web minimum for a click target.
- 17px and no more: several tables have fixed-pixel column widths that do
  not scale with the text, and past that point content starts touching the
  column edges.

---

## [4.7.2] - 2026-08-27

### Fixed

- **Buying threw a 500.** The order builder read `player.name`, an
  attribute `_PlayerSession` does not have — it carries the Discord names.
  No points were lost: the deduction and the insert share one transaction
  and the session rolls back on any exception, which the live balance
  confirmed. Nothing was charged and no order was created.
- **The refund guard did not cover the code that broke.** Points are
  deducted, then the order rows are built, then inserted — but only the
  insert was inside the `try`, so a failure in between escaped the branch
  that logs "charged but not queued" and relied on the session's own
  rollback to save it. Everything after the deduction is now inside the
  guard, and `HTTPException` is re-raised rather than rewritten into the
  generic charge-without-order message.

---

## [4.7.1] - 2026-08-27

### Fixed

- **Two silent failures on the server list.** The player map and the decay
  page both loaded their instance dropdown with `.catch(() => {})`. When
  that call failed the dropdown was simply empty and the page looked
  broken with nothing said — the exact shape of two bugs already hit this
  week (a 422 on the player limit, a 500 on a server enum). Both now
  surface the API's own message.
- **`/shop/catalog` documented itself as authenticated** while being a
  public route. The route is right — it has to serve both the panel JWT
  and a Discord-only player session, and it exposes no personal data — so
  the docstring was corrected rather than the code.

---

## [4.7.0] - 2026-08-27

### Changed

- **Liquid Glass surfaces.** The panel's chrome — sidebar, cards, stat tiles,
  dialogs, alerts, tabs, inputs, secondary buttons — is now a translucent
  material: a blurred, saturated backdrop, a lit top edge, and a soft
  shadow, in both themes. It is one layer appended to `index.css` and
  applied to the dozen surface classes everything else composes from, so no
  page component was touched.
- **Something to refract.** Blur over a flat colour produces nothing, so a
  fixed, very low ambient gradient sits behind the app. It is invisible on
  its own; it is what the glass picks up.
- **Glass on chrome, not on content.** Long text and tables keep solid
  backgrounds, and dropdowns stay fully opaque on purpose: translucency
  there is what once made the blueprint search list unreadable with the page
  text bleeding through. They take the system's border and shadow, not the
  material.

### Accessibility

- `prefers-reduced-transparency: reduce` turns every glass surface opaque
  and removes the ambient layer; `prefers-reduced-motion: reduce` collapses
  transitions and animations. Both are part of the material's definition,
  not an afterthought.

---

## [4.6.3] - 2026-08-27

### Added

- **Shop cards show what is inside.** A pack expands into its lines — icon,
  name, quantity, quality, BP flag — one pack open at a time, because a
  31-line taming kit would otherwise bury the grid. Closed by default,
  one click away, since buying without knowing the contents is not buying.
- **Images on the shop cards**, through the same cached wiki proxy the
  marketplace already uses. `[BOSS]` entries take the boss's own picture
  from its title rather than the first tribute needed to summon it;
  everything else takes the first line of the pack. Where the wiki has no
  page — mod items, non-standard names — the card falls back to an icon per
  type instead of a broken frame, so the grid stays aligned.

---

## [4.6.2] - 2026-08-27

### Fixed

- **The catalogue import silently imported nothing.** It read an ArkShop
  entry as if it had one top-level `Blueprint`, which is the shape of a
  *dino* entry. An *item* entry carries its contents in an `Items` list —
  even when that list has one line — so all 45 items fell into the
  "skipped" branch and the import reported success with 0 rows. The import
  now reads the real shape and keeps the whole list.
- **Bundles are delivered whole.** An ArkShop entry is a package, not an
  object: the desert cloth set is five pieces. A purchase now queues one
  order per line, so all five arrive with `/ritiro`, and the card says how
  many pieces the entry contains before you buy it.
- **`GET /shop/orders` returned 500.** It called `get_current_player` by
  hand, but that is a FastAPI dependency with its own injected session, so
  the session argument arrived as an unresolved `Depends` object. It is
  declared as a dependency now, like every other player route.

---

## [4.6.1] - 2026-08-27

### Fixed

- **The catalogue import had no button.** 4.6.0 shipped the route but no way
  to call it, so the shop said "an admin has to import the catalogue" with
  no import in sight. The button now sits in the shop tab itself — where you
  find out the window is empty — and only for admins.

---

## [4.6.0] - 2026-08-27

### Added

- **Buy from the web with in-game points.** The Market page now holds two
  distinct shops, separated in the tab bar because they are not the same
  thing: the player-to-player marketplace, where someone is selling, and
  the server shop, where ArkShop points buy from the server. The server
  shop has an items/dinos tab (imported from the ArkShop catalogue), a
  GeneShop tab, and a purchases tab that says what is still waiting.
- **Purchases are collected in game with `/ritiro`** (plugin 5.8.0+). The
  web cannot deliver: an item goes into an inventory, and an inventory
  only exists while the player is online. Points are deducted at purchase,
  conditionally (`WHERE Points >= n`), so two simultaneous buys cannot
  drive a balance negative; the order is queued right after, and the one
  case that can still go wrong — charged but not queued — is logged loudly
  because it is the only one where a player pays and gets nothing.
- **Dinos arrive in a cryopod**, not alive: buying from the web happens
  while standing still, and materialising a creature needs room, valid
  ground and some luck.
- **Genes arrive as an item** carrying the trait, the same way a cryopod
  carries a dino. Use it while aiming at or riding the creature.
- **Gene catalogue from the plugin.** The 52 traits live inside the DLL;
  GeneShop now publishes them to `ARKM_gene_traits` at boot, so the web
  window is the server's catalogue by construction rather than a copy that
  drifts on names and prices.

### Notes

- `command`-type ArkShop entries are deliberately not sellable from the
  web: they run arbitrary console commands defined in config, and behind a
  web button that means a panel session can run them on the server.
  Beacons, experience and engram unlocks are out of this first pass too.
- The items catalogue starts empty: an admin imports it from the ArkShop
  config (`POST /shop/admin/import-arkshop`), which is explicit on purpose
  so the web window is chosen rather than dumped.

---

## [4.5.2] - 2026-08-27

### Fixed

- **The detail toggle became unfindable.** Compacting the decay row into
  five bare icons took the one action operators use on nearly every row
  with it. The detail button keeps its label; the three plugin commands
  stay icon-only, each naming its target server in the tooltip.

### Changed

- **In-game coordinates on the player map.** The table, the tooltips and
  the selection panel now read `Lat / Lon` like the in-game GPS instead of
  raw world units. The world units are still there — in the tooltip, and
  in brackets next to the selection — because `cheat TPCoords` needs them,
  and they remain the only display on maps with no calibration.

---

## [4.5.1] - 2026-08-27

### Added

- **Scan from the row.** When a pending tribe has no snapshot yet, the
  detail panel now offers the scan right there and reloads itself when it
  finishes, instead of sending the operator up to the toolbar to work out
  which server that row belongs to.

### Changed

- **Row actions target their own map.** `targeting_team` is assigned per
  map, so the same number is a different tribe on a different server:
  firing RemoveStruct at whatever the toolbar happened to have selected
  could hit an unrelated tribe. Each row now resolves the instance serving
  its own map and every button names that server in its tooltip. Only a
  unique match auto-resolves — with two servers on one map the prefix
  cannot tell them apart, so those fall back to the toolbar choice.
- **Tidier row buttons**: five labelled buttons per row made the table
  unreadable; they are now an icon group with tooltips, the destructive
  ones marked in red and separated from the rest.

---

## [4.5.0] - 2026-08-27

### Added

- **Zoom and pan on the player map.** Scroll to zoom (up to 8x, anchored
  on the cursor), drag to pan, with buttons and a "fit whole map" reset.
  Zoom moves the SVG viewBox rather than scaling coordinates, so dots,
  labels and hit areas keep their pixel size while the terrain grows.
- **Calibration straight from the game.** The plugin (5.7.0+) reads
  `APrimalWorldSettings` at boot and publishes each map's GPS origin and
  scale to `ARKM_map_calibration`; the panel prefers those numbers over
  its built-in table. This is what finally calibrates mod maps, which no
  reference table covers. A hand-written `PlayerMap.MapCalibration`
  override still wins, for a map whose own settings are wrong.
- **Astraeos background**, plus an explicit note on maps that have no
  calibration yet, instead of a silently bare square.

### Changed

- **Fluorescent dots.** Over a photographic map the old muted palette was
  invisible: structures are now cyan, dinos magenta, characters hot pink
  (acid yellow when offline), each with a dark halo so they read over both
  pale coastline and dark interior.

### Fixed

- **Scans starved every layer but structures.** The player scan had a
  single 4000-object budget filled structures-first, so on a big base the
  dinos and characters were never collected — they simply did not exist on
  the map, with nothing saying so. Each layer now has its own budget
  (4000 / 2000 / 500) and the reply names every layer it truncated.
- **The background vanished when switching maps.** The object URL was
  revoked on dependency change, killing the image still on screen while
  the next one downloaded, and an untagged URL could paint the previous
  map's terrain under the new map's dots. The URL is now tagged with its
  map and revoked only when actually replaced.

---

## [4.4.0] - 2026-08-27

### Added

- **View filters, separate from the scan.** The player map and the decay
  detail table each get an explicit *Show* bar: structures, dinos and (on
  the map) characters can be hidden independently, with live counts and an
  "N of M shown" readout. Hiding a layer only changes what you look at —
  it never touches the snapshot — which is why the control sits apart from
  the per-layer scan buttons. On the map the filter moved out of the
  legend and into the toolbar, where it is visible before you scroll down.

### Fixed

- **The map background never appeared.** The image was fetched correctly
  (nginx logged 200s with the full JPEG), but the page's own CSP listed
  `img-src 'self' data: https://cdn.discordapp.com` — no `blob:`. The
  image comes from an authenticated route, so it cannot be a plain `<img
  src>`; it is fetched with the JWT and wrapped in an object URL, which
  the browser then silently refused to paint. `blob:` is now allowed:
  same-origin, unguessable, readable only by the page that made it.
- **The player list stopped at the first page.** The map's player selector
  asked for one page of 500 (the endpoint's hard per-request cap) and then
  showed only the first 60 of those. It now walks the pages and lists
  every player, with the search box for narrowing.

---

## [4.3.1] - 2026-08-27

### Fixed

- **Player map: both dropdowns are now sorted.** Players and servers came
  out in API order — registration order for servers, and for players
  whatever the list endpoint returned — which on a cluster this size
  meant hunting through the list. Both are sorted alphabetically by the
  label actually shown, with `localeCompare` so accented names land where
  an Italian reader expects them. The player list is sorted BEFORE the
  60-row cut, so the names shown are the first 60 alphabetically rather
  than an arbitrary slice that merely looks sorted; nameless accounts
  sink to the bottom.

---

## [4.3.0] - 2026-08-27

### Added

- **Decay manager: per-map command bar.** Every DecayManager command now
  runs against ONE server you pick from a dropdown, instead of the
  cluster-wide fan-out that `/run-purge` does: scan, purge, unclaimed-dino
  cleanup and config reload. Each tribe row also gets its own actions —
  extend the expiry by N days, wipe just the structures, wipe just the
  dinos — and the RCON reply is shown verbatim under the bar.
- **Single-object destruction.** Rows in the pending detail and on the
  player map can be destroyed one at a time, by actor instance name, with
  no radius involved: a 1 m radius would still catch neighbouring
  foundations and penned dinos. Requires plugin 5.5.0+, which records
  `actor_name` in its snapshots.
- **Real map backgrounds.** The player map draws its dots over the
  topographic image from ark.wiki.gg, fetched once and cached on disk
  (`$ARKM_DATA_DIR/map_images/`). Only shown for calibrated maps: over
  auto-fit bounds the image would put dots in convincingly wrong places.
  Mod maps have no image and render as before.
- **Player map: layer filter and per-layer scan.** Structures, dinos and
  characters can be shown or hidden independently — a base with a couple
  of thousand foundations buries the handful of dots that matter — and
  each layer can be re-scanned on its own. The plugin (5.6.0+) then wipes
  only that layer's snapshot, so refreshing dinos leaves the structure
  sweep, the slow part, untouched.

### Notes

- The panel keeps working against an older plugin: rows scanned before
  5.5.0 have no `actor_name` and simply show no single-destroy button,
  and a `kind` argument an older plugin ignores just scans everything.

---

## [4.2.4] - 2026-08-26

### Fixed

- **Player map selectors were empty.** The page asked for
  `GET /players?limit=1000`, but the endpoint caps `limit` at 500, so the
  request came back 422 and the player dropdown stayed empty — with no
  visible error, which made the whole page look broken. The page now
  requests 500 and surfaces the API message instead of swallowing it.

### Notes

- The 12 existing ASA-Manager containers of both game servers are now
  registered as panel instances, which is what the RCON-driven features
  dispatch to. `BobsMissions` is registered inactive: it is launched with
  `-ServerExecutable ArkAscendedServer.exe`, so it loads no AsaApi and no
  ARKM plugin, and every panel action targeting it would fail.
- Registration seeded `update_coordination_role` with a value outside the
  `MASTER`/`FOLLOWER` enum, which made `GET /servers` fail serialization
  with a 500; the rows were corrected in place.

---

## [4.2.3] - 2026-08-26

### Fixed

- **RCON now works on non-POK containers too.** 4.2.2 pointed every RCON
  call at POK-manager's `rcon_interface.sh`, which does not exist on the
  ASA-Manager image the live cluster actually runs — so the player map
  came up empty and every purge dispatch failed. `_rcon_command` now
  probes for the POK interface at run time and otherwise falls back to
  gorcon with explicit `-a host:port -p password`, using the port and
  decrypted admin password the panel already stores per instance. Both
  the password and the command travel through `docker exec` stdin, one
  line each, so neither appears in any process list; `printf '%s'` (not
  `%b`) keeps a backslash in either value intact. Verified live against
  `jdbskniuvm`.

---

## [4.2.2] - 2026-08-26

Realigned the POK-manager integration against upstream 2.1.81
(Acekorneya/Ark-Survival-Ascended-Server), refreshed in `reference/`.
Both fixes below are for calls that were failing outright, not cosmetics.

### Fixed

- **RCON never worked through the panel.** `_rcon_command` invoked a bare
  `rcon` binary inside the container. The POK image installs gorcon as
  **`rcon-cli`**, not `rcon`, and the supported entry point for an
  arbitrary command is `scripts/rcon_interface.sh -custom <cmd>` (which
  resolves host/port/password from the container env and retries). On
  other ASA images a bare `rcon` exists but then fails with
  `open rcon.yaml: no such file or directory`. Every RCON-driven feature
  — decay purge, purge-tribe, and the whole player-map suite — was
  affected. The payload still travels through `docker exec` stdin, so the
  injection-safety of the previous implementation is preserved.
- **Restart was rejected by POK-manager.** Since 2.x `-restart` takes the
  countdown FIRST (`-restart <minutes> <instance>`) and 2.1.81 hard-fails
  the old ordering with *"requires a timer in whole minutes before the
  instance name"*. `_pok_command` now emits the countdown, and
  `POST /servers/{id}/restart` accepts `?minutes=` (default 1, range
  0-60) so players get the in-game warning POK broadcasts before the
  verified save and stop.

### Changed

- Documented that `-update` is a shared-installation operation upstream:
  it ignores the instance name and refuses to replace files while any
  API-enabled instance runs, so the per-instance button is really a
  cluster-wide update trigger.

---

## [4.2.1] - 2026-08-26

### Added

- **Per-map GPS calibration for the player map.** The minimap now places
  dots at their true in-game GPS position (0..100 lat/lon) on calibrated
  maps, with GPS shown next to the UU coordinates of the selected point.
  Official maps ship with built-in calibration
  (`frontend/src/utils/mapCalibration.ts`); mod maps (Astraeos, Lost City,
  …) and corrections to a default are supplied at runtime via the
  `PlayerMap.MapCalibration` config key (server `*`), a JSON object keyed
  by `map_name` — no redeploy needed. Uncalibrated maps keep the auto-fit
  UU scatter, so nothing regresses when a map has no entry.

---

## [4.2.0] - 2026-08-26

Player map: targeted scan with spatial view and surgical admin actions.
Pairs with ARKM-DecayManager 5.4.0.

### Added

- **Player map page** (`/plugins/player-map`, admin only). Pick a player and
  a server instance, trigger the plugin's `ARKM.DM.PlayerScan` over RCON and
  see the snapshot on an auto-fit SVG minimap (north up, UU coordinates):
  where the player is (online character red, offline bodies orange), their
  structures (grey) and dinos (violet), backed by a full list with names,
  levels and coordinates. Click a point to select it, preview a radius, then:
  destroy the tribe's structures / dinos / everything within the radius
  (`ARKM.DM.DestroyRadius`, clamped 1..2000 m server-side, logged to
  decay_log/purge_detail with cryo blobs so dinos stay restorable), kill a
  single dino (1 m radius), or kill the player if online
  (`ARKM.DM.KillPlayer`, normal death with body and item cache). Every
  action re-scans so the map always shows the post-action truth.
  New endpoints: `POST /arkmania/decay/player-scan`,
  `GET /arkmania/decay/player-scan/{eos}`, `POST /arkmania/decay/destroy-radius`,
  `POST /arkmania/decay/kill-player` (all admin-gated).
- **Truncation banners.** Both the pending-detail expansion and the player
  map now surface the plugin's 4000-object snapshot cap with an explicit
  warning banner instead of letting a truncated list pass for a complete
  one (`truncated` flag on both read endpoints).

---

## [4.1.6] - 2026-08-26

Decay management upgrade, paired with ARKM-DecayManager 5.3.0.

### Added

- **Pre-purge object snapshot with coordinates.** The plugin's scan now
  writes a per-object snapshot of every flagged tribe (class, display name,
  custom name, owner, world coordinates, dino level) to `ARKM_scan_detail`.
  The pending tab gains a "Details" expansion per tribe that lists exactly
  what a purge would destroy and where, with a one-click copy of the
  matching `cheat TPCoords X Y Z` command for visual, in-game verification
  BEFORE pulling the trigger. Until now that detail only existed in
  `purge_detail` — i.e. after the destruction had already happened.
  New endpoint: `GET /arkmania/decay/pending/{team}/detail`.
- **"Last login" column in the pending list.** Most recent login of any
  member, across every map, highlighted when within 30 days. On 2026-08-26
  four tribes of active players sat in the purge queue with nothing on
  screen to give them away; this column is the guard-rail against
  repeating that.

---

## [4.1.5] - 2026-08-26

### Fixed

- **Two-letter character names were replaced by engine strings.** The name
  extractor swept the FStrings following the `PlayerCharacterName` marker and
  the sweep drops anything shorter than `_FSTRING_MIN_LEN` (3), so a character
  called `gg` was invisible and the *next* property name was returned instead:
  seven accounts on the live cluster were listed as `RawBoneModifiers` or
  `DynamicMaterialBytes`. The value is now read structurally from the
  `StrProperty` layout (`gg`, `Lo`, `Je`, `Cr`, `Ra`, `HP`, `KG` recovered).
- **Accented names fell back to the account name.** UE stores a non-ASCII
  FString with a negative length in UTF-16-LE; the first cut of the structural
  reader treated that as absent and dropped through to `PlayerName`, which
  would have rewritten `velvé` into `ParmaRick` and `Júlian` into `kekkogame6`.
  Both encodings are handled. Validated against all 509 `.arkprofile` files of
  the live cluster: 502 unchanged, 7 corrected, 0 regressions.

### Notes

- `Human` / `Umano` / `Humain` / `Человек` (51 accounts) are **not** parser
  errors: that is the real value of `PlayerCharacterName`, ARK's per-language
  default when the player never renamed the character. Whether the panel
  should prefer the account name for those is an open product decision.
- Players shown as `Sconosciuto` (7) have an empty name in the DB and **no**
  `.arkprofile` anywhere on the cluster, so no file-based scan can resolve them.

---

## [4.1.4] - 2026-08-26

### Fixed

- **The panel advertised version 3.5.5.** The sidebar rendered a hardcoded
  `V 3.5.5` string, so the UI kept naming a release from months earlier no
  matter what shipped, and `GET /settings/app-settings` fell back to the same
  literal when the `app_version` setting was unset. The version string is now
  derived, not copied: the frontend injects `package.json` at build time
  through a Vite `define`, and the backend reads a single `APP_VERSION`
  constant that `main.py` and the settings route share. The documented
  "version lives in three places" was in fact five.

### Changed

- `CLAUDE.md` versioning section updated to the two files that now actually
  carry the number (`backend/app/core/config.py`, `frontend/package.json`)
  plus the changelog entry.

---

## [4.1.3] - 2026-08-26

Bugfix release for the character/tribe name sync: the scan silently applied
a stale name, and the tribe parser never recovered a real tribe id.

### Fixed

- **Player name sync picked an arbitrary profile.** `scan_and_match_profiles`
  de-duplicated profiles by `file_id` ("first occurrence wins") before
  returning them. Since an `.arkprofile` is named after the EOS id, a player
  who owns one character per map had every replica but one dropped, so the
  route saw a single candidate, took the auto-update branch and never
  surfaced the multi-character case its own docstring described. Which name
  won depended on container ordering, not on recency — on the live cluster a
  player was pinned to a name from a profile five weeks old. The scan now
  returns every profile with its `mtime`, and both the API route and the cron
  job apply the most recently written one.
- **Cron sync-names had the same defect, independently.** `/public/cron/sync-names`
  keeps its own copy of the resolution logic and skipped every profile after
  the first via `seen_eos_ids`, so the scheduled job kept restoring the stale
  name even after a manual sync fixed it. It now accumulates the newest
  profile per EOS across all machines before writing.
- **Tribe id extraction returned a constant.** `find_tribe_id` scanned for the
  int32 after the `TribeID` marker stepping 4 bytes at a time, but the value
  sits 26 bytes past the marker — never on a 4-byte boundary — so the real id
  was unreachable and the first plausible integer was returned instead: 
  1886351952, i.e. `b"Trib"` decoded as int32, for every single tribe file.
  Harmless only because the caller prefers the numeric filename; a single
  non-numeric filename would have written that tribe's name onto an unrelated
  `targeting_team`. It now reads the verified offset and returns `None` rather
  than a guess (validated against all 359 `.arktribe` files of the live
  cluster: 359 correct, 0 wrong, 0 unresolved).
- **`sync-tribes` reported work it had not done.** SavedArks keeps `.arktribe`
  files for tribes the plugin tables no longer track — 537 of 896 on the live
  cluster. They were counted as `matched` and fired two `UPDATE`s each that
  always hit zero rows, so a scan that changed nothing looked like it had
  worked. They are now counted separately as `not_in_db` and skipped, with
  `already_current` split out from `matched`; 1074 pointless statements per
  run are gone.

### Notes

- Multiple distinct names for one EOS are no longer reported as `ambiguous`:
  the field stays in the response and `POST /players/sync-names/resolve` still
  exists, but the resolution modal in `PlayersPage` no longer opens.
- Tribes whose name is the in-game default (`Tribe of <player>`) have no
  `.arktribe` file at all — 159 on the live cluster — and cannot be synced
  from disk by design. The plugin keeps them current in `ARKM_player_tribes`.

---

## [4.1.2] - 2026-07-15

Maintenance release from a full project/DB audit: i18n debt cleared, audit
log finally viewable, container lifecycle fixes.

### Added

- **Audit Log viewer page** (`/settings/audit`, admin only). The NIS2
  audit trail written since 4.1.0 was queryable only via API; it now has
  a paginated, filterable UI (action/username filters) and a sidebar
  entry.
- **`missing` instance status.** The status probe used to map a Docker
  container that no longer exists (`not-found`) to `stopped`, making a
  deleted container indistinguishable from a stopped one. It now maps to
  the new `missing` status with its own badge and translations.

### Fixed

- **299 UI strings were untranslatable.** Whole namespaces (`discord.*`,
  `market.*`, player dashboard, PlayersPage bulk modals) existed only as
  inline `defaultValue` fallbacks — some hardcoded in Italian, shown to
  English users too. All keys are now materialized in both `en.json` and
  `it.json` and the inline defaults removed.
- **99 dead translation keys removed** from both locales (including the
  whole `containersPage` namespace left over from a removed page).
- **StatusBadge now uses i18n** (`machines.status.*`) instead of
  hardcoded English labels.
- **Three modals unreadable in dark mode** (Blueprints import dialog,
  PlayersPage bulk-permission and bulk-align modals) used the translucent
  `--bg-card` background; switched to the opaque popover surface.
- **Machine deletion hardening**: deleting a machine that still has
  server instances now returns a clear 409 instead of an unhandled
  IntegrityError (500), and the machine's entry is removed from the
  persisted `containers_map` so stale scan data no longer lingers.

### Notes

- Production DB cleanup performed alongside this release (stale panel
  tables removed from the plugin DB, orphan rows on dead server_keys
  purged, container map rescanned). Backups in
  `/root/db-cleanup-20260715/` on the panel host.

---

## [4.1.1] - 2026-07-06

Hotfix release: repairs three regressions introduced by the 4.0.0/4.1.0
hardening pass that could make the panel unusable.

### Fixed

- **Rate limiter no longer blocks legitimate users.** The strict auth
  limit (10/min) was compared against the shared per-IP counter that
  counts *all* traffic, so an active session (>10 API calls/min) that
  touched `/auth/me/password` or the Discord OAuth endpoints tripped a
  5-minute full-IP block. Auth endpoints now use a dedicated counter;
  brute-force protection on login is unchanged.
- **Failed audit-log INSERTs no longer break the business operation.**
  `audit_event` now runs inside a SAVEPOINT: if `arkmaniagest_audit_log`
  is missing (e.g. migration 003 not applied), login / user management /
  GDPR endpoints no longer return 500 via `PendingRollbackError`, and
  the caller's own uncommitted work is preserved.
- **`deploy/migrate-env.sh` works again.** The fence-insert used `close`
  as an awk variable name — a reserved awk builtin, fatal error — so new
  `.env` keys were never migrated past the first one on upgrade.
- **`deploy/update-panel.ps1` remote command no longer ships CRLF.** The
  here-string executed over ssh embedded `\r\n` (the `.ps1` is CRLF on
  disk), so remote bash failed with `set: invalid option` /
  `chmod: cannot access '/tmp/server-update.sh\r'`.

### Upgrade notes (from any pre-4.1.0 install)

- `PUBLIC_API_KEY` / `CRON_SECRET` no longer have publicly-known
  defaults: on first boot a fresh random value is generated into `.env`.
  External consumers of `/api/v1/public/*` (e.g. the public website)
  must be reconfigured with the new key, and server-to-server callers
  must have their IP listed in `PUBLIC_SERVER_IPS`.
- The new JWT `aud` claim forces a one-time re-login of every panel
  session after the upgrade.

## [4.1.0] - 2026-06-10

GDPR + NIS2 compliance release: data-subject self-service, security
audit trail, retention policy, and a published privacy notice.

### Added

- **Privacy policy page** at `/privacy` (IT + EN), reachable **before**
  login (GDPR Art. 13 notice) and linked from the login screen and the
  player dashboard.  Documents the data inventory, lawful bases,
  retention horizons, data-subject rights and the strictly-necessary
  cookie position.
- **GDPR self-service endpoints** under the Discord session (work for
  unlinked identities too):
  - `GET /api/v1/me/privacy/export` — JSON export of everything the
    panel stores about the caller (Art. 15/20).  Token ciphertexts are
    excluded by design; their existence/expiry is reported instead.
  - `DELETE /api/v1/me/privacy/account` — erases the Discord account
    row (profile, encrypted OAuth tokens, player link) plus the
    auto-provisioned `discord:<id>` stub user, and clears the session
    cookie (Art. 17).
  - Matching "Export my data" / "Delete my account" controls in the
    player dashboard footer.
- **Security audit trail** (NIS2): new panel table
  `arkmaniagest_audit_log` recording login success/failure (with
  source IP via the trusted-proxy-aware extractor), user
  create/update/delete, own-password changes, SQL-console executions
  (statement verb only — never the query body), first-run setup and
  GDPR requests.  Admin-only `GET /api/v1/audit` with action/username
  filters + pagination.  Migration: `deploy/migrations/003_audit_log.sql`.
- **Data-retention job**: `DATA_RETENTION_DAYS` (.env, default 365,
  0 = off) — a daily background task purges `arkmaniagest_audit_log`
  and `ARKM_instance_actions` rows older than the horizon.  Plugin-DB
  tables are never auto-purged (two-databases rule).
- **docs/COMPLIANCE.md**: GDPR + NIS2 mapping, data inventory,
  retention table, incident-response procedure (24 h / 72 h NIS2 and
  72 h GDPR notification clocks) and an operator checklist.

### Changed

- **Password policy hardened** (NIS2): every password-setting path now
  requires 12+ characters with at least one letter and one digit —
  including first-run setup, which previously accepted 6 characters.
  Existing passwords keep working; the rule applies on the next
  password change.  Setup wizard mirrors the rule client-side, and the
  IT/EN hints were updated.

### Fixed

- `tsconfig.node.json` was missing `composite: true`, which made
  `tsc --noEmit` fail on the project reference and silently masked
  every type error in the repo.  With the reference fixed, ~128
  pre-existing type errors surfaced and were resolved (proper
  interfaces for untyped JSON/API data in ArkShopPage, PlayersPage,
  BlueprintsPage, ArkManiaConfigPage, RareDinosPage; `LucideIcon`
  union for the sidebar's `NavIcon`; `src/vite-env.d.ts` for
  `import.meta.env` typing).  `npx tsc --noEmit` now passes clean.
- Stale `3.5.5` version literals in `schemas/settings.py` and the
  setup route now follow the release version.

---

## [4.0.0] - 2026-05-10

Major release driven by a top-to-bottom security + reliability audit.
Most changes are server-side hardening invisible to operators on the
happy path; a few break compatibility for credential-handling endpoints
and the install scripts (see **Breaking** below).

### Security

- **Marketplace cross-tenant read closed.**  `GET /market/me/wallet`,
  `/me/items` and `/me/transactions` accepted a `?for_eos=` override
  with no admin check, so any Discord-linked player could read another
  player's wallet balance, item inventory and transaction history just
  by guessing the EOS id.  The override now requires an admin panel
  JWT in the Authorization header; player sessions are restricted to
  their own EOS.
- **`PUBLIC_API_KEY` and `CRON_SECRET` no longer ship with hardcoded
  defaults.**  The repo previously committed real-looking values; any
  deployment that forgot to override them in `.env` was effectively
  unauthenticated for the public API and the cron sync hook.  Empty
  defaults plus auto-generation in `ensure_secrets()` (mirroring the
  existing `JWT_SECRET` / `FIELD_ENCRYPTION_KEY` flow) close the
  hole.  Existing deployments are auto-migrated on first boot of 4.0.
- **RCON command injection fixed.**  `/servers/{id}/rcon` previously
  escaped only single quotes inside the user-controlled RCON string
  before dropping it into a double-quoted bash invocation.  The new
  implementation pipes the payload through stdin so no shell
  metacharacter is re-evaluated, and rejects embedded newlines.
- **Path traversal hardening on remote-file helpers.**  The container
  browse endpoint and every `read_remote_file` / `write_remote_file` /
  `backup_remote_file` call now go through `shlex.quote`, plus an
  explicit reject-list for shell metacharacters in `sub_path`.  This
  also closes a latent attack-against-the-panel vector where a
  malicious filename on a managed game host could break out of the
  scanner's quoting.
- **`/settings/database/test` is no longer unauthenticated after
  setup.**  It was usable as an unauthenticated internal port-scanner
  with timing-distinguishable error messages; it now requires an
  admin JWT once at least one panel user exists, and returns a
  generic "Connection failed" instead of echoing the raw exception
  text (the operator still sees the real reason in the backend log).
- **JWT audience claim enforced.**  Panel-issued tokens carry
  `aud=arkmaniagest-panel` and `decode_token` validates it.  This
  prevents a stolen Discord OAuth-state cookie / session cookie
  (signed with the same `JWT_SECRET` but different `aud`) from being
  replayed as a panel Bearer token.
- **Self-update install lock + concurrency guard.**  Two parallel
  admin POSTs against `/system-update/install` previously raced on
  the tarball path and forked two `server-update.sh` processes.  An
  `asyncio.Lock` plus a status-state check now reject the second
  caller with HTTP 409 instead.
- **Last-admin guard extended to `PUT /users/{id}`.**  An admin can
  no longer demote / deactivate themselves nor reduce the panel to
  zero active admins via the update endpoint (the delete endpoint
  already had this guard; the update endpoint did not).
- **Constant-time comparison for `PUBLIC_API_KEY` / `CRON_SECRET`.**
  Both checks now use `hmac.compare_digest`.  Previously: short-circuit
  `!=`, mountable as a timing oracle.
- **Rate-limit auth-path detection switched to an explicit allowlist.**
  The substring match was too narrow (missed `/auth/me/password`,
  Discord OAuth callback) and could be fooled by future paths that
  happen to contain `/auth/login` as a substring.
- **`TRUSTED_PROXY_IPS` now configurable from `.env`.**  Behind a
  remote reverse proxy the panel previously saw every request as
  127.0.0.1 (because only loopback was trusted), making the rate
  limiter and `ALLOWED_IPS` whitelist effectively no-ops.  Operators
  with an off-host nginx / load-balancer must now list its IPs in
  `TRUSTED_PROXY_IPS=10.0.0.1,10.0.0.2`.

### Fixed

- **Global exception handler no longer swallows `HTTPException`.**
  Well-formed 401/403/404/409 from route code reached the catch-all
  handler in some edge cases (background tasks, dependency unwind)
  and became opaque 500s.  The handler now re-raises any
  `StarletteHTTPException` so the default handler picks it up.
- **Production no longer leaks the exception class name and message
  to the client.**  SQLAlchemy / paramiko / OS errors echoed table
  names, hostnames, key paths and absolute filesystem paths in the
  body.  In production we now return `{"detail": "Internal server
  error.", "error_id": "<uuid12>"}` and log the traceback server-side
  keyed by the same `error_id`; the verbose form is preserved when
  `DEBUG=True` in `.env`.
- **`/auth/me` 401 race during boot.**  When the stored panel JWT
  was expired, the global axios interceptor and the App.tsx
  `checkStatus` probe both raced to set `authState`, sometimes
  flashing the login overlay before the Discord-session probe had
  a chance to resolve.  `/auth/me` is now in the 401-exempt list so
  App.tsx is the single source of truth during boot.
- **`authState === "player"` had no `<Routes>` block.**  Discord-only
  players landing on any URL other than `/` saw the dashboard but
  with a misleading address bar, and could not navigate to
  `/market`.  Player branch now mounts a `<Routes>` with
  `/market` + a `*` fallback to the dashboard.
- **Self-updater sudoers regex was a literal substring match.**
  ``"user .* is not allowed" in stderr`` could never match any real
  sudo error.  Replaced with `re.search(r"user \S+ is not allowed",
  …)`.
- **Lifespan no longer crashes the boot when the panel DB is
  unreachable.**  `create_app_tables()` is now wrapped in a try/except
  so the operator can still hit `/health`, see the warning in the
  log and reach the database-test endpoint instead of staring at a
  dead service.
- **Migration 002 (`os_type` / `wsl_distro` on
  `arkmaniagest_machines`) auto-applied at boot.**  Previously the
  ALTER lived only in `deploy/migrations/002_*.sql`; operators
  upgrading via `update-panel.{sh,ps1}` who forgot to run it manually
  saw `Unknown column` errors on the first SSH-machine query.
- **CSS popover regression: `.as-dialog` and `.bp-search-dropdown`
  switched from `--bg-card` to `--bg-popover`.**  Two floating
  surfaces missed in the 3.5.5 sweep -- the ArkShop edit dialog
  and the blueprint search dropdown -- were still painting against
  the translucent card background.
- **`ServerForgePage`: post-action `setTimeout` is now cleared on
  unmount.**  Previously the 3-second delayed `loadAll(true)` could
  fire after the user navigated away, calling state setters on a
  dead component.

### Changed

- **Polling pages pause while the tab is hidden.**  `DashboardPage`,
  `OnlinePlayersPage` and `ServerForgePage` now check
  `document.hidden` before each tick and refresh once on
  `visibilitychange`.  Long-lived admin tabs no longer burn ~120
  background XHRs an hour each.
- **Password minimum length raised from 6 to 12 chars** for new
  account creation, password change and admin user updates.  Login
  for existing accounts is unaffected.
- **`backup.sh` actually backs up the data now.**  Previously it
  archived `.env` + nginx config + an SSL domain list and called
  it a backup.  The script now `mysqldump`s the panel DB and (when
  configured separately) the plugin DB, includes `backend/data/`,
  uses a `defaults-extra-file` so the password never reaches `ps`,
  takes a `flock` to serialise concurrent invocations, and writes
  the resulting tarball with mode 0600.
- **`full-deploy.sh` no longer wipes the operator's UFW rules on
  every redeploy.**  The unconditional `ufw --force reset` was
  destroying any operator-added rules (custom monitoring ports,
  extra ARK ports, IP allowlists) on every rerun.  We now skip the
  reset when UFW is already active and just ensure the required
  rules exist.
- **`setup-cron.sh` writes a fenced `/etc/cron.d/arkmaniagest`
  block** instead of editing the root user's crontab with a fragile
  `grep -v arkmaniagest` filter.  The new layout is atomic, rerun
  safe, and removes the duplication with `full-deploy.sh` (which
  was installing the same entries in parallel, doubling the backup
  schedule and the health watchdog).  Legacy entries in the user
  crontab are stripped automatically on first run.
- **`migrate-env.sh` uses a fenced "appended keys" block.**
  Previously each upgrade appended a new `# --- Added by … ---`
  banner; live `.env` files now collect every migrated key inside
  the same fence.
- **`cron-sync-names.sh` URL-encodes `CRON_SECRET`** before putting
  it in the query string -- a base64 secret containing `+` / `&` /
  `#` previously truncated or got re-decoded server-side.

### Breaking

- **`PUBLIC_API_KEY` / `CRON_SECRET` empty defaults.**  Existing
  deployments running `4.0.0` for the first time will have these
  auto-generated on boot if missing.  Any external website / cron
  job that hardcoded the previous defaults
  (`ark_pub_7f3a9c2e1b5d4f8a6e0c3b7d9a1f5e2c` /
  `ark_cron_x9k4m2v7j8f1q3n6w5p0r`) MUST be updated to read the new
  values from the post-upgrade `.env`.
- **`TRUSTED_PROXY_IPS=` required when behind an off-host reverse
  proxy.**  Deployments where panel and nginx live on different
  hosts must list the proxy IPs in `.env`, otherwise the rate
  limiter and `ALLOWED_IPS` see every request as 127.0.0.1.
- **Admin password minimum length is now 12 characters** for new
  accounts and password changes.  Existing logins are unaffected,
  but next time an admin rotates their password they will need a
  longer one.
- **Generic 500 body in production.**  External monitors that
  parsed `{"detail": "<ClassName>: <message>"}` must switch to
  parsing `{"detail": "Internal server error.", "error_id": "..."}`
  and rely on the backend log for diagnostics.

### Known limitations (deliberately not addressed in 4.0)

- **SSH `AutoAddPolicy`**: every connection still trusts the
  remote host key on first sight (paramiko default).  A proper fix
  needs UI for fingerprint approval per machine.  Tracked separately.
- **Sync DB calls inside async handlers** (`get_machine_sync` &
  friends in `players.py`, `containers.py`, `servers.py`): each
  one blocks the FastAPI worker for the duration.  Refactor planned
  but skipped here to keep 4.0 surgical.
- **Discord access-token refresh**: `dc_client.refresh_token` exists
  but has no callers.  No flow currently needs a long-lived Discord
  bearer; if one lands, this gap must be filled.

---

## [3.5.5] - 2026-04-27

UI fix: floating dropdowns and modal panels were unreadable because
they inherited the translucent `--bg-card` background.  Introduces
a dedicated `--bg-popover` variable + theme-aware alias defaults so
every overlay paints against a solid colour on both themes.

### Fixed

- **Rare-dinos blueprint dropdown** rendered illegible on both
  themes because the dropdown used `var(--bg-card)`, which on the
  dark theme is `rgba(255,255,255,0.03)` -- a 3% white wash designed
  for static cards sitting on the dark page background.  As a
  floating overlay over the form fields below, the bleed-through
  made the suggestion list unreadable.

- **PlayersPage column-filter popup** (Excel-style filter on
  Tribe / Groups / Timed-Active / Timed-Expired): same root cause,
  same fix.

- **'Nuovo Ban' modal**, **'Nuovo dino raro' modal**: same.  The
  modal panels now paint against an opaque background so the text
  inside stays legible regardless of what was underneath the
  overlay.

- **Discord tabs popovers** (member role picker etc.) were rendering
  with a hardcoded white fallback (`var(--surface, #fff)`), which
  forced bright white on the dark theme.  The new `--surface`
  alias points at `--bg-popover` for both themes so they pick up
  the correct surface colour without code changes.

### Internal

- New CSS variable `--bg-popover`: solid background for floating
  overlays.
    * dark : `#0f1410`
    * light: `#ffffff`
- New aliases `--surface` and `--text` (point at `--bg-popover`
  and `--text-primary`) so legacy fallbacks like
  `var(--surface, #fff)` and `var(--text)` resolve to the right
  theme-aware colours instead of dropping to bright white / system
  defaults.
- The translucent `--bg-card` is preserved for static surfaces
  (stats panels, list rows) where it gives the panel its signature
  look against the dark page background.  This patch only flips
  the FLOATING surfaces.

---
## [3.5.4] - 2026-04-27

Two visual refinements to the cryopod marketplace cards.

### Changed

- **Cryopod thumbnail now shows the DINO**, not the empty cryopod's
  grey icon.  When the panel parses out the dino's species from the
  cryopod blob, the image header fetches `Moschops.png` (or `Rex.png`,
  etc.) from the ARK wiki instead of the cryopod item's image.

  Same on-disk cache (`backend/data/market_thumbs/<species>.png`)
  with the same 1-year browser cache header, so the very first dino
  costs a wiki round-trip and every subsequent card hits local disk
  instantly.

- **Gender chip** on the cryopod card is now a 36px circular badge
  with a soft drop-shadow and a thin white outline so the symbol
  reads at a glance from across the listings grid -- previously it
  was a tiny chip the operator had to squint at.  Pink for FEMALE,
  blue for MALE; unchanged visual language.

### Internal

- `ItemImage` gains an optional `nameOverride` prop so any caller
  can route the thumbnail through the local cache for a different
  wiki page than the blueprint would derive.  Useful for the
  cryopod-shows-dino case here, and any future "show this item but
  use a friendlier icon" scenarios.
- The component also resets its local `errored` flag on URL change,
  so a brief network blip on one image doesn't leave the placeholder
  pinned in place after the next render.

---
## [3.5.3] - 2026-04-27

Hot-fix for v3.5.2: cryopod cards on the marketplace dashboard
were still rendering empty after the previous release.

### Fixed

- **Cryopod parser failed on every live blob** because the C++
  plugin writes the FItemNetInfo into the `ARKM_market_items.item_data`
  LONGBLOB column as a base64 *string* (cleaner for SQL inspection)
  rather than as raw binary bytes.  `pymysql` returns those ASCII
  bytes as Python `bytes`, and the panel-side glue was
  unconditionally `base64.b64encode()`-ing them again — producing
  a double-encoded payload (`'TUtSQQUA...'` becomes
  `'VFV0U1FRVUE...'`) that the parser couldn't make sense of.

  Fix: sniff the first 128 bytes of the blob.  When every
  non-whitespace byte is in the standard base64 alphabet
  (A-Za-z0-9+/=), treat the blob as ASCII and feed it directly to
  the parser without re-encoding.  Otherwise (raw binary path,
  preserved as a fallback) base64-encode and forward.

  Verified live against the Moschops cryopod sitting at item id=7:

      species:       Moschops
      level:         197
      display_name:  Moschops - Lvl 197 (Moschops)
      stats:         35,13,24,20,33,8,
      gender:        MALE
      colors:        Dino Albino / Black / Dino Light Green /
                     Dino Light Orange / Dino Dark Brown /
                     Light Brown

### Operational notes

- No DB schema change.  Pure read-side detection.
- After updating, the cryopod cards on the dashboard fill in with
  the dino metadata immediately — no backend restart needed beyond
  the standard self-update flow.
- The fix is idempotent and tolerant: if a future plugin variant
  switches to writing raw binary into the column, the sniffer
  detects the non-base64 case and falls back to the original
  encoding path.

---
## [3.5.2] - 2026-04-26

Cryopod-aware marketplace cards: species, level, gender and stat
distribution extracted from the dino payload embedded in the
item.  Plus the durability `2591980%` glitch that also showed on
cryopods is now suppressed.

### Added

- **Cryopod cards on the marketplace dashboard.**  When a
  marketplace listing's blueprint name contains `cryopod` (stock
  Empty / Socketable cryopods + modded variants), the card now
  surfaces the dino inside instead of just rendering 'Empty
  Cryopod':

    * Headline becomes `Moschops · Lvl 197` (species + level).
    * Image background gets a purple gradient so cryopods stand
      out from regular resources at a glance.
    * Top-right overlay: gold `Lvl N` badge (replaces the
      `×quantity` badge -- cryopods are always qty 1).
    * Top-left overlay: gender symbol (♀ pink / ♂ blue) when
      detected.
    * Stat row: 7-column grid showing the dino's stat distribution
      (`HP / St / Ox / Fd / Wt / Dm / Sp` -- whichever values the
      blob carries) instead of the generic Q/durability/rating
      chips used for regular items.

  All extraction is best-effort and lossless: when the blob
  doesn't yield a usable parse the card falls back to the
  standard layout.

### Backend

- New `app/services/cryopod_parser.py` -- decodes the base64
  `item_data` blob, walks every UE FString in the outer envelope
  AND in the embedded zlib-compressed dino character payload,
  matches against the canonical patterns
  (`Name - Lvl N (Species)`, `Name_Character_BP_C[_id]`,
  `\d+,\d+,...,?`, `MALE`/`FEMALE`, `/Game/.../Dinos/.../X`).
  Returns `CryopodInfo` with whatever fields could be matched;
  None on bad blob.  ~1-3 ms per cryopod.

- `GET /api/v1/market/listed` and `GET /api/v1/market/me/items`
  now SELECT `item_data` too, parse it lazily for any row whose
  blueprint contains `cryopod`, and attach the result as a new
  `dino: { species, level, display_name, stats, gender,
  blueprint, colors }` field on each list item.  Non-cryopod
  rows get `dino: null` and the rest of the response shape is
  unchanged.

### Frontend

- New `MarketDinoCard` typed interface in `services/api.ts`;
  `MarketListedItem` and `MarketMyItem` both extended with
  `dino: MarketDinoCard | null`.
- `MarketPage` ItemCard branches on `it.dino` to switch the
  card into 'cryopod mode'.

### Fixed (carryover from v3.5.1)

- **Durability `2591980%` chip** on Empty Cryopod cards.  ARK's
  ItemDurability field is supposed to live in 0..100 but plugins
  occasionally stuff non-percentage data there for special items
  (cryopods being the most obvious case).  The chip now only
  renders when the value is in the canonical 0..100 range.
  Cryopods take the new dino-stats grid path instead of any
  durability chip, so the regression is gone for them either way.

### Operational notes

- No DB schema change; no migration.  The parser is purely
  read-side over the existing `item_data` LONGBLOB.
- A future plugin update can pre-populate dedicated dino_*
  columns at upload time to skip the parse on every list
  request; the contract doc will document that path when the
  plugin chat picks it up.
- Parser tolerates 1-3 byte truncations in the base64 data
  (occasional copy-paste damage when investigating in the SQL
  console) -- best-effort decode rather than a strict reject.

---
## [3.5.1] - 2026-04-26

Marketplace GUI upgrade: visually richer cards with ARK item
images served same-origin from a local on-disk cache.

### Added

- **Item image proxy + cache.**  New
  `GET /api/v1/market/thumb/{display_name}` endpoint fetches the
  matching PNG from `ark.wiki.gg/wiki/Special:FilePath/<name>.png`
  on first request, persists it to
  `backend/data/market_thumbs/<safe>.png`, then serves every
  subsequent hit from local disk with a 1-year browser-cache
  header.

  Why proxy instead of pointing the `<img>` straight at the wiki:
    - keeps the panel's CSP locked to `img-src 'self' data:
      cdn.discordapp.com` (no need to also whitelist ark.wiki.gg)
    - shields us from any wiki-side URL drift / page renames
    - cold latency stays at ~600 ms only the first time per item

  Negative-cache: when the wiki has no image (mod items, typos
  in the BP), a zero-byte `.404` marker is written that suppresses
  re-fetches for 24h.

- **Frontend item-name helpers** in `src/utils/arkItem.ts`:
    * `arkItemDisplayName(blueprint)` -- maps
      `Blueprint'/Game/.../PrimalItemConsumable_Berry_Mejoberry'`
      to `Mejoberry`.  Handles the `Blueprint'...'` wrapper, the
      `_C` Blueprint Class suffix, every `PrimalItem*_` prefix,
      categorical sub-prefixes (Berry / Egg / Kibble / Soup /
      Veggie), and CamelCase splitting.  Validated against the
      4 real blueprints in the operator's plugin output.
    * `arkItemThumbUrl(blueprint)` -- returns the relative URL
      `/api/v1/market/thumb/<encoded name>` for use as `<img src=>`.

- **Item card redesign** (Browse tab).  Each marketplace listing
  is now a dedicated card with:
    * 1:1 image header on a dark gradient backdrop
    * `×N` quantity badge (top-right)
    * `BP` badge (top-left) when `is_blueprint`
    * Pretty display name + Q / durability / rating chips
    * Seller line with relative timestamp
    * Price footer (red when wallet can't afford) + Buy button
    * Hover lift (translateY -2px + shadow)
    * `loading="lazy"` on every image
    * Graceful fallback to a Lucide Package icon when the wiki
      has no image for that item

- **My-items + History tables** also pick up the new display name
  and a small (32px) item thumbnail in the Item column.

### Operational notes

- Cache lives at `backend/data/market_thumbs/` (already gitignored
  via `backend/data/`).  Override the base directory via the
  `ARKM_DATA_DIR` env var when running in containers / on
  ephemeral filesystems where you want the cache on a persistent
  volume.
- ~5-30 KB per image; 100 distinct items = 0.5-3 MB on disk.  Safe
  to nuke the directory at any point -- next request rebuilds the
  cache from the wiki.
- The cache is per-image-name, not per-blueprint, so two BPs that
  resolve to the same display name (rare; happens with mod items
  copying vanilla names) share one disk file.

---
## [3.5.0] - 2026-04-25

**Phase 8 — Player Marketplace** lands as the panel half of a
two-component feature.  The C++ ARK plugin owns the in-game flow
(`/market upload`, `/market claim`); the panel owns commerce (set
price, browse, buy, wallet, audit).  Strict ownership matrix +
contract documented in `docs/MARKETPLACE_API_CONTRACT.md`.

### Added

- **Marketplace dashboard** at `/market` (admin sidebar entry
  'Mercato'), three tabs:

    * **Sfoglia** -- grid of listed items with search by blueprint,
      sort by newest / price asc / price desc, per-card Buy button.
      Saldo wallet shown at the top; Buy button disabled when
      balance < price.
    * **I miei item** -- per-status counters (Bozza / In vendita /
      Venduti in claim / Conclusi) + a table of every item I own
      OR have queued for claim.  Inline 'Pubblica' (set price +
      list) on drafts; 'Annulla' (cancel listing -- item returns
      to me via /market claim in-game) on listed items.
    * **Storico** -- last 100 transactions where I'm buyer or
      seller, role-coloured ±price chips.

- **Atomic purchase**: `POST /api/v1/market/buy/{id}` runs a SQL
  transaction with `FOR UPDATE` row locks on the item AND on both
  wallet rows so concurrent buyers can't race.  Wallets
  auto-create at balance=0 on first read.

- **Cancel-by-owner via reuse of claim flow**: cancelling a
  listing flips it to `status='sold'` with `buyer_eos_id =
  owner_eos_id`, so the plugin's `/market claim` returns the item
  to its original owner via the same code path that delivers
  purchased items.  No special plugin path needed.

- **Admin endpoints**: `POST /api/v1/market/admin/wallet/credit`
  (top up / debit any wallet, audited) +
  `GET /api/v1/market/admin/audit` (paginated audit log filterable
  by actor / action / item).

### Backend

- New `app/api/routes/market.py` (10 endpoints, mixed-auth: most
  resolve the player from the `disc_session` cookie; admin endpoints
  guarded by `Depends(require_admin)`).
- New `create_marketplace_tables()` boot-time idempotent migration
  in `app/db/session.py` -- creates the four `ARKM_market_*`
  tables in the **plugin** DB (panel-owned at boot, shared at
  runtime per the contract).

### Frontend

- New `marketApi` namespace in `services/api.ts` (10 methods +
  typed responses).
- New `pages/MarketPage.tsx` with the standard standalone /
  embedded dual-mode pattern (matches PlayerDashboardPage).

### Plugin contract

`docs/MARKETPLACE_API_CONTRACT.md` is the canonical source of
truth for the schema and ownership matrix.  Mirrored in the C++
plugin repo (`C:/Claude/ArkMania-Plugin/docs/`) so the plugin chat
session can implement `/market upload` and `/market claim` against
it.  No other plugin work is required for v3.5.0 to be useful on
the panel side -- admins can already credit wallets, players can
already browse and buy listed items even before the plugin lands.

### Operational notes

- The marketplace tables are created automatically on first boot of
  v3.5.0 (no manual migration).  All tables prefixed `ARKM_market_*`
  to match the plugin DB convention.
- Tokens have no in-game source until the plugin's faucet (or
  admin credit) is in place.  Use `POST /admin/wallet/credit` to
  bootstrap a wallet.
- The web dashboard works for both admin (via panel JWT) and
  Discord-only player sessions (via `disc_session` cookie).

---
## [3.4.2] - 2026-04-25

Two new operator actions on the Players page, both born from the
post-v3.4.1 sync-names diagnostic.

### Added

- **Import missing players.** `/sync-names` now returns up to 124
  'orphan' profiles per scan (EOS files on disk but no row in the
  `Players` table -- typically players who joined before the
  Permissions plugin was registered).  A persistent banner appears
  whenever orphans are detected; click 'Importa N giocatori
  mancanti' to open a modal with a checkbox per orphan (default
  all selected) and a single Submit that calls the new
  `POST /api/v1/players/import-from-profiles` endpoint.  Inserts
  rows with `PermissionGroups='Default,'`; existing EOS are
  skipped automatically (no double inserts).

- **Cluster-wide character wipe.**  Per-player action exposed as
  a Skull button next to the existing Ban button on the player
  detail panel.  Click opens a two-step modal:

    1. `GET /api/v1/players/{eos_id}/character-files` lists every
       `<eos>.arkprofile` found across every container's
       SavedArks directory (with full paths so the operator can
       audit before confirming).
    2. Confirm calls `DELETE /api/v1/players/{eos_id}/character-files`
       which `rm -f`s each match across the cluster.

  After the wipe the player respawns as a brand-new character on
  next login.  The `Players` row (permissions) is intentionally
  NOT touched -- that's a separate delete.

### API

- `POST /api/v1/players/import-from-profiles` (admin)
  - Body: `{ players: [{ eos_id, player_name? }], default_groups }`
  - Returns: `{ requested, inserted, skipped_existing, errors }`
- `GET /api/v1/players/{eos_id}/character-files` (admin)
  - Returns: `{ eos_id, total_files, files: [{path, container, machine_id}], errors }`
- `DELETE /api/v1/players/{eos_id}/character-files` (admin)
  - Returns: `{ eos_id, total_deleted, deleted: [...], errors }`

### Operational notes

- The wipe is destructive on disk; the modal preview step is the
  intentional safety net.  Keep it open and verify the file list
  matches what you expect before confirming.
- EOS-id input is validated against a strict charset to defang
  shell-injection through the find filter.
- Re-running `/import-from-profiles` is safe -- existing EOS rows
  are skipped silently.

---
## [3.4.1] - 2026-04-25

Patch + small feature: fixes the sync-names function that was
silently dropping legitimate player names, surfaces what was
previously dropped in the response, and adds a multi-character
picker modal so an admin chooses the right name when the same EOS
has different .arkprofile names across the cluster.

### Fixed

- **'Sync nomi' was skipping some players silently.**  Two root
  causes:

    * The technical-string blacklist used by the .arkprofile parser
      substring-matched a wide list of common English words
      (`name`, `map`, `level`, `str`, `bool`, `int`, `float`,
      `primal`, ...) and rejected legitimate player names that
      happened to contain those letters as 'engine identifiers'.
      Names like **Mapmaker**, **Levellord**, **Aristocrat** were
      dropped.  Replaced with two narrower checks:

        * `_TECHNICAL_FRAGMENTS` -- only strong-evidence patterns
          (`/script/`, `blueprintgenerated`, `default__`, `::`,
          `primalcharacter`, `character_bp_`, ...) that cannot
          appear in a real display name.
        * `_TECHNICAL_EXACT` -- exact-match (case-insensitive)
          reserved-word frozenset (`BoolProperty`, `NameProperty`,
          `None`, `Default`, vector type names, map filenames).

    * `str.isprintable()` was rejecting Unicode whitespace
      categories used in stylised nicknames (NBSP ` `,
      ideographic `　`, tabs).  Replaced with
      `_is_human_readable()` that accepts those + requires at
      least one alphanumeric character.

- **`/sync-names` no longer silently drops profiles with no name.**
  The previous version skipped them at `if not player_name:
  continue` without surfacing them anywhere.  The response now
  includes `no_name_extracted[] / no_name_extracted_total` so the
  admin can see exactly which `.arkprofile` files the parser
  failed on and report them.

### Added

- **Multi-character picker modal on Players page.**  When the
  cluster scan finds multiple `.arkprofile` files for the same EOS
  with **different** player names (common case: a player has one
  character per map, or a rename hasn't propagated yet), the
  endpoint no longer guesses last-wins.  Instead it returns the
  ambiguous list and the page opens a modal:

    * One block per ambiguous EOS with the current DB name and a
      radio-button list of every distinct candidate name (each
      showing the source `.arkprofile` path so the admin can tell
      servers apart).
    * A 'Non aggiornare ora' option per row to skip a single
      player's resolution.
    * Apply button submits the chosen names in one batch via
      the new `POST /api/v1/players/sync-names/resolve` endpoint
      and reloads the table.
    * Cancel discards all picks without touching the DB.

  Cluster-wide replicas of the **same** character (most common
  case) still auto-apply silently as before.

### API

- `POST /api/v1/players/sync-names` response gains:
    * `ambiguous`              -- list of multi-character EOS rows
                                   waiting for admin choice
    * `no_name_extracted`      -- profiles whose name the parser
                                   couldn't read
    * `no_name_extracted_total`
- `POST /api/v1/players/sync-names/resolve` (NEW, admin only):
    * Body  : `{ resolutions: [{ player_id, chosen_name }] }`
    * Empty `chosen_name` = skip that row.
    * Returns `{ success, requested, applied, skipped, not_found }`.

### Operational notes

- The ambiguous modal opens automatically after a sync.  The
  default selection for each row is the first candidate so an
  Apply-without-touching is a sensible 'pick whichever' shortcut.
- Cluster-wide replicas of the same character (common scenario)
  remain auto-applied -- the modal only appears for genuine
  multi-character ambiguity, not for routine cluster duplicates.
- The parser change is permissive: if you spot a clearly-technical
  string getting through and ending up as a player name, please
  add it to `_TECHNICAL_EXACT` (preferred) rather than to
  `_TECHNICAL_FRAGMENTS`.  Substring fragments are kept surgical
  on purpose.

---
## [3.4.0] - 2026-04-24

Big release: configurable Discord role -> ARK group sync engine,
mobile-friendly player dashboard, plus the bug fix for relative
timestamps that was making every VIP/timed-perm chip read 'scade
ora' regardless of the actual expiry.

### Added

- **Generic Discord-role -> ARK-group mapping engine** (Phase 7+).
  Replaces the unused OAuth admin/operator/viewer whitelists with a
  proper CRUD-driven mapping table.  N rules of
  `(discord_role_id -> ark_group_name)` configurable from the
  panel, with a 'Sync ruoli ora' button that walks every active
  rule and pushes the diff into `Players.PermissionGroups`.

  Where: **Settings -> Discord -> Modifica -> Sincronizzazione
  ruoli**.  Each row exposes the colored Discord role + an inline
  ARK group name input + Active toggle + Delete.  A draft row at
  the bottom adds new rules.  The sync report shows per-player
  groups added (green) and removed (amber).

  Backend additions:
    * `GET /api/v1/discord/role-mappings` (list)
    * `POST /api/v1/discord/role-mappings` (create)
    * `PUT  /api/v1/discord/role-mappings/{id}` (patch)
    * `DELETE /api/v1/discord/role-mappings/{id}` (delete)
    * `POST /api/v1/discord/sync-roles` (apply all active rules)
    * `app/discord/sync_roles.py` (the engine)
    * `arkmaniagest_discord_role_map.ark_group_name` column added
      via boot-time idempotent migration

  The VIP sync stays untouched (separate `DISCORD_VIP_ROLE_ID` env,
  separate endpoint, separate button) per operator request.  The
  two engines compose cleanly: the generic engine NEVER touches
  groups not produced by an active rule, so the VIP-managed group
  + admin/custom groups pass through.

### Removed

- **Auto-promotion whitelists section** on the Modifica tab
  (admin / operator / viewer Discord-ID CSVs).  These were the
  bootstrap-admin-via-Discord knobs from Phase 2 and were never
  used in practice.  The .env keys themselves
  (`DISCORD_*_USER_IDS`) stay in place server-side -- `auth_discord`
  still respects them on first OAuth login -- but the UI no longer
  shows or edits them.

### Fixed

- **Player dashboard: every VIP / timed-permission chip read
  'scade ora'.** `fmtRelative()` always treated negative diffs (future
  timestamps) as 'less than 1 minute ago'.  Now bidirectional: past
  values render as `'... fa'` (2h fa, 3g fa, ...), future values as
  `'tra ...'` (tra 2h, tra 12g, ...).

- **Player dashboard: mobile rendering**.  Several viewport
  improvements based on operator feedback:
    * Page padding scales with `clamp(0.75rem, 3vw, 1.5rem)` so it
      breathes on phones without wasting space on desktop.
    * Header greeting block clamps font + ellipsises long names so
      they don't push the avatar off-screen.  Action buttons drop
      to a second line on very narrow viewports.
    * CharacterHero permanent-permission chips no longer have a
      `maxWidth: 40%` constraint -- they wrap to a new row when
      tight (was squeezing to nothing on mobile).
    * Grid `minmax(280px, 1fr)` (was 320px) -- tablet portrait now
      fits 2 columns; mobile still falls to 1.
    * Scrollable lists (tribe roster / rare dinos / activity) use
      `clamp(...)` for `maxHeight` so they don't explode on short
      phones.

### Backend

Total Discord-related routes: 22 -> 27.  Two boot-time idempotent
migrations on `arkmaniagest_discord_role_map`: ADD COLUMN
`ark_group_name VARCHAR(64) NULL` + index, MODIFY `app_role_name`
to NULL-able for back-compat.

### Operational notes

- Run sync from `Settings -> Discord -> Modifica` after configuring
  rules.  The button is disabled when no active rules exist.
- Existing v3.3.x deploys: nothing manual to do.  The migration
  applies on first boot of v3.4.0; the ARK-group column is created
  empty so the new sync engine is a no-op until you add rules.
- The unused OAuth whitelist `.env` keys (`DISCORD_ADMIN_USER_IDS`
  etc.) can be left as-is; they're only consulted by the very first
  Discord login when a brand-new identity has no AppUser link yet,
  and that codepath is unchanged.

---
## [3.3.2] - 2026-04-24

Patch release: two operator-reported papercuts on the Discord pages.

### Fixed

- **Settings -> Discord -> Modifica: 'Save' looked like a no-op.**
  The form was re-fetching `/discord/config` right after a successful
  save, which returned the OLD in-memory values (Pydantic loads
  `.env` only at boot).  The form visually snapped back to its
  pre-save state, hiding the green 'restart required' banner amid
  the visual noise -- making the operator think the save had
  silently failed when in fact `.env` WAS correctly updated.

  Fixed by NOT re-fetching after save: the local 'initial' baseline
  is updated to match what was just submitted, so the form stays
  consistent with the user's input + the green banner is the only
  visible 'pending' cue (which it should be -- the truth is that
  the running backend is still on the old values until restarted).

  Also tightened the disabled Save button: tooltip and label flip
  to 'No changes' so a grey button no longer looks broken.

- **Discord avatars + guild icon were blank squares everywhere.**
  Browser was rejecting every `<img src='https://cdn.discordapp.com/...'>`
  with a Content-Security-Policy violation -- the deployed nginx
  template still had the pre-Phase-3 `img-src 'self' data:` lockdown
  and never got loosened when we added Discord-CDN-fed surfaces in
  v3.0.0+.

  Fixed by whitelisting `https://cdn.discordapp.com` in `img-src`.
  All other directives (script-src / connect-src / frame-ancestors)
  stay locked.  Discord CDN images are public + no-PII so the trust
  boundary doesn't widen meaningfully.

### Operational note

Existing deployments whose `/etc/nginx/sites-available/arkmaniagest`
was already rendered from the previous template need a ONE-SHOT
manual fix on the host (the panel doesn't rewrite nginx config on
every release; only fresh installs pick up the template change).
The release notes carry the exact `sed` one-liner; future fresh
installs are unaffected.

---
## [3.3.1] - 2026-04-24

Patch release: hotfix for the Phase-7 tribe-roster query that landed
broken with v3.3.0.

### Fixed

- **Player dashboard 500ed** when the linked player had a tribe.

  ```
  pymysql.err.OperationalError: (1054, "Unknown column 'pt.player_name'
  in 'SELECT'")
  ```

  Root cause: the Phase-7 tribe-roster query joined
  `ARKM_player_tribes` with `Players` and tried to use
  `COALESCE(NULLIF(p.Giocatore, ''), pt.player_name)` as the member's
  display name -- but `ARKM_player_tribes` does NOT have a
  `player_name` column.  The schema is just `eos_id /
  targeting_team / tribe_name / last_login`.

  Fixed by dropping `pt.player_name` from the SELECT and the
  COALESCE.  Names now come exclusively from `Players.Giocatore` via
  the LEFT JOIN; the frontend already handles a null name with the
  `name || eos_id.slice(0, 8) + '…'` fallback, so the UI is
  unchanged.

  GROUP BY also gets `p.Giocatore` appended -- MariaDB would
  otherwise reject the non-aggregated column once the COALESCE was
  simplified.

### No other changes

Apply via the in-panel self-update -- only one backend file changed,
no frontend rebuild needed.

---
## [3.3.0] - 2026-04-24

Big visual + data refresh of the player dashboard, plus the related
backend enrichments.  The dashboard now exposes most of what the
plugin DB tracks per-player without forcing the player into the
admin panel.

### Added

- **Hero player card** at the top of the dashboard with the player's
  big avatar, an **animated VIP badge** (gold gradient + glow when
  the player is in the VIP permission group), inline online/offline
  pill, and a sub-line that shows tribe + relative time
  ('connesso da 2h 14m' / 'ultimo accesso 3g fa').
- **Cluster pulse banner** at the very top: 'Online su <server>
  (1h 42m) · 8 giocatori su 3/3 server online'.  Lets the player
  know the live state of the cluster at a glance.
- **Leaderboard card** per `server_type` (PvE / PvP):
    * Headline `#12 su 247 (PvE)` with the player's rank
    * Coloured percentile bar (green/amber/red by tier)
    * Two-column 7-stat breakdown: kill wild, tame, kill PvP,
      craft, kill enemy dino, structs destroyed, deaths
- **Tribe roster card** listing every other linked tribe member
  with an online indicator (green dot for live sessions) and
  relative last-seen for offline members.  The current player's
  row is highlighted with a `(tu)` tag.
- **Rare dinos card**: 30-day kill / tame counters as big-stat
  tiles, plus a scrollable list of the 10 most recent rare-dino
  events the player was killer or tamer of.
- **Activity feed card**: merged `ARKM_event_log` + `ARKM_lb_events`
  timeline (15 most recent items combined), with the leaderboard-
  event rows showing their point delta in green.

### Backend

- New `app/api/routes/me.py` enrichments to `GET /api/v1/me/dashboard`:
    * `presence`     -- real-time online status (joins ARKM_sessions
                        with ARKM_servers)
    * `server_pulse` -- cluster-wide online counters
    * `leaderboard`  -- per-server_type scores + computed rank
                        (counts strictly-higher total_points peers)
    * `tribe.members`-- self-join on `ARKM_player_tribes` with
                        latest-entry-per-eos collapse + online flag
                        from `ARKM_sessions`
    * `rare_dinos`   -- last-30-day kills/tames per player from
                        `ARKM_rare_spawns`
    * `activity`     -- UNION of `ARKM_event_log` + `ARKM_lb_events`
                        merge-sorted by time, capped at 15

  Single combined endpoint preserved so the page first-paints in one
  round-trip.  No new routes; all data added to the existing JSON
  response.

### Frontend

- `services/api.ts`: typed `DashboardPresence`, `DashboardServerPulse`,
  `DashboardLeaderboard*`, `DashboardTribe*`, `DashboardRareDinos*`,
  `DashboardActivity*`; `DashboardResponse` extended with the six
  new sections.
- `PlayerDashboardPage.tsx` redesigned around an asymmetric grid
  (`auto-fit minmax(320px, 1fr)` columns when standalone, single
  column when embedded inside the admin sidebar).  Hero character
  card spans full width.
- New helpers: `fmtRelative()` ('ora' / 'Xm fa' / 'Xh fa' / 'Xg fa')
  and `fmtMinutes()` ('Xh YYm') for friendlier presentation.
- The standalone view ships a Discord-blurple gradient header instead
  of the previous flat one; embedded mode keeps the panel's pl-page
  wrapper so it slots into the admin layout without visual collision.

### Roadmap

This release ships the **read-only** enrichments (Phase 7 Asse 1).
The interactive layer (Phase 7 Asse 2 -- Discord DM to tribe member,
opt-in scadenza notifications, derived achievements, auto Discord
nickname sync, web-driven decay refresh) lands in v3.4.0.
Collaborative tools (tribe diary, ticket system, marketplace) are
queued for v3.5.0.

---
## [3.2.1] - 2026-04-24

Patch release: hotfix for the Players page crash that landed with
v3.2.0.

### Fixed

- **PlayersPage crashed at runtime** with
  `TypeError: _s is not a constructor` as soon as the operator
  opened it, blocking access to the page entirely.

  Root cause: `frontend/src/pages/PlayersPage.tsx` imports the
  `Map` icon from `lucide-react` AND uses `new Map()` to build
  the Discord-link index added back in v3.0.0.  Both `Map`
  identifiers compete for the same name; the bundler resolves
  `new Map()` to the React component (a function, not a
  constructor) -- crash on the first render.

  Fixed by aliasing the import to `Map as MapIcon` and updating
  the three JSX usages.  Added an inline comment on the import
  line so a future contributor doesn't innocently revert it
  back to a bare `Map` import.

  Diagnosed by extracting the bytes around the minified crash
  position (line 90 col 84342) of the deployed bundle, which
  decoded to `c.useState(new _s)` -- the smoking gun pointing
  straight at `useState(new Map())`.

### No other changes

This release contains no new features.  Apply via the in-panel
self-update -- the only changed file is the rebuilt frontend
bundle, no migrations or restart caveats.

---
## [3.2.0] - 2026-04-24

Two big additions: a **player-facing dashboard** (Phase 6) so a
Discord-linked player can self-serve their character / shop /
decay status without admin help, and a **manual VIP-role sync**
(Phase 4) that mirrors the ARK plugin DB's VIP permission group
onto a Discord role on demand.

The Settings -> Discord page also gains a fourth tab where an
admin can rotate every Discord credential / ID directly from the
panel (no more SSH + nano).

### Added

- **Player dashboard** at `/me` (admin layout) and as a full-canvas
  view for Discord-only players.  Three cards rendered from the
  new `GET /api/v1/me/dashboard` endpoint:

    * Character: name, tribe, last login, EOS_Id, permanent
                 permission groups + active timed entries (with
                 their expiry timestamps).
    * Shop:      points + total spent (big-stat tiles), plus a
                 collapsible raw view of the plugin's `Kits`
                 column.
    * Decay:     status banner (safe / expiring / expired) with
                 a friendly countdown ('scade tra Xg Yh' /
                 'scaduto da Xh'), tribe info, last-refresh
                 metadata, and a red banner when the tribe is
                 scheduled for purge.

  Authenticated via the existing `disc_session` cookie; unlinked
  Discord callers see a 403 with a hint pointing at the admin
  link flow.

- **Auth state machine** rerouted to the dashboard.  When the
  SPA boots without a panel JWT but with a valid Discord session,
  `App.tsx` resolves to a new `"player"` state and renders the
  dashboard with no admin sidebar.  The previous Phase-2 path
  (admin-linked Discord -> panel JWT -> admin shell) is unchanged.

- **'My dashboard' sidebar entry** for admins -- click it from
  the admin shell to preview your own player view inside the
  existing layout (the same component, mounted with
  `embedded={true}`).

- **Manual VIP-role sync** (Phase 4):

    * `POST /api/v1/discord/sync-vip` (admin only) walks every
      linked discord_account, computes 'should be VIP' from the
      Players row (permanent OR active timed entry for the
      'VIP' permission group -- 'permanenti e temporanei
      gestiti in ugual modo'), and applies the diff to the
      Discord role specified by `DISCORD_VIP_ROLE_ID`.
    * Direction is fixed: ARK plugin DB is authoritative ('VIP
      vince il dato su db gestionale').  Discord-side members
      who hold the role but have no EOS link in our DB are
      reported only -- never stripped.
    * Per-row report: assigned / removed / noop / error counts,
      duration, plus a paginated action table for the operator
      to audit.  A 'user left the guild' 404 becomes a 'noop'
      with detail; other Discord errors per row count as
      'error' but never abort the run.

- **Settings -> Discord -> VIP sync section** with a 'Sync VIP
  now' button + last-result panel (5-metric dashboard + collapsible
  per-row table + 'stranger VIPs' list).

- **Settings -> Discord -> Modifica tab** -- edit every
  `DISCORD_*` key directly from the panel.  Powered by the new
  `PUT /api/v1/discord/config` endpoint and an atomic env-file
  writer (`app/core/env_writer.py`) that:

    * Replaces existing keys in place, preserving comments + key
      order.
    * Appends unknown keys at the end.
    * Atomic write via `<env>.tmp + os.replace`.
    * Preserves the file's 600 mode after the rename.

  The form treats secrets specially: their current values are
  never returned by the GET; the field shows '(currently set,
  leave empty to keep)' and an explicit 'Clear' button is needed
  to wipe them.  Pydantic loads `.env` once at boot, so a save
  surfaces a 'restart required' banner with the exact systemctl
  command + a copy button.

### Backend

- New `app/api/routes/me.py` (`/me/dashboard`); auth via
  `get_current_player()` dependency that decodes the
  `disc_session` cookie + resolves the linked EOS, returning
  401 / 403 / 404 with operator-friendly messages.
- New `app/discord/sync_vip.py` containing
  `sync_vip_role()` (panel -> Discord reconciliation engine) and
  the `VipSyncReport` envelope returned to the route layer.
- New `app/core/env_writer.py` providing
  `update_env_file({KEY: value})` for the panel-driven `.env`
  edit flow, with `keys_in_env(keys)` as a presence-check helper
  for diagnostic UIs.
- New `DISCORD_VIP_ROLE_ID` settings key (defaults to empty;
  `.env.production` template gains a documented placeholder).
- `/discord/config` response extended with `vip_role_id` +
  `vip_sync_ready` so the Config tab can light up / disable the
  sync controls accordingly.

### Frontend

- New `services/api.ts` namespace `meApi` (`dashboard()`) and
  `discordAuthApi` (`me()`, `logout()`); typed responses
  `DashboardResponse / DashboardCharacter / DashboardShop /
  DashboardDecay / DashboardDiscord / DiscordMeResponse`.
- `discordApi` extended with `syncVip()` (5-min timeout, large
  guilds may need it) and `updateConfig(body)`; type additions
  `VipSyncReport`, `VipSyncAction`, `DiscordConfigUpdate`,
  `DiscordConfigUpdateResponse`.
- New `pages/PlayerDashboardPage.tsx` (full-canvas + embedded
  modes; 3 stacked cards).
- New `pages/discord/SettingsTab.tsx` (edit form for every
  `DISCORD_*` key) and a 'VIP sync' section in the existing
  `ConfigTab`.
- Sidebar gets a 'La mia dashboard' entry under the main
  Dashboard.
- The 401 axios interceptor now exempts `/auth/discord/me` and
  `/me/dashboard` so a missing/expired Discord session does NOT
  clear the panel JWT or bounce the admin to /login.

### Operational notes

- **VIP sync prerequisites**: bot must be in the guild with the
  Manage Roles permission AND the bot's role must sit ABOVE the
  VIP role in the guild's role hierarchy.  Discord otherwise
  responds 50013 'Missing Permissions' which the panel surfaces
  verbatim.
- **`.env` editing prerequisites**: the backend process must have
  write access to `/opt/arkmaniagest/backend/.env`.  Default
  install (file owned by `arkmania:arkmania`, mode 600) satisfies
  this.  Changes do NOT take effect until the service is
  restarted -- the response carries the exact command.
- **Player dashboard via Discord-only**: when a Discord-only player
  reaches the panel, the SPA detects the session cookie and lands
  them on the dashboard instead of the admin login screen.  Their
  Discord identity must already be linked to an EOS by an admin
  via Settings -> Discord -> Accounts -> 'Link player'; otherwise
  the dashboard renders a 403 with a hint asking them to ping an
  admin.

---
## [3.1.0] - 2026-04-24

Phase 3 of the Discord integration: a full **admin Discord
console** wired into Settings, plus inline player-side actions
on the Players page.

The operator can now bind ARK players to Discord identities,
moderate the guild from inside the panel (assign/remove roles,
kick, ban, DM), and inspect at a glance which players have a
Discord link straight from the Players table.

Per the operator's design intent the player <-> Discord binding
is **admin-only** -- there is no self-link flow.  This keeps the
audit trail clean and makes the link the trustworthy substrate
the future role-sync engine (Phase 4-5) will build on.

### Added

- **Settings -> Discord page** (admin-only) with three tabs:

  - **Accounts** -- one row per known Discord identity, with
    inline link/unlink for both:
      * panel AppUser   (filterable dropdown of /users)
      * ARK player      (debounced autocomplete by name / EOS /
                         tribe via the new
                         `GET /api/v1/discord/players/search`)
    Both sides surface the verbatim 409 from the UNIQUE indexes
    so the operator sees 'EOS X is already linked to Discord
    ID Y' instead of a generic error.

  - **Members** -- live guild member list driven by the bot.
    Per row: avatar, global_name, role chips (clickable to
    remove), DM, Kick, Ban.  The '+' next to the chips opens a
    popover with the assignable roles (skips @everyone and
    managed-by-integration roles).  Pagination via 'Load more'
    (Discord caps a single page at 1000; we walk pages of 100).
    DM is a 2 000-char-capped textarea with live counter.  Ban
    has audit-log reason + delete-recent-messages picker.

  - **Configuration** -- read-only diagnostic.  OAuth readiness
    + which `.env` keys are still missing.  Bot readiness +
    live guild probe (calls `/discord/guild/info` on mount and
    shows the guild icon + name + member counts in a green
    success block).  Auto-promotion whitelists rendered as
    chips per role (admin / operator / viewer).

- **Players page Discord chip**.  When the row's eos_id has a
  Discord link, a tiny blurple chip is appended next to the
  player name showing the Discord global_name.  Click opens a
  small modal with a textarea for sending an immediate DM and
  a link to the Settings -> Discord page for follow-up actions.
  Non-admin operators silently see no chips (the chip's data
  source `/discord/accounts` is admin-gated).

- **Backend Discord client helpers** (`app/discord/client.py`):
    `get_guild()`, `list_guild_members()` (paginated),
    `remove_guild_member()` (kick), `create_guild_ban()` /
    `remove_guild_ban()`, `create_dm_channel()`, `send_message()`.
  All routed through the existing `_request()` so the 429 /
  Retry-After single-retry honour applies.  Audit-log reasons
  on bans go through the `X-Audit-Log-Reason` header.

- **Backend Discord routes** (all gated by
  `Depends(require_admin)`):

    `GET    /api/v1/discord/players/search?q=&limit=`
    `POST   /api/v1/discord/link-eos/{discord_user_id}`
    `DELETE /api/v1/discord/link-eos/{discord_user_id}`
    `GET    /api/v1/discord/guild/info`
    `GET    /api/v1/discord/guild/roles`
    `GET    /api/v1/discord/guild/members?limit=&after=`
    `PUT    /api/v1/discord/guild/members/{user_id}/roles/{role_id}`
    `DELETE /api/v1/discord/guild/members/{user_id}/roles/{role_id}`
    `DELETE /api/v1/discord/guild/members/{user_id}`         (kick)
    `PUT    /api/v1/discord/guild/bans/{user_id}`            (ban)
    `DELETE /api/v1/discord/guild/bans/{user_id}`            (unban)
    `POST   /api/v1/discord/dm/{user_id}`                    (DM)

  Total Discord surface: 16 routes (was 7 in v3.0.0).

- **`discordApi` namespace** in `frontend/src/services/api.ts`
  with typed responses (`DiscordAccount`, `DiscordPlayerSearchHit`,
  `DiscordGuildInfo`, `DiscordGuildRole`, `DiscordGuildMember`,
  `DiscordConfigStatus`).

- **Shared `DiscordIcon` component** under
  `frontend/src/components/DiscordIcon.tsx`.  Replaces the
  duplicate inline SVG that lived inside `LoginPage.tsx`; both
  the login button, the sidebar Settings -> Discord entry, the
  admin tabs and the Players page chip now import the single
  source.

### Changed

- **`/api/v1/discord/config`** response extended with
  `admin_user_ids`, `operator_user_ids`, `viewer_user_ids`
  (parsed from the existing `DISCORD_*_USER_IDS` env CSVs).
  Drives the Configuration tab's whitelist view.  Backwards-
  compatible: every previous field is unchanged.

- **Sidebar `NavItem.icon` type** widened from `LucideIcon` to
  a structural `ComponentType<{size?, className?}>` so both
  Lucide icons and the inline `DiscordIcon` slot in without
  per-call casts.

- **Discord-call error mapping**: a new `_wrap_discord_call()`
  helper in `routes/discord.py` translates `DiscordAPIError`
  into an HTTPException carrying Discord's own message.
  401 / 403 / 404 / 409 / 429 pass through as-is (semantically
  meaningful for the UI); everything else flattens to 502 so
  the panel doesn't falsely advertise a 500 on its own side.

### Operational notes

- **GUILD_MEMBERS privileged intent** must be enabled on the
  Discord Developer Portal -> Bot tab for the Members tab to
  populate.  Without it Discord returns 403 'Missing Access'
  on `/guild/members`; the panel surfaces the message verbatim
  with a hint pointing at the Dev Portal.

- **Bot role hierarchy**: for kick / ban / role-assign to
  succeed, the bot's role must sit ABOVE the target's highest
  role on Server Settings -> Roles.  Discord otherwise returns
  50013 'Missing Permissions' which the panel forwards verbatim
  so the operator sees the actual fix.

- **Recommended bot permissions integer** for the OAuth invite
  URL (minimum for full Phase 3 functionality):
  `268504070` (View Channels + Send Messages + Read Message
  History + Kick + Ban + Manage Roles).  Or `8` (Administrator)
  for testing.

- **Build housekeeping**: `release.ps1` no longer dies on the
  `git push` stderr lines under PowerShell 5.1 strict mode, and
  the CHANGELOG separator detection is CRLF-tolerant.  Both
  fixes shipped during the v3.0.0 cycle and are now baked in.

---
## [3.0.0] - 2026-04-24

First major release introducing **Discord integration** as a
new capability of the panel.  Operators can now sign in to the
admin UI with their Discord account, and the foundations are in
place for player-link, role-mapping and dashboard features
landing across the next minor releases.

This release also bundles the self-update hardening completed
during the 2.3.9 -> 3.0.0 cycle (no more empty 500s on install
failure).

### Added

- **Discord OAuth2 sign-in** on the LoginPage: a new "Sign in
  with Discord" button (Discord blurple, inline icon) kicks off
  the Authorization Code flow against
  `/api/v1/auth/discord/start`.  The callback at
  `/api/v1/auth/discord/callback` finishes the exchange,
  upserts the Discord identity into
  `arkmaniagest_discord_accounts`, and redirects back to the
  panel with the freshly-minted JWT delivered via URL fragment
  (`#token=...`) so it never lands in nginx access logs.  The
  React shell intercepts the fragment in `App.tsx`, scrubs it
  immediately, and resolves the token via `authApi.me()`.
- **Discord -> AppUser bridge** (admin-only):
  `POST /api/v1/discord/link-app-user/{discord_user_id}` binds
  a Discord identity to an existing panel `AppUser` (by id OR
  username).  After linking, "Sign in with Discord" alone logs
  the operator in as that AppUser with the AppUser's role --
  no whitelist required.  `DELETE` unlinks.  A `UNIQUE` index
  on `app_user_id` enforces a strict 1:1 mapping (linking the
  same AppUser to two different Discord IDs returns 409).
- **Whitelist-based auto-promotion** as a fallback path:
  `DISCORD_ADMIN_USER_IDS`, `DISCORD_OPERATOR_USER_IDS` and
  `DISCORD_VIEWER_USER_IDS` (CSV of Discord snowflakes) auto-
  upsert a `discord:<id>` AppUser at the matching role on
  first login -- handy for spinning up a small fleet of
  trusted operators without pre-creating AppUsers.
- **Discord diagnostic endpoint**
  (`GET /api/v1/discord/config`, admin-only): reports which
  `.env` keys are still missing for OAuth and bot
  capabilities, never exposing the secret values themselves.
  Drives the upcoming Settings -> Discord page banner.
- **Discord accounts admin endpoint**
  (`GET /api/v1/discord/accounts`): lists every known Discord
  identity together with its current AppUser link and (where
  set) ARK player link, ready to power the Phase-3 admin UI.
- **Encrypted token storage**: Discord access + refresh tokens
  travel through `app/discord/store.py` and are stored
  AES-256-GCM-encrypted in `arkmaniagest_discord_accounts`,
  reusing the existing `core/encryption.py` envelope.  Routes
  never see plaintext unless they explicitly ask via
  `include_tokens=True`.
- **Discord HTTP wrapper** (`app/discord/client.py`): thin
  httpx layer that handles both OAuth (Bearer) and bot
  (`Bot <token>`) auth modes, honours one `429 Retry-After`
  bounce, and exposes `exchange_code`, `refresh_token`,
  `get_current_user`, `list_guild_roles`,
  `add_guild_member_role`, `remove_guild_member_role` as
  building blocks for the upcoming role-sync engine.
- **DiscordRoleMap ORM table**
  (`arkmaniagest_discord_role_map`): persists `app_role_name`
  -> `discord_guild_id + discord_role_id` mappings with
  `direction` (`discord->panel`, `panel->discord`,
  `bidirectional`) and `priority` columns.  Schema only -- the
  CRUD UI ships in a follow-up minor.

### Changed

- **Self-update install endpoint** is now wrapped in a
  defensive try/except around both `preflight()` and
  `run_self_update_async()`: any exception (subprocess
  failure, missing sudoers entry, etc.) is now persisted to
  `/tmp/arkmaniagest-update-status.json` AND surfaced to the
  caller as a JSON `{detail, path}` payload, so the
  Settings -> Update card no longer renders an empty "HTTP 500"
  banner.  Pairs with a global FastAPI exception handler in
  `main.py` that converts any uncaught exception to the same
  JSON shape and logs the full traceback to
  `backend-error.log`.
- **JWT storage** now lives in `sessionStorage` (not
  `localStorage`) keyed at `arkmaniagest.authToken`.  The
  shell restores the token on F5 by calling `authApi.me()`
  before falling back to the login screen, so a hard refresh
  no longer forces re-login while keeping the token out of
  cross-tab reach.
- **systemd hardening trade-off**: `NoNewPrivileges` is now
  `no` so the in-UI self-update can call `sudo
  /opt/arkmaniagest/deploy/server-update.sh`.  The blast
  radius stays bounded by a single literal-path entry in
  `/etc/sudoers.d/arkmaniagest-update`.
- **Beacon import endpoint** is exempted from the global 10 MB
  request cap (raised the per-route ceiling so multi-mod
  bundles up to 100 MB can be imported).  nginx
  `client_max_body_size` is bumped to match.

### Database

- **New migration on boot**: idempotent ALTER on
  `arkmaniagest_discord_accounts` adds `app_user_id INT NULL`,
  a `UNIQUE` index `uq_discord_app_user`, and a foreign key
  `fk_discord_app_user -> arkmaniagest_users(id) ON DELETE SET
  NULL`.  Driven by the new `_add_column_if_missing()` helper
  in `app/db/session.py`, guarded by `INFORMATION_SCHEMA` so
  re-runs are no-ops.
- **New table**: `arkmaniagest_discord_role_map` (id,
  app_role_name, discord_guild_id, discord_role_id, direction,
  priority, created_at, updated_at) -- created automatically
  on first boot of 3.0.0.

### Configuration

- New `.env` keys (template in `deploy/.env.production`):
  - `DISCORD_CLIENT_ID`, `DISCORD_CLIENT_SECRET`,
    `DISCORD_PUBLIC_KEY`
  - `DISCORD_BOT_TOKEN`, `DISCORD_GUILD_ID`
  - `DISCORD_REDIRECT_URI` (must match the URI registered on
    the Discord Developer Portal *exactly*; the panel ships
    `https://<host>/api/v1/auth/discord/callback`)
  - `DISCORD_ADMIN_USER_IDS`, `DISCORD_OPERATOR_USER_IDS`,
    `DISCORD_VIEWER_USER_IDS` (CSV, optional)

### Security

- Discord OAuth state + session cookies are JWT-signed with
  the existing `JWT_SECRET` and segregated by `audience`
  (`discord:state` vs `discord:session`) so a captured cookie
  cannot be replayed across audiences.
- The panel JWT issued at the end of the OAuth flow is
  delivered to the SPA via URL fragment, so it never reaches
  nginx access logs or upstream proxies.
- All OAuth tokens are AES-256-GCM-encrypted at rest using
  the existing envelope helper -- a snapshot of the panel DB
  cannot be replayed against Discord without
  `ARKM_ENCRYPTION_KEY`.

### Documentation

- New `docs/DISCORD_INTEGRATION.md` describing the 7-phase
  rollout plan, the security model, and the operational
  notes (what to register on the Discord Dev Portal, how to
  rotate credentials, expected DB row layout).

### Migration notes (2.3.9 -> 3.0.0)

The release is **drop-in**: the panel boots normally without
any of the `DISCORD_*` keys set (the Discord button is hidden
in that case).  To enable Discord login:

1. Create an application on the Discord Developer Portal,
   copy the Client ID, Client Secret, Bot Token and Public
   Key into `.env`.
2. Register the redirect URI **exactly** as
   `https://<your-host>/api/v1/auth/discord/callback` under
   the application's "OAuth2 -> Redirects" tab.
3. (Optional) Pre-populate `DISCORD_ADMIN_USER_IDS` so the
   first Discord login lands directly in the admin UI; or,
   log in as an existing admin AppUser and call `POST
   /api/v1/discord/link-app-user/{discord_user_id}` to bind
   that Discord identity to the AppUser explicitly.
4. Restart the service -- the `app_user_id` column is added
   automatically by the boot-time migration.

---
## [2.3.9] - 2026-04-23

Quality-of-life batch focused on the daily ops workflows: bulk
permission management, single-tribe purge controls, and
fast-iteration knobs across the panel.

### Added

- **Bulk timed-permission grant** on Players: per-row checkboxes +
  a master select-all in the table header drive a 'Bulk grant (N)'
  button in the page header.  Click opens a modal with a group
  dropdown, four duration shortcuts (+7d / +1m / +3m / +12m) and a
  custom 'N days' input.  Backed by the new
  `POST /api/v1/players/bulk-add-timed-perm` endpoint with
  EXTENSION semantics: existing entries get bumped by the chosen
  delta (clamped to `now` for already-expired ones), missing
  entries get inserted with `now + delta`.  Other timed
  permissions on those players are never touched; the response
  reports `extended` / `added` counts separately.
- **Excel-style column filters** on the Players table (Tribe,
  Groups, Timed-Active, Timed-Expired).  Each filterable column
  has a small filter icon next to its sort caret; click opens a
  popup with a search box, select-all-with-indeterminate
  master checkbox, a Clear button and one row per distinct
  value found across the loaded players (plus an '(empty)'
  sentinel for rows that have no value in the column).  Filters
  AND across columns, ANY-match within a column, and the
  Timed-perms popup is split into ACTIVE / EXPIRED tabs so 'who
  currently has VIP' is separable from 'who once had VIP that's
  now expired'.
- **'+7d' quick-extend button** in the per-player timed-permission
  editor, alongside the existing +1m / +3m / +12m for short-term
  grants.
- **Tribe-name sync** (`POST /api/v1/players/sync-tribes`):
  sibling of the player-name sync.  Walks each scanned
  container's SavedArks dir for `*.arktribe` files, extracts the
  TribeName via a new `ark_parse_tribe.py` parser uploaded to the
  remote host, and updates `tribe_name` in both
  `ARKM_player_tribes` and `ARKM_tribe_decay` matched by
  `targeting_team`.  New 'Sync Tribù' button next to 'Sync Nomi'
  on the Players page.
- **Per-row decay actions** (Tribes tab): a new red `Trash2 +
  'Now'` button schedules a single tribe AND immediately fires
  `ARKM.DM.Purge` over RCON on every active ARK instance via the
  existing `exec_rcon` plumbing -- so the destructive sweep
  doesn't have to wait for the next periodic plugin tick.  A
  smaller `Clock` button next to it is the queue-only schedule
  (legacy behaviour).  Pending tab gains a per-row `XCircle +
  Cancel` button to remove the queued entry without firing the
  sweep.
- **Cluster-wide 'Run DM.Purge' button** on the Decay page header
  (admin only).  Sends `ARKM.DM.Purge` to every active ARK
  instance, returns a per-instance result with stdout/stderr
  tails so the operator can confirm each server actually
  executed the command.
- **'Clear PvE' / 'Clear PvP' buttons** on the Leaderboard page
  header.  Each wipes both the score table (`ARKM_lb_scores`)
  and the per-event log (`ARKM_lb_events`) for the matching
  `server_type` only -- the other mode's history is untouched.
- **'Clear spawn table' button** on the Rare Dinos page.
  Truncates `ARKM_rare_spawns` (the event log) without touching
  the configured pool in `ARKM_rare_dinos`.

### Changed

- Players list cap raised from 100 to 500 to match the backend
  default; the subtitle 'N registered' and the filtered/sorted
  table now agree on small/medium clusters (real offset
  pagination is still needed beyond 500).
- The bulk-grant entry point lives in the page header now
  (next to Sync buttons), not in an inline strip above the
  table -- one less context jump, button-disabled state shows
  immediately when no rows are selected.
- 'Containers' was removed from the sidebar in 2.3.8; 2.3.9 has
  no further nav changes.
- Dashboard right-side 'Server status' box was removed in 2.3.8.

### Fixed

- Route-ordering bug: `DELETE /arkmania/rare-dinos/spawns` was
  returning HTTP 422 because FastAPI matches routes in
  declaration order and `DELETE /{dino_id}` was registered first
  -- the literal string 'spawns' got parsed as int and validation
  rejected it.  Same pattern fixed for the new
  `/decay/run-purge` and `/decay/purge-tribe/{team}` endpoints.
- React 'Minified error #31' (object passed to JSX) when a
  FastAPI 422 validation array reached `setError(detail)`.  The
  global axios response interceptor now coerces
  `error.response.data.detail` to a single-line string when it's
  an array or object, so every page is safe regardless of which
  FastAPI failure mode it hits.

---

## [2.3.8] - 2026-04-22

UI consolidation, light theme, fresh blueprint catalog and rare-dino
event log management.

### Added

- **Containers + ARK Instances merged** into a single `/instances`
  page.  The new Instances page lists every registered managed
  instance and adds a "Scan machines" action that surfaces "orphan"
  containers (discovered by SSH but not yet in `ARKM_server_instances`)
  in a separate section, each with a one-click **Import** workflow
  backed by the new `POST /api/v1/servers/import-from-container`
  endpoint.  The old `/containers` route now redirects to `/instances`.
- **Light theme.**  `index.css` ships a `[data-theme="light"]` palette
  alongside the dark default; `src/theme.ts` reads / persists the
  choice in `localStorage` and applies it to `<html>` BEFORE React
  paints (no flash of wrong theme).  A Sun/Moon button next to the
  language selector toggles between modes.  System preference is
  honoured when the user hasn't picked yet.
- **Beacon `.beacondata` import** for the blueprint catalog.  The
  Dododex GitHub mirror is stale (1,973 entries, last refresh 2024-11-08,
  zero ASA additions); Beacon's complete export yields 15,243 unique
  blueprints across 80 content packs (4,586 creatures + 12,283 engrams)
  including ASA-era creatures like Maeguana, Helminth and Bog Spider
  PLUS any mods loaded in Beacon.  Multipart upload via the new
  `POST /api/v1/blueprints/import-beacondata` endpoint; primary
  "Import Beacon (.beacondata)" button on the empty-state screen,
  smaller "Beacon" button in the toolbar.
- **"Clear spawn table" button** on the Rare Dinos page (top-right,
  next to "Generate Random") — wipes the `ARKM_rare_spawns` event
  log without touching the configured pool.  Backed by the new
  `DELETE /api/v1/arkmania/rare-dinos/spawns` endpoint with optional
  `server_key` / `older_than_days` filters for future fine-grained
  cleanups.

### Changed

- ServerInstancesPage rewritten on the design-system classes
  (`.page-header`, `.card`, `.card-form`, `.form-grid`, `.machine-card`,
  `.badge`, `.btn-primary/secondary/ghost/danger`).  Almost all inline
  styles removed -- font sizes, spacing and colours now match the rest
  of the panel.
- "Containers" sidebar entry retired; the Instances page absorbs its
  list-view + scan responsibilities.
- `POST /api/v1/blueprints/sync` no longer scrapes 18 ARK Wiki pages
  (which added ~60s of latency, occasional 429s, and marginal gain
  over Dododex).  Sync is Dododex-only; the wiki helpers are kept
  in-module ready to re-enable if ever needed.  Operators reading the
  log now see an explicit `Blueprint sync: wiping N previous entries`
  line so a no-op run is distinguishable from a real refresh.
- `RateLimitMiddleware` exempts the polling endpoints (`/settings/status`,
  `/system-update/status`, `/health`) and raises the general per-IP
  quota from 120/min to 300/min so an active admin session can't
  429-lock itself.
- The frontend's GitHub-derived 429 messages now include the reset
  time + a hint to add `GITHUB_TOKEN` to `.env`.

### Fixed

- `[data-theme="light"]` selector for `color-scheme` was nested wrong
  (would only have matched an `<html>` inside a `data-theme="light"`
  element, which is impossible) — native dropdowns rendered with dark
  defaults on a white page.  Fixed plus belt-and-braces explicit
  `select option` background/colour so Firefox renders correctly too.
- `RareDinosPage` add-modal now warns up front when the local blueprint
  DB is empty + offers a deep link to Settings → Blueprints, instead
  of returning silent zero-result autocomplete.
- Self-update sudo probe (`POST /system-update/preflight`) used the
  strict `sudo -n -l <command>` form which doesn't match a sudoers
  rule ending with `*` when no argument is supplied.  Switched to the
  relaxed `sudo -n -l` listing + grep, matching the operator-readable
  manual verification.  Banner hint surfaces the concrete sudo error
  (`NOPASSWD missing`, `no rule for this user`, ...) instead of a
  generic "sudoers entry missing".
- `arkmaniagest.service` had `NoNewPrivileges=yes`, which silently
  vetoed every sudo from inside the service and made the in-UI
  self-update unusable -- flipped to `no` (the matching sudoers
  whitelist still constrains escalation to the single trusted
  `server-update.sh` path).  `PrivateTmp` flipped to `no` and `/tmp`
  added to `ReadWritePaths` so the detached update child + the
  post-restart backend share the status / log / tarball files.
- `server-update.sh` now writes `state=success` to the panel-side
  status JSON BEFORE calling `systemctl restart arkmaniagest`,
  because the script is in the panel's cgroup and gets SIGTERM-ed
  the moment systemd starts stopping the service.  Adds an `ERR`
  trap that writes `state=failed` on any non-zero exit earlier.
- `server-update.sh` auto-detects the GitHub-release tarball layout
  (`arkmaniagest-vX.Y.Z/` as a single top-level directory) and shifts
  ROOT one level deeper before the rsync -- the old logic blew away
  most of `/opt/arkmaniagest/` when fed a release-style archive.
  A follow-up sweep cleans up any orphan `arkmaniagest-v*/` directory
  left by previous broken runs.
- Hitting F5 on any panel page no longer kicks the user back to the
  login screen.  The JWT is now persisted in `sessionStorage` (cleared
  on tab close) and restored on boot via `authApi.me()`.
- Nginx `client_max_body_size` raised from 10 MB to 100 MB so Beacon
  uploads (~12 MB) reach the backend.
- `RequestSizeLimitMiddleware` exempts the `/blueprints/import-*`
  endpoints from the 10 MB cap so the Beacon upload isn't blocked
  by the global limit either.

### Tooling

- **`deploy/update-panel.ps1`** + **`deploy/update-panel.sh`**:
  interactive dev-side update scripts (push working tree to an
  existing panel host without cutting a GitHub release).  Honour
  `.deployignore`, support `--backend-only` / `--frontend-only` /
  `--no-deps` / `--dry-run`.
- `release.ps1` no longer aborts on vite stderr (PS 5.1 turned it
  into a NativeCommandError) and reads files as UTF-8 explicitly so
  em-dashes / accented characters don't round-trip to mojibake.
- `release.ps1` + `package-release.ps1` resolve `$PROJECT` two levels
  up from `deploy/maintainer/` (where they actually live).
- `full-deploy.sh` writes `/etc/sudoers.d/arkmaniagest` after
  `visudo -c` validation in phase 9, enabling the in-UI self-update
  on fresh installs.

---

## [2.3.7] - 2026-04-22

Hotfix release for two regressions surfaced by the first real-world
end-to-end test of the in-UI self-updater introduced in 2.3.5/2.3.6.

### Fixed

- **`server-update.sh` misread the GitHub release tarball layout**,
  wiping most of `/opt/arkmaniagest/` in the process.  The release
  workflow packs the code under a single top-level
  `arkmaniagest-vX.Y.Z/` directory; the old sync logic ran
  `rsync --delete $TMP/ $APP/` which saw only that one dir in source,
  interpreted every existing dir at the destination as "obsolete",
  and tried to delete `backend/`, `frontend/`, `deploy/` and friends.
  Partial success left the host unreachable (`deploy/` gone,
  `find: '/opt/arkmaniagest/deploy': No such file or directory`).

  Fix: detect when `$TMP` contains exactly one project-root-shaped
  directory and rsync FROM that inner dir instead.  A follow-up sweep
  also removes any `arkmaniagest-v*/` leftover from a botched prior
  run so the tree is self-healing.
- **F5 on any panel page kicked the operator back to the login
  screen**.  The JWT was held in a module-level variable with no
  persistence, so the in-memory state was wiped by every page reload.
  The token is now kept in `sessionStorage` (survives F5 inside the
  same tab, wiped on tab close) and `App.tsx` restores the session on
  boot via `authApi.me()` before falling back to the login route.
  The proper long-term fix is an httpOnly cookie + CSRF token;
  sessionStorage is a pragmatic middle ground with the same narrow
  XSS exposure as the old in-memory approach.

### Upgrade note

The 2.3.6 release tarball, if installed via the in-UI updater,
leaves `/opt/arkmaniagest/` in a half-broken state.  Recovery path:

```powershell
.\deploy\update-panel.ps1 -Server root@<panel-host>
```

which pushes a correctly-shaped (root-level) tarball of the dev
working tree and runs the new `server-update.sh` that cleans up the
orphan `arkmaniagest-v2.3.6/` directory on its way through.

---

## [2.3.6] - 2026-04-22

First release where the in-UI self-update actually works end-to-end --
2.3.5 shipped the UI button and the endpoint, but the systemd service
unit + the sudo probe + the restart race each silently broke the flow
in a different place.  All fixed here.

### Fixed

- **systemd unit contradicted the self-update path**: shipped with
  `NoNewPrivileges=yes`, which makes `sudo` refuse to elevate from
  inside the service with `sudo: The "no new privileges" flag is set,
  which prevents sudo from running as root`.  Flipped to `no`, plus
  `PrivateTmp=no` and `/tmp` added to `ReadWritePaths` so the detached
  update child and the post-restart backend see the same status /
  log files.  Threat-model compensation: the sudoers snippet still
  whitelists only a single literal path (`bash server-update.sh *`),
  so a panel compromise cannot escalate beyond (re-)running the
  already-trusted update pipeline.
- **Preflight sudo probe returned a false negative**: used
  `sudo -n -l bash <script>` which, on recent sudo versions, does not
  match a sudoers rule ending with `*` when no argument is supplied.
  Probe now runs `sudo -n -l` (without a command) and grep-checks for
  `server-update.sh` + `NOPASSWD`, matching the manual verification
  operators run in the README.
- **Preflight banner was uninformative**: the hint now surfaces the
  concrete reason (`no sudoers rule at all`, `NOPASSWD missing`,
  `sudo binary not in PATH`, ...) instead of a generic "Sudoers entry
  missing".
- **`server-update.sh` got SIGTERM-ed mid-restart**: the script runs
  inside the panel's own cgroup, and `systemctl restart arkmaniagest`
  is synchronous, so when systemd stops the old service it kills the
  still-running script -- the UI status poll could never transition
  to `success`.  The script now writes the final status JSON *before*
  the restart, and installs an `ERR` trap that writes `failed` on any
  non-zero exit earlier in the run, so the browser gets a clean
  terminal state regardless.
- **GitHub 429 / 403 rate-limit errors** now translate to a
  human-readable `"Try again in ~N minute(s). Add GITHUB_TOKEN to
  backend/.env to lift the limit from 60/h anonymous to 5000/h
  authenticated"` message in both `/version-check` and
  `/system-update/install`, and the `/version-check` cache honours
  `X-RateLimit-Reset` so the panel does not keep pounding GitHub
  during the lockout window.
- **Admin panel lockout via internal rate limiter**: the per-IP
  120 req/min window was eaten by `/settings/status` (pre-login
  polling), `/system-update/status` (install progress drawer) and
  `/health` (dashboard auto-refresh) combined, so an active admin
  could 429-lock themselves on a normal session.  Those three
  polling paths are now exempt from the counter, and the general
  quota is raised from 120 to 300/min.

### Tooling

- `deploy/update-panel.ps1` / `.sh`: fixed a PS 5.1 trailing-comma
  parse error in the `WriteAllText` invocation.

---

## [2.3.5] - 2026-04-22

### Added

- **In-UI self-update** (Settings -> General -> Updates card, new
  "Install update" button).  When a newer release is available on
  GitHub, an admin can now install it directly from the browser:
  - `GET  /api/v1/system-update/preflight` -- reports whether the
    sudoers entry, `server-update.sh` and `GITHUB_REPO` are in place;
    the UI uses it to enable/disable the button and explain what is
    missing.
  - `POST /api/v1/system-update/install` -- fetches the latest GitHub
    release metadata, downloads the Linux tarball to `/tmp`, verifies
    its SHA-256 against `SHA256SUMS`, then spawns `server-update.sh`
    in a detached process (`start_new_session=True`) so it survives
    the backend restart it triggers.
  - `GET  /api/v1/system-update/status` -- poll-friendly snapshot of
    the in-flight update, including a tail of `/tmp/arkmaniagest-update.log`.
  The UI polls `/status` every 2 s during the install and displays a
  live drawer with the build log, then re-checks `/health` and the
  version banner once the new backend is up.
- **`deploy/sudoers-arkmaniagest`**: drop this file under
  `/etc/sudoers.d/arkmaniagest` (mode 0440) to allow the panel user
  `arkmania` to run `server-update.sh` as root without a password.
  The snippet whitelists only the literal script path under bash, so
  a panel compromise cannot escalate via this entry.  `full-deploy.sh`
  installs it automatically (and reverts if `visudo -c` rejects it).
- **`deploy/update-panel.ps1`** and **`deploy/update-panel.sh`**:
  interactive dev-side update scripts.  Unlike the release-based
  flow, these pack the local working tree, upload it to an existing
  panel and run `server-update.sh` in place -- so a developer can
  iterate against a remote panel without cutting a GitHub release.
  Both honour `.deployignore`, auto-detect `deploy/deploy.conf`,
  support `--backend-only` / `--frontend-only` / `--no-deps`, and
  survive the backend restart via stdout streaming.

### Changed

- `full-deploy.sh` phase 9 now also installs the sudoers snippet,
  validated with `visudo -c`.  Existing deployments can enable the
  in-UI updater by running once:
  ```
  sudo install -m 0440 /opt/arkmaniagest/deploy/sudoers-arkmaniagest \
      /etc/sudoers.d/arkmaniagest
  ```

---

## [2.3.4] - 2026-04-22

### Added

- **ARK server instances module** (`/instances` page, `/api/v1/servers/*`).
  Full CRUD over `ARKM_server_instances` + lifecycle actions executed via
  SSH against POK-manager: **start / stop / restart / update / backup /
  status probe / rcon**.  Every call is audited into
  `ARKM_instance_actions` (stdout / stderr / exit code / duration) and
  the instance `status` column is transitioned (`starting` -> `running`,
  `stopping` -> `stopped`, `error` on failure, ...).
- **`ssh/pok_executor.py`**: new module that wraps POK-manager invocations
  through `PlatformAdapter` (bash on Linux, `wsl.exe` on Windows hosts),
  runs them off the event loop via `asyncio.to_thread`, and persists the
  outcome.  Long-running actions (e.g. `POK -update`, 10+ min) are
  supported; the per-call axios timeout on the UI side is bumped to 30
  minutes only for `/update`.
- **Global instance-action log endpoint** `GET /api/v1/instance-actions`
  with filters (`instance_id`, `machine_id`, `action`, `status`).

### Fixed

- **Backend boots on installs that emit empty `.env` values**.
  pydantic v2 refused to parse `PLUGIN_DB_PORT=""` into `int` and the
  service stayed in an `exited` loop after the installer wrote the real
  `.env`.  Added a `@field_validator(mode="before")` on every int / bool
  field that treats empty strings as "use the default".
- **`release.ps1` aborting on vite stderr**.  With
  `$ErrorActionPreference = "Stop"` any native command writing to stderr
  (including vite's progress lines) got promoted to a
  `NativeCommandError` before `$LASTEXITCODE` could be checked; fix
  lowers the preference for the build call only.
- **`release.ps1` mojibake on non-ASCII characters**.  `Get-Content -Raw`
  without `-Encoding UTF8` on PS 5.1 with the Italian locale re-read
  files as Windows-1252, so em-dashes / arrows / ellipses round-tripped
  to garbage when rewritten.  All three call sites now pass
  `-Encoding UTF8` explicitly.
- **`release.ps1` + `package-release.ps1` resolved `$PROJECT` wrong**.
  The scripts were moved under `deploy/maintainer/` but still did
  `$PSScriptRoot\..`, pointing at `deploy/` instead of the repo root
  ("cannot find path deploy\backend\app\main.py").
- **`full-deploy.sh` GeoIP nginx config**: the generated
  `/etc/nginx/conf.d/geoip2.conf` is now written directly from bash
  instead of via `awk` template substitution, which on Ubuntu's mawk
  silently flattened the country/whitelist multi-line variables into a
  single line ("unknown directive CH").  GeoIP DB fallback also
  extended to the current month + the previous 3 months so early-
  in-the-month deploys succeed before db-ip publishes the new DB.
- **`full-deploy.sh`**: npm is now upgraded to latest right after
  installing NodeSource Node.js 20 (silences the
  "new major version of npm available" notice on every deploy).

### UI

- New **"ARK Instances"** entry in the Main sidebar group
  (`/instances`), between Containers and Game Config.
- Per-row action toolbar with icons for start / stop / restart /
  probe / backup / update / edit / delete.  Delete gated to admin role;
  optional host-side stop before deletion.
- Expandable drawer below each row showing the 20 most recent audit
  entries with stdout/stderr/exit code/duration/user.
- `serverInstancesApi` + `instanceActionsApi` in `services/api.ts`;
  typed `ServerInstance`, `InstanceAction`, `InstanceActionResult`
  added to `types/index.ts`; `instances.*` i18n section in both
  `en.json` and `it.json`.

### Installer

- Both `install-panel.ps1` and `install-panel.sh` now dump
  `/var/log/arkmaniagest/backend-error.log` when the post-install
  `/health` poll times out — that's where uvicorn's stderr actually
  lives.  `journalctl` alone only shows systemd "Main process exited"
  noise, which is useless for diagnosing Python tracebacks.

---

## [2.3.3] - 2026-04-21

### Fixed

- **`install-panel.ps1` SSH test always failing** with
  `SSH test failed (exit ArkManiaGest-SSH-OK 0)`.  The helper
  functions `Invoke-SSH` / `Invoke-SCP` were returning
  `[stdout lines..., $LASTEXITCODE]` as a merged PowerShell pipeline,
  so the caller's `$test_rc` was an array, not an integer, and the
  `-ne 0` comparison was always truthy.
  Fix: every helper now routes the external-process output to
  `Out-Host` (or `Out-Null` for silent probes) and returns ONLY
  `$LASTEXITCODE`.  Added a second helper `Invoke-SSH-Quiet` for
  connectivity probes that must not echo to the console.

---

## [2.3.2] - 2026-04-21

### Fixed

- **`install-panel.ps1`**: the interactive installer failed to parse on
  Windows PowerShell 5.1 with the Italian UI locale.  Two issues were
  at play:
  - PowerShell 5.1 reads files without a UTF-8 BOM as Windows-1252, so
    the em-dashes (`—`) and ellipses (`…`) in comments and section
    banners broke the parser ("Token non riconosciuto").  All PS
    scripts are now ASCII-only.
  - `"@"` as a literal string inside a concatenation was parsed as a
    here-string opener.  Replaced with `[char]0x40` builder.
  - `"$var1:$var2"` interpolation was parsed as "scoped variable
    reference".  Replaced with `${var1}:${var2}` form (and string
    concatenation where safer).
- Same sanitisation applied to `deploy-remote.ps1`,
  `update-remote.ps1`, `maintainer/package-release.ps1`.

---

## [2.3.1] - 2026-04-21

First-class interactive installers and release-bundle cleanup.

### Added

- **`deploy/install-panel.ps1`** (Windows client) and
  **`deploy/install-panel.sh`** (Linux client): interactive installers
  that prompt for target server / domain / DB credentials / admin
  user, probe SSH (default keys or `ssh-agent` first; fall back to
  explicit key file or password), generate `deploy.conf` + `.env`
  with random `JWT_SECRET` / `FIELD_ENCRYPTION_KEY`, upload the
  release tree via SCP, and run `full-deploy.sh` on the remote host —
  then seed the first admin user via the `/settings/setup` endpoint.
- **`docs/INSTALL.en.md`** and **`docs/INSTALL.it.md`**: end-user
  installation guides in English and Italian, shipped inside the
  release bundle.
- README section "Panel on a Windows server" documenting the
  WSL2 + Ubuntu approach for hosting the panel on Windows VPSes.

### Changed

- Release bundles (`arkmaniagest-v*-windows.zip` /
  `arkmaniagest-v*-linux.tar.gz`) now contain **only** the scripts an
  end user needs to install or update the panel.  Maintainer scripts
  (`release.ps1`, `package-release.ps1`) moved to
  `deploy/maintainer/` and excluded from release artefacts via
  `.deployignore`.
- `.github/workflows/release.yml` keeps the user-facing `.ps1` / `.bat`
  helpers inside the Windows zip (previously all `*.ps1 *.bat *.vbs`
  were excluded because the shared exclude list served the Linux
  tarball too).  The Linux tarball still strips them, as before.

### Fixed

- **v2.3.0 Windows zip**: shipped without any `.ps1` script, making
  the interactive flow impossible from a Windows client.  Re-tagged
  and re-built.

---

## [2.3.0] - 2026-04-21

First public release.  Consolidates the entire V2 work behind a single
source-available repository: split panel/plugin databases, cross-platform
SSH support, the schema for managed Docker ARK ASA instances, a fully
bilingual (IT/EN) UI, release packaging, and an in-panel update checker.

### Added

- **Dual database architecture**: panel DB (users, SSH machines,
  settings, managed Docker instances) kept separate from the plugin DB
  (ArkMania game tables).  Configure with `DB_*` and `PLUGIN_DB_*` in
  `.env`; `PLUGIN_DB_*` empty → plugin falls back to the panel DSN, so
  legacy single-database installs keep working.
- **Managed instances schema** in the panel DB: `ARKM_server_instances`,
  `ARKM_instance_actions`, `ARKM_mariadb_instances`.  REST routes to
  manipulate these land in a follow-up release.
- **Cross-platform SSH layer** (`backend/app/ssh/platform.py`): a
  `PlatformAdapter` that wraps `docker`, `docker compose`, and
  `POK-manager.sh` invocations so they work transparently on native
  Linux hosts *and* Windows + WSL Ubuntu hosts.
- **i18n (IT/EN)**: every user-facing string on every page now goes
  through `react-i18next`.  Language toggle in the sidebar, default
  from the browser, persisted in `localStorage`.
- **SQL Console dual-DB toggle**: Panel DB / Plugin DB switch in the
  toolbar.
- **In-panel update checker**: `GET /settings/version-check` polls the
  GitHub Releases API (cached 1 h) and a card in General Settings shows
  the running version, the latest release, and a link to its notes.
- **Release packaging**:
  - `deploy/package-release.ps1` builds self-contained Linux and
    Windows bundles locally.
  - `.github/workflows/release.yml` publishes the same two artefacts
    plus `SHA256SUMS.txt` to a GitHub Release whenever a `v*` tag is
    pushed.  The release body is auto-populated from this CHANGELOG.
- **Community files**: `LICENSE` (source-available, non-commercial),
  `CONTRIBUTING.md` (contribution assignment clause), `SECURITY.md`,
  `.github/ISSUE_TEMPLATE/*`, `.github/PULL_REQUEST_TEMPLATE.md`, CI
  workflow.
- **`deploy/migrate-env.sh`**: idempotent backfill of new `.env`
  keys on upgrade.

### Changed

- README + CHANGELOG + all deploy scripts rewritten in English.
- `Specifiche/` → `docs/` with an English walkthrough of the ServerForge
  API reference.
- `deploy/deploy.conf` is no longer tracked; `deploy/deploy.conf.example`
  ships as the template.  Scripts fall back to the template with a
  warning when the real config is missing.
- History rewrite: earlier internal development has been squashed into
  a single "V2 baseline" commit; the git log now starts with V2.

### Security

- Sensitive IPs previously tracked in the repo (production server IP +
  admin office IP) have been scrubbed from git history via
  `git-filter-repo`.
- SSH passwords and passphrases stored AES-256-GCM encrypted in the
  panel DB (unchanged, documented).

### Licensing

- Project released as **source-available** under the **ArkManiaGest
  Source-Available License v1.0** (see `LICENSE`).  Commercial use is
  prohibited; deployment / redistribution require prior written
  authorisation from Lomatek / ArkMania.it (`info@arkmania.it`).

### Upgrade notes

- Run `deploy/migrations/001_arkmania_config_unique.sql` and
  `deploy/migrations/002_ssh_machines_os_type.sql` once on the live DB.
- If you upgrade an existing install: `deploy/migrate-env.sh` will
  add the new `PLUGIN_DB_*`, `GITHUB_REPO`, `GITHUB_TOKEN` keys to
  your `.env` with safe empty defaults.
- POK integration (container lifecycle routes, bootstrap endpoint,
  frontend management page) is deliberately NOT in 2.3.0 — it is the
  headline feature of the upcoming 2.4 line.

---

## [Unreleased] — Phase 2: Cross-platform SSH (Linux / Windows+WSL)

### New `PlatformAdapter` abstraction

Prerequisite for the POK bootstrap work: every `docker`, `docker compose`
and `POK-manager.sh` invocation now goes through a wrapper that
translates a bash command into whatever syntax the game host's OS
expects.

### Backend

- **`arkmaniagest_machines`**: new columns `os_type` (`linux` / `windows`,
  default `linux`) and `wsl_distro` (default `Ubuntu`).  The
  `server_default` transparently covers pre-existing rows.
- **`deploy/migrations/002_ssh_machines_os_type.sql`**: idempotent
  `ALTER TABLE` for deployments upgrading an existing DB.
- **`app/schemas/ssh_machine.py`**: new `OSTypeEnum` + `os_type` /
  `wsl_distro` fields on Create / Update / Read schemas.
- **`app/ssh/platform.py`**: new `PlatformAdapter` class (`wrap_shell`,
  `docker`, `compose`, `pok`, `prereqs_check_cmd`, `default_pok_base_dir`,
  `join_path`).  Correct bash single-quote escaping for the
  `wsl.exe -d <distro> -- bash -c '...'` wrapper on Windows hosts.
  `from_machine(dict)` falls back to `linux` for legacy rows.
- **`app/api/routes/machines.py`**: create / update / duplicate persist
  `os_type` / `wsl_distro`; the read endpoint returns them normalised.

### Frontend

- **`types/index.ts`**: new `OSType = "linux" | "windows"` +
  `os_type` / `wsl_distro` fields on `SSHMachine` / `SSHMachineCreate`.
- **`MachinesPage`**: "Host OS" selector (native Linux / Windows + WSL),
  WSL distro field shown only when Windows is selected, OS badge in the
  card header, and a dedicated "Host OS" detail inside the expanded
  panel.

### No new routes in Phase 2

The POK bootstrap and prereqs-check endpoints land in Phase 3 and will
reuse `PlatformAdapter.prereqs_check_cmd()` which is already in place.

---

## [Unreleased] — Phase 1: Docker/POK instance schema

### New tables (Panel DB)

Three panel-owned tables to host the ARK ASA instances managed through
POK-manager plus the MariaDB instances co-located on the same machines.
They are auto-created on the next startup via `create_app_tables()` on
the Panel DB only.

- **`ARKM_server_instances`** (35 columns) — one row per ARK ASA
  container.  Key fields: `machine_id`, `name`, `map_name`,
  `session_name`, `game_port` / `rcon_port`, `cluster_id`, mods,
  `container_name`, `image`, `mem_limit_mb`, `pok_base_dir` /
  `instance_dir`, feature flags (`mod_api` / `battleye` /
  `update_server` / …), runtime state + timestamps.  Admin and server
  passwords are stored AES-256-GCM encrypted in the `*_enc` columns.
- **`ARKM_instance_actions`** (15 columns) — lifecycle audit log
  (bootstrap / create / start / stop / restart / update / backup /
  delete / rcon / pok_sync).  Rows are preserved even after the related
  instance is deleted (`ON DELETE SET NULL` on `instance_id` /
  `machine_id` / `user_id`) so the history remains queryable.
- **`ARKM_mariadb_instances`** (17 columns) — one row per managed
  MariaDB container.  Root password AES-256-GCM, `databases_json` with
  the list of databases + users provisioned inside the container
  (per-database passwords encrypted too).

### Backend

- **`app/db/session.py`**: `create_app_tables()` now creates **only**
  the tables defined in `app.db.models.app`, even though `Base.metadata`
  also contains the ARK plugin ORM classes (`Players`, `ArkShopPlayers`,
  …).  The plugin tables stay owned by the game plugins and must never
  be touched by the panel.
- **`app/db/models/app.py`**: the three new ORM classes with explicit
  foreign keys to `arkmaniagest_machines` and `arkmaniagest_users`.
- **`app/schemas/server_instance.py`** / **`instance_action.py`** /
  **`mariadb_instance.py`**: Pydantic Create / Update / Read schemas
  with enums for state, update coordination role and action types.
  Passwords are never returned in read responses (only the
  `has_*_password` flags).
- **`app/core/store.py`**: async helpers `get_instance_async`,
  `get_all_instances_async`, `log_action_async`,
  `finalise_action_async`, `list_actions_async`, `get_mariadb_async`,
  `get_all_mariadb_async` + row-to-dict normalisers that decrypt
  passwords and sanitise the JSON inside MariaDB instances.

### No REST routes yet

The REST API (`/api/v1/instances/…`, `/api/v1/mariadb/…`) lands in the
following phases (POK bootstrap + instance CRUD), after the
cross-platform SSH layer is in place.

---

## [Unreleased] — Phase 0: Panel / Plugin DB separation

### Infrastructure refactor

First step of the Docker POK-manager effort: the panel database is
split from the game-plugin database.  This is a prerequisite for
hosting the new `ARKM_server_instances`, `ARKM_instance_actions`,
`ARKM_mariadb_instances` tables on the panel without polluting the
plugin schema.

#### Backend

- **`.env`**: new `PLUGIN_DB_HOST`, `PLUGIN_DB_PORT`, `PLUGIN_DB_NAME`,
  `PLUGIN_DB_USER`, `PLUGIN_DB_PASSWORD` variables.  When any of them
  is left empty the plugin connection transparently falls back to the
  panel DSN — existing single-DB deployments keep working without
  changes.
- **`app/core/config.py`**: new `plugin_database_url`,
  `plugin_db_host/port/name/user/password`, `plugin_db_is_separate`
  properties.
- **`app/db/session.py`**: second engine / session factory with
  `init_plugin_engine()` and a `get_plugin_db()` dependency (alongside
  `get_db` / alias `get_panel_db`).  New `close_plugin_engine()`
  wired in the lifespan handler.
- **`app/core/store.py`**: new `_sync_plugin_db_connection()` context
  manager for sync code that needs to target the plugin DB.
- **Routes switched to `get_plugin_db`**: `arkmania_bans`,
  `arkmania_rare_dinos`, `arkmania_transfer_rules`,
  `arkmania_leaderboard`, `arkmania_config`, `arkmania_decay`,
  `players`, `public`.  No route performs cross-DB joins: every
  left-join was between plugin tables (`ARKM_*` + native ARK
  `Players`), so queries remain atomic.
- **Panel routes unchanged** (`get_db`): `auth`, `machines`,
  `serverforge`, `settings`.
- **SQL Console**: the `/sql/execute`, `/sql/tables`,
  `/sql/tables/{name}/schema` endpoints now accept
  `database: "panel" | "plugin"` (default: `panel`).
- **`GET /settings/database`**: schema upgraded to
  `DualDatabaseConfigRead` with `panel` + `plugin` blocks + the
  `plugin_is_separate` / `plugin_configured` flags.
- **New endpoint**: `POST /settings/database/test-plugin` to test the
  plugin DB with the credentials currently in `.env`.
- **`/health`**: new `plugin_db_ready` field.

#### Frontend

- **`DatabaseSettingsPage`**: renders two separate cards (Panel /
  Plugin), each with its own connection parameters and Test button.
  "separate" / "shared with panel" badge on the plugin card + a hint
  explaining the fallback.
- **`SqlConsolePage`**: Panel DB / Plugin DB toggle in the toolbar.
  Switching the target reloads the tables listing and resets the
  schema accordion.  Every `Execute` includes the selected target.
- **Types**: new `DualDatabaseConfig` + `SqlDatabaseTarget`.

#### Developer setup

- POK reference (`reference/POK-ASA-Server/`) is now cloned locally and
  listed in `.gitignore` as the reference for Phase 3 (ARK ASA
  container bootstrap).

---

## Historical

Earlier development of ArkManiaGest (migration from the local vault to
the `.env` + DB architecture, introduction of the ArkMania plugin
editor, ServerForge import, shop editor, blueprint database, and the
SSH scanner) has been consolidated into a single baseline commit
("Unificazione commit per V2 gestionale arkmania") at the start of
the V2 work.  The detailed timeline of that pre-V2 history is no
longer tracked in this file; the squashed baseline is the starting
point of the public repository.
