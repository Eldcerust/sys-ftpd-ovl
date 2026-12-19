# sys-ftpd-ovl fork notes (`logging-audit`)

## Repository state

- Fork: <https://github.com/Eldcerust/sys-ftpd-ovl> (from `SegFault42/sys-ftpd-ovl`)
- Local clone: `/home/alvin/Documents/Random/sys-ftpd-ovl`
- Branch: `logging-audit` (merged to `master` for release `1.1.0`); remotes `origin` = fork, `upstream` = SegFault42/sys-ftpd-ovl
- Upstream commit analyzed: `3d3a468` (tag 1.0.2; Makefile `APP_VERSION 1.0.1`)
- Fork version: `1.1.0` (`Makefile` and `OVL_VERSION`)
- `libs/libtesla` submodule: fast-forwarded to `f766e9b` (2023-05-27); patched
  headers vendored at `include/tesla.hpp` + `include/stb_truetype.h`

## Deliverables

### 1. Exhaustive logging

- `source/ovl_log.hpp`: SD-card logger writing
  `sdmc:/config/sys-ftpd/logs/sys-ftpd-ovl.log`, rotating to
  `sys-ftpd-ovl.old.log` at 256 KiB, mounting/unmounting `sdmc` per write,
  INFO/WARN/ERROR levels, uptime ms and sequence number.
- `source/main.cpp`: 39 `OVL_LOG_*` sites covering `main`, constructors and
  destructors, `initServices`/`exitServices`, `onShow`/`onHide`,
  `loadInitialGui`, `createUI` (hostname success/failure/empty, sys-ftpd probe),
  `update` frame heartbeat (every 600 frames), and `handleInput` (first call and
  every `keysDown` event), plus FTP probe warnings/info.
- Build fix: `source/main.cpp` uses the modern libnx signatures
  (`HidTouchState`, `HidAnalogStickState`, `.x`/`.y`).

### 2. Auto-update check

- Finding: upstream has no in-app auto-updater; there is no HTTP client,
  downloader, or self-replacement code in source or git history.
- Added `scripts/check_updates.py`: read-only GitHub releases GET, compares
  `APP_VERSION` in `Makefile`; supports `--json`, `--fail-if-update`,
  `--log-file`, `--timeout`. `python3 -m py_compile` passed.
- Live run after version bump: current `APP_VERSION` 1.1.0; upstream latest
  release 1.0.2 (published 2024-05-22T09:56:03Z); fork 404 handled pre-release;
  result `up to date (1.1.0 >= 1.0.2)`; exit 0.

### 3. Fragmented encrypted GitHub PAT `.env` builder

- `scripts/pat_env_builder.py`: default 3 shards, each encrypted with
  AES-256-GCM using a scrypt-derived key (n=2^15, r=8, p=1, len=32); metadata
  stores no token; catches wrong passphrase/tampering via AEAD.
- Storage: `.secrets/pat-fragments/` (gitignored, mode 0700/0600). Passphrase
  key at `~/.config/sys-ftpd-ovl/pat-passphrase` (mode 0600, outside repo).
- Subcommands: `init-passphrase`, `store --token-stdin`, `build --out .env`
  (mode 0600), `exec -- <cmd>` (sets `GH_TOKEN`/`GITHUB_TOKEN` in child env
  only), `check`, `status`. The token value is never printed.
- Validation: fake-token round trip in loop scratch
  (`.multiloop/active/ftpd-ovl/logging-audit/pat-roundtrip`): `.env` contents
  matched, mode 600, `exec` env matched, wrong passphrase rejected, tampered
  shard rejected. User-supplied PAT entered via Shell Yeah hidden prompt (93
  chars, never printed/read); `check` OK; `exec -- gh api user --jq .login`
  returned `Eldcerust`.
- `.gitignore` additions: `.env`, `.env.*`, `!.env.example`, `.secrets/`,
  `__pycache__/`, `*.pyc`, `build/`, `dist/`, `*.ovl`, `*.nacp`, `*.nro`.

### 4. FTP-enable root-cause diagnosis

