#!/usr/bin/env python3
"""Fragmented, encrypted GitHub PAT store and .env builder for sys-ftpd-ovl.

The PAT is split into shards, each shard is encrypted with AES-256-GCM using a
scrypt-derived key, and the ciphertexts are written under .secrets/part-XX.enc
(default path, gitignored). No plaintext token is written to the repository or
printed by this tool. `build` materialises a mode-0600 .env file on demand;
`exec` injects GH_TOKEN/GITHUB_TOKEN into a child process without writing .env.
"""

from __future__ import annotations

import argparse
import base64
import getpass
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

try:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
except Exception as exc:  # pragma: no cover - exercised only when dependency is missing
    CRYPTO_IMPORT_ERROR: Exception | None = exc
else:
    CRYPTO_IMPORT_ERROR = None

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_STORE_DIR = REPO_ROOT / ".secrets" / "pat-fragments"
DEFAULT_KEY_FILE = Path.home() / ".config" / "sys-ftpd-ovl" / "pat-passphrase"
DEFAULT_OUT = REPO_ROOT / ".env"

MAGIC = b"SFPATv1\n"
NONCE_LEN = 12
SCRYPT_N = 2 ** 15
SCRYPT_R = 8
SCRYPT_P = 1
KEY_LEN = 32
MIN_SHARDS = 2
MAX_SHARDS = 8


class BuilderError(Exception):
    pass


def require_crypto() -> None:
    if CRYPTO_IMPORT_ERROR is not None:
        raise BuilderError(
            "python package 'cryptography' is required: "
            f"pip install cryptography ({CRYPTO_IMPORT_ERROR})"
        )


def resolve_store_dir(args: argparse.Namespace) -> Path:
    raw = getattr(args, "store_dir", None)
    path = Path(raw).expanduser() if raw else DEFAULT_STORE_DIR
    return path.resolve()


def resolve_key_file(args: argparse.Namespace) -> Path:
    raw = (
        getattr(args, "key_file", None)
        or os.environ.get("SYS_FTPD_OVL_PAT_KEYFILE")
        or str(DEFAULT_KEY_FILE)
    )
    return Path(raw).expanduser()


def resolve_passphrase(args: argparse.Namespace, *, prompt: bool) -> str:
    path = getattr(args, "passphrase_file", None) or os.environ.get("PAT_ENV_PASSPHRASE_FILE")
    if path:
        lines = Path(path).expanduser().read_text(encoding="utf-8").splitlines()
        if not lines or not lines[0]:
            raise BuilderError(f"passphrase file is empty: {path}")
        return lines[0]

    env_passphrase = os.environ.get("PAT_ENV_PASSPHRASE")
    if env_passphrase:
        return env_passphrase

    key_path = resolve_key_file(args)
    if key_path.is_file():
        lines = key_path.read_text(encoding="utf-8").splitlines()
        if lines and lines[0]:
            return lines[0]

    if prompt and sys.stdin.isatty():
        first = getpass.getpass("PAT store passphrase: ")
        if not first:
            raise BuilderError("empty passphrase")
        second = getpass.getpass("Repeat passphrase: ")
        if first != second:
            raise BuilderError("passphrases do not match")
        return first

    raise BuilderError(
        "no passphrase source: run `init-passphrase` first, or set "
        "PAT_ENV_PASSPHRASE / PAT_ENV_PASSPHRASE_FILE"
    )


def derive_key(passphrase: str, salt: bytes, n: int, r: int, p: int, length: int) -> bytes:
    kdf = Scrypt(salt=salt, length=length, n=n, r=r, p=p)
    return kdf.derive(passphrase.encode("utf-8"))


