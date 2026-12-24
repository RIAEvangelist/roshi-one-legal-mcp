"""Roshi's One Legal MCP Server (FastMCP / stdio).

Provides programmatic court filing (eFiling & Physical), eService, Courtesy Copy Delivery,
Service of Process, Sheriff Delivery, Re-Filing, real-time court clerk status monitoring,
SHA-256 conformed-copy vaulting, encrypted local credential management, and Roshi/TWiN
ecosystem integration for Hermes, Antigravity, Claude Code, Codex, and any MCP client.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

try:
    from mcp.server.mcpserver import MCPServer as _MCPServer
except ImportError:  # pragma: no cover - compatibility with mcp 1.x
    from mcp.server.fastmcp import FastMCP as _MCPServer

from . import CANONICAL_HOSTNAME, CANONICAL_URL, DEFAULT_DASHBOARD_PORT, SERVICE_ID, SERVICE_NAME, __version__
from .auth import AccountStore, detect_system_browser_channel, parse_cookie_header_string
from .client import OneLegalClient
from .config import DEFAULT_CONFIG_DIR, DEFAULT_EXPORTS_DIR, DEFAULT_VAULT_DIR, ONE_LEGAL_ORIGIN
from .crypto import active_crypto_backend
from .dashboard import get_dashboard_singleton
from .desktop_app import open_dashboard_window
from .hosting import default_state_dir as hosting_state_dir, handle_hosting_action
from .policy import PolicyStore
from .roshi_ecosystem import ecosystem_status, register_async
from .vault import DocketVault
from .watcher import WatchRuleStore, delta_probe_orders, sync_and_evaluate_watches
from .wizard import OneLegalOrderWizard

mcp = _MCPServer(
    SERVICE_ID,
    instructions=(
        "Roshi's One Legal MCP manages California/Nevada/Federal court eFiling, Physical Filing, "
        "eService, Courtesy Copy Delivery, Service of Process, Sheriff Delivery, court clerk "
        "rejection monitoring, and a SHA-256 conformed-copy vault. Always preview order placements "
        "with dry_run=True or mode='save_draft' unless the user explicitly confirmed live submission "
        "(mode='submit', dry_run=False, confirm_submit=True). Never expose passwords, cookies, or raw payment cards."
    ),
)


def _stores() -> tuple[AccountStore, DocketVault, PolicyStore, WatchRuleStore, OneLegalOrderWizard]:
    store = AccountStore()
    vault = DocketVault()
    policy = PolicyStore(store.config_dir)
    rules = WatchRuleStore(store.config_dir)
    wizard = OneLegalOrderWizard(store=store, policy_store=policy, vault_dir=vault.vault_dir)
    return store, vault, policy, rules, wizard


# --- 1. Diagnostics & Account / Credential Management ---


@mcp.tool()
def one_legal_doctor() -> dict[str, Any]:
    """Run full diagnostics across accounts, browser detection, encryption backend, desktop session, vault, policy, dashboard, and Roshi ecosystem."""
    from .setup_window import get_desktop_session_info

    store, vault, policy_store, rule_store, _ = _stores()
    channel, browser_exe = detect_system_browser_channel()
    playwright_ok = True
    try:
        import playwright  # noqa: F401
    except ImportError:
        playwright_ok = False
    dash = get_dashboard_singleton()
    return {
        "service": SERVICE_ID,
        "name": SERVICE_NAME,
        "version": __version__,
        "canonical_hostname": CANONICAL_HOSTNAME,
        "dashboard_url": CANONICAL_URL,
        "default_port": DEFAULT_DASHBOARD_PORT,
        "config_dir": str(store.config_dir),
        "vault_dir": str(vault.vault_dir),
        "exports_dir": str(DEFAULT_EXPORTS_DIR),
        "crypto_backend": active_crypto_backend(),
        "desktop_session": get_desktop_session_info(),
        "playwright_installed": playwright_ok,
        "system_browser": {"channel": channel, "executable": browser_exe or ""},
        "accounts": [a.safe_dict() for a in store.list_accounts()],
        "default_account": store.get_default_alias(),
        "vault_stats": vault.stats(),
        "watch_rule_count": len(rule_store.list_rules()),
        "policy": policy_store.load().to_dict(),
        "dashboard": dash.status(),
        "ecosystem": ecosystem_status(),
    }


@mcp.tool()
def list_accounts() -> dict[str, Any]:
    """List all configured One Legal accounts (safe metadata only — zero passwords or cookies)."""
    store, _, _, _, _ = _stores()
    return {
        "default_account": store.get_default_alias(),
        "accounts": [a.safe_dict() for a in store.list_accounts()],
    }


@mcp.tool()
def add_account(
    account: str = "default",
    email: str = "",
    password: str = "",
    mode: str = "auto",
    verify_login: bool = True,
    headless: bool = False,
    set_as_default: bool = True,
) -> dict[str, Any]:
    """Add a One Legal account with encrypted local credential storage (DPAPI / 0600 vault) and/or interactive browser login.

    - If `email` and `password` are provided (or `mode='credentials'`), credentials are encrypted
      immediately at rest under `~/.roshi-one-legal-mcp/accounts/<slug>/credentials.enc` so the
      MCP can automatically log in and silently refresh expired One Legal ASP.NET sessions.
    - If no password is supplied (or `mode='browser'`), launches Chrome/Edge on `idp.onelegal.com`
      with an isolated persistent browser profile (ideal for SSO/MFA or keeping passwords out of chat).
    - You can also add accounts privately via the CLI (`roshi-one-legal-cli add-account --email ...`)
      or the local dashboard (`https://roshi.onelegal.local`) without typing passwords in chat.
    """
    store, _, _, _, _ = _stores()
    mode_l = (mode or "auto").strip().lower()
    if mode_l == "auto":
        mode_l = "credentials" if (email and password) else "browser"

    result: dict[str, Any] = {"mode": mode_l}
    if mode_l == "credentials":
        if not email or not password:
            raise ValueError(
                "Both email and password are required for mode='credentials'. "
                "For browser-only SSO/MFA sign-in, use mode='browser' or add credentials privately via "
                "`roshi-one-legal-cli add-account --email <you@firm.com>` or the localhost dashboard."
            )
        prof = store.save_credentials(account, email, password)
        result["credentials_stored"] = True
        result["crypto_scheme"] = prof.crypto_scheme
        if set_as_default:
            store.set_default_alias(prof.alias)
        if verify_login:
            result["login"] = store.login_via_browser(
                prof.alias,
                headless=headless,
                use_stored_credentials=True,
            )
            with OneLegalClient(store=store, alias=prof.alias, auto_refresh=False) as client:
                result["verified"] = client.verify_session()
        result["account"] = store.get_account(prof.alias).safe_dict()
        return result

    # Interactive browser login mode
    prof = store.get_or_create_account(account)
    if email:
        prof.email = email.strip()
        store.save_account(prof)
    if set_as_default:
        store.set_default_alias(prof.alias)
    result["login"] = store.login_via_browser(
        prof.alias,
        headless=headless,
        use_stored_credentials=False,
    )
    with OneLegalClient(store=store, alias=prof.alias, auto_refresh=False) as client:
        result["verified"] = client.verify_session()
    result["account"] = store.get_account(prof.alias).safe_dict()
    return result


@mcp.tool()
def remove_account(account: str, confirm_delete: bool = False) -> dict[str, Any]:
    """Remove a configured One Legal account and wipe its encrypted credentials, session cookies, and browser profile."""
    if not confirm_delete:
        return {
            "status": "confirmation_required",
            "account": account,
            "message": f"Re-call remove_account(account='{account}', confirm_delete=True) to delete stored credentials and session data.",
        }
    store, _, _, _, _ = _stores()
    removed = store.remove_account(account)
    return {"status": "removed" if removed else "not_found", "account": account}


@mcp.tool()
def set_default_account(account: str) -> dict[str, Any]:
    """Switch the default One Legal account alias used by all tools when `account` is omitted."""
    store, _, _, _, _ = _stores()
    prof = store.get_account(account)
    store.set_default_alias(prof.alias)
    return {"default_account": prof.alias, "account": prof.safe_dict()}


@mcp.tool()
def store_credentials(
    email: str,
    password: str,
    account: str = "default",
    verify_login: bool = False,
    headless: bool = True,
) -> dict[str, Any]:
    """Encrypt and store One Legal login credentials locally (DPAPI on Windows / owner-only 0600 encrypted vault on POSIX).

    SECURITY: Password is encrypted immediately and never returned in output or logs.
    Set `verify_login=True` to immediately perform OIDC login via `idp.onelegal.com` and cache session cookies.
    """
    store, _, _, _, _ = _stores()
    prof = store.save_credentials(account, email, password)
    result: dict[str, Any] = {
        "status": "credentials_stored",
        "account": prof.safe_dict(),
        "crypto_scheme": prof.crypto_scheme,
    }
    if verify_login:
        login_res = store.login_via_browser(
            prof.alias,
            headless=headless,
            use_stored_credentials=True,
        )
        with OneLegalClient(store=store, alias=prof.alias, auto_refresh=False) as client:
            verify_res = client.verify_session()
        result["login"] = login_res
        result["verification"] = verify_res
    return result


@mcp.tool()
def connect_account(
    account: str = "default",
    mode: str = "credentials",
    headless: bool = False,
    timeout_seconds: int = 240,
    set_as_default: bool = True,
) -> dict[str, Any]:
    """Authenticate a One Legal account via `idp.onelegal.com` and verify live portal access.

    Modes:
      - `credentials` (default): Uses stored encrypted credentials (`add_account` / `store_credentials`
        or Antigravity Accounts tab) to sign in and automatically refresh short-lived One Legal sessions.
      - `browser`: Launches system Chrome/Edge to `idp.onelegal.com` with an isolated persistent
        profile for interactive SSO/MFA sign-in.
    """
    store, _, _, _, _ = _stores()
    mode_l = mode.strip().lower()
    if mode_l == "browser":
        login_info = store.login_via_browser(
            account,
            headless=headless,
            timeout_seconds=timeout_seconds,
            use_stored_credentials=False,
        )
    else:
        login_info = store.login_via_browser(
            account,
            headless=headless,
            timeout_seconds=timeout_seconds,
            use_stored_credentials=True,
        )
    prof = store.get_account(account)

    if set_as_default:
        store.set_default_alias(prof.alias)

    with OneLegalClient(store=store, alias=prof.alias, auto_refresh=False) as client:
        verified = client.verify_session()

    return {
        "login": login_info,
        "verified": verified,
    }


# --- 2. Monitoring, Sync, Docket Search & Conformed-Copy Downloads ---


@mcp.tool()
def sync_docket(
    account: str = "",
    fetch_details_for_changed: bool = True,
    download_conformed_docs: bool = False,
    download_invoices: bool = False,
    sync_matters: bool = True,
    limit: int = 1000,
) -> dict[str, Any]:
    """Sync One Legal orders, matters, court clerk messages, and eServe timelines into `~/RoshiOneLegal/`, evaluating watch rules and optionally auto-downloading conformed copies."""
    store, vault, policy_store, rule_store, _ = _stores()
    with OneLegalClient(store=store, alias=account or None) as client:
        return sync_and_evaluate_watches(
            client,
            vault,
            rule_store,
            policy_store,
            fetch_details_for_changed=fetch_details_for_changed,
            download_conformed_docs=download_conformed_docs,
            download_invoices=download_invoices,
            sync_matters=sync_matters,
            limit=limit,
        )


@mcp.tool()
def list_orders(
    source: str = "live",
    account: str = "",
    search_text: str = "",
    order_number: str = "",
    matter_number: str = "",
    order_type: str = "",
    status: str = "",
    court_name: str = "",
    party_served: str = "",
    only_user_orders: bool = False,
    limit: int = 50,
) -> dict[str, Any]:
    """List and filter One Legal orders from `source='live'` (portal JSON API) or `source='vault'` (offline local SQLite)."""
    store, vault, policy_store, _, _ = _stores()
    pol = policy_store.load()

    if source.strip().lower() == "vault":
        rows = vault.list_orders(
            account_alias=account,
            status=status,
            order_type=order_type,
            case_number=search_text,
            matter_billing_code=matter_number,
            limit=limit,
        )
        filtered = [
            pol.redact_obj(r)
            for r in rows
            if not pol.is_ignored(
                account=r.get("account_alias", ""),
                case_number=r.get("case_number", ""),
                matter_number=r.get("matter_billing_code", ""),
                order_id=r.get("order_id", ""),
            )
        ]
        return {"source": "vault", "count": len(filtered), "orders": filtered}

    with OneLegalClient(store=store, alias=account or None) as client:
        pol.assert_allowed(account=client.profile.alias)
        res = client.search_orders(
            search_text=search_text,
            order_number=order_number,
            matter_number=matter_number,
            order_type=order_type,
            status=status,
            court_name=court_name,
            party_served=party_served,
            only_user_orders=only_user_orders,
            results_limit=limit,
        )
        out = []
        for o in res["orders"]:
            if pol.is_ignored(
                account=client.profile.alias,
                case_number=o.get("case_number", ""),
                matter_number=o.get("matter_billing_code", ""),
                order_id=o.get("order_id", ""),
            ):
                continue
            vault.upsert_order(o, account_alias=client.profile.alias)
            safe_o = {k: v for k, v in o.items() if k != "raw"}
            out.append(pol.redact_obj(safe_o))
        return {"source": "live", "total_of_products": res["total_of_products"], "count": len(out), "orders": out}


@mcp.tool()
def get_order_details(
    order_id: str,
    account: str = "",
    include_receipt: bool = False,
    source: str = "live",
) -> dict[str, Any]:
    """Get complete details for a One Legal order: Status, Court Transaction #, Message from Court Clerk, Message from One Legal, Returned Docs vs Your Files, eServe recipient open/view timeline, Related Bundled Orders, and Re-File eligibility."""
    store, vault, policy_store, _, _ = _stores()
    pol = policy_store.load()
    pol.assert_allowed(order_id=str(order_id))

    if source.strip().lower() == "vault":
        bundle = vault.get_order_bundle(str(order_id))
        if not bundle:
            raise KeyError(f"Order #{order_id} not found in local vault. Run with source='live' or sync_docket.")
        pol.assert_allowed(
            account=bundle.get("account_alias", ""),
            case_number=bundle.get("case_number", ""),
            matter_number=bundle.get("matter_billing_code", ""),
            order_id=str(order_id),
        )
        return pol.redact_obj(bundle)

    with OneLegalClient(store=store, alias=account or None) as client:
        pol.assert_allowed(account=client.profile.alias)
        cached = vault.get_order_bundle(str(order_id)) or {}
        details = client.get_order_details(str(order_id), product_id=str(cached.get("product_id") or ""))
        case_info = details.get("case_info") or {}
        pol.assert_allowed(
            account=client.profile.alias,
            case_number=case_info.get("case_number", ""),
            matter_number=case_info.get("matter_billing_code", ""),
            order_id=str(order_id),
        )
        vault.upsert_order(details, account_alias=client.profile.alias)
        for doc in details.get("returned_documents") or []:
            vault.record_document(order_id=str(order_id), doc_id=doc["doc_id"], category="returned", title=doc.get("title", ""))
        for doc in details.get("your_files") or []:
            vault.record_document(order_id=str(order_id), doc_id=doc["doc_id"], category="your_files", title=doc.get("title", ""))
        if details.get("eserve_recipients"):
            vault.record_eserve_recipients(str(order_id), details["eserve_recipients"])
        if include_receipt and details.get("receipt_id"):
            details["receipt"] = client.get_order_receipt(details["receipt_id"])
        bundle = vault.get_order_bundle(str(order_id))
        details["status_history"] = (bundle or {}).get("status_history", [])
        return pol.redact_obj(details)


