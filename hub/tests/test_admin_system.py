"""«Ещё» → «О приложении» / «Хранилище» / «С телефона» and database restore (plan 2.1, 2.3, 2.4, 2.6)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from tests.support import app_client


@pytest.fixture
async def app(hub_env, monkeypatch):
    import hashlib

    import httpx
    import respx

    from app.api import admin_system
    from app.main import create_app

    monkeypatch.setenv("WIBEMUSIC_NO_RESTART", "1")
    monkeypatch.setattr(admin_system, "restart_process", lambda delay=0: None)

    def subsonic(request: httpx.Request) -> httpx.Response:
        p = request.url.params
        ok = {"status": "ok", "version": "1.16.1"}
        password = "adminpw" if p.get("u") == "admin" else None
        if password is None or hashlib.md5((password + p.get("s", "")).encode()).hexdigest() != p.get("t"):
            return httpx.Response(200, json={"subsonic-response": {"status": "failed",
                                                                   "error": {"code": 40, "message": "Wrong"}}})
        if request.url.path.rsplit("/", 1)[-1] == "getUser":
            return httpx.Response(200, json={"subsonic-response": {**ok, "user": {"adminRole": True}}})
        return httpx.Response(200, json={"subsonic-response": ok})

    app = create_app()
    async with app.router.lifespan_context(app):
        with respx.mock(assert_all_called=False) as mock:
            mock.route(host="navidrome.test").mock(side_effect=subsonic)
            yield app


def _make_db(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
        conn.execute("INSERT INTO t (v) VALUES ('restored')")
        conn.commit()
    finally:
        conn.close()
    return path


# --- about / diagnostics / logs ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_about_reports_version_and_paths(app, hub_env):
    async with app_client(app) as client:
        data = (await client.get("/api/system/about")).json()
    assert data["version"]
    assert data["paths"]["music_root"] == str(hub_env)
    assert "log_dir" in data["paths"]
    assert data["desktop"] is False  # no desktop secrets in the test environment


@pytest.mark.asyncio
async def test_about_needs_a_login(app):
    async with app_client(app, login=None) as client:
        assert (await client.get("/api/system/about")).status_code == 401


@pytest.mark.asyncio
async def test_diagnostics_never_carry_secrets(app):
    from app.config import get_settings

    logs = get_settings().logs_dir
    logs.mkdir(parents=True, exist_ok=True)
    (logs / "hub.log").write_text("started\npassword=supersecret\napi_key: abc123\n", encoding="utf-8")
    async with app_client(app) as client:
        response = await client.get("/api/system/diagnostics")
    assert response.status_code == 200
    text = response.text
    assert "WibeMusic" in text and "supersecret" not in text and "abc123" not in text
    assert "***" in text


@pytest.mark.asyncio
async def test_logs_tail_and_unknown_name(app):
    from app.config import get_settings

    logs = get_settings().logs_dir
    logs.mkdir(parents=True, exist_ok=True)
    (logs / "navidrome.log").write_text("a\nb\ntoken=xyz\n", encoding="utf-8")
    async with app_client(app) as client:
        data = (await client.get("/api/system/logs/navidrome")).json()
        assert data["lines"] == ["a", "b", "token: ***"]
        assert (await client.get("/api/system/logs/nope")).status_code == 404


# --- backups ------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_backups_list_create_and_path_safety(app, hub_env):
    from app.config import get_settings

    backups = get_settings().backups_dir / "hub"
    src = _make_db(backups / "hub-20260101.sqlite3")
    _make_db(backups / "hub-20260102-120000.sqlite3")
    async with app_client(app) as client:
        data = (await client.get("/api/system/backups")).json()
        names = [i["name"] for i in data["items"]]
        assert names == ["hub-20260102-120000.sqlite3", "hub-20260101.sqlite3"]
        assert data["items"][0]["kind"] == "hub" and data["items"][0]["size_bytes"] > 0
        # a name outside the backups folder or with `..` is refused before touching the filesystem
        assert (await client.post("/api/system/backups/..%2F..%2Fetc%2Fpasswd/restore")).status_code in (400, 404, 405)
        # a real backup is created from the working database
        created = await client.post("/api/system/backups")
        assert created.status_code == 200 and created.json()["name"].startswith("hub-")
    assert src.is_file()


@pytest.mark.asyncio
async def test_restore_replaces_the_database_and_keeps_the_previous_one(app, hub_env):
    from app.config import get_settings

    s = get_settings()
    backup = _make_db(s.backups_dir / "hub" / "hub-20260103.sqlite3")
    old = s.db_path.read_bytes()
    async with app_client(app) as client:
        response = await client.post("/api/system/backups/hub-20260103.sqlite3/restore")
        assert response.status_code == 200, response.text
        assert response.json()["ok"] is True
        previous = Path(response.json()["previous"])
    assert previous.is_file()
    snapshot = sqlite3.connect(previous)
    try:
        assert snapshot.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert snapshot.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0] > 0
    finally:
        snapshot.close()
    assert s.db_path.read_bytes() == backup.read_bytes()
    restored = sqlite3.connect(s.db_path)
    try:
        assert restored.execute("SELECT v FROM t").fetchone()[0] == "restored"
    finally:
        restored.close()
    assert old != b""


@pytest.mark.asyncio
async def test_restore_refuses_a_broken_copy(app, hub_env):
    from app.config import get_settings

    broken = get_settings().backups_dir / "hub" / "hub-20260104.sqlite3"
    broken.parent.mkdir(parents=True, exist_ok=True)
    broken.write_bytes(b"not a database")
    async with app_client(app) as client:
        assert (await client.post("/api/system/backups/hub-20260104.sqlite3/restore")).status_code == 400


@pytest.mark.asyncio
async def test_restore_is_admin_only(app):
    async with app_client(app, login=None) as client:
        assert (await client.post("/api/system/backups/x/restore")).status_code == 401


# --- storage ------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_storage_reports_the_music_folder(app, hub_env):
    async with app_client(app) as client:
        data = (await client.get("/api/system/storage")).json()
    assert data["music_root"] == str(hub_env)
    assert data["library_dir"] == str(hub_env / "library")
    assert data["free_bytes"] is None or data["free_bytes"] > 0


@pytest.mark.asyncio
async def test_storage_saves_folders_and_music_root(app, tmp_path, hub_env):
    extra = tmp_path / "my-collection"
    extra.mkdir()
    async with app_client(app) as client:
        data = (await client.post("/api/system/storage", json={"folders": [str(extra)]})).json()
        assert data["folders"][0]["path"] == str(extra) and data["folders"][0]["exists"] is True
        assert data["need_restart"] is True
        root = tmp_path / "new-music"
        data = (await client.post("/api/system/storage", json={"music_root": str(root)})).json()
        assert data["music_root"] == str(root) and root.is_dir()
        # no absolute path, no missing folder: a human message, not a 500
        bad = await client.post("/api/system/storage", json={"folders": [str(tmp_path / "gone")]})
        assert bad.status_code == 400 and "Папки нет" in bad.json()["detail"]
        assert (await client.post("/api/system/storage", json={"folders": ["relative/path"]})).status_code == 400
    from app.config import get_settings

    assert get_settings().cfg.library.folders == [str(extra)]


@pytest.mark.asyncio
async def test_rescan_queues_a_scan(app):
    async with app_client(app) as client:
        response = await client.post("/api/system/library/rescan")
    assert response.status_code == 200 and response.json()["ok"] is True


# --- LAN mode and the phone address -------------------------------------------------------------


@pytest.mark.asyncio
async def test_network_is_local_by_default(app):
    async with app_client(app) as client:
        data = (await client.get("/api/system/network")).json()
    assert data["lan"] is False and data["public_url"] == ""
    assert data["hub_url"].startswith("http://localhost:")
    assert data["password_available"] is False and data["desktop"] is False


@pytest.mark.asyncio
async def test_network_switch_writes_the_shared_file(app):
    from app import runtime

    async with app_client(app) as client:
        data = (await client.post("/api/system/network", json={"lan": True})).json()
        assert data["lan"] is True
        assert runtime.read()["lan"] is True
        data = (await client.post("/api/system/network", json={"lan": False, "public_url": "https://pc.tailnet.ts.net/"},
                                  )).json()
        assert data["public_url"] == "https://pc.tailnet.ts.net"
        assert (await client.post("/api/system/network", json={"public_url": "ftp://nope"})).status_code == 400


@pytest.mark.asyncio
async def test_admin_password_is_shown_only_from_the_desktop_secrets(app, tmp_path):
    from app import runtime

    async with app_client(app) as client:
        assert (await client.post("/api/system/network/password")).status_code == 404
        runtime.secrets_file().write_text(json.dumps({"admin_user": "admin", "admin_password": "pw-123"}),
                                          encoding="utf-8")
        data = (await client.post("/api/system/network/password")).json()
        assert data == {"username": "admin", "password": "pw-123"}