def read_token_input(args: argparse.Namespace) -> str:
    if getattr(args, "token_stdin", False):
        data = sys.stdin.read()
    elif os.environ.get("PAT_ENV_TOKEN"):
        data = os.environ["PAT_ENV_TOKEN"]
    elif sys.stdin.isatty():
        data = getpass.getpass("GitHub PAT: ")
    else:
        raise BuilderError(
            "no token input: pipe a token with --token-stdin "
            "(e.g. `gh auth token | pat_env_builder.py store --token-stdin`) "
            "or set PAT_ENV_TOKEN"
        )

    token = data.strip()
    if not token:
        raise BuilderError("empty token")
    if len(token) < 10:
        raise BuilderError("token is too short")
    if any(ch.isspace() for ch in token):
        raise BuilderError("token contains whitespace")
    return token


def load_token(store_dir: Path, passphrase: str) -> str:
    require_crypto()
    meta_path = store_dir / "meta.json"
    if not meta_path.is_file():
        raise BuilderError(f"no PAT store found at {store_dir}; run `store` first")

    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise BuilderError(f"cannot read {meta_path}: {exc}") from exc

    if meta.get("format") != 1:
        raise BuilderError("unsupported PAT store format")
    shards = meta.get("shards")
    files = meta.get("files")
    if not isinstance(shards, int) or not (MIN_SHARDS <= shards <= MAX_SHARDS):
        raise BuilderError("invalid shard count in metadata")
    if not isinstance(files, list) or len(files) != shards:
        raise BuilderError("fragment list does not match shard count")

    kdf = meta.get("kdf")
    if not isinstance(kdf, dict):
        raise BuilderError("missing kdf metadata")
    try:
        salt = base64.b64decode(kdf["salt"], validate=True)
        n = int(kdf["n"])
        r = int(kdf["r"])
        p = int(kdf["p"])
        length = int(kdf["length"])
    except Exception as exc:
        raise BuilderError(f"invalid kdf metadata: {exc}") from exc

    if not (2 ** 14 <= n <= 2 ** 20):
        raise BuilderError("kdf n out of range in metadata")
    if not (1 <= r <= 32) or not (1 <= p <= 16) or length != KEY_LEN:
        raise BuilderError("kdf parameters out of range in metadata")

    key = derive_key(passphrase, salt, n, r, p, length)
    aes = AESGCM(key)
    parts: list[bytes] = []
    for index, name in enumerate(files):
        if not isinstance(name, str) or "/" in name or "\\" in name or name.startswith("."):
            raise BuilderError("invalid fragment filename in metadata")
        shard_path = store_dir / name
        if not shard_path.is_file():
            raise BuilderError(f"missing fragment: {shard_path}")
        blob = shard_path.read_bytes()
        if not blob.startswith(MAGIC):
            raise BuilderError(f"bad fragment header: {name}")
        nonce = blob[len(MAGIC):len(MAGIC) + NONCE_LEN]
        ciphertext = blob[len(MAGIC) + NONCE_LEN:]
        if len(nonce) != NONCE_LEN or not ciphertext:
            raise BuilderError(f"truncated fragment: {name}")
        aad = f"sys-ftpd-ovl-pat-v1:{index}:{shards}".encode("utf-8")
        try:
            parts.append(aes.decrypt(nonce, ciphertext, aad))
        except InvalidTag as exc:
            raise BuilderError(
                "fragment authentication failed (wrong passphrase or tampered store)"
            ) from exc

    padded = b"".join(parts)
    try:
        token_length = int(meta["token_length"])
    except Exception as exc:
        raise BuilderError("invalid token_length in metadata") from exc
    if token_length <= 0 or token_length > len(padded):
        raise BuilderError("token_length out of range in metadata")

    try:
        token = padded[:token_length].decode("utf-8")
    except UnicodeDecodeError as exc:
        raise BuilderError("decrypted token is not valid UTF-8") from exc
    if not token or any(ch.isspace() for ch in token):
        raise BuilderError("decrypted token is malformed")
    return token