@mcp.tool()
def search_docket(query: str, limit: int = 25) -> dict[str, Any]:
    """Full-text SQLite FTS5 search across all synced cases, orders, court clerk rejection messages, parties served, and document titles."""
    _, vault, policy_store, _, _ = _stores()
    pol = policy_store.load()
    hits = [
        pol.redact_obj(r)
        for r in vault.search_fts(query, limit=limit)
        if not pol.is_ignored(
            account=r.get("account_alias", ""),
            case_number=r.get("case_number", ""),
            matter_number=r.get("matter_billing_code", ""),
            order_id=r.get("order_id", ""),
        )
    ]
    return {"query": query, "count": len(hits), "results": hits}


@mcp.tool()
def download_order_documents(
    order_id: str,
    account: str = "",
    doc_id: str = "",
    which: str = "returned",
    include_invoice: bool = False,
    include_zip: bool = False,
    output_dir: str = "",
) -> dict[str, Any]:
    """Download conformed copies, returned court documents, original uploaded files, ZIP archive, or invoice PDF with SHA-256 verification.

    `which`: `'returned'` (default — court-stamped conformed copies & proofs), `'your_files'`, `'all'`, or specify `doc_id` for one file.
    """
    store, vault, policy_store, _, _ = _stores()
    pol = policy_store.load()
    pol.assert_allowed(order_id=str(order_id))

    with OneLegalClient(store=store, alias=account or None) as client:
        pol.assert_allowed(account=client.profile.alias)
        cached = vault.get_order_bundle(str(order_id)) or {}
        details = client.get_order_details(str(order_id), product_id=str(cached.get("product_id") or ""))
        case_no = (details.get("case_info") or {}).get("case_number", "")
        pol.assert_allowed(
            account=client.profile.alias,
            case_number=case_no,
            matter_number=(details.get("case_info") or {}).get("matter_billing_code", ""),
            order_id=str(order_id),
        )
        base_dir = Path(output_dir).expanduser() if output_dir else None
        downloads: list[dict[str, Any]] = []

        if doc_id:
            dest = base_dir or vault.order_storage_dir(case_no, str(order_id), "returned")
            dl = client.download_document(str(doc_id), dest)
            vault.record_document(
                order_id=str(order_id),
                doc_id=str(doc_id),
                category="returned",
                filename=dl["filename"],
                local_path=dl["path"],
                sha256=dl["sha256"],
                size_bytes=dl["size_bytes"],
                content_type=dl["content_type"],
                downloaded_at=dl["downloaded_at"],
            )
            downloads.append(dl)
        else:
            targets: list[dict[str, Any]] = []
            if which in ("returned", "all"):
                targets.extend(details.get("returned_documents") or [])
            if which in ("your_files", "all"):
                targets.extend(details.get("your_files") or [])
            for doc in targets:
                cat = doc.get("category", "returned")
                dest = base_dir or vault.order_storage_dir(case_no, str(order_id), cat)
                dl = client.download_document(doc["doc_id"], dest, suggested_name=doc.get("title", ""))
                dl["category"] = cat
                vault.record_document(
                    order_id=str(order_id),
                    doc_id=doc["doc_id"],
                    category=cat,
                    title=doc.get("title", ""),
                    filename=dl["filename"],
                    local_path=dl["path"],
                    sha256=dl["sha256"],
                    size_bytes=dl["size_bytes"],
                    content_type=dl["content_type"],
                    downloaded_at=dl["downloaded_at"],
                )
                downloads.append(dl)

        zip_dl = None
        if include_zip:
            dest = base_dir or vault.order_storage_dir(case_no, str(order_id), "archive")
            zip_dl = client.download_all_documents(str(order_id), dest)

        invoice_dl = None
        if include_invoice:
            dest = base_dir or vault.order_storage_dir(case_no, str(order_id), "invoices")
            invoice_dl = client.download_invoice_pdf(str(order_id), dest)

        return {
            "order_id": str(order_id),
            "case_number": case_no,
            "downloaded_count": len(downloads),
            "documents": downloads,
            "zip_archive": zip_dl,
            "invoice_pdf": invoice_dl,
        }


