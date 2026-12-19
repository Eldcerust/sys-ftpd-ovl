# Why FTP refuses to enable — root-cause diagnosis

Scope: fork `Eldcerust/sys-ftpd-ovl` of `SegFault42/sys-ftpd-ovl` at commit
`3d3a468` (tag 1.0.2 / Makefile `APP_VERSION 1.0.1`), analyzed 2026-12-19.

## Summary

The upstream overlay cannot enable FTP because it contains no FTP control code:
it only reads the console hostname and renders one `"Ip :"` list item. Beyond
that, FTP availability depends on the `sys-ftpd` sysmodule being
installed/running and configured with usable credentials. On newer
firmware/Ultrahand, the patched control fork (`Alpacinator/sys-ftpd-ovl`,
referenced by open issue #4) is needed. In that control fork, launch failures
are silent because `pmshellLaunchProgram` results are discarded and nothing is
logged — which also looks like "refuses to enable".

## Evidence — primary cause: overlay has no enable path

- `SegFault42/sys-ftpd-ovl` `source/main.cpp` (81 lines) calls only
  `gethostname()`, adds `new tsl::elm::ListItem("Ip : ", hostname)`, and
  `handleInput()` returns `false` with no toggle. No `pmshell*`/`pmdmnt*` calls,
  no config writes, no sockets.
- `git log -p --all -- source/main.cpp` searched for
  `pmshell|pmdmnt|enable|toggle|ftp|start` shows only title/version changes;
  no control code ever existed in the repo history.
- Repo issue #1 (connection error) owner reply: "You should have sys-ftpd
  running. This is just an overlay."
  <https://github.com/SegFault42/sys-ftpd-ovl/issues/1>
- Repo issue #4 (open, "Updated for FW 22.1.0") says upstream stopped working
  in Ultrahand and points to patched fork `Alpacinator/sys-ftpd-ovl`:
  <https://github.com/SegFault42/sys-ftpd-ovl/issues/4>

## Evidence — secondary cause: sys-ftpd requirements (server side)

- Sysmodule files must be at
  `sd:/atmosphere/contents/420000000000000E/exefs.nsp` and `toolbox.json`
  (`cathery/sys-ftpd` README).
- Credentials: `sd:/config/sys-ftpd/config.ini` must have non-empty
  `[User] user:=` + `[Password] password:=`, or `[Anonymous] anonymous:=1`.
  Otherwise `source/ftp.c` in `cathery/sys-ftpd` replies `430 Unknown user or
  password, please check /config/sys-ftpd/config.ini` or `430 User or password
  are not set. They must be set in /config/sys-ftpd/config.ini` (lines
  ~4233/4241).
- Missing config: `ftp_init()` reads `[Port] port:` with default `"dummy"` and
  passes it to `atoi()`, yielding 0 -> binds an ephemeral port instead of 5000,
  so client connections to 5000 are refused.
- Bind/listen failure (port conflict or network down): `ftp_init()` returns -1
  and the main loop exits with `LOOP_EXIT` instead of retrying, leaving the
  sysmodule stopped. `poll()` returning `ENETDOWN` requests a restart
  (`LOOP_RESTART`).
- Launching the sysmodule uses program ID `0x420000000000000E`. The control
  fork toggles auto-start via
  `sdmc:/atmosphere/contents/420000000000000E/flags/boot2.flag`.

## If using the control fork (Alpacinator)

- Enable path: `isRunning()` calls
  `pmdmntGetProcessId(&pid, 0x420000000000000E)`; `startModule()` calls
  `pmshellLaunchProgram(0, &loc, nullptr)` with
  `NcmProgramLocation{.program_id = 0x420000000000000E, .storageID = NcmStorageId_None}`.
- Silent failure: `startModule()` discards the `Result` returned by
  `pmshellLaunchProgram`; `enableBoot()` ignores `mkdir`/`fopen` failures; the
  fork has no logging. A failed launch therefore looks identical to "FTP
  refuses to enable" (status stays Off).
- Its `GuiMain` constructor reads then immediately rewrites `config.ini` via
  `writeConfig()`; unrecognized keys/comments are dropped, and defaults produce
  empty user/password with `anonymous=0` -> 430 login rejection.
- Requirements from its README: Atmosphere >= 1.10.0, Ultrahand or Tesla Menu
  with nx-ovlloader, and build patches for libnx 4.12 / gcc 15 on newer
  firmware.

## What this fork adds (diagnosis logging + on-device probe)

`source/main.cpp` now probes and logs:

- `pmdmntGetProcessId(&pid, 0x420000000000000E)` ->
  `daemon_running`, `pid`, `result`
- `sdmc:/config/sys-ftpd/config.ini` existence plus booleans `user_set`,
  `password_set`, `anonymous`, and `port` (secret values are reduced to
  booleans and never logged)
- Warnings for: sysmodule not running; config missing; credentials not
  configured
- UI list items: `sys-ftpd : Running/Not running`,
  `Config : Ready/Credentials not set/Missing`, `Port : <port>`

Log file: `sdmc:/config/sys-ftpd/logs/sys-ftpd-ovl.log`.

### Quick triage from the log

| daemon_running | config_present | credentials_ready | Meaning / action |
|---|---|---|---|
| false | any | any | Start/install sys-ftpd sysmodule (or use a control overlay / reboot) |
| true | false | any | Create config.ini; set user/password or anonymous=1; restart sysmodule |
| true | true | false | Set credentials or anonymous=1; FTP returns 430 login rejection |
| true | true | true | Overlay shows ready; if connection still fails check port conflict, network state, and firewall/AP isolation |

## Fix path

1. Client-side: install the `sys-ftpd` sysmodule release, write `config.ini`
   with credentials or `anonymous=1` (port 5000), reboot, ensure the sysmodule
   is running. On FW 22.1.0 / current Ultrahand, use the patched control fork
   if the 18.0.1 build fails to load.
2. In this fork, if the overlay itself must toggle FTP: port the control path
   with explicit `Result` logging around `pmshellLaunchProgram` /
   `pmshellTerminateProgram`, validate `pmdmntGetProcessId`, add a start/stop
   toggle, preserve unknown config keys on write, and surface launch results.
   This is left as a follow-up (diagnosis only here; no Switch hardware or
   devkitPro toolchain is available in this environment for build/runtime
   verification).
