"""Unit & HTTP tests for Rule 12 Native Chromeless Desktop App, PWA & Installer in Roshi's One Legal MCP."""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from one_legal_mcp import cli, dashboard, desktop_app, hosting, server
from one_legal_mcp.auth import AccountStore
from one_legal_mcp.dashboard import OneLegalDashboardServer
from one_legal_mcp.policy import PolicyStore
from one_legal_mcp.vault import DocketVault
from one_legal_mcp.watcher import WatchRuleStore


def _http_req(
    opener: urllib.request.OpenerDirector,
    url: str,
    *,
    method: str = "GET",
    body: dict | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    hdrs = dict(headers or {})
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with opener.open(req, timeout=5) as resp:
            return resp.status, dict(resp.headers.items()), resp.read()
    except urllib.error.HTTPError as err:
        return err.code, dict(err.headers.items()), err.read()


def test_manifest_service_worker_widget_and_ico(tmp_path: Path) -> None:
    manifest = desktop_app.build_manifest_json()
    assert manifest["name"] == "Roshi's One Legal"
    assert manifest["short_name"] == "Roshi One Legal"
    assert manifest["display"] == "standalone"
    assert manifest["background_color"] == "#08101c"
    assert manifest["theme_color"] == "#08101c"
    assert manifest["icons"][0]["src"] == "/assets/logo.png"

    assert "skipWaiting" in desktop_app.SERVICE_WORKER_JS
    assert "clients.claim" in desktop_app.SERVICE_WORKER_JS

    widget = desktop_app.render_app_install_widget()
    assert "Install Roshi&#x27;s One Legal as a Local Desktop App" in widget
    assert "beforeinstallprompt" in widget
    assert "/api/v1/app/install" in widget
    assert "/api/v1/app/dismiss-install" in widget
    assert "Not now" in widget
    assert "https://roshi.onelegal.local/" in widget
    assert "http://127.0.0.1:" not in widget

    # Pure-stdlib / Pillow PNG -> ICO conversion from real logo.png
    ico_out = desktop_app.png_to_ico(desktop_app.DEFAULT_LOGO_PATH, tmp_path / "app.ico")
    assert ico_out is not None and ico_out.exists()
    raw_ico = ico_out.read_bytes()
    assert raw_ico[:4] == b"\x00\x00\x01\x00"


def test_install_detect_and_dismiss_desktop_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    state_dir = tmp_path / "state"
    sm_dir = tmp_path / "StartMenu" / "Roshi Apps"
    desk_dir = tmp_path / "Desktop"
    apps_dir = tmp_path / "Apps"

    # Isolate detection strictly to tmp_path dirs
    monkeypatch.setattr(
        desktop_app,
        "_windows_search_dirs",
        lambda start_menu_dir=None, desktop_dir=None: [
            (sm_dir, "desktop_app"),
            (desk_dir, "desktop_app"),
        ],
    )
    monkeypatch.setattr(desktop_app, "find_app_mode_browser", lambda: (r"C:\Fake\msedge.exe", "Microsoft Edge"))

    if sys.platform == "win32":
        def fake_lnk(shortcut_path: Path, **_kwargs) -> bool:
            shortcut_path.parent.mkdir(parents=True, exist_ok=True)
            shortcut_path.write_bytes(b"FAKE_LNK")
            return True

        monkeypatch.setattr(desktop_app, "_create_windows_lnk", fake_lnk)

    before = desktop_app.find_installed_pwa_or_app(
        state_dir=state_dir,
        start_menu_dir=sm_dir,
        desktop_dir=desk_dir,
        applications_dir=apps_dir,
    )
    assert before["installed"] is False
    assert before["dismissed"] is False
    assert before["canonical_url"] == "https://roshi.onelegal.local/"

    # Dismiss persists cleanly
    dismissed = desktop_app.dismiss_app_install_prompt(state_dir=state_dir)
    assert dismissed["dismissed"] is True

    # Install creates shortcuts, ico, and persists app_install.json
    rec = desktop_app.install_local_desktop_app(
        state_dir=state_dir,
        start_menu_dir=sm_dir,
        desktop_dir=desk_dir,
        applications_dir=apps_dir,
    )
    assert rec["installed"] is True
    assert rec["dismissed"] is False
    assert rec["canonical_url"] == "https://roshi.onelegal.local/"
    assert Path(rec["shortcut_path"]).exists()
    assert (state_dir / "app_install.json").exists()
    assert "http://127.0.0.1:" not in json.dumps(rec)

    after = desktop_app.find_installed_pwa_or_app(
        state_dir=state_dir,
        start_menu_dir=sm_dir,
        desktop_dir=desk_dir,
        applications_dir=apps_dir,
    )
    assert after["installed"] is True
    assert after["shortcut_path"] == rec["shortcut_path"]


def test_open_dashboard_window_prefers_installed_pwa_then_chromeless_and_delegates_isolated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state_dir = tmp_path / "state"
    fake_pwa = tmp_path / "Chrome Apps" / "Roshi's One Legal.lnk"
    fake_pwa.parent.mkdir(parents=True, exist_ok=True)
    fake_pwa.write_bytes(b"PWA_LNK")

    # 1. Prefers installed PWA shortcut first
    launched: list[str] = []
    monkeypatch.setattr(
        desktop_app,
        "get_desktop_session_info",
        lambda: {"os": "win32", "desktop_name": "Default", "is_interactive_default": True, "warning": ""},
    )
    monkeypatch.setattr(
        desktop_app,
        "find_installed_pwa_or_app",
        lambda **_kw: {
            "installed": True,
            "kind": "pwa",
            "shortcut_path": str(fake_pwa),
            "all_shortcuts": [str(fake_pwa)],
            "dismissed": False,
            "canonical_url": "https://roshi.onelegal.local/",
        },
    )
    monkeypatch.setattr(
        desktop_app,
        "_launch_installed_shortcut",
        lambda path: (launched.append(path) or True, 4321),
    )
    monkeypatch.setattr(desktop_app, "_promote_dashboard_window", lambda *a, **kw: None)

    res_pwa = desktop_app.open_dashboard_window(
        state_dir=state_dir,
        ensure_running_fn=lambda: True,
        prefer_installed_app=True,
    )
    assert res_pwa["opened"] is True
    assert res_pwa["launch_method"] == "installed_pwa"
    assert res_pwa["url"] == "https://roshi.onelegal.local/"
    assert launched == [str(fake_pwa)]
    assert "http://127.0.0.1:" not in json.dumps(res_pwa)

    # 2. Falls back to chromeless Edge/Chrome --app= (1120x840) when not installed
    spawned_cmds: list[list[str]] = []

    class DummyProc:
        pid = 9999

    def fake_popen(cmd, **_kw):
        spawned_cmds.append(cmd)
        return DummyProc()

    monkeypatch.setattr(
        desktop_app,
        "find_installed_pwa_or_app",
        lambda **_kw: {"installed": False, "kind": "none", "shortcut_path": "", "all_shortcuts": [], "dismissed": False},
    )
    monkeypatch.setattr(desktop_app, "find_app_mode_browser", lambda: (r"C:\Fake\msedge.exe", "Microsoft Edge"))
    monkeypatch.setattr(desktop_app, "_canonical_https_reachable", lambda *_a, **_kw: True)
    monkeypatch.setattr(desktop_app.subprocess, "Popen", fake_popen)

    res_app = desktop_app.open_dashboard_window(
        state_dir=state_dir,
        ensure_running_fn=lambda: True,
    )
    assert res_app["opened"] is True
    assert res_app["launch_method"] == "chromeless_browser:Microsoft Edge"
    assert res_app["url"] == "https://roshi.onelegal.local/"
    assert any(arg == "--app=https://roshi.onelegal.local/" for arg in spawned_cmds[0])
    assert "--window-size=1120,840" in spawned_cmds[0]

    # 3. Delegates via loopback POST /api/v1/app/open on isolated Windows desktop (exebox-*)
    monkeypatch.setattr(
        desktop_app,
        "get_desktop_session_info",
        lambda: {"os": "win32", "desktop_name": "exebox-42", "is_interactive_default": False, "warning": "isolated"},
    )
    delegated_calls: list[tuple[int, bool]] = []
    monkeypatch.setattr(
        desktop_app,
        "_delegate_open_via_loopback",
        lambda port, prefer_installed_app=True: (
            delegated_calls.append((port, prefer_installed_app))
            or {"opened": True, "launch_method": "installed_desktop_app", "url": "https://roshi.onelegal.local/"}
        ),
    )

    res_del = desktop_app.open_dashboard_window(
        port=8794,
        state_dir=state_dir,
        ensure_running_fn=lambda: True,
    )
    assert res_del["opened"] is True
    assert res_del["launch_method"] == "daemon_delegated:installed_desktop_app"
    assert res_del["url"] == "https://roshi.onelegal.local/"
    assert delegated_calls == [(8794, True)]


def test_dashboard_pwa_and_loopback_app_endpoints(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hosting, "register_with_server_manager", lambda **kw: {"registered": False})
    monkeypatch.setattr(
        desktop_app,
        "_windows_search_dirs",
        lambda start_menu_dir=None, desktop_dir=None: [(tmp_path / "sm", "desktop_app")],
    )

    cfg_dir = tmp_path / "cfg"
    store = AccountStore(config_dir=cfg_dir, hydrate_from_env=False)
    vault = DocketVault(vault_dir=tmp_path / "vault")
    pol_store = PolicyStore(config_dir=cfg_dir)
    rule_store = WatchRuleStore(config_dir=cfg_dir)

    # Mock install & open on dashboard module so live Desktop is untouched
    monkeypatch.setattr(
        dashboard,
        "install_local_desktop_app",
        lambda **kw: {
            "installed": True,
            "kind": "desktop_app",
            "canonical_url": "https://roshi.onelegal.local/",
            "shortcut_path": str(tmp_path / "sm" / "Roshi's One Legal.lnk"),
        },
    )
    monkeypatch.setattr(
        dashboard,
        "open_dashboard_window",
        lambda **kw: {
            "opened": True,
            "launch_method": "installed_desktop_app",
            "url": "https://roshi.onelegal.local/",
            "canonical_url": "https://roshi.onelegal.local/",
        },
    )

    dash = OneLegalDashboardServer(
        host="127.0.0.1",
        port=0,
        store=store,
        vault=vault,
        policy_store=pol_store,
        rule_store=rule_store,
    )
    info = dash.start(background=True)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    base = f"http://{info['host']}:{info['port']}"
    try:
        st, _hdrs, raw_html = _http_req(opener, f"{base}/")
        assert st == 200
        page = raw_html.decode("utf-8")
        assert '<link rel="manifest" href="/manifest.webmanifest"' in page
        assert "Install Roshi&#x27;s One Legal as a Local Desktop App" in page
        assert "http://127.0.0.1:" not in page

        st, hdrs, raw_mf = _http_req(opener, f"{base}/manifest.webmanifest")
        assert st == 200
        assert "application/manifest+json" in hdrs.get("Content-Type", "")
        mf = json.loads(raw_mf.decode("utf-8"))
        assert mf["name"] == "Roshi's One Legal"
        assert mf["display"] == "standalone"

        st, hdrs, raw_sw = _http_req(opener, f"{base}/sw.js")
        assert st == 200
        assert "javascript" in hdrs.get("Content-Type", "")
        assert b"skipWaiting" in raw_sw

        st, _, raw_status = _http_req(opener, f"{base}/api/v1/app/status")
        assert st == 200
        app_st = json.loads(raw_status.decode("utf-8"))
        assert app_st["installed"] is False
        assert app_st["canonical_url"] == "https://roshi.onelegal.local/"

        # Loopback POST endpoints succeed
        st, _, raw_ins = _http_req(opener, f"{base}/api/v1/app/install", method="POST", body={"create_desktop_shortcut": True})
        assert st == 200
        assert json.loads(raw_ins.decode("utf-8"))["installed"] is True

        st, _, raw_dis = _http_req(opener, f"{base}/api/v1/app/dismiss-install", method="POST", body={})
        assert st == 200
        assert json.loads(raw_dis.decode("utf-8"))["dismissed"] is True

        st, _, raw_open = _http_req(opener, f"{base}/api/v1/app/open", method="POST", body={})
        assert st == 200
        open_data = json.loads(raw_open.decode("utf-8"))
        assert open_data["opened"] is True
        assert open_data["url"] == "https://roshi.onelegal.local/"

        # Enable intranet with token and verify LAN clients STILL get 403 on loopback-only app mutation routes
        hosting.set_hosting_mode(mode="intranet", require_auth=True, state_dir=cfg_dir, sync_server_manager=False)
        tok = hosting.get_effective_bearer_token(cfg_dir)
        lan_headers = {"X-Forwarded-For": "192.168.1.99", "Authorization": f"Bearer {tok}"}
        for ep in ("/api/v1/app/install", "/api/v1/app/dismiss-install", "/api/v1/app/open"):
            st_blk, _, _ = _http_req(opener, f"{base}{ep}", method="POST", body={}, headers=lan_headers)
            assert st_blk == 403
    finally:
        dash.stop()


def test_mcp_tool_and_cli_desktop_app(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("ONE_LEGAL_MCP_CONFIG_DIR", str(tmp_path))
    assert "open_dashboard" in server.mcp._tool_manager._tools

    monkeypatch.setattr(
        server,
        "open_dashboard_window",
        lambda **kw: {
            "opened": True,
            "launch_method": "installed_desktop_app",
            "url": "https://roshi.onelegal.local/",
            "canonical_url": "https://roshi.onelegal.local/",
        },
    )
    res = server.open_dashboard()
    assert res["opened"] is True
    assert res["url"] == "https://roshi.onelegal.local/"
    assert "http://127.0.0.1:" not in json.dumps(res)

    monkeypatch.setattr(
        cli,
        "open_dashboard_window",
        lambda **kw: {"opened": True, "url": "https://roshi.onelegal.local/", "launch_method": "installed_pwa"},
    )
    monkeypatch.setattr(
        cli,
        "install_local_desktop_app",
        lambda **kw: {"installed": True, "canonical_url": "https://roshi.onelegal.local/"},
    )

    assert cli.main(["hosting", "open-dashboard"]) == 0
    out_open = json.loads(capsys.readouterr().out)
    assert out_open["opened"] is True
    assert out_open["url"] == "https://roshi.onelegal.local/"

    assert cli.main(["hosting", "install-app", "--no-desktop-shortcut"]) == 0
    out_inst = json.loads(capsys.readouterr().out)
    assert out_inst["installed"] is True
    assert out_inst["canonical_url"] == "https://roshi.onelegal.local/"