# --- 3. Cases, Matters, Drafts, Billing & Court Reference Lookups ---


@mcp.tool()
def list_cases_and_matters(
    account: str = "",
    search_text: str = "",
    matter_id: str = "",
    include_portfolio: bool = True,
    page_number: int = 1,
    page_size: int = 25,
) -> dict[str, Any]:
    """Browse One Legal Matters (BFF API), Case Portfolio, and optional matter-level billing summary & invoices."""
    store, vault, policy_store, _, _ = _stores()
    pol = policy_store.load()
    with OneLegalClient(store=store, alias=account or None) as client:
        pol.assert_allowed(account=client.profile.alias)
        out: dict[str, Any] = {}
        if matter_id:
            out["billing_summary"] = client.get_matter_billing_summary(matter_id)
            out["invoices"] = client.get_matter_invoices(matter_id, page_number=page_number, page_size=page_size)
        else:
            matters = client.search_matters(search_text=search_text, page_number=page_number, page_size=page_size)
            kept = []
            for m in matters.get("matters") or []:
                if pol.is_ignored(
                    account=client.profile.alias,
                    case_number=str(m.get("caseNumber") or ""),
                    matter_number=str(m.get("matterNumber") or ""),
                ):
                    continue
                vault.upsert_matter(m, account_alias=client.profile.alias)
                kept.append(m)
            out["matters"] = kept
            out["total_matters"] = matters.get("totalItems", len(kept))
        if include_portfolio:
            cases = [
                c
                for c in client.list_case_portfolio()
                if not pol.is_ignored(
                    account=client.profile.alias,
                    case_number=c.get("case_number", ""),
                    matter_number=c.get("matter_code", ""),
                )
            ]
            out["case_portfolio"] = cases
        return pol.redact_obj(out)


@mcp.tool()
def list_drafts(
    account: str = "",
    all_contacts: bool = False,
    page: int = 1,
    page_size: int = 25,
    filter_text: str = "",
) -> dict[str, Any]:
    """List saved One Legal draft orders via `GET /Drafts/GetDraftListItems`."""
    store, _, policy_store, _, _ = _stores()
    pol = policy_store.load()
    with OneLegalClient(store=store, alias=account or None) as client:
        pol.assert_allowed(account=client.profile.alias)
        return pol.redact_obj(
            client.list_drafts(
                all_contacts=all_contacts,
                page=page,
                page_size=page_size,
                filter_text=filter_text,
            )
        )


