"""Comprehensive test suite for Roshi's One Legal MCP."""

from __future__ import annotations

import hashlib
import json
import urllib.request
from pathlib import Path

import httpx
import pytest

from one_legal_mcp.auth import AccountStore, parse_cookie_header_string
from one_legal_mcp.client import OneLegalClient, SessionExpiredError
from one_legal_mcp.crypto import (
    SecretCryptoError,
    _hmac_stream_decrypt,
    _hmac_stream_encrypt,
    read_encrypted_file,
    write_encrypted_file,
)
from one_legal_mcp.dashboard import OneLegalDashboardServer
from one_legal_mcp.parsers import (
    mask_payment_method,
    normalize_order_search_row,
    parse_case_portfolio_html,
    parse_order_details_html,
)
from one_legal_mcp.policy import OneLegalPolicy, PolicyLockedError, PolicyStore, PolicyViolationError
from one_legal_mcp.vault import DocketVault
from one_legal_mcp.watcher import WatchRuleStore, sync_and_evaluate_watches
from one_legal_mcp.wizard import OneLegalOrderWizard

SAMPLE_ORDER_HTML = """
<html><body>
<h1>Filing Order #29847697</h1>
<div class="status-banner">Rejected by Court</div>
<p>Submitted on: 12/01/2026 09:15 AM PST | Court Transaction #: TX-998877</p>
<h3>MESSAGE FROM ONE LEGAL</h3>
<div>Your filing was rejected by the clerk. You may re-file with corrected PDF bookmarks.</div>
<h3>MESSAGE FROM THE COURT CLERK</h3>
<div>Missing proof of service caption on page 2. Please attach Judicial Council Form POS-040.</div>
<form action="/OrderStatus/ReFile/29847697" method="post"><button>RE-FILE</button></form>
<h3>Documents</h3>
<div>Returned (1)</div>
<a href="/Document/Index/551001">Conformed_Rejection_Notice.pdf</a>
<div>Your Files (1)</div>
<a href="/Document/Index/551002">Motion_to_Compel.pdf</a>
<a href="/Document/DownloadAll/29847697">Download All</a>
<section>
<h3>eServe Recipients</h3>
<div>opposing@lawfirm.test Notification Sent: 12/01/2026 09:16 AM Retrieved: 12/01/2026 09:22 AM Viewed: 12/01/2026 09:24 AM</div>
</section>
<h3>Related Orders</h3>
<a href="/OrderStatus/Details/29847698">eServe Order #29847698</a>
<h3>Case Information</h3>
<div>Court: Los Angeles Superior Court Branch: Stanley Mosk Courthouse Case Number: 24STCV01234 Case Title: Doe v. Acme Corp Matter / Billing Code: MAT-2026-01</div>
<a href="/OrderReceipt/Index/884422">Confirmation Receipt</a>
<button onclick="RetrieveInvoicePdf()">Download Invoice</button>
</body></html>
"""


def test_crypto_roundtrip_and_tamper_detection(tmp_path: Path) -> None:
    secret_file = tmp_path / "credentials.enc"
    payload = {"email": "clerk@firm.test", "password": "SuperSecretPassword!42"}
    scheme = write_encrypted_file(secret_file, payload, config_dir=tmp_path)
    assert scheme in ("win32-dpapi-v1", "hmac-ctr-sha256-v1")
    raw_disk = secret_file.read_text(encoding="utf-8")
    assert "SuperSecretPassword!42" not in raw_disk
    assert read_encrypted_file(secret_file, config_dir=tmp_path) == payload

    # Explicitly test portable HMAC-CTR stream cipher + MAC tamper rejection
    key = b"k" * 32
    env = _hmac_stream_encrypt(b'{"secret":"yes"}', key)
    assert _hmac_stream_decrypt(env, key) == b'{"secret":"yes"}'
    tampered = dict(env)
    tampered["tag"] = "A" * len(env["tag"])
    with pytest.raises(SecretCryptoError):
        _hmac_stream_decrypt(tampered, key)


def test_account_store_credentials_and_remove(tmp_path: Path) -> None:
    store = AccountStore(config_dir=tmp_path)
    prof = store.save_credentials("firm-ca", "filing@firm.test", "MyPassword99!")
    assert prof.alias == "firm-ca"
    safe = prof.safe_dict()
    assert safe["has_stored_credentials"] is True
    assert "MyPassword99!" not in json.dumps(safe)
    assert store.load_credentials("firm-ca") == ("filing@firm.test", "MyPassword99!")

    cookies = parse_cookie_header_string("ASP.NET_SessionId=abc123; .AspNet.Cookies=xyz789")
    store.save_cookies("firm-ca", cookies)
    cmap = store.load_cookie_map("firm-ca")
    assert cmap["ASP.NET_SessionId"] == "abc123"
    assert store.remove_account("firm-ca") is True
    assert store.list_accounts() == []


def test_parsers_order_details_and_case_portfolio() -> None:
    parsed = parse_order_details_html("29847697", SAMPLE_ORDER_HTML)
    assert parsed["status"] == "Rejected by Court"
    assert parsed["court_transaction_number"] == "TX-998877"
    assert "POS-040" in parsed["message_from_court_clerk"]
    assert "bookmarks" in parsed["message_from_one_legal"]
    assert len(parsed["returned_documents"]) == 1
    assert parsed["returned_documents"][0]["doc_id"] == "551001"
    assert len(parsed["your_files"]) == 1
    assert parsed["your_files"][0]["doc_id"] == "551002"
    assert parsed["can_refile"] is True
    assert parsed["refile_url"] == "/OrderStatus/ReFile/29847697"
    assert parsed["receipt_id"] == "884422"
    assert parsed["has_invoice"] is True
    assert parsed["eserve_recipients"][0]["email"] == "opposing@lawfirm.test"
    assert parsed["related_orders"][0]["order_id"] == "29847698"
    assert parsed["case_info"]["case_number"] == "24STCV01234"

    portfolio_html = """
    <table><tr>
      <td>24STCV01234</td><td>Doe v. Acme</td><td>Los Angeles Superior Court</td><td>MAT-1</td>
      <td><a href="/CasePortfolio/StartFilingOrder/9001">File</a></td>
    </tr></table>
    """
    cases = parse_case_portfolio_html(portfolio_html)
    assert len(cases) == 1
    assert cases[0]["case_id"] == "9001"
    assert cases[0]["case_number"] == "24STCV01234"

    masked = mask_payment_method({"CardNumber": "4111-1111-1111-4242", "CardType": "Visa", "IsPrimary": True})
    assert masked["masked_number"] == "****-4242"
    assert "4111" not in json.dumps(masked)


def test_client_api_downloads_and_session_expiry(tmp_path: Path) -> None:
    store = AccountStore(config_dir=tmp_path)
    store.save_cookies("default", parse_cookie_header_string("ASP.NET_SessionId=live"))

    pdf_bytes = b"%PDF-1.7\nConformed Stamp Copy\n%%EOF"

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/Proxy/Info":
            return httpx.Response(200, json={"user": {"ContactId": 101, "ContactName": "Jane Clerk", "CustomerId": 505, "CustomerName": "Roshi Law", "CustomerNumber": "C-505"}})
        if path == "/PlatformUi/GetUiConfigs":
            return httpx.Response(200, json={"IsSuccess": True, "Results": {"UserContactId": 101, "UserCustomerId": 505, "OlPlatformBffUrlBase": "https://prod-s2-ol-platform-bff.onelegal.com/api/v1", "FeatureFlagCSV": "Matters,Downloads"}})
        if path == "/MattersOrderStatus/GetSearchResults":
            return httpx.Response(200, json={"HasOrders": True, "TotalOfProducts": 1, "OrderStatusSearchResults": [{"OrderId": 29847697, "ProductId": 1, "ProductTypeName": "Filing", "Status": "Rejected by Court", "CaseNumber": "24STCV01234", "CaseTitle": "Doe v. Acme", "Court": "Los Angeles Superior Court", "ReFile": True}]})
        if path == "/OrderStatus/Details/29847697":
            return httpx.Response(200, text=SAMPLE_ORDER_HTML, headers={"Content-Type": "text/html"})
        if path == "/Document/Index/551001":
            return httpx.Response(200, content=pdf_bytes, headers={"Content-Type": "application/pdf", "Content-Disposition": 'attachment; filename="Conformed_Order_29847697.pdf"'})
        if path == "/Drafts/GetDraftListItems":
            return httpx.Response(200, json={"Items": [], "TotalCount": 0})
        if path == "/BillingCenter/CreditCardsByCustomersGrid_ReadAsync":
            return httpx.Response(200, json={"Data": [{"CardNumber": "5555-4444-3333-1111", "CardType": "MasterCard", "IsActive": True}]})
        if path == "/expired":
            return httpx.Response(302, headers={"Location": "https://idp.onelegal.com/Account/Login"})
        return httpx.Response(404)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    with OneLegalClient(store=store, alias="default", auto_refresh=False, http_client=http) as client:
        ver = client.verify_session()
        assert ver["authenticated"] is True
        assert ver["account"]["customer_id"] == "505"

        ords = client.search_orders()
        assert len(ords["orders"]) == 1
        assert ords["orders"][0]["order_id"] == "29847697"

        dl = client.download_document("551001", tmp_path / "dl")
        assert dl["filename"] == "Conformed_Order_29847697.pdf"
        assert dl["sha256"] == hashlib.sha256(pdf_bytes).hexdigest()

        cards = client.get_payment_methods()
        assert cards[0]["masked_number"] == "****-1111"

        with pytest.raises(SessionExpiredError):
            client._request("GET", "https://platform.onelegal.com/expired")


