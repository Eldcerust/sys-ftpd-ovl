# sys-ftpd-ovl
ovl for sysftpd homebrew

## Unofficial sys-ftpd overlay

Made it for my personal use

### Screenshot
![](https://gbatemp.net/proxy.php?image=https%3A%2F%2Fi.gyazo.com%2F50c537fc9fe3bd6d8cf91802586e3676.jpg&hash=a2328c327baacd6ab25774a4d0fa2a0d)

### Build

The libtesla headers used by this fork are vendored in `include/` (from
`WerWolv/libtesla` master `f766e9b`, patched for current libnx / GCC 15:
`ScissoringConfig` constructors and a `std::memcpy` font cache key). Requires
devkitPro with `switch-dev` (devkitA64 + libnx) and GNU make:

```
$ git clone https://github.com/Eldcerust/sys-ftpd-ovl
$ cd sys-ftpd-ovl
$ make
```

Using the official devkitPro Docker image:

```
$ docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -v "$PWD":/work/sys-ftpd-ovl -w /work/sys-ftpd-ovl \
    devkitpro/devkita64:20260219 bash -lc 'make'
```

Output: `sys-ftpd-ovl.ovl` (this fork is version 1.1.0).

### Download

https://github.com/Eldcerust/sys-ftpd-ovl/releases/download/1.1.0/sys-ftpd-ovl-1.1.0.zip

### Installation

Extract `sys-ftpd-ovl-1.1.0.zip` to the root of your SD card so the overlay
lands at `sd:/switch/.overlays/sys-ftpd-ovl.ovl`, or copy
`sys-ftpd-ovl.ovl` to `/switch/.overlays/` manually.

### Logging

Overlay activity is logged to `sdmc:/config/sys-ftpd/logs/sys-ftpd-ovl.log`.
The log records startup/exit, service and visibility callbacks, GUI creation,
hostname lookup results/errors, input events, and a periodic frame heartbeat.
When the active log reaches 256 KiB it is rotated to `sys-ftpd-ovl.old.log`.

### Auto-update check (host-side, read-only)

There is no in-app auto-updater in this overlay: the source contains no
HTTP client, downloader, or self-replacement path. The overlay logs only its
build version and a note that update checks are host-side.

To compare `APP_VERSION` in `Makefile` with the latest GitHub release, run:

```
python3 scripts/check_updates.py
```

Options: `--json`, `--fail-if-update` (exit 10 when a newer tag exists),
`--log-file PATH`, and `--timeout SECONDS`. The check is read-only and never
downloads or overwrites the `.ovl`.

### GitHub PAT .env builder (fragmented, encrypted)

`scripts/pat_env_builder.py` stores a GitHub PAT as encrypted fragments and
builds a `.env` file only on demand. Requirements: Python 3 and the
`cryptography` package. Nothing secret is ever committed, `.env`/`.secrets/`
are gitignored, and the tool never prints the token value.

```
# 1. Create a local passphrase key outside the repo (~/.config/sys-ftpd-ovl/pat-passphrase, mode 0600)
python3 scripts/pat_env_builder.py init-passphrase

# 2. Store the token as 3 AES-256-GCM encrypted shards (scrypt-derived key); avoids argv exposure
gh auth token | python3 scripts/pat_env_builder.py store --token-stdin

# 3. Verify decryption and gitignore state without printing the secret
python3 scripts/pat_env_builder.py check

# 4a. Materialise .env (mode 0600, gitignored) when a tool needs a file
python3 scripts/pat_env_builder.py build --out .env

# 4b. Or run a command with GH_TOKEN/GITHUB_TOKEN in its environment only
python3 scripts/pat_env_builder.py exec -- gh issue list -R Eldcerust/sys-ftpd-ovl
```

Other subcommands: `status` (metadata only). Passphrase sources in order:
`--passphrase-file`, `PAT_ENV_PASSPHRASE_FILE`, `PAT_ENV_PASSPHRASE`, the
local key file (override with `--key-file` or `SYS_FTPD_OVL_PAT_KEYFILE`), then
an interactive prompt. Token inputs: `--token-stdin`, `PAT_ENV_TOKEN`, or a
prompt. The passphrase key stays outside the repo by default; for stronger
separation, supply `PAT_ENV_PASSPHRASE` yourself and delete the key file.

### FTP enable troubleshooting

FTP is provided by the `sys-ftpd` sysmodule, not by this overlay alone. The
overlay now probes and logs whether the sysmodule is running and whether
`sdmc:/config/sys-ftpd/config.ini` has usable credentials, and shows
`sys-ftpd`, `Config`, and `Port` status items. See
[docs/FTP_ENABLE_DIAGNOSIS.md](docs/FTP_ENABLE_DIAGNOSIS.md) for root-cause
evidence, the triage table, and the fix path.