@mcp.tool()
def lookup_court_filing_rules(
    lookup: str = "court_catalog",
    account: str = "",
    jurisdiction: str = "State",
    state: str = "California",
    court: str = "",
    court_id: int = 0,
    case_category_code: str = "",
    case_category: str = "",
    document_label: str = "Lead Document",
    query: str = "",
    search: str = "",
    no_fee_only: bool = False,
    include_vault_fallback: bool = True,
) -> dict[str, Any]:
    """Query live One Legal court catalogs, Fee vs. No-Fee document types / filing codes, locations, sheriff courts, optional services, party types, fee exemptions & service levels.

    `lookup` options:
      `court_catalog` (unified summary, parity with Tyler Tech `lookup_court_filing_rules`),
      `filing_codes` / `document_types` (supports `search=...` & `no_fee_only=True`, falls back to synced vault-observed doc types when JTI wizard session is idle),
      `jurisdictions`, `states`, `courts`, `order_courts`, `court_locations`, `location_codes`,
      `sheriff_states`, `sheriff_courts`, `case_categories`, `case_types`,
      `party_types`, `optional_services`, `fee_exemption_types`, `service_catalog`,
      `courtesy_copy_locations`, `courtesy_copy_service_levels`, `delivery_service_levels`,
      `order_types`, `order_statuses`, `firm_contacts`,
      `autocomplete_cases`, `autocomplete_contacts`, `customer_locations`, `vault_document_types`.
    """
    from .parsers import parse_document_types

    store, vault, _, _, _ = _stores()
    lk = (lookup or "court_catalog").strip().lower()
    eff_search = (search or query or "").strip()

    def _vault_doc_titles() -> list[str]:
        if not include_vault_fallback:
            return []
        try:
            with vault._connect() as conn:
                if court:
                    rows = conn.execute(
                        "SELECT DISTINCT d.title FROM order_documents d "
                        "JOIN orders o ON o.order_id = d.order_id "
                        "WHERE d.category = 'your_files' AND d.title != '' AND LOWER(o.court) LIKE ? "
                        "ORDER BY d.title",
                        (f"%{court.strip().lower()}%",),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT DISTINCT title FROM order_documents "
                        "WHERE category = 'your_files' AND title != '' ORDER BY title"
                    ).fetchall()
                return [str(r[0]) for r in rows if r and r[0]]
        except Exception:
            return []

    # Offline / static lookups that do not require a live One Legal HTTP call
    if lk == "fee_exemption_types":
        return {"lookup": lk, "data": OneLegalClient.get_fee_exemption_types()}
    if lk == "service_catalog":
        return {"lookup": lk, "data": OneLegalClient.get_service_catalog()}
    if lk == "vault_document_types":
        parsed = parse_document_types(
            _vault_doc_titles(),
            search=eff_search,
            no_fee_only=no_fee_only,
            source="vault_observed",
        )
        return {
            "lookup": lk,
            "count": len(parsed),
            "no_fee_count": sum(1 for d in parsed if d.get("is_no_fee")),
            "data": parsed,
        }

    with OneLegalClient(store=store, alias=account or None) as client:
        def _doc_types_lookup() -> Any:
            live = client.get_document_types(
                document_label,
                search=eff_search,
                no_fee_only=no_fee_only,
                normalized=True,
            )
            if live or not include_vault_fallback:
                return live
            return parse_document_types(
                _vault_doc_titles(),
                search=eff_search,
                no_fee_only=no_fee_only,
                source="vault_observed",
            )

        dispatch: dict[str, Any] = {
            "court_catalog": lambda: client.get_court_catalog_summary(
                court=court,
                state=state,
                jurisdiction=jurisdiction,
                case_category_code=case_category_code,
                case_category=case_category,
                document_label=document_label,
                search=eff_search,
                no_fee_only=no_fee_only,
                vault_doc_titles=_vault_doc_titles(),
            ),
            "jurisdictions": lambda: client.get_jurisdictions(),
            "states": lambda: client.get_states(jurisdiction),
            "courts": lambda: [
                c for c in client.get_courts(state, jurisdiction=jurisdiction)
                if not eff_search or eff_search.lower() in str(c).lower()
            ],
            "order_courts": lambda: client.get_order_courts(),
            "court_locations": lambda: client.get_court_locations(court),
            "location_codes": lambda: client.get_location_codes(
                court,
                court_id=int(court_id) if court_id and int(court_id) > 0 else None,
            ),
            "sheriff_states": lambda: client.get_sheriff_states(),
            "sheriff_courts": lambda: [
                c for c in client.get_sheriff_courts(state)
                if not eff_search or eff_search.lower() in str(c).lower()
            ],
            "case_categories": lambda: client.get_case_categories(),
            "case_types": lambda: client.get_case_types(case_category_code, case_category),
            "party_types": lambda: client.get_party_types(search=eff_search),
            "optional_services": lambda: client.get_optional_services(search=eff_search),
            "courtesy_copy_locations": lambda: client.get_courtesy_copy_locations(),
            "courtesy_copy_service_levels": lambda: client.get_courtesy_copy_service_levels(),
            "delivery_service_levels": lambda: client.get_delivery_service_levels(),
            "document_types": _doc_types_lookup,
            "filing_codes": _doc_types_lookup,
            "order_types": lambda: client.get_order_types(),
            "order_statuses": lambda: client.get_order_statuses(),
            "firm_contacts": lambda: client.get_firm_contacts(),
            "autocomplete_cases": lambda: client.autocomplete_cases(eff_search),
            "autocomplete_contacts": lambda: client.autocomplete_contacts(eff_search),
            "customer_locations": lambda: client.get_customer_locations(),
        }
        if lk not in dispatch:
            raise ValueError(f"Unknown lookup {lookup!r}. Supported: {', '.join(sorted(dispatch))}")
        data = dispatch[lk]()
        out: dict[str, Any] = {"lookup": lk, "data": data}
        if lk in ("document_types", "filing_codes") and isinstance(data, list):
            out["count"] = len(data)
            out["no_fee_count"] = sum(1 for d in data if isinstance(d, dict) and d.get("is_no_fee"))
        return out


@mcp.tool()
def get_billing_summary(
    account: str = "",
    page: int = 1,
    page_size: int = 25,
) -> dict[str, Any]:
    """Retrieve One Legal Billing Center invoices, recent statements, payments, and strictly masked payment methods."""
    store, _, policy_store, _, _ = _stores()
    pol = policy_store.load()
    with OneLegalClient(store=store, alias=account or None) as client:
        pol.assert_allowed(account=client.profile.alias)
        return pol.redact_obj(
            {
                "invoices": client.get_billing_invoices(page=page, page_size=page_size),
                "statements": client.get_billing_statements(page=page, page_size=page_size),
                "payments": client.get_billing_payments(page=page, page_size=page_size),
                "payment_methods": client.get_payment_methods(),
            }
        )


# --- 4. Filing, eService, Courtesy Copy, Service of Process, Sheriff & Re-File ---