def test_vault_fts_history_and_export(tmp_path: Path) -> None:
    vault = DocketVault(vault_dir=tmp_path / "vault")
    r1 = vault.upsert_order(
        {
            "order_id": "29847697",
            "product_type": "Filing",
            "status": "In Progress",
            "case_number": "24STCV01234",
            "case_title": "Doe v. Acme Corp",
            "court": "Los Angeles Superior Court",
        }
    )
    assert r1["transition"]["kind"] == "new_order"

    r2 = vault.upsert_order(
        {
            "order_id": "29847697",
            "status": "Rejected by Court",
            "message_from_court_clerk": "Missing POS-040 proof of service.",
        }
    )
    assert r2["transition"]["kind"] == "status_changed"
    assert r2["transition"]["previous_status"] == "In Progress"
    assert r2["transition"]["new_status"] == "Rejected by Court"

    bundle = vault.get_order_bundle("29847697")
    assert bundle is not None
    assert len(bundle["status_history"]) == 2

    hits = vault.search_fts("POS-040")
    assert len(hits) == 1
    assert hits[0]["order_id"] == "29847697"

    md = vault.export_docket(fmt="markdown", output_dir=tmp_path / "exports")
    assert Path(md["path"]).exists()
    assert "24STCV01234" in Path(md["path"]).read_text(encoding="utf-8")


def test_policy_lock_and_wizard_safety_rails(tmp_path: Path) -> None:
    store = AccountStore(config_dir=tmp_path / "cfg")
    store.get_or_create_account("default")
    pol_store = PolicyStore(config_dir=tmp_path / "cfg")
    pol = OneLegalPolicy(
        locked=True,
        draft_only_mode=True,
        max_order_fee_usd=150.0,
        ignored_case_numbers=["24SEALED999"],
    )
    pol_store.save(pol, from_cli=True)

    # Agent cannot modify a CLI-locked policy
    with pytest.raises(PolicyLockedError):
        pol_store.save(OneLegalPolicy(locked=False), from_cli=False)

    # Create sample PDF
    sample_pdf = tmp_path / "motion.pdf"
    sample_pdf.write_bytes(b"%PDF-1.7\nTest Motion\n%%EOF")

    wizard = OneLegalOrderWizard(store=store, policy_store=pol_store, vault_dir=tmp_path / "vault")

    # Dry-run succeeds with SHA-256 verification
    preview = wizard.create_filing_order(
        documents=[str(sample_pdf)],
        court="Los Angeles Superior Court",
        case_number="24STCV01234",
        mode="dry_run",
    )
    assert preview["status"] == "dry_run_validated"
    assert preview["plan"]["documents"][0]["is_pdf"] is True

    # Sealed case blocked
    with pytest.raises(PolicyViolationError):
        wizard.create_filing_order(documents=[str(sample_pdf)], case_number="24SEALED999")

    # Live submit blocked without confirm_submit AND blocked by draft_only_mode
    with pytest.raises(PolicyViolationError):
        wizard.create_filing_order(
            documents=[str(sample_pdf)],
            case_number="24STCV01234",
            mode="submit",
            dry_run=False,
            confirm_submit=True,
        )

    # Clerk message > 255 chars rejected
    with pytest.raises(ValueError):
        wizard.create_filing_order(
            documents=[str(sample_pdf)],
            case_number="24STCV01234",
            clerk_message="x" * 260,
        )


