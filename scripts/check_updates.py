#!/usr/bin/env python3
"""Read-only GitHub release check for sys-ftpd-ovl.

The overlay has no in-app auto-updater: it never downloads or replaces itself.
This host-side helper compares APP_VERSION in the Makefile with the latest
GitHub release of the upstream repository (and the fork, when it has releases).
It only performs read-only HTTPS GET requests.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
MAKEFILE = REPO_ROOT / "Makefile"
UPSTREAM_REPO = "SegFault42/sys-ftpd-ovl"
FORK_REPO = "Eldcerust/sys-ftpd-ovl"
DEFAULT_TIMEOUT = 10


def read_app_version(makefile: Path = MAKEFILE) -> str:
    text = makefile.read_text(encoding="utf-8")
    match = re.search(r"^APP_VERSION\s*:=\s*(\S+)", text, re.MULTILINE)
    if not match:
        raise ValueError(f"APP_VERSION not found in {makefile}")
    return match.group(1).strip()


def version_key(value: str) -> tuple[int, ...]:
    main = value.strip().lstrip("vV").split("-", 1)[0]
    parts: list[int] = []
    for piece in main.split("."):
        digits = re.match(r"\d+", piece)
        parts.append(int(digits.group(0)) if digits else 0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def fetch_json(url: str, token: str | None, timeout: int) -> dict:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "sys-ftpd-ovl-update-check",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = response.read().decode("utf-8")
    return json.loads(payload)


def latest_release(repo: str, token: str | None, timeout: int) -> dict:
    result = {
        "repo": repo,
        "tag": None,
        "name": None,
        "url": None,
        "published_at": None,
        "error": None,
    }
    url = f"https://api.github.com/repos/{repo}/releases/latest"
    try:
        data = fetch_json(url, token, timeout)
        result.update(
            tag=data.get("tag_name"),
            name=data.get("name"),
            url=data.get("html_url"),
            published_at=data.get("published_at"),
        )
        if not result["tag"]:
            result["error"] = "latest release has no tag_name"
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            result["error"] = "no releases published (HTTP 404)"
        else:
            result["error"] = f"HTTP {exc.code}"
    except Exception as exc:  # network/proxy/parse failure: report, do not crash
        result["error"] = f"{type(exc).__name__}: {exc}"
    return result


def build_report(timeout: int) -> dict:
    current = read_app_version()
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or None

    releases = [
        latest_release(UPSTREAM_REPO, token, timeout),
        latest_release(FORK_REPO, token, timeout),
    ]

    available = [item for item in releases if item["tag"]]
    latest = None
    if available:
        latest = max(available, key=lambda item: version_key(item["tag"]))

    update_available = False
    if latest is not None:
        update_available = version_key(latest["tag"]) > version_key(current)

    reachable = any(item["error"] in (None, "no releases published (HTTP 404)") for item in releases)

    return {
        "current_version": current,
        "releases": releases,
        "latest": latest,
        "update_available": update_available,
        "auto_updater": "absent (static overlay; read-only host-side check only)",
        "reachable": reachable,
    }


def format_report(report: dict) -> list[str]:
    lines = [
        f"[check_updates] current APP_VERSION: {report['current_version']}",
        f"[check_updates] auto-updater: {report['auto_updater']}",
    ]
    for item in report["releases"]:
        label = "upstream" if item["repo"] == UPSTREAM_REPO else "fork"
        if item["tag"]:
            lines.append(
                f"[check_updates] {label} {item['repo']}: latest release {item['tag']}"
                f" published={item['published_at']} url={item['url']}"
            )
        else:
            lines.append(
                f"[check_updates] {label} {item['repo']}: unavailable ({item['error']})"
            )
    if report["latest"] is not None:
        latest_tag = report["latest"]["tag"]
        if report["update_available"]:
            lines.append(
                f"[check_updates] result: UPDATE AVAILABLE {report['current_version']} -> {latest_tag}"
            )
        else:
            lines.append(
                f"[check_updates] result: up to date ({report['current_version']} >= {latest_tag})"
            )
    else:
        lines.append("[check_updates] result: no release metadata reachable; nothing changed")
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--json", action="store_true", help="print JSON instead of text")
    parser.add_argument(
        "--fail-if-update",
        action="store_true",
        help="exit with code 10 when a newer release tag is available",
    )
    parser.add_argument(
        "--log-file",
        metavar="PATH",
        help="append the text report to PATH",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=DEFAULT_TIMEOUT,
        help=f"HTTP timeout in seconds (default: {DEFAULT_TIMEOUT})",
    )
    args = parser.parse_args(argv)

    report = build_report(args.timeout)
    if args.json:
        output = json.dumps(report, indent=2, sort_keys=True)
        lines = output.splitlines()
    else:
        lines = format_report(report)

    text = "\n".join(lines)
    print(text)

    if args.log_file:
        log_path = Path(args.log_file)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(text + "\n")

    if not report["reachable"]:
        print("[check_updates] error: could not reach GitHub release API", file=sys.stderr)
        return 2
    if args.fail_if_update and report["update_available"]:
        return 10
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