@mcp.tool()
def create_filing_order(
    documents: list[str] | None = None,
    filings: list[dict[str, Any]] | None = None,
    court: str = "",
    case_number: str = "",
    case_portfolio_id: str = "",
    case_initiation: bool = False,
    case_category_code: str = "",
    case_type_code: str = "",
    case_title: str = "",
    jurisdiction: str = "State",
    state: str = "California",
    document_type: str = "",
    lead_document_path: str = "",
    lead_document_description: str = "",
    document_security: str = "Public",
    attachment_paths: list[str] | None = None,
    optional_services: list[dict[str, Any]] | None = None,
    assignment_type: str = "efiling_only",
    eservice_recipients: list[str] | None = None,
    include_courtesy_copy: bool = False,
    courtesy_copy_location: str = "",
    courtesy_copy_service_level: str = "",
    courtesy_copy_instructions: str = "",
    matter_billing_code: str = "",
    clerk_message: str = "",
    notification_emails: list[str] | None = None,
    filing_party_name: str = "",
    complaint: str = "",
    consent_to_eservice: bool = True,
    use_fee_waiver: bool = False,
    fee_mode: str = "standard",
    exemption_type: str = "",
    fee_exemption_basis: str = "",
    fee_waiver_granted_date: str = "",
    judgment_entered_date: str = "",
    estimated_fee_usd: float | None = None,
    max_document_mb: int = 25,
    max_order_mb: int = 35,
    account: str = "",
    draft_id: str = "",
    mode: str = "dry_run",
    dry_run: bool = True,
    confirm_submit: bool = False,
    headless: bool = False,
) -> dict[str, Any]:
    """Prepare (`dry_run`), stage as a One Legal Draft (`mode='save_draft', dry_run=False`), or submit (`mode='submit', dry_run=False, confirm_submit=True`) a multi-document Court Filing order.

    Supports eFiling, Physical Filing, Case Initiation, Subsequent Filing, structured multi-document `filings=[...]`
    (per-document `document_type`/`filing_code`, exact caption `document_description`, `security`, `attachments`),
    full No-Fee / Fee Waiver / Government Agency exemption handling (`fee_mode`: `standard`, `waiver_existing`,
    `waiver_concurrent`, `no_fee_statutory`, `zero_fee_filing`), automatic 255-char Clerk Message composition,
    CRC 2.250 confidentiality & separate-filing bundling guardrails, post-judgment 60-day fee waiver expiry alerts,
    bundled eService (`assignment_type='efiling_eservice'`), Process Serving (`assignment_type='efiling_serve'`),
    and inline Courtesy Copy Delivery (`include_courtesy_copy=True`).
    """
    _, _, _, _, wizard = _stores()
    return wizard.create_filing_order(
        account=account or None,
        draft_id=draft_id,
        mode=mode,
        dry_run=dry_run,
        confirm_submit=confirm_submit,
        case_portfolio_id=case_portfolio_id,
        jurisdiction=jurisdiction,
        state=state,
        court=court,
        case_number=case_number,
        case_initiation=case_initiation,
        case_category_code=case_category_code,
        case_type_code=case_type_code,
        case_title=case_title,
        documents=documents,
        filings=filings,
        document_type=document_type,
        lead_document_path=lead_document_path,
        lead_document_description=lead_document_description,
        document_security=document_security,
        attachment_paths=attachment_paths,
        optional_services=optional_services,
        assignment_type=assignment_type,
        eservice_recipients=eservice_recipients,
        include_courtesy_copy=include_courtesy_copy,
        courtesy_copy_location=courtesy_copy_location,
        courtesy_copy_service_level=courtesy_copy_service_level,
        courtesy_copy_instructions=courtesy_copy_instructions,
        matter_billing_code=matter_billing_code,
        clerk_message=clerk_message,
        notification_emails=notification_emails,
        filing_party_name=filing_party_name,
        complaint=complaint,
        consent_to_eservice=consent_to_eservice,
        use_fee_waiver=use_fee_waiver,
        fee_mode=fee_mode,
        exemption_type=exemption_type,
        fee_exemption_basis=fee_exemption_basis,
        fee_waiver_granted_date=fee_waiver_granted_date,
        judgment_entered_date=judgment_entered_date,
        estimated_fee_usd=estimated_fee_usd,
        max_document_mb=max_document_mb,
        max_order_mb=max_order_mb,
        headless=headless,
    )


@mcp.tool()
def update_draft(
    draft_id: str,
    documents_action: str = "auto",
    remove_documents: list[str] | None = None,
    documents: list[str] | None = None,
    filings: list[dict[str, Any]] | None = None,
    document_type: str = "",
    lead_document_path: str = "",
    lead_document_description: str = "",
    document_security: str = "Public",
    attachment_paths: list[str] | None = None,
    optional_services: list[dict[str, Any]] | None = None,
    assignment_type: str | None = None,
    matter_billing_code: str | None = None,
    clerk_message: str | None = None,
    include_courtesy_copy: bool | None = None,
    courtesy_copy_instructions: str | None = None,
    eservice_recipients: list[str] | None = None,
    eservice_action: str = "replace",
    complaint: str = "",
    filing_party_name: str = "",
    consent_to_eservice: bool | None = True,
    use_fee_waiver: bool | None = None,
    fee_mode: str | None = None,
    exemption_type: str = "",
    fee_exemption_basis: str = "",
    fee_waiver_granted_date: str = "",
    judgment_entered_date: str = "",
    estimated_fee_usd: float | None = None,
    max_document_mb: int = 25,
    max_order_mb: int = 35,
    account: str = "",
    mode: str = "dry_run",
    dry_run: bool = True,
    confirm_submit: bool = False,
    headless: bool = False,
) -> dict[str, Any]:
    """Inspect (`mode='inspect'`), modify in place (`mode='save_draft', dry_run=False`), preview (`mode='dry_run'`), or submit (`mode='submit', dry_run=False, confirm_submit=True`) an existing saved One Legal draft WITHOUT creating duplicate drafts.

    Restores `/Drafts/Restore/{draft_id}`, preserves any unspecified Order Info, Documents, Filer Info,
    Fee Waiver, and eService recipients, enforces `Consent to eService: Yes` by default, and saves back
    to the exact same `draft_id` (`POST /SaveAsDraft/Post`). Supports replacing PDFs (`documents_action='replace_all'`),
    appending PDFs (`documents_action='add'`), removing specific documents (`remove_documents=[...]`),
    editing Clerk Message / Billing Code / Assignment Type, and replacing/adding/removing eService recipients.
    """
    _, _, _, _, wizard = _stores()
    return wizard.update_draft(
        draft_id=draft_id,
        account=account or None,
        mode=mode,
        dry_run=dry_run,
        confirm_submit=confirm_submit,
        documents_action=documents_action,
        remove_documents=remove_documents,
        documents=documents,
        filings=filings,
        document_type=document_type,
        lead_document_path=lead_document_path,
        lead_document_description=lead_document_description,
        document_security=document_security,
        attachment_paths=attachment_paths,
        optional_services=optional_services,
        assignment_type=assignment_type,
        matter_billing_code=matter_billing_code,
        clerk_message=clerk_message,
        include_courtesy_copy=include_courtesy_copy,
        courtesy_copy_instructions=courtesy_copy_instructions,
        eservice_recipients=eservice_recipients,
        eservice_action=eservice_action,
        complaint=complaint,
        filing_party_name=filing_party_name,
        consent_to_eservice=consent_to_eservice,
        use_fee_waiver=use_fee_waiver,
        fee_mode=fee_mode,
        exemption_type=exemption_type,
        fee_exemption_basis=fee_exemption_basis,
        fee_waiver_granted_date=fee_waiver_granted_date,
        judgment_entered_date=judgment_entered_date,
        estimated_fee_usd=estimated_fee_usd,
        max_document_mb=max_document_mb,
        max_order_mb=max_order_mb,
        headless=headless,
    )


@mcp.tool()
def delete_draft(
    draft_id: str,
    account: str = "",
    dry_run: bool = True,
    confirm_delete: bool = False,
) -> dict[str, Any]:
    """Preview (`dry_run=True`) or permanently remove (`dry_run=False, confirm_delete=True`) an existing saved One Legal draft via `POST /Drafts/RemoveDraft/{draft_id}`."""
    _, _, _, _, wizard = _stores()
    return wizard.delete_draft(
        draft_id=draft_id,
        account=account or None,
        dry_run=dry_run,
        confirm_delete=confirm_delete,
    )


@mcp.tool()
def create_eservice_order(
    documents: list[str],
    recipients: list[dict[str, str]],
    court: str = "",
    case_number: str = "",
    matter_billing_code: str = "",
    instructions: str = "",
    account: str = "",
    draft_id: str = "",
    mode: str = "dry_run",
    dry_run: bool = True,
    confirm_submit: bool = False,
    headless: bool = False,
) -> dict[str, Any]:
    """Prepare, save as draft, or submit a standalone One Legal eService order with trackable open/download receipts."""
    _, _, _, _, wizard = _stores()
    return wizard.create_eservice_order(
        account=account or None,
        mode=mode,
        dry_run=dry_run,
        confirm_submit=confirm_submit,
        court=court,
        case_number=case_number,
        recipients=recipients,
        documents=documents,
        matter_billing_code=matter_billing_code,
        instructions=instructions,
        headless=headless,
    )


