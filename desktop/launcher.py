"""WibeMusic desktop launcher: starts Navidrome and the Hub locally, then opens the app in a browser.

Runs from the installed folder with the bundled Python (no system Python, Docker or Node needed).
Data lives in %LOCALAPPDATA%\\WibeMusic; secrets are generated once on first start.

Services listen on 127.0.0.1 by default. «Ещё» → «С телефона» writes `network.json` and restarts the Hub: the
launcher reads that file on every start, so LAN mode (0.0.0.0) applies without reinstalling anything.
"""

from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

INSTALL = Path(__file__).resolve().parent
DATA = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "WibeMusic"
MUSIC = Path(os.environ.get("WIBEMUSIC_MUSIC", str(Path.home() / "Music" / "WibeMusic")))
HUB_PORT = int(os.environ.get("WIBEMUSIC_HUB_PORT", "8080"))
ND_PORT = 4533
PID_FILE = DATA / "pids.json"
SECRETS_FILE = DATA / "secrets.json"
NETWORK_FILE = DATA / "hub" / "network.json"
LOG_DIR = DATA / "logs"

# The bundled dependencies (PyYAML among them) live here, next to the interpreter.
sys.path.insert(0, str(INSTALL / "site"))


def load_or_create_secrets() -> dict:
    if SECRETS_FILE.exists():
        return json.loads(SECRETS_FILE.read_text(encoding="utf-8"))
    from cryptography.fernet import Fernet

    data = {
        "hub_secret_key": Fernet.generate_key().decode(),
        "nd_encryption_key": Fernet.generate_key().decode(),
        "admin_user": "admin",
        "admin_password": secrets.token_urlsafe(18),
    }
    DATA.mkdir(parents=True, exist_ok=True)
    SECRETS_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data


def read_config() -> dict:
    """`config.example.yaml` of the install: storage paths the user changed from «Хранилище» live in it."""
    try:
        import yaml

        data = yaml.safe_load((INSTALL / "config.example.yaml").read_text(encoding="utf-8")) or {}
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def library_settings(config: dict) -> tuple[Path, list[str]]:
    """Music folder (default %USERPROFILE%\\Music\\WibeMusic) and extra folders of the user's own collection."""
    library = config.get("library") if isinstance(config.get("library"), dict) else {}
    root = str(library.get("music_root") or "").strip()
    music = Path(root).expanduser() if root else MUSIC
    folders = [str(f) for f in library.get("folders") or [] if str(f).strip()]
    return music, folders


