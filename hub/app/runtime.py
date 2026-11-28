"""Settings the desktop launcher and the Hub share at run time: LAN mode, public address, the admin password.

They live in a small JSON next to the database (`DATA_DIR/network.json`), not in `config.yaml`: the launcher reads
that file **before** starting the Hub and needs no YAML parser for it, and a change applies on the next start.

Docker and other headless installs have no launcher: the file is still written, but nothing re-binds, so the
interface only offers the switch when the desktop secrets file exists (`is_desktop`).
"""

from __future__ import annotations

import json
import os
import socket
from pathlib import Path

from app.config import get_settings

DEFAULTS = {"lan": False, "public_url": ""}


def network_file() -> Path:
    return get_settings().data_dir / "network.json"


def read() -> dict:
    data = dict(DEFAULTS)
    try:
        raw = json.loads(network_file().read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return data
    if not isinstance(raw, dict):
        return data
    if isinstance(raw.get("lan"), bool):
        data["lan"] = raw["lan"]
    url = raw.get("public_url")
    if isinstance(url, str) and url.strip():
        data["public_url"] = url.strip().rstrip("/")
    return data


def write(**changes: object) -> dict:
    """Merge `changes` into the file and return the new state; unknown keys are ignored."""
    data = read()
    for key, value in changes.items():
        if key in DEFAULTS:
            data[key] = value
    path = network_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
    return data


def secrets_file() -> Path:
    """`secrets.json` of the desktop build (`%LOCALAPPDATA%\\WibeMusic\\secrets.json`): `DATA_DIR` is its `hub/`."""
    return get_settings().data_dir.parent / "secrets.json"


def is_desktop() -> bool:
    return os.environ.get("WIBEMUSIC_LOCAL_AUTOLOGIN") == "1" or secrets_file().is_file()


def read_secrets() -> dict:
    try:
        raw = json.loads(secrets_file().read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def lan_ip() -> str | None:
    """IPv4 of this machine in the local network, as a phone on the same Wi-Fi would reach it."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        # no packet is sent: connect() only asks the routing table which local address leads out
        sock.connect(("192.168.1.1", 9))
        ip = sock.getsockname()[0]
        return None if ip.startswith("127.") else ip
    except OSError:
        return None
    finally:
        sock.close()


def hub_port() -> int:
    return get_settings().hub_port