@mcp.tool()
def create_courtesy_copy_order(
    documents: list[str],
    court: str = "",
    case_number: str = "",
    case_portfolio_id: str = "",
    delivery_type: str = "DeliveryType-CCD",
    delivery_location: str = "",
    service_level: str = "",
    hearing_date: str = "",
    hearing_time: str = "",
    hearing_room: str = "",
    matter_billing_code: str = "",
    instructions: str = "",
    account: str = "",
    draft_id: str = "",
    mode: str = "dry_run",
    dry_run: bool = True,
    confirm_submit: bool = False,
    headless: bool = False,
) -> dict[str, Any]:
    """Prepare, save as draft, or submit a Courtesy Copy Delivery (`DeliveryType-CCD`) or Other Court Delivery (`DeliveryType-OCD`) order."""
    _, _, _, _, wizard = _stores()
    return wizard.create_courtesy_copy_order(
        account=account or None,
        mode=mode,
        dry_run=dry_run,
        confirm_submit=confirm_submit,
        case_portfolio_id=case_portfolio_id,
        court=court,
        case_number=case_number,
        delivery_type=delivery_type,
        delivery_location=delivery_location,
        service_level=service_level,
        hearing_date=hearing_date,
        hearing_time=hearing_time,
        hearing_room=hearing_room,
        documents=documents,
        matter_billing_code=matter_billing_code,
        instructions=instructions,
        headless=headless,
    )


@mcp.tool()
def create_service_of_process_order(
    documents: list[str],
    party_to_serve: str,
    service_address: str,
    order_kind: str = "process_serving",
    service_method: str = "personal",
    rush: bool = False,
    court: str = "",
    case_number: str = "",
    case_portfolio_id: str = "",
    matter_billing_code: str = "",
    instructions: str = "",
    account: str = "",
    draft_id: str = "",
    mode: str = "dry_run",
    dry_run: bool = True,
    confirm_submit: bool = False,
    headless: bool = False,
) -> dict[str, Any]:
    """Prepare, save as draft, or submit a Service of Process (`order_kind='process_serving'`) or Sheriff Delivery (`order_kind='sheriff_delivery'`) order."""
    _, _, _, _, wizard = _stores()
    return wizard.create_service_of_process_order(
        account=account or None,
        mode=mode,
        dry_run=dry_run,
        confirm_submit=confirm_submit,
        order_kind=order_kind,
        case_portfolio_id=case_portfolio_id,
        court=court,
        case_number=case_number,
        party_to_serve=party_to_serve,
        service_address=service_address,
        service_method=service_method,
        rush=rush,
        documents=documents,
        matter_billing_code=matter_billing_code,
        instructions=instructions,
        headless=headless,
    )


@mcp.tool()
def refile_rejected_order(
    order_id: str,
    replacement_documents: list[str] | None = None,
    filings: list[dict[str, Any]] | None = None,
    clerk_message: str = "",
    fee_mode: str = "standard",
    exemption_type: str = "",
    fee_exemption_basis: str = "",
    fee_waiver_granted_date: str = "",
    judgment_entered_date: str = "",
    use_fee_waiver: bool = False,
    account: str = "",
    draft_id: str = "",
    mode: str = "dry_run",
    dry_run: bool = True,
    confirm_submit: bool = False,
    headless: bool = False,
) -> dict[str, Any]:
    """Prepare, draft, or execute One Legal's `RE-FILE` workflow on a `Rejected by Court` order with full fee waiver, CRC 2.250 & clerk-note guardrails."""
    _, _, _, _, wizard = _stores()
    return wizard.refile_rejected_order(
        order_id=str(order_id),
        account=account or None,
        mode=mode,
        dry_run=dry_run,
        confirm_submit=confirm_submit,
        replacement_documents=replacement_documents,
        filings=filings,
        clerk_message=clerk_message,
        fee_mode=fee_mode,
        exemption_type=exemption_type,
        fee_exemption_basis=fee_exemption_basis,
        fee_waiver_granted_date=fee_waiver_granted_date,
        judgment_entered_date=judgment_entered_date,
        use_fee_waiver=use_fee_waiver,
        headless=headless,
    )


# --- 5. Exports, Watch Rules, Policy & Localhost Dashboard ---


@mcp.tool()
def export_docket(
    fmt: str = "markdown",
    case_number: str = "",
    status: str = "",
    output_dir: str = "",
) -> dict[str, Any]:
    """Export the local docket and clerk status log to Markdown, CSV, or JSON under `~/OneLegalExports/`."""
    _, vault, _, _, _ = _stores()
    return vault.export_docket(
        fmt=fmt,
        case_number=case_number,
        status=status,
        output_dir=Path(output_dir).expanduser() if output_dir else None,
    )


@mcp.tool()
def manage_watch_rules(
    action: str = "list",
    rule_id: str = "",
    name: str = "",
    account: str = "",
    case_number_filter: str = "",
    order_type_filter: str = "",
    trigger_statuses: list[str] | None = None,
    watch_eserve_opens: bool = True,
    auto_download_conformed: bool = True,
    auto_download_invoice: bool = False,
    notify_agent_board: bool = True,
    notify_speech: bool = False,
    webhook_url: str = "",
    enabled: bool = True,
    cadence: bool | dict[str, Any] = False,
    auto_star: bool = False,
    conversation_id: str = "",
    force_all: bool = False,
    fetch_details_for_changed: bool = False,
    limit: int = 100,
) -> dict[str, Any]:
    """Manage One Legal docket monitoring rules (`list`, `add`, `toggle`, `delete`, `events`, `run_once`, `delta_probe`)."""
    store, vault, policy_store, rule_store, _ = _stores()
    act = action.strip().lower()
    if act == "list":
        return {"rules": [r.to_dict() for r in rule_store.list_rules()]}
    if act == "events":
        return {"events": vault.list_watch_events(limit=50)}
    if act == "add":
        if not name.strip():
            raise ValueError("name is required when adding a watch rule.")
        rule = rule_store.add_rule(
            name=name.strip(),
            account=account,
            case_number_filter=case_number_filter,
            order_type_filter=order_type_filter,
            trigger_statuses=trigger_statuses
            or ["Complete", "Rejected by Court", "Action Needed", "Serve Failed", "Quote Approval Required"],
            watch_eserve_opens=watch_eserve_opens,
            auto_download_conformed=auto_download_conformed,
            auto_download_invoice=auto_download_invoice,
            notify_agent_board=notify_agent_board,
            notify_speech=notify_speech,
            webhook_url=webhook_url,
            enabled=enabled,
            cadence=cadence,
            auto_star=auto_star,
            conversation_id=conversation_id or None,
        )
        return {"status": "rule_added", "rule": rule.to_dict()}
    if act == "toggle":
        rule = rule_store.toggle_rule(rule_id, enabled)
        out: dict[str, Any] = {"status": "rule_updated", "rule": rule.to_dict()}
        if not enabled and rule_store.last_auto_unstar is not None:
            out["auto_unstar"] = rule_store.last_auto_unstar
        return out
    if act == "delete":
        res = rule_store.delete_rule_with_meta(rule_id)
        out = {"status": "deleted" if res["deleted"] else "not_found", "rule_id": rule_id}
        if "auto_unstar" in res:
            out["auto_unstar"] = res["auto_unstar"]
        return out
    if act == "delta_probe":
        with OneLegalClient(store=store, alias=account or None) as client:
            return delta_probe_orders(
                client,
                vault,
                rule_store,
                policy_store,
                limit=limit,
                case_number=case_number_filter,
                force_all=force_all,
                fetch_details_for_changed=fetch_details_for_changed,
            )
    if act == "run_once":
        with OneLegalClient(store=store, alias=account or None) as client:
            return sync_and_evaluate_watches(
                client,
                vault,
                rule_store,
                policy_store,
                fetch_details_for_changed=True,
                download_conformed_docs=True,
            )
    raise ValueError(
        f"Unknown watch action {action!r}. Use list, add, toggle, delete, events, run_once, or delta_probe."
    )