- `docs/FTP_ENABLE_DIAGNOSIS.md`:
  - upstream `source/main.cpp` has no enable/control path (only hostname/IP
    list item; history has no pmshell/pmdmnt/toggle code);
  - upstream issue #1 owner confirmation: "You should have sys-ftpd running.
    This is just an overlay.";
  - issue #4 (FW 22.1.0) points to the patched `Alpacinator/sys-ftpd-ovl`
    control fork;
  - sys-ftpd requirements: config.ini needs non-empty user+password or
    `anonymous=1`, otherwise 430 login rejection; missing config makes port
    parse to 0 (ephemeral) so port 5000 is refused; `ftp_init()` failure exits
    the sysmodule;
  - control fork silent failure: `pmshellLaunchProgram` `Result` is discarded
    and the fork has no logging;
  - boot flag path `sdmc:/atmosphere/contents/420000000000000E/flags/boot2.flag`.
- `source/main.cpp` adds `FtpProbe`: `pmdmntGetProcessId` for TID
  `0x420000000000000E` plus read-only `config.ini` parsing to booleans/port
  (secret values never logged); UI items `sys-ftpd`, `Config`, `Port`; WARN
  branches for stopped daemon / missing config / unset credentials; triage
  table in the doc.

## Filed issues

Created on the fork with `scripts/pat_env_builder.py exec -- gh issue create`
(encrypted PAT store; the fork initially had issues disabled and was enabled
via `PATCH repos/Eldcerust/sys-ftpd-ovl has_issues=true`):

- #1 FTP cannot be enabled from this overlay: root cause and fix path —
  <https://github.com/Eldcerust/sys-ftpd-ovl/issues/1>
- #2 Add exhaustive overlay logging and read-only update check —
  <https://github.com/Eldcerust/sys-ftpd-ovl/issues/2>
- #3 Add fragmented encrypted GitHub PAT store and .env builder —
  <https://github.com/Eldcerust/sys-ftpd-ovl/issues/3>

## Build and release (1.1.0)

- Headers: `include/tesla.hpp` + `include/stb_truetype.h` vendored from
  `WerWolv/libtesla` master `f766e9b` with compatibility patches:
  `ScissoringConfig()`/4-arg constructor added and font cache key computed with
  `std::memcpy` (C++17/GCC 15, no strict-aliasing warning).
- Built in `devkitpro/devkita64:20260219` (devkitA64 GCC 15.2.0, libnx) via
  Docker mounted at `/work/sys-ftpd-ovl`: clean compile, zero warnings/errors.
- Artifacts: `sys-ftpd-ovl.ovl` 352,312 bytes, SHA-256
  `1ff38f8921032b1a32eebe7c410bdd53613c0277dee5268572eb11f7a67c40af`;
  `sys-ftpd-ovl.nacp` 16,384 bytes; embedded log strings verified with
  `strings`.
- Install zip: `dist/sys-ftpd-ovl-1.1.0.zip` (159,286 bytes), SHA-256
  `c3060cff52edc92a954ccb9430472c14cab249594e55f9e44f15a2701a0d0203`,
  containing `switch/.overlays/sys-ftpd-ovl.ovl`; integrity test OK.
- GitHub release `1.1.0` asset: <https://github.com/Eldcerust/sys-ftpd-ovl/releases/download/1.1.0/sys-ftpd-ovl-1.1.0.zip>

## Verification evidence

- Multiloop lane `ftpd-ovl/logging-audit`: baseline 7 open items; progress
  7 → 6 → 5 → 4 → 3 → 2 → 1 → 0.
- Guard passed each iteration: no plaintext PAT patterns in `sys-ftpd-ovl`
  (excluding `.git` and `.multiloop`) and all `*.sh` pass `bash -n`.
- Additional checks: `python3 -m py_compile scripts/check_updates.py
  scripts/pat_env_builder.py`; live update check; PAT builder round-trip and
  real store/check/exec; `git check-ignore` confirms `.env`, `.secrets/`, and
  `__pycache__/` are ignored.
- Work committed on `logging-audit`, merged to `master`, pushed to `origin`;
  release tag `1.1.0` and asset zip published.

## Known limitations / follow-ups

- The `.ovl` was built cleanly but not runtime-tested on Switch hardware here.
- The overlay still does not start/stop `sys-ftpd`; only diagnosis/probe/status
  was added. A control toggle would require porting the control path with
  explicit launch-result logging (see fix path in the diagnosis doc).
- Encrypted PAT shards and the local passphrase key exist only on this host and
  are never committed.