def test_watcher_sync_and_dashboard_server(tmp_path: Path) -> None:
    cfg = tmp_path / "cfg"
    vault = DocketVault(vault_dir=tmp_path / "vault")
    store = AccountStore(config_dir=cfg)
    store.save_cookies("default", parse_cookie_header_string("ASP.NET_SessionId=ok"))
    pol_store = PolicyStore(config_dir=cfg)
    rule_store = WatchRuleStore(config_dir=cfg)
    rule_store.add_rule(name="All Rejections & Conformed", notify_agent_board=False, notify_speech=False)

    # Seed prior In Progress state so sync detects transition -> Rejected by Court
    vault.upsert_order({"order_id": "29847697", "status": "In Progress", "case_number": "24STCV01234"})

    pdf_bytes = b"%PDF-1.7\nNotice\n%%EOF"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/MattersOrderStatus/GetSearchResults":
            return httpx.Response(200, json={"HasOrders": True, "TotalOfProducts": 1, "OrderStatusSearchResults": [{"OrderId": 29847697, "ProductTypeName": "Filing", "Status": "Rejected by Court", "CaseNumber": "24STCV01234", "Court": "Los Angeles Superior Court"}]})
        if request.url.path == "/OrderStatus/Details/29847697":
            return httpx.Response(200, text=SAMPLE_ORDER_HTML, headers={"Content-Type": "text/html"})
        if request.url.path == "/Document/Index/551001":
            return httpx.Response(200, content=pdf_bytes, headers={"Content-Type": "application/pdf", "Content-Disposition": 'attachment; filename="RejectionNotice.pdf"'})
        return httpx.Response(404)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    with OneLegalClient(store=store, alias="default", auto_refresh=False, http_client=http) as client:
        res = sync_and_evaluate_watches(
            client,
            vault,
            rule_store,
            pol_store,
            sync_matters=False,
            download_conformed_docs=True,
        )
    assert res["synced_orders"] == 1
    assert len(res["transitions"]) == 1
    assert len(res["downloaded_files"]) == 1
    assert len(res["alerts_fired"]) == 1

    # Non-loopback without Bearer token rejected
    with pytest.raises(ValueError):
        OneLegalDashboardServer(host="0.0.0.0", port=0, store=store, vault=vault, policy_store=pol_store, rule_store=rule_store)

    # Ephemeral loopback dashboard serves health, UI, and POST /api/v1/accounts
    dash = OneLegalDashboardServer(host="127.0.0.1", port=0, store=store, vault=vault, policy_store=pol_store, rule_store=rule_store)
    info = dash.start(background=True)
    assert info["url"] == "https://roshi.onelegal.local"
    assert info["dashboard_url"] == "https://roshi.onelegal.local"
    assert info["canonical_hostname"] == "roshi.onelegal.local"
    local_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        base = f"http://{info['host']}:{info['port']}"
        with local_opener.open(f"{base}/api/v1/health", timeout=5) as r:
            health = json.loads(r.read())
            assert health["status"] == "ok"
            assert health["url"] == "https://roshi.onelegal.local"
        with local_opener.open(f"{base}/", timeout=5) as r:
            page_html = r.read().decode("utf-8")
            assert "https://roshi.onelegal.local" in page_html
            assert "http://127.0.0.1:" not in page_html
        with local_opener.open(f"{base}/api/v1/orders", timeout=5) as r:
            ords = json.loads(r.read())["orders"]
            assert len(ords) == 1
        req = urllib.request.Request(
            f"{base}/api/v1/accounts",
            data=json.dumps({"account": "nv-firm", "email": "nv@firm.test", "password": "SecretPassword!"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with local_opener.open(req, timeout=5) as r:
            created = json.loads(r.read())
            assert created["status"] == "credentials_stored"
            assert "SecretPassword!" not in json.dumps(created)
    finally:
        dash.stop()


def test_mcp_server_registers_all_25_tools() -> None:
    from one_legal_mcp.server import mcp, one_legal_doctor

    tools = set(mcp._tool_manager._tools.keys())
    expected = {
        "one_legal_doctor",
        "list_accounts",
        "add_account",
        "remove_account",
        "set_default_account",
        "store_credentials",
        "connect_account",
        "sync_docket",
        "list_orders",
        "get_order_details",
        "search_docket",
        "download_order_documents",
        "list_cases_and_matters",
        "list_drafts",
        "lookup_court_filing_rules",
        "get_billing_summary",
        "create_filing_order",
        "create_eservice_order",
        "create_courtesy_copy_order",
        "create_service_of_process_order",
        "refile_rejected_order",
        "export_docket",
        "manage_watch_rules",
        "manage_policy",
        "manage_dashboard",
    }
    assert expected.issubset(tools)
    doc = one_legal_doctor()
    assert doc["service"] == "roshi-one-legal-mcp"
    assert doc["canonical_hostname"] == "roshi.onelegal.local"
    assert doc["dashboard_url"] == "https://roshi.onelegal.local"
    assert doc["dashboard"]["url"] == "https://roshi.onelegal.local"


def test_canonical_https_urls_and_local_ca_fallback() -> None:
    from one_legal_mcp import roshi_ecosystem

    assert roshi_ecosystem.SERVER_MANAGER_URL == "https://roshi.servers.local"
    assert roshi_ecosystem.MODEL_MANAGER_URL == "https://roshi.models.local"
    assert roshi_ecosystem.AGENT_BOARD_URL == "https://roshi.board.local"
    assert roshi_ecosystem.SPEECH_DAEMON_URL == "https://roshi.speech.local"
    assert roshi_ecosystem.ENVIRONMENT_URL == "https://roshi.env.local"
    assert roshi_ecosystem.ONE_LEGAL_URL == "https://roshi.onelegal.local"

    assert (
        roshi_ecosystem._fallback_loopback_url("https://roshi.servers.local/api/v1/health")
        == "http://127.0.0.1:8790/api/v1/health"
    )
    assert (
        roshi_ecosystem._fallback_loopback_url("https://roshi.onelegal.local/api/v1/health")
        == "http://127.0.0.1:8794/api/v1/health"
    )
    assert roshi_ecosystem._fallback_loopback_url("https://example.com/health") is None

    opener = roshi_ecosystem.get_local_opener()
    assert not any(isinstance(h, urllib.request.ProxyHandler) and h.proxies for h in opener.handlers)
    assert any(isinstance(h, urllib.request.HTTPSHandler) for h in opener.handlers)


def test_setup_modal_and_no_antigravity_auth_json(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    auth_json = Path(__file__).resolve().parent.parent / "auth.json"
    assert not auth_json.exists()

    monkeypatch.setenv("ONE_LEGAL_CREDENTIALS", "clerk@law.test:TopSecret#2026")
    monkeypatch.setenv("AGY_ACCOUNT", "firm-main")
    store = AccountStore(config_dir=tmp_path)
    assert store.load_credentials("firm-main") == ("clerk@law.test", "TopSecret#2026")

    # Verify sleek summary-strip modal & standalone Keisaku-style /setup app window render cleanly
    from one_legal_mcp.dashboard import render_dashboard_html
    from one_legal_mcp.setup_window import WINDOW_TITLE_MARKER, render_standalone_setup_html

    html_doc = render_dashboard_html(8794)
    assert 'id="setupModal"' in html_doc
    assert "ACCOUNT ACCESS SETUP REQUIRED" in html_doc
    assert 'class="summary-strip"' in html_doc
    assert 'class="info-grid"' not in html_doc
    assert "/assets/mokugyo.png" in html_doc
    assert "CREDENTIALS FAILED" in html_doc
    assert "Open One Legal Browser Sign-In" not in html_doc

    standalone_doc = render_standalone_setup_html(reason="reauth", account="default", email="clerk@firm.test", error_message="Invalid password")
    assert WINDOW_TITLE_MARKER in standalone_doc
    assert "CREDENTIALS FAILED" in standalone_doc
    assert "Invalid password" in standalone_doc
    assert 'class="fact-row"' in standalone_doc
    assert "/assets/mokugyo.png" in standalone_doc


def test_reachability_gated_reauth_prompt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from one_legal_mcp import auth as auth_mod
    from one_legal_mcp import client as client_mod

    store = AccountStore(config_dir=tmp_path, hydrate_from_env=False)
    store.save_credentials("default", "clerk@firm.test", "WrongPass!")

    # Case 1: One Legal is UNREACHABLE -> do NOT invalidate credentials or open browser!
    opened_calls: list[dict] = []
    monkeypatch.setattr(client_mod, "is_one_legal_reachable", lambda: False)
    monkeypatch.setattr(client_mod, "open_account_setup_browser", lambda **kw: opened_calls.append(kw) or {"opened": True, "canonical_url": "https://roshi.onelegal.local/?setup=reauth"})

    def expired_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "https://idp.onelegal.com/Account/Login"})

    c1 = OneLegalClient(store=store, alias="default", auto_refresh=False, prompt_on_auth_failure=True)
    c1._http.close()
    c1._http = httpx.Client(transport=httpx.MockTransport(expired_handler))
    with pytest.raises(client_mod.OneLegalUnreachableError):
        c1._request("GET", "https://platform.onelegal.com/Proxy/Info")
    assert opened_calls == []
    assert store.get_account("default").auth_state != "credentials_invalid"

    # Case 2: One Legal IS reachable -> mark credentials_invalid and trigger throttled browser setup!
    monkeypatch.setattr(client_mod, "is_one_legal_reachable", lambda: True)
    monkeypatch.setattr(client_mod, "publish_agent_board_event", lambda **kw: {"published": False})
    with pytest.raises(SessionExpiredError):
        c1._request("GET", "https://platform.onelegal.com/Proxy/Info")
    assert len(opened_calls) == 1
    assert opened_calls[0]["reason"] == "reauth"
    assert store.get_account("default").auth_state == "credentials_invalid"

    # Verify cooldown prevents browser spam
    monkeypatch.setattr(auth_mod, "ensure_dashboard_daemon_running", lambda port=8794: True)
    monkeypatch.setattr(auth_mod, "is_server_manager_running", lambda: True)
    first = auth_mod.open_account_setup_browser(reason="account", config_dir=tmp_path, open_browser=False)
    second = auth_mod.open_account_setup_browser(reason="account", config_dir=tmp_path, open_browser=False)
    assert first["throttled"] is False
    assert first["canonical_url"].startswith("https://roshi.onelegal.local/setup?")
    assert second["throttled"] is True


def test_cross_process_wizard_lock(tmp_path: Path) -> None:
    import subprocess
    import sys
    from one_legal_mcp.client import WizardLockTimeoutError, account_wizard_lock

    # Spawn a real separate Python process that acquires the lock on 'default' and signals via stdout
    holder_code = "\n".join(
        [
            "import sys",
            "from pathlib import Path",
            "from one_legal_mcp.client import account_wizard_lock",
            f"cfg = Path(r'{tmp_path}')",
            "with account_wizard_lock('default', config_dir=cfg, timeout_seconds=5):",
            "    print('LOCKED', flush=True)",
            "    sys.stdin.readline()",
        ]
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", holder_code],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert proc.stdout is not None and proc.stdin is not None
        line = proc.stdout.readline().strip()
        assert line == "LOCKED"

        # Same account in parent process must time out cleanly rather than colliding
        with pytest.raises(WizardLockTimeoutError):
            with account_wizard_lock("default", config_dir=tmp_path, timeout_seconds=0.25):
                pass

        # Different account runs in parallel with zero blocking!
        with account_wizard_lock("second-firm", config_dir=tmp_path, timeout_seconds=0.25) as lp:
            assert lp.exists()

        # Re-entrant acquisition on same thread/process succeeds
        with account_wizard_lock("second-firm", config_dir=tmp_path, timeout_seconds=0.25):
            with account_wizard_lock("second-firm", config_dir=tmp_path, timeout_seconds=0.25):
                pass

        # Release child process lock -> parent acquires immediately!
        proc.stdin.write("go\n")
        proc.stdin.flush()
        proc.wait(timeout=5)
        with account_wizard_lock("default", config_dir=tmp_path, timeout_seconds=2.0) as lp:
            assert lp.exists()
    finally:
        if proc.poll() is None:
            proc.kill()


def test_partial_rejection_filed_returned_docs_and_dates(tmp_path: Path) -> None:
    partial_html = """
    <html><body>
      <h1>Filing Order #30112233</h1>
      <div class="status-banner">Partially Rejected</div>
      <p>Submitted on: 12/02/2026 08:30 AM PST | Rejected on: 12/03/2026 02:15 PM PST | Court Transaction #: TX-555111</p>
      <h3>MESSAGE FROM THE COURT CLERK</h3>
      <div>Notice of Motion Accepted; Proposed Order Rejected (missing judge signature block).</div>
      <h3>Documents</h3>
      <div>Returned (2)</div>
      <tr><td><a href="/Document/Index/7701">Notice_of_Motion_Conformed.pdf</a></td><td>Accepted</td></tr>
      <tr><td><a href="/Document/Index/7702">Proposed_Order_Rejection_Notice.pdf</a></td><td>Rejected</td></tr>
      <div>Your Files (2)</div>
      <tr><td><a href="/Document/Index/7703">Notice_of_Motion.pdf</a></td><td>Accepted</td></tr>
      <tr><td><a href="/Document/Index/7704">Proposed_Order.pdf</a></td><td>Rejected</td></tr>
      <h3>Case Information</h3>
      <div>Court: Los Angeles Superior Court Case Number: 25STCV09999 Case Title: Smith v. Roe</div>
    </body></html>
    """
    parsed = parse_order_details_html("30112233", partial_html)
    assert parsed["status"] == "Partially Rejected"
    assert parsed["is_partial_rejection"] is True
    assert "12/02/2026" in parsed["filed_at"]
    assert "12/03/2026" in parsed["outcome_date"]
    assert len(parsed["returned_documents"]) == 2
    assert len(parsed["your_files"]) == 2
    assert parsed["returned_documents"][0]["doc_status"] == "Accepted"
    assert parsed["returned_documents"][1]["doc_status"] == "Rejected"

    vault = DocketVault(vault_dir=tmp_path / "vault")
    vault.upsert_order(parsed)
    for d in parsed["returned_documents"]:
        vault.record_document(order_id="30112233", doc_id=d["doc_id"], category="returned", title=d["title"], doc_status=d["doc_status"])
    for d in parsed["your_files"]:
        vault.record_document(order_id="30112233", doc_id=d["doc_id"], category="your_files", title=d["title"], doc_status=d["doc_status"])

    rows = vault.list_orders(status="Partially Rejected")
    assert len(rows) == 1
    row = rows[0]
    assert row["is_partial_rejection"] is True
    assert row["outcome_label"] == "Partially Rejected"
    assert "12/02/2026" in row["filed_at"]
    assert "12/03/2026" in row["outcome_date"]
    assert len(row["filed_documents"]) == 2
    assert len(row["returned_documents"]) == 2

    md = vault.export_docket(fmt="markdown", output_dir=tmp_path / "exp")
    md_text = Path(md["path"]).read_text(encoding="utf-8")
    assert "Notice_of_Motion.pdf" in md_text
    assert "Notice_of_Motion_Conformed.pdf" in md_text
    assert "Partially Rejected" in md_text

    # Also verify domain-scoped cookie jar keeps identical cookie names separate per host
    store = AccountStore(config_dir=tmp_path / "cfg", hydrate_from_env=False)
    store.save_cookies(
        "default",
        [
            {"name": "ASP.NET_SessionId", "value": "platform_val", "domain": "platform.onelegal.com", "path": "/"},
            {"name": "ASP.NET_SessionId", "value": "idp_val", "domain": "idp.onelegal.com", "path": "/"},
        ],
    )
    client = OneLegalClient(store=store, alias="default", auto_refresh=False, prompt_on_auth_failure=False)
    try:
        jar_items = {(c.domain, c.name): c.value for c in client._http.cookies.jar}
        assert jar_items[("platform.onelegal.com", "ASP.NET_SessionId")] == "platform_val"
        assert jar_items[("idp.onelegal.com", "ASP.NET_SessionId")] == "idp_val"
    finally:
        client.close()


def test_heartbeat_config_and_secret_free_cookie_metadata(tmp_path: Path) -> None:
    from one_legal_mcp.heartbeat import inspect_cookie_metadata, load_heartbeat_config, save_heartbeat_config

    cfg_dir = tmp_path / "hb_cfg"
    default_cfg = load_heartbeat_config(cfg_dir)
    assert default_cfg["enabled"] is True
    assert default_cfg["mode"] == "http_with_playwright_fallback"

    saved = save_heartbeat_config({"mode": "playwright_persistent", "interval_seconds": 300}, cfg_dir)
    assert saved["mode"] == "playwright_persistent"
    assert saved["interval_seconds"] == 300
    assert load_heartbeat_config(cfg_dir)["interval_seconds"] == 300

    # Clamp bounds & reject invalid mode
    clamped = save_heartbeat_config({"interval_seconds": 5}, cfg_dir)
    assert clamped["interval_seconds"] == 60
    with pytest.raises(ValueError):
        save_heartbeat_config({"mode": "bogus_mode"}, cfg_dir)

    store = AccountStore(config_dir=cfg_dir, hydrate_from_env=False)
    store.save_cookies(
        "default",
        [{"name": "olp-hybrid-prod", "value": "SUPER_SECRET_COOKIE_VALUE", "domain": "platform.onelegal.com", "httpOnly": True}],
    )
    meta = inspect_cookie_metadata(store, "default")
    assert len(meta) == 1
    assert meta[0]["name"] == "olp-hybrid-prod"
    assert "SUPER_SECRET_COOKIE_VALUE" not in str(meta)


def test_converter_page_fts_and_decisions_search(tmp_path: Path) -> None:
    from one_legal_mcp.decisions import decisions_search_documents

    vault = DocketVault(vault_dir=tmp_path / "vault")
    vault.upsert_order(
        {
            "order_id": "99001122",
            "product_id": "88001122",
            "case_number": "26FL000123",
            "status": "Complete",
            "filed_at": "2026-11-19 02:22 PM",
            "outcome_date": "2026-11-24 01:52 PM",
        }
    )
    vault.record_document(
        order_id="99001122",
        doc_id="770011",
        category="returned",
        title="Responsive Declaration FL-320",
        doc_status="Accepted",
        local_path=str(tmp_path / "sample.pdf"),
    )
    vault.record_document_markdown(
        order_id="99001122",
        doc_id="770011",
        category="returned",
        markdown_path=str(tmp_path / "sample.md"),
        page_count=1,
        stamp_summary="ELECTRONICALLY FILED | 11/19/2026 at 12:22:07 PM",
        checkbox_count=4,
        checked_count=2,
        converter_engine="deterministic (pymupdf+rapidocr)",
    )
    inserted = vault.record_document_pages(
        order_id="99001122",
        doc_id="770011",
        category="returned",
        case_number="26FL000123",
        doc_title="Responsive Declaration FL-320",
        markdown_path=str(tmp_path / "sample.md"),
        pages=[
            {
                "page_number": 1,
                "text": "Keep minor child in the United States pending noticed hearing. Do not travel to Japan without court order.",
                "stamp_text": "ELECTRONICALLY FILED | 11/19/2026 at 12:22:07 PM",
                "checkbox_count": 4,
                "checked_count": 2,
                "checkboxes": [{"checked": True, "label": "No travel outside the United States"}],
                "is_pleading_layout": False,
                "is_scanned": False,
                "text_source": "native_pdf_with_inline_checkboxes",
                "warnings": [],
            }
        ],
    )
    assert inserted == 1
    assert vault.count_indexed_pages() == 1
    assert vault.stats()["converted_documents"] == 1
    assert vault.stats()["total_pages_indexed"] == 1

    res = decisions_search_documents(
        vault,
        "Does this filing request restricting international travel to Japan?",
        keyword_query="Japan",
        case_number="26FL000123",
        backend="fts_only",
    )
    assert res["backend_used"] == "fts_only"
    assert res["matches_returned"] == 1
    assert res["hits"][0]["doc_id"] == "770011"
    assert "ELECTRONICALLY FILED" in res["hits"][0]["stamp_text"]

    # Optional PyMuPDF end-to-end synthetic court PDF conversion test when pymupdf is installed
    try:
        import pymupdf  # type: ignore
        from one_legal_mcp.converter import ConversionConfig, convert_pdf_to_markdown, verify_single_conversion

        pdf_p = tmp_path / "pleading.pdf"
        doc = pymupdf.open()
        pg = doc.new_page(width=612, height=792)
        for ln in range(1, 16):
            y = 80 + ln * 24
            pg.insert_text((42, y), str(ln), fontsize=10)
            pg.insert_text((90, y), f"Pleading line number {ln} sample declaration text.", fontsize=10)
        # Draw one checked 18x9 Judicial Council checkbox & one unchecked box
        pg.draw_rect(pymupdf.Rect(90, 500, 108, 509), color=(0, 0, 0), width=0.8)
        pg.draw_line((96, 501.5), (102, 507.5), color=(0, 0, 0), width=1.0)
        pg.draw_line((102, 501.5), (96, 507.5), color=(0, 0, 0), width=1.0)
        pg.insert_text((114, 508), "Order granted", fontsize=10)
        pg.draw_rect(pymupdf.Rect(90, 520, 108, 529), color=(0, 0, 0), width=0.8)
        pg.insert_text((114, 528), "Order denied", fontsize=10)
        doc.save(str(pdf_p))
        doc.close()

        conv = convert_pdf_to_markdown(
            pdf_p,
            tmp_path / "md_out",
            config=ConversionConfig(render_dpi=150, engine="deterministic"),
        )
        assert conv["status"] == "converted"
        assert conv["pleading_pages"] == 1
        assert conv["checkbox_count"] == 2
        assert conv["checked_count"] == 1
        md_txt = Path(conv["markdown_path"]).read_text(encoding="utf-8")
        assert "[X] Order granted" in md_txt
        assert "[ ] Order denied" in md_txt
        assert verify_single_conversion(pdf_p, conv["markdown_path"])["ok"] is True

        # Second run hits SHA-256 + config cache instantly
        conv2 = convert_pdf_to_markdown(
            pdf_p,
            tmp_path / "md_out",
            config=ConversionConfig(render_dpi=150, engine="deterministic"),
        )
        assert conv2["skipped_cached"] is True
    except ImportError:
        pass


def test_resource_budget_headroom_and_bounded_rapidocr() -> None:
    import threading
    from one_legal_mcp.resources import (
        read_memory_status,
        resolve_resource_budget,
        wait_for_headroom,
    )

    b24 = resolve_resource_budget("balanced", logical_cores=24)
    assert b24.cpu_core_cap == 12
    assert b24.reserved_free_cores == 12
    assert b24.max_workers * b24.threads_per_worker <= b24.cpu_core_cap
    assert b24.min_free_ram_pct == 20.0
    assert b24.min_free_ram_gb == 4.0

    g24 = resolve_resource_budget("gentle", logical_cores=24)
    assert g24.cpu_core_cap <= 6
    assert g24.reserved_free_cores >= 18
    assert g24.idle_priority is True

    m24 = resolve_resource_budget("max", logical_cores=24)
    assert m24.cpu_core_cap <= 19
    assert m24.reserved_free_cores >= 2

    b8 = resolve_resource_budget("balanced", logical_cores=8)
    assert b8.cpu_core_cap == 4 and b8.reserved_free_cores == 4

    with pytest.raises(ValueError):
        resolve_resource_budget("turbo")

    mem = read_memory_status()
    assert "available_gb" in mem
    ev = threading.Event()
    ev.set()
    hr = wait_for_headroom(b24, cancel_event=ev)
    assert hr.get("cancelled") is True

    try:
        from one_legal_mcp.resources import build_bounded_rapidocr

        ocr = build_bounded_rapidocr(threads=2)
        for attr in ("text_detector", "text_recognizer", "text_cls"):
            sub = getattr(ocr, attr, None)
            if sub is not None and getattr(getattr(sub, "infer", None), "session", None) is not None:
                opts = sub.infer.session.get_session_options()
                assert opts.intra_op_num_threads == 2
                assert opts.inter_op_num_threads == 1
    except ImportError:
        pass


def test_heartbeat_activity_gating_idle_and_wake(tmp_path: Path) -> None:
    import time as _time
    from one_legal_mcp.heartbeat import (
        SessionHeartbeatWorker,
        load_heartbeat_config,
        save_heartbeat_config,
    )

    cfg_dir = tmp_path / "hb_active"
    defaults = load_heartbeat_config(cfg_dir)
    assert defaults["only_when_active"] is True
    assert defaults["idle_timeout_seconds"] == 1800

    # Clamps idle_timeout_seconds to [120, 14400]
    saved = save_heartbeat_config({"idle_timeout_seconds": 10}, cfg_dir)
    assert saved["idle_timeout_seconds"] == 120
    saved2 = save_heartbeat_config({"idle_timeout_seconds": 999999}, cfg_dir)
    assert saved2["idle_timeout_seconds"] == 14400
    save_heartbeat_config({"only_when_active": True, "idle_timeout_seconds": 300}, cfg_dir)

    store = AccountStore(config_dir=cfg_dir, hydrate_from_env=False)
    worker = SessionHeartbeatWorker(store)
    assert worker.is_active() is True
    assert worker.status()["state"] == "active"

    # Simulate going idle beyond 300s
    worker._last_activity_epoch = _time.time() - 600.0
    worker._paused_for_idle = True
    assert worker.is_active() is False
    st = worker.status()
    assert st["state"] == "idle_paused"
    assert st["active_now"] is False
    assert st["idle_seconds"] >= 599.0
    assert st["next_cycle_at"] == ""

    # Interactive touch wakes worker right back to active
    worker.touch_activity("GET /api/v1/orders")
    assert worker.is_active() is True
    assert worker.status()["state"] == "active"
    assert worker.status()["last_activity_source"] == "GET /api/v1/orders"

    # When only_when_active=False, remains active even when idle
    save_heartbeat_config({"only_when_active": False}, cfg_dir)
    worker._last_activity_epoch = _time.time() - 3600.0
    assert worker.is_active() is True
    assert worker.status()["state"] == "active"


def test_open_weight_decision_model_recognition_and_checkbox_regressions(tmp_path: Path) -> None:
    from one_legal_mcp.converter import _is_dark_color
    from one_legal_mcp.decisions import is_open_weight_decision_model

    for name in (
        "karpo-decision-31b-q4_k_m.gguf",
        "Mammoth-1-27B",
        "Elephant-1-9B",
        "cloudflare/clef-27b",
        "clef-flash",
        "d3-27B-Artemis",
        "d3-ultra",
        "doofz/THX-01",
        "decider-4b",
        "winnow-12b",
        "nimble:9b",
        "laya-400m",
        "von-400m",
        "tev1:4b",
    ):
        assert is_open_weight_decision_model(name) is True, f"Expected {name} to match"

    assert is_open_weight_decision_model("qwen3:8b") is False
    assert is_open_weight_decision_model("avondale-embed") is False
    assert is_open_weight_decision_model("custom-model", modality="decision") is True

    # White & pale fills MUST NOT be treated as dark checkmark ink
    assert _is_dark_color((1.0, 1.0, 1.0)) is False
    assert _is_dark_color((0.92, 0.94, 0.97)) is False
    assert _is_dark_color((0.0, 0.0, 0.0), opacity=0.0) is False
    assert _is_dark_color((0.0, 0.0, 0.0)) is True
    assert _is_dark_color((0.0, 0.2, 0.6)) is True

    # Synthetic PDF regression tests for BOTH checkbox bugs when PyMuPDF is installed
    try:
        import pymupdf  # type: ignore
        from one_legal_mcp.converter import _detect_checkboxes_on_page

        pdf_p = tmp_path / "checkbox_regressions.pdf"
        doc = pymupdf.open()
        pg = doc.new_page(width=612, height=792)

        # Bug 2 regression (FW-001 pattern): white background fill rect behind black border MUST stay unchecked!
        pg.draw_rect(pymupdf.Rect(72, 100, 82, 110), color=None, fill=(1.0, 1.0, 1.0))
        pg.draw_rect(pymupdf.Rect(72, 100, 82, 110), color=(0.0, 0.0, 0.0), fill=None, width=0.8)
        pg.insert_text((88, 109), "Yes (unchecked white fill)", fontsize=10)

        # Checked box with white background + dark X MUST evaluate checked=True!
        pg.draw_rect(pymupdf.Rect(72, 125, 82, 135), color=None, fill=(1.0, 1.0, 1.0))
        pg.draw_rect(pymupdf.Rect(72, 125, 82, 135), color=(0.0, 0.0, 0.0), fill=None, width=0.8)
        pg.draw_line((74, 127), (80, 133), color=(0.0, 0.0, 0.0), width=1.1)
        pg.draw_line((80, 127), (74, 133), color=(0.0, 0.0, 0.0), width=1.1)
        pg.insert_text((88, 134), "No (checked X)", fontsize=10)

        # Bug 1 regression (FL-300 interactive your_files pattern): AcroForm widget offset ~0.8pt from vector frame -> 1 box, NOT 2!
        pg.draw_rect(pymupdf.Rect(72.0, 160.0, 90.0, 169.0), color=(0.0, 0.0, 0.0), width=0.8)
        w = pymupdf.Widget()
        w.field_type = pymupdf.PDF_WIDGET_TYPE_CHECKBOX
        w.field_name = "cb_custody"
        w.rect = pymupdf.Rect(72.8, 160.6, 90.8, 169.6)
        w.field_value = True
        pg.add_widget(w)
        pg.insert_text((96, 168), "Child Custody", fontsize=10)

        # Vertically adjacent 18x9 boxes spaced 11pt apart MUST stay separate (2 distinct boxes!)
        pg.draw_rect(pymupdf.Rect(72.0, 200.0, 90.0, 209.0), color=(0.0, 0.0, 0.0), width=0.8)
        pg.draw_rect(pymupdf.Rect(72.0, 211.0, 90.0, 220.0), color=(0.0, 0.0, 0.0), width=0.8)

        doc.save(str(pdf_p))
        doc.close()

        doc2 = pymupdf.open(str(pdf_p))
        try:
            detected = _detect_checkboxes_on_page(doc2[0], dpi=250)
        finally:
            doc2.close()

        assert len(detected) == 5, f"Expected 5 boxes (no duplicate widget/frame), got {len(detected)}: {detected}"
        assert detected[0]["checked"] is False, f"White-filled box falsely marked checked: {detected[0]}"
        assert detected[1]["checked"] is True, f"Dark X box missed: {detected[1]}"
        assert detected[2]["source"] == "acroform_widget" and detected[2]["checked"] is True
        assert detected[3]["checked"] is False and detected[4]["checked"] is False
    except ImportError:
        pass


def test_efm_clerk_notes_enrichment_fuzzy_search_and_sanctuary_ui(tmp_path: Path) -> None:
    from one_legal_mcp.dashboard import render_dashboard_html
    from one_legal_mcp.decisions import (
        _is_non_text_model_name,
        expand_fuzzy_query,
        stream_decisions_search_documents,
    )
    from one_legal_mcp.enrichment import (
        enrich_vault_orders_and_docs,
        extract_form_codes,
        parse_efm_return_document,
    )

    # 1. Audio codec decoder tagged as 'llm' MUST be excluded from text LLM pools
    assert _is_non_text_model_name("nemo_nano_codec_22khz_1.89kbps_21.5fps.decoder.f16", "llm") is True
    assert _is_non_text_model_name("qwen3.8-27b-q4_k_m", "llm") is False
    assert _is_non_text_model_name("gemma-4-26b-a4b", "vlm") is False

    # 2. Fuzzy query expansion for colloquial family-law questions
    ex_broke = expand_fuzzy_query("where she said I was broke and she knew it")
    assert "indigent" in ex_broke["terms"] or "waiver" in ex_broke["terms"]
    assert "aware" in ex_broke["terms"] or "admitted" in ex_broke["terms"]
    assert ex_broke["is_contradiction_query"] is False

    ex_lie = expand_fuzzy_query("where it was clear she was lieing")
    assert ex_lie["is_contradiction_query"] is True
    assert "perjury" in ex_lie["terms"] or "contradict" in ex_lie["terms"]

    # 3. Parse EFM Rejection & Partial-Acceptance Confirmation notices
    rej_txt = (
        "NOTICE OF COURT REJECTION OF ELECTRONIC FILING\n"
        "Transaction Number: 26EX00000101\n"
        "Court received Date: 11/05/2026\nCourt received Time: 2:57 pm\n"
        "Notice Generated Date: 11/05/2026\nNotice Generated Time: 4:03 pm\n\n"
        "Documents Electronically Rejected\n\n"
        "Ex Parte Application / Petition\nOrder (Proposed)\n\n"
        "This electronic filing was rejected based on the following reason(s)\n"
        "Reject Reason Other: Please provide a new fee waiver or pay the $60 filing fee.\nThank you, JF\n\n"
        "02/09/2017   E-FILING REJECTION NOTICE   Page: 1\n"
    )
    p_rej = parse_efm_return_document(rej_txt, title="EFM Rejected", doc_id="9001")
    assert p_rej["kind"] == "efm_rejection"
    assert p_rej["transaction_number"] == "26EX00000101"
    assert len(p_rej["reject_reasons"]) == 1
    assert "fee waiver" in p_rej["reject_reasons"][0].lower()
    assert "E-FILING REJECTION" not in p_rej["reject_reasons"][0]

    conf_txt = (
        "NOTICE OF CONFIRMATION OF ELECTRONIC FILING\n"
        "Submission Number: 26EX00000102\n"
        "Documents Electronically Filed/Received           Status\n\n"
        "Request for Order (FL-300)          Accepted\n\n"
        "Order (Proposed)              Rejected\n"
        "Reject Reason(s):\nSubmit the Proposed Order with an Application/Petition.\n\n"
        "Comments\n"
        "Submitter's Comments: Re-file with updated proof of service.\n\n"
        "Clerk's Comments: Please note we are routing the RFO to Judge for review. Thank you, JF\n\n"
        "Electronic Filing Service Provider Information\n"
    )
    p_conf = parse_efm_return_document(conf_txt, title="Notice of E-Filing Confirmation", doc_id="9002")
    assert p_conf["kind"] == "efm_confirmation"
    assert "routing the RFO" in p_conf["clerk_comments"]
    assert "updated proof of service" in p_conf["submitter_comments"]
    assert any(d["status"] == "Rejected" and "Application/Petition" in d["reject_reason"] for d in p_conf["document_statuses"])

    # Empty Clerk's Comments MUST NOT capture trailing boilerplate
    empty_conf = "NOTICE OF CONFIRMATION OF ELECTRONIC FILING\nClerk's Comments:\n\nElectronic Filing Service Provider Information\n"
    assert parse_efm_return_document(empty_conf, title="Notice of E-Filing Confirmation")["clerk_comments"] == ""

    assert extract_form_codes("Fee Waiver (FW-001)", "Form FL-300 attachment") == ["FW-001", "FL-300"]

    # 4. End-to-end vault enrichment + streaming fuzzy search
    vault = DocketVault(vault_dir=tmp_path / "enr_vault")
    vault.upsert_order({"order_id": "555100", "case_number": "26FL000123", "status": "Partially Rejected", "filed_at": "2026-11-19 12:22 PM"})
    vault.record_document(order_id="555100", doc_id="1001", category="your_files", title="Order (Proposed)", doc_status="Rejected")
    vault.record_document(order_id="555100", doc_id="1002", category="returned", title="Notice of E-Filing Confirmation", doc_status="Accepted")
    vault.record_document(order_id="555100", doc_id="1003", category="returned", title="Declaration re Finances", doc_status="Accepted")
    vault.record_document_pages(order_id="555100", doc_id="1002", category="returned", case_number="26FL000123", doc_title="Notice of E-Filing Confirmation", markdown_path="", pages=[{"page_number": 1, "text": conf_txt}])
    vault.record_document_pages(order_id="555100", doc_id="1003", category="returned", case_number="26FL000123", doc_title="Declaration re Finances", markdown_path="", pages=[{"page_number": 1, "text": "She was fully aware that I was indigent and applied for a fee waiver due to zero income."}])

    enr = enrich_vault_orders_and_docs(vault)
    assert enr["orders_updated"] == 1
    assert enr["orders_with_clerk_comments"] == 1
    assert enr["orders_with_reject_reasons"] == 1
    orders = vault.list_orders(limit=10)
    o = orders[0]
    assert o["has_efm_note"] is True
    assert "routing the RFO" in o["efm_clerk_comments"]
    assert o["filed_documents"][0]["clerk_reject_reason"].startswith("Submit the Proposed Order")

    evs = list(stream_decisions_search_documents(vault, "where she said I was broke and knew it", backend="fts_only"))
    types = [e["type"] for e in evs]
    assert "expansion" in types and "candidates" in types and "hit" in types and types[-1] == "done"
    hit_docs = [e["hit"]["doc_id"] for e in evs if e["type"] == "hit"]
    assert "1003" in hit_docs

    # 5. Sanctuary UI modern web semantics
    doc_html = render_dashboard_html(8794)
    assert '<dialog id="docViewerDialog"' in doc_html
    assert 'closedby="any"' in doc_html
    assert "overscroll-behavior: contain" in doc_html
    assert "/api/v1/decisions/search/stream" in doc_html
    assert "/api/v1/stream" in doc_html
    assert "Heartbeat: Idle (Paused)" in doc_html


def test_filing_parity_fee_waivers_multidoc_and_monterey_guardrails(tmp_path: Path) -> None:
    store = AccountStore(config_dir=tmp_path / "cfg")
    store.get_or_create_account("default")
    pol_store = PolicyStore(config_dir=tmp_path / "cfg")
    wiz = OneLegalOrderWizard(store=store, policy_store=pol_store, vault_dir=tmp_path / "vault")

    rfo = tmp_path / "FL-300_Request_for_Order.pdf"
    fw001 = tmp_path / "FW-001_Fee_Waiver.pdf"
    fw003 = tmp_path / "FW-003_Order.pdf"
    pos = tmp_path / "POS-050_Proof_of_Service.pdf"
    dv110 = tmp_path / "DV-110_TRO.pdf"
    dv150 = tmp_path / "DV-150_Visitation.pdf"
    prop = tmp_path / "Proposed_Order_After_Hearing.pdf"
    stamped = tmp_path / "Exhibit_A_file_stamped.pdf"
    enc_pdf = tmp_path / "locked.pdf"
    for p in (rfo, fw001, fw003, pos, dv110, dv150, prop, stamped):
        p.write_bytes(b"%PDF-1.7\nBody\n%%EOF")
    enc_pdf.write_bytes(b"%PDF-1.7\n1 0 obj << /Encrypt 2 0 R >> endobj\n%%EOF")

    # 1. Existing fee waiver + auto-composed <= 255 char Clerk Note + post-judgment 60-day expiry warning
    expired = wiz.create_filing_order(
        filings=[
            {
                "document_type": "Request for Order",
                "document_description": "Request for Order re Modification",
                "lead_document_path": str(rfo),
                "security": "Confidential",  # Arbitrarily restricted public pleading -> CRC 2.250 warning!
                "attachments": [
                    {"path": str(pos), "description": "Proof of Electronic Service very long description exceeding forty chars"},
                ],
            }
        ],
        court="Monterey County, Superior Court of California",
        case_number="26FL000123",
        fee_mode="waiver_existing",
        fee_waiver_granted_date="2024-03-01",
        judgment_entered_date="2025-01-15",
        include_courtesy_copy=True,
        mode="dry_run",
    )
    assert expired["status"] == "dry_run_validated"
    plan = expired["plan"]
    assert plan["party_fee_exemption"]["checked"] is True
    assert plan["party_fee_exemption"]["dropdown_value"] == "Fee Waiver"
    assert "2024-03-01" in plan["clerk_message"]
    assert "FW-003" in plan["clerk_message"]
    assert len(plan["clerk_message"]) <= 255
    joined_w = " || ".join(plan["warnings"]).lower()
    assert "60-day" in joined_w and "68634" in joined_w
    assert "crc 2.250" in joined_w
    assert "separate document row" in joined_w
    assert "exceeds 40 characters" in joined_w
    assert "courtesy copy" in joined_w or "physical" in joined_w

    # Fresh waiver granted AFTER judgment must NOT emit 60-day expiry warning
    fresh_w = wiz.create_filing_order(
        documents=[str(rfo)],
        case_number="26FL000123",
        fee_mode="waiver_existing",
        fee_waiver_granted_date="2026-11-01",
        judgment_entered_date="2025-01-15",
        mode="dry_run",
    )
    assert not any("60-day" in w or "68634" in w for w in fresh_w["warnings"])

    # 2. Concurrent waiver: FW-001 without FW-003 warns; FW-001 + FW-003 (Confidential) passes cleanly
    half_conc = wiz.create_filing_order(
        filings=[
            {"document_type": "Request for Order", "lead_document_path": str(rfo)},
            {"document_type": "FW-001", "document_description": "FW-001 Request to Waive Court Fees", "lead_document_path": str(fw001), "security": "Confidential"},
        ],
        case_number="26FL000123",
        fee_mode="waiver_concurrent",
    )
    assert any("without fw-003" in w.lower() for w in half_conc["warnings"])
    assert not any("crc 2.250" in w.lower() for w in half_conc["warnings"])

    full_conc = wiz.create_filing_order(
        filings=[
            {"document_type": "Request for Order", "lead_document_path": str(rfo)},
            {"document_type": "FW-001", "lead_document_path": str(fw001), "security": "Confidential"},
            {"document_type": "FW-003", "lead_document_path": str(fw003), "security": "Confidential"},
        ],
        case_number="26FL000123",
        fee_mode="waiver_concurrent",
    )
    assert full_conc["plan"]["filing_count"] == 3
    assert "fw-001 & fw-003" in full_conc["plan"]["clerk_message"].lower()
    assert not any("fw-003" in w.lower() for w in full_conc["warnings"])

    # 3. Government Agency statutory exemption (Gov. Code § 6103)
    gov = wiz.create_filing_order(
        documents=[str(rfo)],
        case_number="26FL000123",
        fee_mode="no_fee_statutory",
        fee_exemption_basis="Cal. Gov. Code § 6103 (DCSS)",
    )
    assert gov["plan"]["party_fee_exemption"]["checked"] is True
    assert gov["plan"]["party_fee_exemption"]["dropdown_value"] == "Government Agency"
    assert "6103" in gov["plan"]["clerk_message"]

    # 4. Auto-append truncates safely to <= 255 chars when raw clerk_message is near limit
    near_max = wiz.create_filing_order(
        documents=[str(rfo)],
        case_number="26FL000123",
        clerk_message="A" * 240,
        fee_mode="waiver_existing",
    )
    assert len(near_max["plan"]["clerk_message"]) <= 255

    # 5. Clerk rejection guardrails: DV-150 + DV-110, standalone Proposed Order & file-stamped copy, & encrypted PDF
    dv_bundle = wiz.create_filing_order(documents=[str(dv110), str(dv150)], case_number="26DV000123")
    assert any("dv-150" in w.lower() and "post-hearing" in w.lower() for w in dv_bundle["warnings"])

    solo_prop = wiz.create_filing_order(documents=[str(prop)], case_number="26FL000123")
    assert any("standalone proposed order" in w.lower() for w in solo_prop["warnings"])

    stamped_res = wiz.create_filing_order(documents=[str(stamped), str(enc_pdf)], case_number="26FL000123")
    sw = " || ".join(stamped_res["warnings"]).lower()
    assert "file-stamped" in sw
    assert "/encrypt" in sw

    # 6. Per-document size guard (with appellate override) & invalid fee_mode error
    big = tmp_path / "huge.pdf"
    big.write_bytes(b"%PDF-1.7\n" + b"0" * (2 * 1024 * 1024))
    with pytest.raises(ValueError, match="per-document limit"):
        wiz.create_filing_order(documents=[str(big)], case_number="26FL000123", max_document_mb=1, max_order_mb=5)
    ok_big = wiz.create_filing_order(documents=[str(big)], case_number="26FL000123", max_document_mb=5, max_order_mb=10)
    assert ok_big["status"] == "dry_run_validated"

    with pytest.raises(ValueError, match="Invalid fee_mode"):
        wiz.create_filing_order(documents=[str(rfo)], case_number="26FL000123", fee_mode="bogus_mode")

    # 7. Refile rejected order inherits fee_mode & post-judgment waiver expiry guardrails
    ref = wiz.refile_rejected_order(
        order_id="10000001",
        replacement_documents=[str(rfo)],
        fee_mode="waiver_existing",
        fee_waiver_granted_date="2024-03-01",
        judgment_entered_date="2025-01-15",
    )
    assert ref["status"] == "dry_run_validated"
    assert "FW-003" in ref["plan"]["clerk_message"]
    assert any("68634" in w for w in ref["warnings"])


def test_document_types_catalog_no_fee_and_locator_links(tmp_path: Path) -> None:
    from one_legal_mcp.parsers import (
        parse_case_portfolio_html,
        parse_catalog_items,
        parse_document_types,
        parse_filing_codes,
    )
    from one_legal_mcp.server import lookup_court_filing_rules

    assert parse_filing_codes is parse_document_types
    raw_docs = [
        {"Code": "RFO", "Name": "Request for Order", "Fee": 60.0},
        {"Value": "POS050", "Text": "Proof of Electronic Service (No Fee)", "Fee": 0.0},
        {"DocumentTypeCode": "FW001", "DocumentTypeName": "Request to Waive Court Fees", "Fee": 0.0, "IsConfidential": True},
        {"Text": "Declaration - No Fee", "Value": "DECL_NF"},
        "CLETS-001 Confidential CLETS Information",
        "Select document type...",
    ]
    parsed = parse_document_types(raw_docs)
    assert len(parsed) == 5
    by_code = {d["code"]: d for d in parsed}
    assert by_code["RFO"]["is_no_fee"] is False
    assert by_code["RFO"]["fee_usd"] == 60.0
    assert by_code["POS050"]["is_no_fee"] is True
    assert by_code["FW001"]["is_waiver_form"] is True
    assert by_code["FW001"]["is_confidential_default"] is True
    assert by_code["DECL_NF"]["is_no_fee"] is True
    assert by_code["CLETS-001 Confidential CLETS Information"]["is_no_fee"] is True
    assert by_code["CLETS-001 Confidential CLETS Information"]["is_confidential_default"] is True

    no_fee = parse_document_types(raw_docs, no_fee_only=True)
    assert len(no_fee) == 4
    assert all(d["is_no_fee"] for d in no_fee)

    waive_only = parse_document_types(raw_docs, search="waive")
    assert [d["code"] for d in waive_only] == ["FW001"]

    opt = parse_catalog_items([{"Code": "CERT", "Name": "Certified Copy", "Fee": "$40.00", "HasMultiplier": True}])
    assert opt[0]["fee_usd"] == 40.0
    assert opt[0]["has_multiplier"] is True

    # Case Portfolio includes live /LocatorAppView/Index/{case_id}
    html = '<tr><td>26FL000123</td><td>Doe v. Doe</td><td>Monterey</td><td>M1</td><td><a href="/CasePortfolio/StartFilingOrder/5820149">File</a></td></tr>'
    cases = parse_case_portfolio_html(html)
    assert cases[0]["start_locator_path"] == "/LocatorAppView/Index/5820149"

    # Offline lookups work with zero network calls
    ex = lookup_court_filing_rules("fee_exemption_types")
    assert {e["exemption_type"] for e in ex["data"]} == {"fee_waiver", "government_agency", "statutory"}
    svc = lookup_court_filing_rules("service_catalog")
    assert any(s["order_type"] == "Person & Business Locator" for s in svc["data"])
    assert any(s["order_type"] == "Research & Retrieval" for s in svc["data"])

    # Unified court_catalog summary via mocked HTTP client with vault-observed fallback
    store = AccountStore(config_dir=tmp_path / "cfg")
    store.save_cookies("default", parse_cookie_header_string("ASP.NET_SessionId=ok"))

    def handler(req: httpx.Request) -> httpx.Response:
        p = req.url.path
        if p == "/CourtInfo/GetCourts":
            return httpx.Response(200, json=["Monterey County, Superior Court of California"])
        if p == "/CourtInfo/GetLocations":
            return httpx.Response(200, json=[{"CourtId": 10373, "CourtLocation": "Monterey, 1200 Aquajito Road"}])
        if p == "/CourtInfo/GetLocationCodesByCourt":
            return httpx.Response(200, json=[{"LocationCode": "MON", "LocationName": "Monterey"}])
        if p == "/JtiOrderDocumentAdd/GetDocumentTypes":
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    with OneLegalClient(store=store, alias="default", auto_refresh=False, http_client=http) as client:
        cat = client.get_court_catalog_summary(
            court="Monterey",
            no_fee_only=True,
            vault_doc_titles=["Request for Order", "Proof of Electronic Service", "FW-001 Request to Waive Court Fees"],
        )
    assert cat["court"] == "Monterey County, Superior Court of California"
    assert cat["locations"][0]["CourtId"] == 10373
    assert cat["document_types_source"] == "vault_observed"
    assert cat["filing_codes_count"] == 2
    assert cat["no_fee_filing_codes_count"] == 2
    assert cat["default_limits"]["max_document_mb"] == 25
    assert cat["default_limits"]["post_judgment_waiver_expiry_days"] == 60


def test_hybrid_sanctuary_studio_layout_pdf_first_and_ephemeral_guard(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify Hybrid Sanctuary Studio controls, PDF-first default, word-boundary summaries, and port=0 proxy guard."""
    import one_legal_mcp.dashboard as dash_mod
    from one_legal_mcp.dashboard import render_dashboard_html
    from one_legal_mcp.enrichment import _trim_at_word_boundary, build_extractive_doc_summary

    html = render_dashboard_html(8794)
    assert "http://127.0.0.1:" not in html
    for marker in (
        "pane-resizer",
        "toggleTheaterMode",
        "toggleImmersiveMode",
        "fullscreenchange",
        "exitImmersiveBtn",
        "roshi_onelegal_studio_v2",
        "async function openDocument(oid, docId, mode = 'pdf'",
        "Manifest",
        "PDF / Scan",
        "icon-dock",
        "right-rail-strip",
        "hostingDialog",
        "Server Manager: Online",
    ):
        assert marker in html, f"Missing Hybrid Studio marker: {marker}"

    # Prevent CSS Grid auto-placement bug: never leave `0px` placeholder tracks for `display: none` panes
    assert "grid-template-columns: 0px" not in html
    assert "0px 0px minmax(0, 1fr)" not in html
    assert "ecosystem.server_manager" in html or "eco.server_manager" in html
    assert "total_candidates" in html and "indexed_pages_total" in html

    # Word-boundary truncation + legacy mid-word checkbox repair
    assert _trim_at_word_boundary("alpha beta gamma", 11) == "alpha beta…"
    assert _trim_at_word_boundary("alpha beta gamma", 10) == "alpha…"
    t_waive = _trim_at_word_boundary("Request to waive your court fees for Case 26FL000123", 28)
    assert not t_waive.endswith("yo…")
    assert t_waive.endswith("…")
    assert len(t_waive) <= 28
    t_paren = _trim_at_word_boundary("Temporary Emergency Orders (Family Law Ex Parte Request)", 38)
    assert "(" not in t_paren and t_paren.endswith("…")
    assert _trim_at_word_boundary("My gross monthly household income (before d", 64) == "My gross monthly household income"

    summary = build_extractive_doc_summary(
        title="FW-001 Request to Waive Court Fees",
        first_pages_text=(
            "Request to Waive Court Fees — Jane Doe v. John Smith, Case 26FL000123. "
            "Check here if you asked the court to waive your court fees in the last six months. "
            "I agree that one or more domestic violence restraining/protective orders are in effect."
        ),
        doc_status="Accepted",
        page_count=2,
        form_codes=["FW-001"],
        checked_labels=[
            "Check here if you asked the court to waive yo",
            "I agree that one or more domestic violence restrain",
            "My gross monthly household income (before d",
        ],
    )
    assert "waive your court fees" in summary
    assert "waive yo;" not in summary and "waive yo…" not in summary
    assert "restrain;" not in summary
    assert "(before d" not in summary
    assert "household income" in summary
    assert len(summary) <= 255

    # Ephemeral port=0 (and pytest runs) MUST NEVER overwrite the live Server Manager reverse-proxy port
    calls: list[dict] = []
    monkeypatch.setattr(dash_mod, "register_with_server_manager", lambda **kw: calls.append(kw) or {"registered": True})
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    store = AccountStore(config_dir=tmp_path / "cfg")
    vault = DocketVault(tmp_path / "vault")
    pol_store = PolicyStore(config_dir=tmp_path / "cfg")
    rule_store = WatchRuleStore(config_dir=tmp_path / "cfg")
    dash = OneLegalDashboardServer(
        host="127.0.0.1",
        port=0,
        store=store,
        vault=vault,
        policy_store=pol_store,
        rule_store=rule_store,
    )
    try:
        info = dash.start(background=True)
        assert info["server_manager"]["skipped_ephemeral"] is True
        assert info["server_manager"]["registered"] is False
        assert calls == []
    finally:
        dash.stop()


def test_jti_wizard_helpers_consent_default_and_fee_extraction(tmp_path: Path) -> None:
    """Verify JTI Kendo matching, complaint/party selection, eService consent default, and fee total extraction."""
    from one_legal_mcp.wizard import (
        _extract_estimated_fee_usd,
        _match_kendo_item,
        _normalize_assignment_type,
        _pick_complaint_item,
        _pick_filing_party_row,
    )

    # 1. Kendo DropDownList matching (exact -> punctuation-normalized -> shortest substring -> token set)
    doc_types = [
        {"Value": "101", "Text": "Proof - Electronic Service"},
        {"Value": "102", "Text": "Proof - Electronic Service (Supplemental Attachment)"},
        {"Value": "103", "Text": "Request for Order (FL-300)"},
        {"Value": "104", "Text": " Declaration - Payment History (FL-420)"},
    ]
    assert _match_kendo_item(doc_types, "Proof - Electronic Service")["Value"] == "101"
    assert _match_kendo_item(doc_types, "proof electronic service")["Value"] == "101"
    assert _match_kendo_item(doc_types, "Declaration - Payment History (FL-420)")["Value"] == "104"
    assert _match_kendo_item(doc_types, "FL-300")["Value"] == "103"
    assert _match_kendo_item(doc_types, "Nonexistent Form XYZ") is None

    # 2. Complaint selection prefers primary Petition/Complaint over Appeal unless hinted
    complaints = [
        {"Value": "901", "Text": "Family Law Appeal - Dissolution - 10/30/2026"},
        {"Value": "902", "Text": "FL-632 - Child Support - 04/29/2026"},
        {"Value": "903", "Text": "Petition - Dissolution w/Minor Child - 10/28/2024"},
    ]
    assert _pick_complaint_item(complaints)["Value"] == "903"
    assert _pick_complaint_item(complaints, "Appeal")["Value"] == "901"
    assert _pick_complaint_item(complaints, "Child Support")["Value"] == "902"

    # 3. Filing Party matching prefers primary role (Respondent/Petitioner) over secondary/minor rows
    parties = [
        {"rowIdx": 0, "PartyDisplayName": "Jane Doe", "FullName": "Jane Doe", "Role": "Petitioner"},
        {"rowIdx": 1, "PartyDisplayName": "John Q. Smith", "FullName": "John Q. Smith", "Role": "Father"},
        {"rowIdx": 2, "PartyDisplayName": "John Q. Smith", "FullName": "John Q. Smith", "Role": "Respondent"},
        {"rowIdx": 3, "PartyDisplayName": "Alex Smith", "FullName": "Alex Smith", "Role": "Minor"},
    ]
    picked = _pick_filing_party_row(parties, account_display_name="John Smith")
    assert picked is not None and picked["rowIdx"] == 2 and picked["Role"] == "Respondent"
    picked_explicit = _pick_filing_party_row(parties, filing_party_name="Jane Doe", account_display_name="John Smith")
    assert picked_explicit is not None and picked_explicit["rowIdx"] == 0

    # 4. Assignment type normalization auto-enables eService when recipients are supplied
    assert _normalize_assignment_type("efiling_only", has_eservice_recipients=False) == "efiling_only"
    assert _normalize_assignment_type("efiling_only", has_eservice_recipients=True) == "efiling_eservice"
    assert _normalize_assignment_type("efiling_eservice") == "efiling_eservice"
    assert _normalize_assignment_type("efiling_serve") == "efiling_serve"

    # 5. Review page fee parsing handles One Legal's `ESTIMATED ORDER TOTAL $27.00`
    assert _extract_estimated_fee_usd("eFiling Charge $25.00 eServe Charge $2.00 ESTIMATED ORDER TOTAL $27.00") == 27.0
    assert _extract_estimated_fee_usd("ESTIMATED ORDER TOTAL $0.00") == 0.0
    assert _extract_estimated_fee_usd("No total yet") is None

    # 6. Dry-run plan defaults consent_to_eservice=True and tracks description_explicit cleanly
    store = AccountStore(config_dir=tmp_path / "cfg")
    pol_store = PolicyStore(config_dir=tmp_path / "cfg")
    wiz = OneLegalOrderWizard(store=store, policy_store=pol_store, vault_dir=tmp_path / "vault")
    pos_pdf = tmp_path / "POS050_Sample_2026.pdf"
    pos_pdf.write_bytes(b"%PDF-1.4\n%synthetic\n")

    dry = wiz.create_filing_order(
        documents=[str(pos_pdf)],
        document_type="Proof - Electronic Service",
        case_number="26FL000123",
        eservice_recipients=["counsel@example.com"],
        mode="dry_run",
        dry_run=True,
    )
    assert dry["status"] == "dry_run_validated"
    assert dry["plan"]["consent_to_eservice"] is True
    assert dry["plan"]["effective_assignment_type"] == "efiling_eservice"
    assert dry["plan"]["filings"][0]["description_explicit"] is False


def test_update_and_delete_draft_helpers_policy_and_mcp_registration(tmp_path: Path) -> None:
    """Verify in-place draft modification helpers, safety policy rails, client HTTP calls, and MCP tool registration."""
    from one_legal_mcp.server import mcp
    from one_legal_mcp.wizard import _match_draft_document, _resolve_documents_action

    # 1. MCP server exposes update_draft and delete_draft alongside list_drafts & create_filing_order
    tools = set(mcp._tool_manager._tools.keys())
    assert {"list_drafts", "update_draft", "delete_draft", "create_filing_order"}.issubset(tools)

    # 2. documents_action resolution
    assert _resolve_documents_action("auto", has_new_docs=False, has_remove_docs=False) == "keep"
    assert _resolve_documents_action("auto", has_new_docs=True, has_remove_docs=False) == "replace_all"
    assert _resolve_documents_action("auto", has_new_docs=False, has_remove_docs=True) == "remove_only"
    assert _resolve_documents_action("auto", has_new_docs=True, has_remove_docs=True) == "add"
    assert _resolve_documents_action("add", has_new_docs=True, has_remove_docs=False) == "add"
    with pytest.raises(ValueError, match="Invalid documents_action"):
        _resolve_documents_action("bogus", has_new_docs=False, has_remove_docs=False)

    # 3. Draft document matching by GUID, filename, title, and document type
    row = {
        "DocumentId": "631fa228-ee63-4d8f-bcac-d895206792db",
        "CustomerFileName": "POS050_Sample_REV02.pdf",
        "DocumentTitle": "Proof - Electronic Service",
        "DocumentTypeName": "Proof - Electronic Service",
        "Description": "Service of Orders",
    }
    assert _match_draft_document(row, "631fa228-ee63-4d8f-bcac-d895206792db") is True
    assert _match_draft_document(row, "631fa228") is True
    assert _match_draft_document(row, "REV02.pdf") is True
    assert _match_draft_document(row, "electronic service") is True
    assert _match_draft_document(row, "Unrelated Motion") is False

    # 4. update_draft & create_filing_order(draft_id=...) dry_run validation & safety rails
    store = AccountStore(config_dir=tmp_path / "cfg")
    pol_store = PolicyStore(config_dir=tmp_path / "cfg")
    wiz = OneLegalOrderWizard(store=store, policy_store=pol_store, vault_dir=tmp_path / "vault")
    rev_pdf = tmp_path / "POS050_Sample_REV03.pdf"
    rev_pdf.write_bytes(b"%PDF-1.4\n%revised\n")
    sample_did = "11111111-2222-3333-4444-555555555555"

    # Metadata-only edit keeps existing documents untouched
    meta_edit = wiz.update_draft(
        draft_id=sample_did,
        clerk_message="Updated clerk note for Case 26FL000123",
        eservice_recipients=["counsel@example.com"],
        eservice_action="add",
        mode="dry_run",
        dry_run=True,
    )
    assert meta_edit["status"] == "dry_run_validated"
    assert meta_edit["draft_id"] == sample_did
    assert meta_edit["plan"]["documents_action"] == "keep"
    assert meta_edit["plan"]["order_info_overrides"]["clerk_message"] == "Updated clerk note for Case 26FL000123"
    assert meta_edit["plan"]["eservice_overrides"]["eservice_action"] == "add"
    assert meta_edit["plan"]["filer_info_overrides"]["consent_to_eservice"] is True

    # create_filing_order(draft_id=...) delegates cleanly to update_draft in place!
    via_create = wiz.create_filing_order(
        draft_id=sample_did,
        documents=[str(rev_pdf)],
        document_type="Proof - Electronic Service",
        mode="dry_run",
        dry_run=True,
    )
    assert via_create["status"] == "dry_run_validated"
    assert via_create["draft_id"] == sample_did
    assert via_create["plan"]["documents_action"] == "replace_all"
    assert "Update Saved Draft In Place" in via_create["plan"]["order_pipeline"]

    # Live submit blocked without confirm_submit & draft_only_mode
    with pytest.raises(PolicyViolationError):
        wiz.update_draft(draft_id=sample_did, mode="submit", dry_run=False, confirm_submit=False)
    with pytest.raises(ValueError, match="Invalid One Legal draft_id"):
        wiz.update_draft(draft_id="not valid!!", mode="dry_run")

    # delete_draft dry_run preview & mocked HTTP remove_draft
    del_prev = wiz.delete_draft(draft_id=sample_did, dry_run=True)
    assert del_prev["status"] == "dry_run_validated"
    assert del_prev["draft_id"] == sample_did

    store.save_cookies("default", parse_cookie_header_string("ASP.NET_SessionId=ok"))
    calls: list[tuple[str, str]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append((req.method, req.url.path))
        if req.url.path == "/Drafts/GetDraftListItems":
            return httpx.Response(200, json={"Items": [{"Id": sample_did, "CaseNumber": "26FL000123"}], "TotalCount": 1})
        if req.url.path == f"/Drafts/RemoveDraft/{sample_did}":
            return httpx.Response(200, text="ok")
        return httpx.Response(404)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    with OneLegalClient(store=store, alias="default", auto_refresh=False, http_client=http) as client:
        found = client.find_draft(sample_did)
        assert found is not None and found["CaseNumber"] == "26FL000123"
        rm = client.remove_draft(sample_did)
        assert rm["status"] == "removed" and rm["http_status"] == 200
    assert ("POST", f"/Drafts/RemoveDraft/{sample_did}") in calls




def test_one_legal_twin_bridge_silent_capture(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    store = AccountStore(config_dir=tmp_path / "ol_cfg", hydrate_from_env=False)
    fake_cookies = [
        {"name": ".AspNetCore.Cookies", "value": "ol-cookie-1", "domain": "platform.onelegal.com", "path": "/", "secure": True},
    ]

    class _FakeResp:
        status_code = 200
        headers = {"content-type": "application/json"}

    class _FakeHttpx:
        def __init__(self, **kw):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def post(self, url, headers=None):
            return _FakeResp()

    monkeypatch.setattr(
        "one_legal_mcp.twin_bridge_client.ensure_twin_bridge_session",
        lambda *a, **kw: {"session_id": "ol-s1", "browser": "chrome", "profile_directory": "Profile 1"},
    )
    monkeypatch.setattr("one_legal_mcp.twin_bridge_client.TwinBridgeClient.get_cookies", lambda *a, **kw: fake_cookies)
    monkeypatch.setattr("httpx.Client", _FakeHttpx)

    res = store.login_via_browser("primary", headless=False)
    assert res["status"] == "authenticated"
    assert res["auth_source"] == "twin_bridge"
    assert res["cookie_count"] == 1
    assert store.load_cookie_map("primary")[".AspNetCore.Cookies"] == "ol-cookie-1"