@mcp.tool()
def manage_policy(
    action: str = "get",
    draft_only_mode: bool | None = None,
    max_order_fee_usd: float | None = None,
    add_ignored_case: str = "",
    add_ignored_matter: str = "",
    add_ignored_order_id: str = "",
) -> dict[str, Any]:
    """Inspect (`get`) or update (`update`) local One Legal filing safety & sealed-case policy (respects CLI lock)."""
    _, _, policy_store, _, _ = _stores()
    pol = policy_store.load()
    if action.strip().lower() == "get":
        return pol.to_dict()
    if draft_only_mode is not None:
        pol.draft_only_mode = bool(draft_only_mode)
    if max_order_fee_usd is not None:
        pol.max_order_fee_usd = float(max_order_fee_usd)
    if add_ignored_case and add_ignored_case not in pol.ignored_case_numbers:
        pol.ignored_case_numbers.append(add_ignored_case)
    if add_ignored_matter and add_ignored_matter not in pol.ignored_matter_numbers:
        pol.ignored_matter_numbers.append(add_ignored_matter)
    if add_ignored_order_id and add_ignored_order_id not in pol.ignored_order_ids:
        pol.ignored_order_ids.append(str(add_ignored_order_id))
    saved = policy_store.save(pol, from_cli=False)
    return {"status": "updated", "policy": saved.to_dict()}


@mcp.tool()
def manage_hosting(action: str = "status", require_auth: bool = True) -> dict[str, Any]:
    """Inspect or toggle Local-Only vs Intranet (LAN) hosting for Roshi's One Legal MCP (`https://roshi.onelegal.local/`).

    Defaults strictly to `local_only`. Enabling `intranet` auto-generates a Bearer token and syncs
    exposure policy to Roshi's Server Manager (`https://roshi.servers.local/`). Never returns raw tokens.

    Args:
        action: One of 'status', 'enable_intranet', 'disable_intranet', or 'rotate_token'.
        require_auth: Require Bearer token authentication on non-loopback requests (default True).
    """
    return handle_hosting_action(
        action=action,
        require_auth=require_auth,
        state_dir=hosting_state_dir(),
        port=DEFAULT_DASHBOARD_PORT,
    )


@mcp.tool()
def manage_dashboard(
    action: str = "status",
    host: str = "127.0.0.1",
    port: int = DEFAULT_DASHBOARD_PORT,
) -> dict[str, Any]:
    """Start, stop, or inspect the local Court-Clerk Dashboard & REST/SSE API (`https://roshi.onelegal.local`)."""
    dash = get_dashboard_singleton(host=host, port=port)
    act = action.strip().lower()
    if act == "start":
        return dash.start(background=True)
    if act == "stop":
        return dash.stop()
    return dash.status()


@mcp.tool()
def open_dashboard(prefer_installed_app: bool = True) -> dict[str, Any]:
    """Ensure the Court-Clerk Dashboard daemon is running and open it as a native desktop app window (`https://roshi.onelegal.local/`).

    Prefers an already-installed local PWA / Roshi Local Desktop App shortcut first; otherwise opens
    Edge/Chrome/Brave in chromeless `--app=` mode (1120x840 centered).
    """
    return open_dashboard_window(
        port=DEFAULT_DASHBOARD_PORT,
        state_dir=hosting_state_dir(),
        prefer_installed_app=prefer_installed_app,
    )


@mcp.tool()
def manage_heartbeat(
    action: str = "status",
    mode: str = "",
    interval_seconds: int = 0,
    allow_auto_relogin: bool | None = None,
    only_when_active: bool | None = None,
    idle_timeout_seconds: int = 0,
    account: str = "",
) -> dict[str, Any]:
    """Inspect, pulse, or configure the One Legal session keep-alive heartbeat.

    Keeps `platform.onelegal.com` & `idp.onelegal.com` cookies warm via lightweight HTTP pings
    (~0 MB idle RAM) **only while actively used** by default (`only_when_active=True`, auto-pausing
    with zero outbound pings after `idle_timeout_seconds` of inactivity — default 1800s / 30m).
    Attempts a silent OIDC bounce before headless Playwright DPAPI re-login.
    Supports modes: `'http_with_playwright_fallback'`, `'playwright_persistent'`, or `'off'`.

    Args:
        action: One of `'status'`, `'pulse'`, `'start'`, `'stop'`, or `'configure'`.
        mode: Optional heartbeat mode when `action='configure'`.
        interval_seconds: Pulse interval (60–7200s, default 720s / 12m).
        allow_auto_relogin: Allow automatic headless Playwright DPAPI re-login if IdP cookie expires.
        only_when_active: When True (default), pause outbound pings automatically while idle.
        idle_timeout_seconds: Inactivity window before pausing (120–14400s, default 1800s / 30m).
        account: Optional account alias when `action='pulse'`.
    """
    from .heartbeat import (
        inspect_cookie_metadata,
        load_heartbeat_config,
        pulse_account_session,
        save_heartbeat_config,
    )

    store, _, _, _, _ = _stores()
    dash = get_dashboard_singleton()
    act = (action or "status").strip().lower().replace("-", "_")
    if act == "pulse":
        if dash.is_running and dash.heartbeat is not None:
            return dash.heartbeat.pulse_now(account=account)
        cfg = load_heartbeat_config(store.config_dir)
        targets = [account] if account else [a.alias for a in store.list_accounts()]
        eff_mode = cfg["mode"] if cfg["mode"] != "off" else "http_with_playwright_fallback"
        results = [
            pulse_account_session(
                store,
                al,
                allow_auto_relogin=cfg.get("allow_auto_relogin", True),
                mode=eff_mode,
            )
            for al in targets
        ]
        return {"mode": eff_mode, "results": results, "all_ok": all(r.get("ok") for r in results) if results else True}
    if act == "configure":
        updates: dict[str, Any] = {}
        if mode:
            updates["mode"] = mode.strip().lower()
            updates["enabled"] = updates["mode"] != "off"
        if interval_seconds and int(interval_seconds) > 0:
            updates["interval_seconds"] = int(interval_seconds)
        if allow_auto_relogin is not None:
            updates["allow_auto_relogin"] = bool(allow_auto_relogin)
        if only_when_active is not None:
            updates["only_when_active"] = bool(only_when_active)
        if idle_timeout_seconds and int(idle_timeout_seconds) > 0:
            updates["idle_timeout_seconds"] = int(idle_timeout_seconds)
        if dash.heartbeat is not None:
            return dash.heartbeat.configure(updates)
        return save_heartbeat_config(updates, store.config_dir)
    if act == "start":
        if dash.heartbeat is not None:
            dash.heartbeat.configure({"enabled": True})
            return dash.heartbeat.status()
        return save_heartbeat_config({"enabled": True}, store.config_dir)
    if act == "stop":
        if dash.heartbeat is not None:
            dash.heartbeat.stop()
            return dash.heartbeat.status()
        return save_heartbeat_config({"enabled": False}, store.config_dir)
    if dash.heartbeat is not None:
        return dash.heartbeat.status()
    cfg = load_heartbeat_config(store.config_dir)
    return {
        "running": False,
        **cfg,
        "accounts": {
            a.alias: {"auth_state": a.auth_state, "cookies": inspect_cookie_metadata(store, a.alias)}
            for a in store.list_accounts()
        },
    }


