"""Standalone CLI (`roshi-one-legal-cli`) for Hermes, OpenClaw, goose, cron, scripts, and humans."""

from __future__ import annotations

import argparse
import getpass
import json
import sys
from pathlib import Path
from typing import Any

from . import CANONICAL_URL, DEFAULT_DASHBOARD_PORT, __version__
from .auth import AccountStore, parse_cookie_header_string
from .client import OneLegalClient
from .dashboard import OneLegalDashboardServer
from .desktop_app import install_local_desktop_app, open_dashboard_window
from .hosting import default_state_dir as hosting_state_dir, handle_hosting_action
from .policy import PolicyStore
from .vault import DocketVault
from .watcher import WatchRuleStore, delta_probe_orders, sync_and_evaluate_watches


def _print_json(data: Any) -> None:
    print(json.dumps(data, indent=2, default=str))


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="roshi-one-legal-cli",
        description="Roshi's One Legal MCP standalone CLI (court filing, eService, monitoring & conformed vault).",
    )
    p.add_argument("--version", action="version", version=f"roshi-one-legal-mcp {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("doctor", help="Inspect accounts, encryption backend, vault, policy, and Roshi ecosystem")
    sub.add_parser("accounts", help="List configured One Legal accounts (safe metadata)")

    cred = sub.add_parser("store-credentials", help="Encrypt and store One Legal login credentials locally")
    cred.add_argument("--account", default="default")
    cred.add_argument("--email", required=True)
    cred.add_argument("--verify", action="store_true", help="Immediately verify login via idp.onelegal.com")
    cred.add_argument("--headed", action="store_true", help="Show browser window during verification")

    add_acc = sub.add_parser("add-account", help="Add a One Legal account (encrypted credentials + optional immediate login)")
    add_acc.add_argument("--account", default="default")
    add_acc.add_argument("--email", required=True)
    add_acc.add_argument("--browser-only", action="store_true", help="Skip password storage and sign in interactively in browser")
    add_acc.add_argument("--verify", action="store_true", default=True)
    add_acc.add_argument("--no-verify", action="store_false", dest="verify")
    add_acc.add_argument("--headed", action="store_true")

    rem_acc = sub.add_parser("remove-account", help="Remove a One Legal account and wipe its local credentials/cookies")
    rem_acc.add_argument("--account", required=True)

    ens = sub.add_parser("ensure-setup", help="Open Account Access Setup in browser if no credentials are stored (or if credentials failed while One Legal is reachable)")
    ens.add_argument("--force", action="store_true", help="Open setup modal even if within cooldown or account exists")
    ens.add_argument("--no-browser", action="store_true", help="Ensure daemon is running without launching browser")

    conn = sub.add_parser("connect", help="Authenticate a One Legal account (credentials or interactive browser)")
    conn.add_argument("--account", default="default")
    conn.add_argument("--mode", choices=["credentials", "browser"], default="credentials")
    conn.add_argument("--headless", action="store_true")

    sy = sub.add_parser("sync", help="Sync orders, matters, clerk notes & download conformed copies")
    sy.add_argument("--account", default="")
    sy.add_argument("--download-docs", action="store_true", default=True)
    sy.add_argument("--no-download-docs", action="store_false", dest="download_docs")
    sy.add_argument("--download-invoices", action="store_true")
    sy.add_argument("--limit", type=int, default=100)

    wt = sub.add_parser("watch", help="Watch rules & cheap read-only delta probe (Emissary-compatible JSON)")
    wt_sub = wt.add_subparsers(dest="watch_action", required=True)
    wt_sub.add_parser("list", help="List configured watch rules")
    wt_prb = wt_sub.add_parser("probe", help="Run cheap SHA-256 delta probe over One Legal order summaries")
    wt_prb.add_argument("--account", default="")
    wt_prb.add_argument("--case", dest="case_number", default="")
    wt_prb.add_argument("--limit", type=int, default=100)
    wt_prb.add_argument("--force-all", action="store_true")
    wt_prb.add_argument("--fetch-details", action="store_true")
    wt_prb.add_argument("--snapshot-path", default="")
    wt_tog = wt_sub.add_parser("toggle", help="Enable or disable a watch rule")
    wt_tog.add_argument("rule_id")
    wt_tog_grp = wt_tog.add_mutually_exclusive_group(required=True)
    wt_tog_grp.add_argument("--enable", action="store_true")
    wt_tog_grp.add_argument("--disable", action="store_true")
    wt_del = wt_sub.add_parser("delete", help="Delete a watch rule")
    wt_del.add_argument("rule_id")

    ords = sub.add_parser("orders", help="List synced or live One Legal orders")
    ords.add_argument("--source", choices=["live", "vault"], default="vault")
    ords.add_argument("--account", default="")
    ords.add_argument("--status", default="")
    ords.add_argument("--type", dest="order_type", default="")
    ords.add_argument("--case", dest="case_number", default="")
    ords.add_argument("--limit", type=int, default=50)

    det = sub.add_parser("order", help="Show detailed dossier for a specific Order ID")
    det.add_argument("order_id")
    det.add_argument("--account", default="")
    det.add_argument("--source", choices=["live", "vault"], default="live")

    srch = sub.add_parser("search", help="Full-text FTS5 search across local docket & clerk notes")
    srch.add_argument("query")
    srch.add_argument("--limit", type=int, default=25)

    dl = sub.add_parser("download", help="Download conformed copies / docs / ZIP / invoice for an order")
    dl.add_argument("order_id")
    dl.add_argument("--account", default="")
    dl.add_argument("--which", choices=["returned", "your_files", "all"], default="returned")
    dl.add_argument("--zip", action="store_true")
    dl.add_argument("--invoice", action="store_true")

    exp = sub.add_parser("export", help="Export local docket to markdown, csv, or json")
    exp.add_argument("--format", dest="fmt", choices=["markdown", "csv", "json"], default="markdown")
    exp.add_argument("--case", dest="case_number", default="")
    exp.add_argument("--status", default="")

    pol = sub.add_parser("policy", help="Inspect, lock, unlock, or update filing safety policy")
    pol.add_argument("action", choices=["show", "lock", "unlock", "draft-only-on", "draft-only-off", "set-cap"])
    pol.add_argument("--max-fee", type=float, default=500.0)

    drf = sub.add_parser("drafts", help="List, inspect, or delete saved One Legal draft orders")
    drf_sub = drf.add_subparsers(dest="drafts_action", required=True)
    drf_ls = drf_sub.add_parser("list", help="List saved One Legal draft orders")
    drf_ls.add_argument("--account", default="")
    drf_ls.add_argument("--all-contacts", action="store_true")
    drf_in = drf_sub.add_parser("inspect", help="Inspect full live contents of a saved draft read-only")
    drf_in.add_argument("draft_id")
    drf_in.add_argument("--account", default="")
    drf_in.add_argument("--headless", action="store_true", default=True)
    drf_del = drf_sub.add_parser("delete", help="Delete a saved One Legal draft (dry-run unless --confirm)")
    drf_del.add_argument("draft_id")
    drf_del.add_argument("--account", default="")
    drf_del.add_argument("--confirm", action="store_true")

    dash = sub.add_parser("dashboard", help="Run the localhost Court-Clerk Dashboard & REST/SSE API")
    dash.add_argument("--host", default="127.0.0.1")
    dash.add_argument("--port", type=int, default=DEFAULT_DASHBOARD_PORT)

    host_p = sub.add_parser("hosting", help="Manage Local-Only vs Intranet (LAN) hosting & Bearer auth")
    host_sub = host_p.add_subparsers(dest="hosting_action", required=True)
    host_sub.add_parser("status", help="Show current Local-Only / Intranet (LAN) hosting status (secret-free)")
    host_en = host_sub.add_parser("enable-intranet", help="Enable opt-in Intranet (LAN) hosting with Bearer auth")
    host_en.add_argument("--no-auth", dest="require_auth", action="store_false", default=True, help="Disable Bearer auth (not recommended)")
    host_sub.add_parser("disable-intranet", help="Switch back to strict Local-Only (127.0.0.1) hosting")
    host_sub.add_parser("rotate-token", help="Rotate the Intranet (LAN) Bearer authentication token")
    host_open = host_sub.add_parser("open-dashboard", help="Open the Court-Clerk Dashboard as a native desktop app window")
    host_open.add_argument(
        "--no-prefer-installed",
        dest="prefer_installed_app",
        action="store_false",
        default=True,
        help="Skip installed PWA/desktop shortcut lookup and launch a fresh chromeless browser window",
    )
    host_inst = host_sub.add_parser("install-app", help="Install Roshi's One Legal as a Local Desktop App (Start Menu + Desktop shortcut)")
    host_inst.add_argument(
        "--no-desktop-shortcut",
        dest="create_desktop_shortcut",
        action="store_false",
        default=True,
        help="Create Start Menu / Applications entry only without a Desktop shortcut",
    )

    hb = sub.add_parser("heartbeat", help="Inspect, pulse, or configure the One Legal session keep-alive heartbeat")
    hb_sub = hb.add_subparsers(dest="hb_action", required=True)
    hb_sub.add_parser("status", help="Show heartbeat config and safe cookie lifetimes (no values)")
    hb_pulse = hb_sub.add_parser("pulse", help="Send an immediate keep-alive pulse now")
    hb_pulse.add_argument("--account", default="")
    hb_cfg = hb_sub.add_parser("configure", help="Configure heartbeat mode, interval & activity gating")
    hb_cfg.add_argument("--mode", choices=["http_with_playwright_fallback", "playwright_persistent", "off"], default="")
    hb_cfg.add_argument("--interval", type=int, default=0, help="Interval in seconds (60-7200, default 720)")
    hb_cfg.add_argument("--idle-timeout", type=int, default=0, help="Pause after N seconds idle (120-14400, default 1800)")
    hb_cfg.add_argument("--only-when-active", dest="only_when_active", action="store_true", default=None, help="Run only while active (default)")
    hb_cfg.add_argument("--always-on", dest="only_when_active", action="store_false", help="Keep pulsing even while idle")
    hb_cfg.add_argument("--no-auto-relogin", dest="no_auto_relogin", action="store_true", default=False)

    dc = sub.add_parser("download-convert", help="Download vault PDFs & convert locally to auditable Markdown + FTS5 index")
    dc.add_argument("--case", dest="case_number", default="")
    dc.add_argument("--order-id", action="append", dest="order_ids", default=[])
    dc.add_argument("--filed-only", action="store_true", default=False)
    dc.add_argument("--returned-only", action="store_true", default=False)
    dc.add_argument("--no-download", action="store_true", default=False)
    dc.add_argument("--no-convert", action="store_true", default=False)
    dc.add_argument("--engine", choices=["hybrid", "deterministic", "vlm"], default="hybrid")
    dc.add_argument("--vlm-model", default="")
    dc.add_argument("--dpi", type=int, default=160)
    dc.add_argument("--resource-profile", choices=["gentle", "balanced", "max"], default="balanced")
    dc.add_argument("--ocr-all-pages", action="store_true", default=False)
    dc.add_argument("--no-page-images", action="store_true", default=False)
    dc.add_argument("--overwrite", action="store_true", default=False)
    dc.add_argument("--limit", type=int, default=0)
    dc.add_argument("--account", default="")

    cpdf = sub.add_parser("convert-pdf", help="Convert any standalone court PDF to auditable Markdown")
    cpdf.add_argument("pdf_path")
    cpdf.add_argument("--output-dir", required=True)
    cpdf.add_argument("--output-filename", default="")
    cpdf.add_argument("--engine", choices=["hybrid", "deterministic", "vlm"], default="hybrid")
    cpdf.add_argument("--vlm-model", default="")
    cpdf.add_argument("--dpi", type=int, default=200)
    cpdf.add_argument("--ocr-all-pages", action="store_true", default=False)
    cpdf.add_argument("--no-page-images", action="store_true", default=False)
    cpdf.add_argument("--overwrite", action="store_true", default=False)

    vmd = sub.add_parser("verify-markdown", help="Read-only direct-PDF verifier for converted vault Markdown")
    vmd.add_argument("--case", dest="case_number", default="")
    vmd.add_argument("--limit", type=int, default=0)

    dec = sub.add_parser("decide", help="Run calibrated local Decisions-style search over converted court documents")
    dec.add_argument("question", help="Yes/No or decision question to ask across court filings")
    dec.add_argument("--query", default="", help="Optional FTS5 keyword pre-filter")
    dec.add_argument("--case", dest="case_number", default="")
    dec.add_argument("--order-id", default="")
    dec.add_argument("--status", dest="order_status", default="")
    dec.add_argument("--category", choices=["", "filed", "returned"], default="")
    dec.add_argument("--doc-status", default="")
    dec.add_argument("--model", default="", help="Optional local model (e.g. karpo, mammoth-1, elephant-1, clef, d3-27b-artemis, thx-01, qwen3:8b)")
    dec.add_argument("--backend", choices=["auto", "systemone", "thx01", "chat_json", "fts_only"], default="auto")
    dec.add_argument("--base-url", default="", help="Optional local server URL (e.g. llama.cpp, vLLM SR, or Ollama)")
    dec.add_argument("--threshold", type=float, default=0.5)
    dec.add_argument("--max-candidates", type=int, default=25)
    dec.add_argument("--include-negative", action="store_true", default=False)

    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    store = AccountStore()
    vault = DocketVault()
    policy_store = PolicyStore(store.config_dir)
    rule_store = WatchRuleStore(store.config_dir)

    if args.cmd == "doctor":
        from .server import one_legal_doctor
        _print_json(one_legal_doctor())
        return 0

    if args.cmd == "accounts":
        _print_json({"default": store.get_default_alias(), "accounts": [a.safe_dict() for a in store.list_accounts()]})
        return 0

    if args.cmd == "store-credentials":
        pwd = getpass.getpass(f"One Legal password for {args.email}: ")
        prof = store.save_credentials(args.account, args.email, pwd)
        out: dict[str, Any] = {"status": "credentials_stored", "account": prof.safe_dict()}
        if args.verify:
            out["login"] = store.login_via_browser(prof.alias, headless=not args.headed, use_stored_credentials=True)
            with OneLegalClient(store=store, alias=prof.alias) as client:
                out["verified"] = client.verify_session()
        _print_json(out)
        return 0

    if args.cmd == "add-account":
        if args.browser_only:
            prof = store.get_or_create_account(args.account)
            prof.email = args.email.strip()
            store.save_account(prof)
            store.set_default_alias(prof.alias)
            out = {"status": "account_added", "login": store.login_via_browser(prof.alias, headless=False, use_stored_credentials=False)}
            with OneLegalClient(store=store, alias=prof.alias) as client:
                out["verified"] = client.verify_session()
            _print_json(out)
            return 0
        pwd = getpass.getpass(f"One Legal password for {args.email}: ")
        prof = store.save_credentials(args.account, args.email, pwd)
        store.set_default_alias(prof.alias)
        out = {"status": "account_added", "account": prof.safe_dict()}
        if args.verify:
            out["login"] = store.login_via_browser(prof.alias, headless=not args.headed, use_stored_credentials=True)
            with OneLegalClient(store=store, alias=prof.alias) as client:
                out["verified"] = client.verify_session()
        _print_json(out)
        return 0

    if args.cmd == "remove-account":
        removed = store.remove_account(args.account)
        _print_json({"status": "removed" if removed else "not_found", "account": args.account})
        return 0

    if args.cmd == "ensure-setup":
        from .auth import is_one_legal_reachable, open_account_setup_browser

        accounts = store.list_accounts()
        invalid = [a for a in accounts if a.auth_state == "credentials_invalid"]
        if args.force or not accounts:
            res = open_account_setup_browser(
                reason="account",
                account=store.get_default_alias(),
                config_dir=store.config_dir,
                force=args.force,
                open_browser=not args.no_browser,
            )
            _print_json({"setup_required": True, **res})
            return 0
        if invalid and is_one_legal_reachable():
            res = open_account_setup_browser(
                reason="reauth",
                account=invalid[0].alias,
                config_dir=store.config_dir,
                force=args.force,
                open_browser=not args.no_browser,
            )
            _print_json({"setup_required": True, "reason": "credentials_invalid", **res})
            return 0
        _print_json({"setup_required": False, "accounts": [a.safe_dict() for a in accounts]})
        return 0

    if args.cmd == "connect":
        res: dict[str, Any] = store.login_via_browser(
            args.account,
            headless=args.headless,
            use_stored_credentials=(args.mode == "credentials"),
        )
        with OneLegalClient(store=store, alias=args.account) as client:
            res["verified"] = client.verify_session()
        _print_json(res)
        return 0

    if args.cmd == "sync":
        with OneLegalClient(store=store, alias=args.account or None) as client:
            res = sync_and_evaluate_watches(
                client,
                vault,
                rule_store,
                policy_store,
                download_conformed_docs=args.download_docs,
                download_invoices=args.download_invoices,
                limit=args.limit,
            )
        _print_json(res)
        return 0

    if args.cmd == "watch":
        if args.watch_action == "list":
            _print_json({"rules": [r.to_dict() for r in rule_store.list_rules()]})
            return 0
        if args.watch_action == "probe":
            with OneLegalClient(store=store, alias=args.account or None) as client:
                _print_json(
                    delta_probe_orders(
                        client,
                        vault,
                        rule_store,
                        policy_store,
                        limit=args.limit,
                        case_number=args.case_number,
                        force_all=bool(args.force_all),
                        fetch_details_for_changed=bool(args.fetch_details),
                        snapshot_path=args.snapshot_path or None,
                    )
                )
            return 0
        if args.watch_action == "toggle":
            rule = rule_store.toggle_rule(args.rule_id, bool(args.enable))
            _print_json({"status": "rule_updated", "rule": rule.to_dict()})
            return 0
        if args.watch_action == "delete":
            _print_json(rule_store.delete_rule_with_meta(args.rule_id))
            return 0

    if args.cmd == "orders":
        if args.source == "vault":
            _print_json(
                vault.list_orders(
                    account_alias=args.account,
                    status=args.status,
                    order_type=args.order_type,
                    case_number=args.case_number,
                    limit=args.limit,
                )
            )
        else:
            with OneLegalClient(store=store, alias=args.account or None) as client:
                _print_json(
                    client.search_orders(
                        status=args.status,
                        order_type=args.order_type,
                        search_text=args.case_number,
                        results_limit=args.limit,
                    )
                )
        return 0

    if args.cmd == "order":
        if args.source == "vault":
            _print_json(vault.get_order_bundle(args.order_id))
        else:
            with OneLegalClient(store=store, alias=args.account or None) as client:
                _print_json(client.get_order_details(args.order_id))
        return 0

    if args.cmd == "search":
        _print_json(vault.search_fts(args.query, limit=args.limit))
        return 0

    if args.cmd == "download":
        from .server import download_order_documents
        _print_json(
            download_order_documents(
                order_id=args.order_id,
                account=args.account,
                which=args.which,
                include_zip=args.zip,
                include_invoice=args.invoice,
            )
        )
        return 0

    if args.cmd == "export":
        _print_json(vault.export_docket(fmt=args.fmt, case_number=args.case_number, status=args.status))
        return 0

    if args.cmd == "policy":
        pol = policy_store.load()
        if args.action == "show":
            _print_json(pol.to_dict())
            return 0
        if args.action == "lock":
            pol.locked = True
        elif args.action == "unlock":
            pol.locked = False
        elif args.action == "draft-only-on":
            pol.draft_only_mode = True
        elif args.action == "draft-only-off":
            pol.draft_only_mode = False
        elif args.action == "set-cap":
            pol.max_order_fee_usd = float(args.max_fee)
        saved = policy_store.save(pol, from_cli=True)
        _print_json(saved.to_dict())
        return 0

    if args.cmd == "hosting":
        if args.hosting_action == "open-dashboard":
            _print_json(
                open_dashboard_window(
                    port=DEFAULT_DASHBOARD_PORT,
                    state_dir=hosting_state_dir(),
                    prefer_installed_app=bool(getattr(args, "prefer_installed_app", True)),
                )
            )
            return 0
        if args.hosting_action == "install-app":
            _print_json(
                install_local_desktop_app(
                    port=DEFAULT_DASHBOARD_PORT,
                    state_dir=hosting_state_dir(),
                    create_desktop_shortcut=bool(getattr(args, "create_desktop_shortcut", True)),
                )
            )
            return 0
        _print_json(
            handle_hosting_action(
                action=args.hosting_action,
                require_auth=bool(getattr(args, "require_auth", True)),
                state_dir=hosting_state_dir(),
                port=DEFAULT_DASHBOARD_PORT,
            )
        )
        return 0

    if args.cmd == "heartbeat":
        from .heartbeat import inspect_cookie_metadata, load_heartbeat_config, pulse_account_session, save_heartbeat_config

        if args.hb_action == "status":
            cfg = load_heartbeat_config(store.config_dir)
            _print_json({
                **cfg,
                "accounts": {
                    a.alias: {"auth_state": a.auth_state, "cookies": inspect_cookie_metadata(store, a.alias)}
                    for a in store.list_accounts()
                },
            })
            return 0
        if args.hb_action == "pulse":
            cfg = load_heartbeat_config(store.config_dir)
            targets = [args.account] if args.account else [a.alias for a in store.list_accounts()]
            mode = cfg["mode"] if cfg["mode"] != "off" else "http_with_playwright_fallback"
            res = [pulse_account_session(store, al, allow_auto_relogin=cfg.get("allow_auto_relogin", True), mode=mode) for al in targets]
            _print_json({"mode": mode, "results": res, "all_ok": all(r.get("ok") for r in res) if res else True})
            return 0
        if args.hb_action == "configure":
            upd: dict[str, Any] = {}
            if args.mode:
                upd["mode"] = args.mode
                upd["enabled"] = args.mode != "off"
            if args.interval and args.interval > 0:
                upd["interval_seconds"] = args.interval
            if args.idle_timeout and args.idle_timeout > 0:
                upd["idle_timeout_seconds"] = args.idle_timeout
            if args.only_when_active is not None:
                upd["only_when_active"] = bool(args.only_when_active)
            if args.no_auto_relogin:
                upd["allow_auto_relogin"] = False
            _print_json(save_heartbeat_config(upd, store.config_dir))
            return 0

    if args.cmd == "download-convert":
        from .converter import download_and_convert_vault_documents

        inc_filed = not args.returned_only
        inc_ret = not args.filed_only
        if not args.no_download:
            with OneLegalClient(store=store, alias=args.account or None) as client:
                res = download_and_convert_vault_documents(
                    client, vault, policy_store,
                    include_filed=inc_filed, include_returned=inc_ret,
                    download_missing=True, convert_to_markdown=not args.no_convert,
                    case_number=args.case_number, order_ids=args.order_ids or None,
                    engine=args.engine, vlm_model=args.vlm_model, render_dpi=args.dpi,
                    ocr_all_pages=args.ocr_all_pages, save_rendered_pages=not args.no_page_images,
                    overwrite=args.overwrite, limit_docs=args.limit,
                    resource_profile=args.resource_profile,
                )
        else:
            res = download_and_convert_vault_documents(
                None, vault, policy_store,
                include_filed=inc_filed, include_returned=inc_ret,
                download_missing=False, convert_to_markdown=not args.no_convert,
                case_number=args.case_number, order_ids=args.order_ids or None,
                engine=args.engine, vlm_model=args.vlm_model, render_dpi=args.dpi,
                ocr_all_pages=args.ocr_all_pages, save_rendered_pages=not args.no_page_images,
                overwrite=args.overwrite, limit_docs=args.limit,
                resource_profile=args.resource_profile,
            )
        _print_json(res)
        return 0

    if args.cmd == "convert-pdf":
        from .converter import ConversionConfig, convert_pdf_to_markdown

        cfg = ConversionConfig(
            render_dpi=args.dpi, engine=args.engine, vlm_model=args.vlm_model,
            ocr_all_pages=args.ocr_all_pages, save_rendered_pages=not args.no_page_images,
        )
        res = convert_pdf_to_markdown(
            args.pdf_path, args.output_dir, output_filename=args.output_filename,
            config=cfg, overwrite=args.overwrite,
        )
        res.pop("pages", None)
        _print_json(res)
        return 0

    if args.cmd == "verify-markdown":
        from .converter import verify_vault_markdown

        res = verify_vault_markdown(vault, case_number=args.case_number, limit=args.limit)
        _print_json(res)
        return 0 if res.get("ok") else 2

    if args.cmd == "decide":
        from .decisions import decisions_search_documents

        res = decisions_search_documents(
            vault, args.question, keyword_query=args.query,
            case_number=args.case_number, order_id=args.order_id,
            order_status=args.order_status, category=args.category,
            doc_status=args.doc_status, model=args.model, backend=args.backend,
            base_url=args.base_url,
            threshold=args.threshold, max_candidates=args.max_candidates,
            include_negative=args.include_negative,
        )
        _print_json(res)
        return 0

    if args.cmd == "drafts":
        from .wizard import OneLegalOrderWizard

        wiz = OneLegalOrderWizard(store=store, policy_store=policy_store, vault_dir=vault.vault_dir)
        if args.drafts_action == "list":
            with OneLegalClient(store=store, alias=args.account or None) as client:
                _print_json(client.list_drafts(all_contacts=bool(args.all_contacts)))
            return 0
        if args.drafts_action == "inspect":
            _print_json(wiz.update_draft(draft_id=args.draft_id, account=args.account or None, mode="inspect", dry_run=False, headless=bool(args.headless)))
            return 0
        if args.drafts_action == "delete":
            _print_json(wiz.delete_draft(draft_id=args.draft_id, account=args.account or None, dry_run=not bool(args.confirm), confirm_delete=bool(args.confirm)))
            return 0

    if args.cmd == "dashboard":
        srv = OneLegalDashboardServer(
            host=args.host,
            port=args.port,
            store=store,
            vault=vault,
            policy_store=policy_store,
            rule_store=rule_store,
        )
        print(f"Roshi's One Legal Dashboard ready at {CANONICAL_URL} (internal bind {args.host}:{args.port})")
        srv.start(background=False)
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