def read_network() -> dict:
    """LAN mode and the public address written by the Hub («С телефона» / «Удалённый доступ»)."""
    try:
        data = json.loads(NETWORK_FILE.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {"lan": False, "public_url": ""}
    if not isinstance(data, dict):
        return {"lan": False, "public_url": ""}
    return {"lan": data.get("lan") is True, "public_url": str(data.get("public_url") or "").strip()}


def build_info() -> dict:
    try:
        data = json.loads((INSTALL / "BUILD_INFO.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def read_version() -> str:
    try:
        return (INSTALL / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def wait_http(url: str, timeout: float = 60) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        try:
            with urllib.request.urlopen(url, timeout=3):
                return True
        except Exception:
            time.sleep(1)
    return False


def start(args: list[str], env: dict, log_name: str, cwd: Path) -> subprocess.Popen:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log = open(LOG_DIR / f"{log_name}.log", "ab")
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    return subprocess.Popen(args, env=env, cwd=cwd, stdout=log, stderr=log, creationflags=flags)


def hub_args(host: str) -> list[str]:
    return [str(INSTALL / "python" / "python.exe"), "-m", "uvicorn", "app.main:app",
            "--host", host, "--port", str(HUB_PORT),
            # a reverse proxy on this machine (Tailscale serve) may pass X-Forwarded-Proto: https
            "--proxy-headers", "--forwarded-allow-ips", "127.0.0.1"]


def run_service(env: dict, args: list[str] | None = None) -> subprocess.Popen:
    """Start the Hub with the settings that are current right now (LAN mode may have been switched)."""
    host = "0.0.0.0" if read_network()["lan"] else "127.0.0.1"
    return start(args or hub_args(host), env, "hub", INSTALL / "hub")


def main() -> int:
    # `--no-browser`: the desktop shell (Electron) shows the app itself in its own window;
    # without it the launcher also opens a system browser tab, as it always did.
    no_browser = "--no-browser" in sys.argv

    if "--stop" in sys.argv:
        if PID_FILE.exists():
            for pid in json.loads(PID_FILE.read_text()).values():
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
            PID_FILE.unlink()
        return 0

    if wait_http(f"http://127.0.0.1:{HUB_PORT}/healthz", timeout=2):
        if not no_browser:
            webbrowser.open(f"http://localhost:{HUB_PORT}")
        return 0

    cfg = load_or_create_secrets()
    config = read_config()
    music, extra_folders = library_settings(config)
    network = read_network()
    music.mkdir(parents=True, exist_ok=True)
    (DATA / "navidrome").mkdir(parents=True, exist_ok=True)
    (DATA / "hub").mkdir(parents=True, exist_ok=True)
    (music / "library").mkdir(exist_ok=True)
    for folder in extra_folders:
        Path(folder).mkdir(parents=True, exist_ok=True)

    # Navidrome stays on localhost: the phone reaches music through the Hub only (`/api/listen/stream`).
    nd_env = dict(os.environ)
    nd_env.update({
        "ND_MUSICFOLDER": ",".join([str(music / "library"), *extra_folders]),
        "ND_DATAFOLDER": str(DATA / "navidrome"),
        "ND_PORT": str(ND_PORT),
        "ND_ADDRESS": "127.0.0.1",
        "ND_CONFIGFILE": str(INSTALL / "navidrome" / "navidrome.toml"),
        "ND_DEFAULTLANGUAGE": "ru",
        "ND_SCANSCHEDULE": "1h",
        "ND_SCANNER_WATCHERENABLED": "false",
        "ND_AUTOIMPORTPLAYLISTS": "false",
        "ND_ENABLEINSIGHTSCOLLECTOR": "false",
        "ND_ENABLESHARING": "true",
        "ND_PASSWORDENCRYPTIONKEY": cfg["nd_encryption_key"],
        "ND_DEVAUTOCREATEADMINPASSWORD": cfg["admin_password"],
        "ND_DEVAUTOCREATEADMINUSER": cfg["admin_user"],
    })
    navidrome = start([str(INSTALL / "bin" / "navidrome.exe")], nd_env, "navidrome", DATA / "navidrome")

    info = build_info()
    hub_env = dict(os.environ)
    hub_env.update({
        "PYTHONPATH": f"{INSTALL / 'site'};{INSTALL / 'hub'}",
        "PYTHONUNBUFFERED": "1",
        "PATH": f"{INSTALL / 'bin'};{hub_env.get('PATH', '')}",
        "MUSIC_ROOT": str(music),
        "DATA_DIR": str(DATA / "hub"),
        "CONFIG_FILE": str(INSTALL / "config.example.yaml"),
        "STATIC_DIR": str(INSTALL / "hub" / "app" / "static"),
        "NAVIDROME_URL": f"http://127.0.0.1:{ND_PORT}",
        "NAVIDROME_ADMIN_USER": cfg["admin_user"],
        "NAVIDROME_ADMIN_PASSWORD": cfg["admin_password"],
        "HUB_SECRET_KEY": cfg["hub_secret_key"],
        "HUB_PORT": str(HUB_PORT),
        "WIBEMUSIC_LOCAL_AUTOLOGIN": "1",
        "WIBEMUSIC_VERSION": read_version(),
        "WIBEMUSIC_BUILT_AT": str(info.get("built_at") or ""),
        "WIBEMUSIC_LOG_DIR": str(LOG_DIR),
        "PUBLIC_HUB_URL": network["public_url"] or f"http://localhost:{HUB_PORT}",
        "PUBLIC_MUSIC_URL": network["public_url"] or f"http://localhost:{HUB_PORT}",
        "FFMPEG_BIN": str(INSTALL / "bin" / "ffmpeg.exe"),
        # no embedder is bundled here (it wants a GPU, see the compose profile `gpu`): without this the Hub would
        # advertise search by meaning and every request would wait 1.5 s for a host name that does not resolve
        "EMBEDDER_URL": os.environ.get("WIBEMUSIC_EMBEDDER_URL", ""),
        "LOG_LEVEL": "INFO",
    })
    hub = run_service(hub_env)

    PID_FILE.write_text(json.dumps({"navidrome": navidrome.pid, "hub": hub.pid}))

    if wait_http(f"http://127.0.0.1:{HUB_PORT}/healthz") and not no_browser:
        webbrowser.open(f"http://localhost:{HUB_PORT}")
    while True:
        if hub.poll() is not None or navidrome.poll() is not None:
            time.sleep(5)
            if hub.poll() is not None:
                hub = run_service(hub_env)
            if navidrome.poll() is not None:
                navidrome = start([str(INSTALL / "bin" / "navidrome.exe")], nd_env, "navidrome", DATA / "navidrome")
            PID_FILE.write_text(json.dumps({"navidrome": navidrome.pid, "hub": hub.pid}))
        time.sleep(5)


if __name__ == "__main__":
    raise SystemExit(main())
