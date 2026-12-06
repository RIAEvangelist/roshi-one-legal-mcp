"""Thorough tests for Local-Only / Intranet (LAN) Hosting in Roshi's One Legal MCP."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from one_legal_mcp import cli, hosting, server
from one_legal_mcp.auth import AccountStore
from one_legal_mcp.dashboard import OneLegalDashboardServer
from one_legal_mcp.policy import PolicyStore
from one_legal_mcp.vault import DocketVault
from one_legal_mcp.watcher import WatchRuleStore


def _http_json(
    opener: urllib.request.OpenerDirector,
    url: str,
    *,
    method: str = "GET",
    body: dict | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict]:
    hdrs = dict(headers or {})
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with opener.open(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        return err.code, json.loads(raw) if raw.strip() else {}


def test_hosting_module_persistence_masking_and_server_manager_sync(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[dict] = []

    def fake_register(**kwargs):
        calls.append(kwargs)
        return {"registered": True, "server_manager_online": True}

    monkeypatch.setattr(hosting, "register_with_server_manager", fake_register)
    monkeypatch.setattr(hosting, "detect_lan_ipv4_addresses", lambda: ["192.168.10.25"])

    info0 = hosting.get_hosting_info(state_dir=tmp_path)
    assert info0["service"] == "roshi-one-legal-mcp"
    assert info0["mode"] == "local_only"
    assert info0["intranet_enabled"] is False
    assert info0["canonical_url"] == "https://roshi.onelegal.local/"
    assert info0["lan_ips"] == ["192.168.10.25"]
    assert info0["intranet_urls"] == []
    assert info0["auth_required"] is False
    assert info0["token_configured"] is False
    assert info0["token_preview"] == ""
    assert "bearer_token" not in info0

    assert hosting.is_rfc1918_ipv4("10.20.30.40") is True
    assert hosting.is_rfc1918_ipv4("172.31.255.1") is True
    assert hosting.is_rfc1918_ipv4("192.168.0.5") is True
    assert hosting.is_rfc1918_ipv4("127.0.0.1") is False
    assert hosting.is_rfc1918_ipv4("1.1.1.1") is False

    info1 = hosting.set_hosting_mode(mode="intranet", require_auth=True, state_dir=tmp_path)
    assert info1["mode"] == "intranet"
    assert info1["intranet_enabled"] is True
    assert info1["auth_required"] is True
    assert info1["token_configured"] is True
    assert info1["token_preview"].startswith("rsh_...")
    assert info1["server_manager_synced"] is True
    assert info1["intranet_urls"] == ["https://roshi.onelegal.local/", "http://192.168.10.25:8794/"]
    assert calls[-1]["expected_exposure"] == "intranet"
    assert calls[-1]["bind_host"] == "0.0.0.0"

    raw_tok = json.loads((tmp_path / "hosting.json").read_text(encoding="utf-8"))["bearer_token"]
    assert raw_tok.startswith("rsh_")
    assert raw_tok not in json.dumps(info1)
    assert info1["token_preview"] == f"{raw_tok[:4]}...{raw_tok[-4:]}"

    # Rotate token
    info2 = hosting.set_hosting_mode(mode="intranet", rotate_token=True, state_dir=tmp_path)
    raw_tok2 = json.loads((tmp_path / "hosting.json").read_text(encoding="utf-8"))["bearer_token"]
    assert raw_tok2 != raw_tok
    assert raw_tok2 not in json.dumps(info2)

    # Reveal loopback-only
    rev = hosting.reveal_bearer_token(state_dir=tmp_path, client_ip="127.0.0.1")
    assert rev["bearer_token"] == raw_tok2
    with pytest.raises(PermissionError):
        hosting.reveal_bearer_token(state_dir=tmp_path, client_ip="10.0.0.8")

    # Disable intranet
    info3 = hosting.set_hosting_mode(mode="local_only", state_dir=tmp_path)
    assert info3["mode"] == "local_only"
    assert info3["intranet_enabled"] is False
    assert calls[-1]["expected_exposure"] == "local_only"
    assert calls[-1]["bind_host"] == "127.0.0.1"


def test_dashboard_hosting_endpoints_and_security(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(hosting, "register_with_server_manager", lambda **kw: {"registered": False})
    monkeypatch.setattr(hosting, "detect_lan_ipv4_addresses", lambda: ["192.168.5.77"])

    cfg_dir = tmp_path / "cfg"
    store = AccountStore(config_dir=cfg_dir, hydrate_from_env=False)
    vault = DocketVault(vault_dir=tmp_path / "vault")
    pol_store = PolicyStore(config_dir=cfg_dir)
    rule_store = WatchRuleStore(config_dir=cfg_dir)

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
        with opener.open(f"{base}/", timeout=5) as r:
            page_html = r.read().decode("utf-8")
            assert "Hosting &amp; Intranet (LAN) Access" in page_html
            assert "toggleHostingMode()" in page_html
            assert "http://127.0.0.1:" not in page_html

        st, h0 = _http_json(opener, f"{base}/api/v1/hosting")
        assert st == 200
        assert h0["mode"] == "local_only"
        assert "bearer_token" not in h0

        # LAN client blocked with 403 while local_only
        st_blk, _ = _http_json(
            opener, f"{base}/api/v1/hosting", headers={"X-Forwarded-For": "192.168.5.120"}
        )
        assert st_blk == 403

        # Enable intranet via POST
        st, h1 = _http_json(
            opener,
            f"{base}/api/v1/hosting",
            method="POST",
            body={"mode": "intranet", "require_auth": True},
        )
        assert st == 200
        assert h1["mode"] == "intranet"
        assert h1["token_configured"] is True
        assert "bearer_token" not in h1

        # Loopback reveal works
        st, rev = _http_json(
            opener, f"{base}/api/v1/hosting", method="POST", body={"action": "reveal_token"}
        )
        assert st == 200
        raw_tok = rev["bearer_token"]
        assert raw_tok.startswith("rsh_")
        assert raw_tok not in json.dumps(h1)

        # LAN client without token -> 401
        st_401, _ = _http_json(
            opener, f"{base}/api/v1/hosting", headers={"X-Forwarded-For": "192.168.5.120"}
        )
        assert st_401 == 401

        # LAN client WITH token -> 200 (secret-masked)
        st_200, lan_h = _http_json(
            opener,
            f"{base}/api/v1/hosting",
            headers={
                "X-Forwarded-For": "192.168.5.120",
                "Authorization": f"Bearer {raw_tok}",
            },
        )
        assert st_200 == 200
        assert lan_h["intranet_enabled"] is True
        assert raw_tok not in json.dumps(lan_h)

        # LAN client reveal -> 403 even WITH valid token
        st_403, _ = _http_json(
            opener,
            f"{base}/api/v1/hosting",
            method="POST",
            body={"reveal_token": True},
            headers={
                "X-Forwarded-For": "192.168.5.120",
                "Authorization": f"Bearer {raw_tok}",
            },
        )
        assert st_403 == 403
    finally:
        dash.stop()


def test_mcp_tool_and_cli_hosting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("ONE_LEGAL_MCP_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(hosting, "register_with_server_manager", lambda **kw: {"registered": True})
    monkeypatch.setattr(hosting, "detect_lan_ipv4_addresses", lambda: ["10.0.1.5"])

    assert "manage_hosting" in server.mcp._tool_manager._tools

    st0 = server.manage_hosting(action="status")
    assert st0["mode"] == "local_only"
    assert st0["canonical_url"] == "https://roshi.onelegal.local/"

    st1 = server.manage_hosting(action="enable_intranet", require_auth=True)
    assert st1["mode"] == "intranet"
    raw_tok = json.loads((tmp_path / "hosting.json").read_text(encoding="utf-8"))["bearer_token"]
    assert raw_tok not in json.dumps(st1)

    st2 = server.manage_hosting(action="rotate_token")
    raw_tok2 = json.loads((tmp_path / "hosting.json").read_text(encoding="utf-8"))["bearer_token"]
    assert raw_tok2 != raw_tok
    assert raw_tok2 not in json.dumps(st2)

    assert cli.main(["hosting", "status"]) == 0
    cli_st = json.loads(capsys.readouterr().out)
    assert cli_st["mode"] == "intranet"
    assert raw_tok2 not in json.dumps(cli_st)

    assert cli.main(["hosting", "disable-intranet"]) == 0
    cli_off = json.loads(capsys.readouterr().out)
    assert cli_off["mode"] == "local_only"

    assert cli.main(["hosting", "enable-intranet"]) == 0
    cli_on = json.loads(capsys.readouterr().out)
    assert cli_on["mode"] == "intranet"

    assert cli.main(["hosting", "rotate-token"]) == 0
    cli_rot = json.loads(capsys.readouterr().out)
    raw_tok3 = json.loads((tmp_path / "hosting.json").read_text(encoding="utf-8"))["bearer_token"]
    assert raw_tok3 != raw_tok2
    assert raw_tok3 not in json.dumps(cli_rot)