@mcp.tool()
def download_and_convert_docket(
    include_filed: bool = True,
    include_returned: bool = True,
    download_missing: bool = True,
    convert_to_markdown: bool = True,
    case_number: str = "",
    order_ids: list[str] | None = None,
    engine: str = "hybrid",
    vlm_model: str = "",
    render_dpi: int = 160,
    ocr_all_pages: bool = False,
    save_rendered_pages: bool = True,
    overwrite: bool = False,
    limit_docs: int = 0,
    resource_profile: str = "balanced",
    account: str = "",
) -> dict[str, Any]:
    """Download One Legal PDFs (`filed` & `returned`) to `~/RoshiOneLegal/cases/` with SHA-256 and convert them locally into auditable, page-linked Markdown + FTS5 page index.

    Preserves 1–28 California pleading-paper margin line numbers, detects interactive & flattened Judicial Council
    checkboxes inline (`[X]` / `[ ]`), extracts anti-aliased image court filing stamps (`ELECTRONICALLY FILED`),
    runs RapidOCR on scanned pages, and optionally uses a local VLM (`glm-ocr`, `qwen3-vl`, `deepseek-ocr`, `olmocr2`)
    via Roshi Model Manager (`https://roshi.models.local`) or Ollama (`http://127.0.0.1:11434`).
    """
    from .converter import download_and_convert_vault_documents

    store, vault, policy_store, _, _ = _stores()
    if download_missing:
        with OneLegalClient(store=store, alias=account or None) as client:
            return download_and_convert_vault_documents(
                client,
                vault,
                policy_store,
                include_filed=include_filed,
                include_returned=include_returned,
                download_missing=True,
                convert_to_markdown=convert_to_markdown,
                case_number=case_number,
                order_ids=order_ids,
                engine=engine,
                vlm_model=vlm_model,
                render_dpi=render_dpi,
                ocr_all_pages=ocr_all_pages,
                save_rendered_pages=save_rendered_pages,
                overwrite=overwrite,
                limit_docs=limit_docs,
                resource_profile=resource_profile,
            )
    return download_and_convert_vault_documents(
        None,
        vault,
        policy_store,
        include_filed=include_filed,
        include_returned=include_returned,
        download_missing=False,
        convert_to_markdown=convert_to_markdown,
        case_number=case_number,
        order_ids=order_ids,
        engine=engine,
        vlm_model=vlm_model,
        render_dpi=render_dpi,
        ocr_all_pages=ocr_all_pages,
        save_rendered_pages=save_rendered_pages,
        overwrite=overwrite,
        limit_docs=limit_docs,
        resource_profile=resource_profile,
    )


@mcp.tool()
def convert_court_pdf(
    pdf_path: str,
    output_dir: str,
    output_filename: str = "",
    engine: str = "hybrid",
    vlm_model: str = "",
    render_dpi: int = 200,
    ocr_all_pages: bool = False,
    save_rendered_pages: bool = True,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Convert any local court PDF into an auditable, page-linked Markdown derivative + provenance manifest.json.

    Never writes inside the source PDF directory unless `output_dir` explicitly points there.
    """
    from .converter import ConversionConfig, convert_pdf_to_markdown

    cfg = ConversionConfig(
        render_dpi=int(render_dpi),
        engine=engine,
        vlm_model=vlm_model,
        ocr_all_pages=bool(ocr_all_pages),
        save_rendered_pages=bool(save_rendered_pages),
    )
    res = convert_pdf_to_markdown(
        pdf_path,
        output_dir,
        output_filename=output_filename,
        config=cfg,
        overwrite=overwrite,
    )
    res_slim = {k: v for k, v in res.items() if k != "pages"}
    res_slim["pages_count"] = len(res.get("pages") or [])
    return res_slim


@mcp.tool()
def verify_markdown_vault(case_number: str = "", limit: int = 0) -> dict[str, Any]:
    """Perform read-only direct-PDF verification of every converted Markdown document, SHA-256 hash, manifest, and rendered page PNG in `~/RoshiOneLegal/`."""
    from .converter import verify_vault_markdown

    _, vault, _, _, _ = _stores()
    return verify_vault_markdown(vault, case_number=case_number, limit=limit)


@mcp.tool()
def decisions_search_documents(
    question: str,
    keyword_query: str = "",
    criteria: dict[str, str] | None = None,
    case_number: str = "",
    order_id: str = "",
    order_status: str = "",
    category: str = "",
    doc_status: str = "",
    model: str = "",
    backend: str = "auto",
    base_url: str = "",
    threshold: float = 0.5,
    max_candidates: int = 25,
    include_negative: bool = False,
) -> dict[str, Any]:
    """Run 100% local calibrated Decisions-style search (yes/no or custom choice rubric) across converted court filing Markdown pages.

    Stage 1 retrieves candidate pages via SQLite FTS5 + docket filters. Stage 2 scores each page with a free,
    self-hosted open-weight local decision model discovered via Roshi Model Manager (`https://roshi.models.local`),
    Roshi Environment MCP (`https://roshi.env.local`), `llama.cpp`, `vLLM Semantic Router`, `Ollama`, or local `thx01`:
      - Open Jev-compatible local `POST /v1/systemone` (Karpo Decision 31B, Mammoth-1 27B, Elephant-1 9B,
        Cloudflare Clef 27B Apache 2.0 multimodal, vLLM-SR d3 family, Decider 4B, Winnow 12B, Nimble 9B, Tev1)
      - Single-pass local `THX-01` (322M Apache 2.0 encoder, `backend='thx01'`, ~10 ms/page)
      - Structured JSON local LLM (`/v1/chat/completions` or `/api/chat`)
      - Graceful zero-model FTS5 BM25 fallback when no local model is running yet.
    """
    from .decisions import decisions_search_documents as _run_decisions

    _, vault, policy_store, _, _ = _stores()
    pol = policy_store.load()
    res = _run_decisions(
        vault,
        question,
        keyword_query=keyword_query,
        criteria=criteria,
        case_number=case_number,
        order_id=order_id,
        order_status=order_status,
        category=category,
        doc_status=doc_status,
        model=model,
        backend=backend,
        base_url=base_url,
        threshold=threshold,
        max_candidates=max_candidates,
        include_negative=include_negative,
    )
    res["hits"] = [
        pol.redact_obj(h)
        for h in res.get("hits") or []
        if not pol.is_ignored(order_id=h.get("order_id", ""), case_number=h.get("case_number", ""))
    ]
    res["matches_returned"] = len(res["hits"])
    return res


@mcp.tool()
def open_account_setup(
    account: str = "default",
    reason: str = "account",
    force: bool = True,
) -> dict[str, Any]:
    """Launch the standalone Keisaku-style One Legal Account Access Setup desktop window on the user's real desktop."""
    from .auth import open_account_setup_browser

    store, _, _, _, _ = _stores()
    return open_account_setup_browser(
        reason=reason,
        account=account,
        config_dir=store.config_dir,
        force=force,
        open_browser=True,
    )


def main() -> None:
    try:
        from .process_identity import apply_current_process_identity
        apply_current_process_identity("roshi-one-legal-mcp", "Roshi's One Legal MCP")
    except Exception:
        pass
    import threading
    from .auth import open_account_setup_browser

    register_async()

    def _first_run_setup_check() -> None:
        try:
            store = AccountStore()
            accounts = store.list_accounts()
            if not accounts:
                open_account_setup_browser(
                    reason="account",
                    account="default",
                    config_dir=store.config_dir,
                    cooldown_seconds=3600,
                )
        except Exception:
            pass

    threading.Thread(target=_first_run_setup_check, name="roshi-onelegal-first-run", daemon=True).start()
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