def cmd_init_passphrase(args: argparse.Namespace) -> int:
    key_path = resolve_key_file(args)
    if key_path.exists() and not args.force:
        raise BuilderError(f"key file already exists: {key_path}; pass --force to replace")
    parent_existed = key_path.parent.exists()
    key_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not parent_existed:
        try:
            os.chmod(key_path.parent, 0o700)
        except OSError:
            pass
    passphrase = secrets.token_urlsafe(48)
    fd = os.open(str(key_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(passphrase + "\n")
    os.chmod(key_path, 0o600)
    print(f"[pat_env_builder] wrote passphrase key {key_path} (mode 0600, value not printed)")
    return 0


def cmd_store(args: argparse.Namespace) -> int:
    require_crypto()
    store_dir = resolve_store_dir(args)
    token = read_token_input(args)
    shards = args.shards
    if not (MIN_SHARDS <= shards <= MAX_SHARDS):
        raise BuilderError(f"--shards must be between {MIN_SHARDS} and {MAX_SHARDS}")
    passphrase = resolve_passphrase(args, prompt=True)

    salt = secrets.token_bytes(16)
    key = derive_key(passphrase, salt, SCRYPT_N, SCRYPT_R, SCRYPT_P, KEY_LEN)
    aes = AESGCM(key)

    token_bytes = token.encode("utf-8")
    pad_len = (-len(token_bytes)) % shards
    padded = token_bytes + secrets.token_bytes(pad_len)
    chunk_size = len(padded) // shards

    parent_existed = store_dir.parent.exists()
    store_dir.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not parent_existed:
        try:
            os.chmod(store_dir.parent, 0o700)
        except OSError:
            pass
    temp_dir = Path(tempfile.mkdtemp(prefix="pat-fragments-", dir=str(store_dir.parent)))
    try:
        os.chmod(temp_dir, 0o700)
        files: list[str] = []
        for index in range(shards):
            shard = padded[index * chunk_size:(index + 1) * chunk_size]
            nonce = secrets.token_bytes(NONCE_LEN)
            aad = f"sys-ftpd-ovl-pat-v1:{index}:{shards}".encode("utf-8")
            ciphertext = aes.encrypt(nonce, shard, aad)
            filename = f"part-{index:02d}.enc"
            shard_path = temp_dir / filename
            shard_path.write_bytes(MAGIC + nonce + ciphertext)
            os.chmod(shard_path, 0o600)
            files.append(filename)

        meta = {
            "format": 1,
            "cipher": "AES-256-GCM",
            "kdf": {
                "name": "scrypt",
                "salt": base64.b64encode(salt).decode("ascii"),
                "n": SCRYPT_N,
                "r": SCRYPT_R,
                "p": SCRYPT_P,
                "length": KEY_LEN,
            },
            "shards": shards,
            "token_length": len(token_bytes),
            "padding_length": pad_len,
            "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "files": files,
        }
        meta_path = temp_dir / "meta.json"
        meta_path.write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.chmod(meta_path, 0o600)

        if store_dir.exists():
            shutil.rmtree(store_dir)
        os.rename(temp_dir, store_dir)
    except Exception:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise

    print(
        f"[pat_env_builder] stored token ({len(token)} chars) as {shards} "
        f"AES-256-GCM/scrypt encrypted shards in {store_dir} (mode 0700)"
    )
    print("[pat_env_builder] token value was not printed")
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    store_dir = resolve_store_dir(args)
    passphrase = resolve_passphrase(args, prompt=True)
    token = load_token(store_dir, passphrase)
    out_path = Path(args.out).expanduser()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    content = (
        "# Generated by scripts/pat_env_builder.py from encrypted fragments. Do not commit.\n"
        f"GH_TOKEN={token}\n"
        f"GITHUB_TOKEN={token}\n"
    )
    temp_path = out_path.with_name(f"{out_path.name}.tmp.{os.getpid()}")
    fd = os.open(str(temp_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        os.chmod(temp_path, 0o600)
        os.replace(temp_path, out_path)
    except Exception:
        try:
            temp_path.unlink()
        except OSError:
            pass
        raise
    print(f"[pat_env_builder] wrote {out_path} (mode 0600, GH_TOKEN + GITHUB_TOKEN); token value not printed")
    return 0


def cmd_exec(args: argparse.Namespace) -> int:
    command = list(args.cmd)
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        raise BuilderError("exec requires a command after --")

    store_dir = resolve_store_dir(args)
    passphrase = resolve_passphrase(args, prompt=True)
    token = load_token(store_dir, passphrase)

    env = os.environ.copy()
    env["GH_TOKEN"] = token
    env["GITHUB_TOKEN"] = token
    try:
        completed = subprocess.run(command, env=env)
    except FileNotFoundError as exc:
        raise BuilderError(f"command not found: {command[0]}") from exc
    return completed.returncode


def cmd_check(args: argparse.Namespace) -> int:
    store_dir = resolve_store_dir(args)
    passphrase = resolve_passphrase(args, prompt=True)
    token = load_token(store_dir, passphrase)

    def ignore_state(relative: str) -> str:
        if not (REPO_ROOT / ".git").exists():
            return "no-git"
        result = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "check-ignore", "-q", relative],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return "ignored" if result.returncode == 0 else "NOT-ignored"

    print(
        f"[pat_env_builder] OK: decrypted fragmented token (length {len(token)}); "
        "token value not printed"
    )
    print(
        "[pat_env_builder] gitignore: "
        f".env={ignore_state('.env')} "
        f".secrets/pat-fragments/meta.json={ignore_state('.secrets/pat-fragments/meta.json')}"
    )
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    store_dir = resolve_store_dir(args)
    meta_path = store_dir / "meta.json"
    if not meta_path.is_file():
        raise BuilderError(f"no PAT store at {store_dir}")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    print(f"[pat_env_builder] store: {store_dir}")
    print(f"[pat_env_builder] format: {meta.get('format')} cipher: {meta.get('cipher')}")
    print(f"[pat_env_builder] shards: {meta.get('shards')} files: {', '.join(meta.get('files', []))}")
    print(f"[pat_env_builder] created_utc: {meta.get('created_utc')}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--store-dir", help=f"fragment store directory (default: {DEFAULT_STORE_DIR})")
    common.add_argument("--passphrase-file", help="file containing the passphrase on its first line")
    common.add_argument("--key-file", help=f"passphrase key file (default: {DEFAULT_KEY_FILE})")

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    init_p = sub.add_parser("init-passphrase", parents=[common], help="generate a local passphrase key file")
    init_p.add_argument("--force", action="store_true", help="replace an existing key file")
    init_p.set_defaults(func=cmd_init_passphrase)

    store_p = sub.add_parser("store", parents=[common], help="fragment and encrypt a PAT")
    store_p.add_argument("--token-stdin", action="store_true", help="read token from stdin")
    store_p.add_argument("--shards", type=int, default=3, help="number of encrypted shards (default: 3)")
    store_p.set_defaults(func=cmd_store)

    build_p = sub.add_parser("build", parents=[common], help="write .env from encrypted fragments")
    build_p.add_argument("--out", default=str(DEFAULT_OUT), help=f"output path (default: {DEFAULT_OUT})")
    build_p.set_defaults(func=cmd_build)

    exec_p = sub.add_parser("exec", parents=[common], help="run a command with GH_TOKEN/GITHUB_TOKEN set")
    exec_p.add_argument("cmd", nargs=argparse.REMAINDER, help="-- command [args...]")
    exec_p.set_defaults(func=cmd_exec)

    check_p = sub.add_parser("check", parents=[common], help="decrypt and validate fragments without printing")
    check_p.set_defaults(func=cmd_check)

    status_p = sub.add_parser("status", parents=[common], help="show metadata without decrypting")
    status_p.set_defaults(func=cmd_status)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        result = args.func(args)
    except BuilderError as exc:
        print(f"[pat_env_builder] error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("[pat_env_builder] interrupted", file=sys.stderr)
        return 130
    return int(result or 0)


if __name__ == "__main__":
    raise SystemExit(main())
