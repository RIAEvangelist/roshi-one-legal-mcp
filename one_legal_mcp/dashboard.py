"""Local Court-Clerk Sanctuary Dashboard & REST/SSE Daemon (`https://roshi.onelegal.local`).

Features:
  - Blocking Account Access Setup modal whenever no One Legal account is configured yet
    (explaining local DPAPI/0600 encryption, offering Credential login + Verify OR
    one-click Interactive Browser SSO/MFA sign-in, plus Draft-Only Safety toggle)
  - Live Docket & Orders table, Matters view, Watch Alert feed, Accounts & Policy manager,
    one-click Sync button, and Connect AI Hosts snippets (Hermes, Antigravity, Codex, Claude, CLI)

SECURITY CONTRACT:
  - Binds strictly to `127.0.0.1` by default.
  - If bound to any non-loopback address, requires `Authorization: Bearer <ONE_LEGAL_MCP_TOKEN>`.
  - Never returns raw passwords, session cookies, or full credit card numbers.
"""

from __future__ import annotations

import base64
import json
import os
import queue
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from . import CANONICAL_HOSTNAME, CANONICAL_URL, DEFAULT_DASHBOARD_PORT, SERVICE_ID, SERVICE_NAME, __version__
from .auth import AccountStore
from .client import OneLegalClient
from .crypto import active_crypto_backend
from .converter import converter_doctor, download_and_convert_vault_documents, verify_vault_markdown
from .decisions import (
    decisions_search_documents,
    discover_local_decision_models,
    stream_decisions_search_documents,
)
from .enrichment import enrich_vault_orders_and_docs, summarize_document_with_local_llm
from .heartbeat import SessionHeartbeatWorker
from .sanctuary_ui import render_sanctuary_html
from .desktop_app import (
    APP_CANONICAL_URL,
    APP_NAME,
    SERVICE_WORKER_JS,
    build_manifest_json,
    dismiss_app_install_prompt,
    get_app_status,
    install_local_desktop_app,
    open_dashboard_window,
    render_app_install_widget,
)
from .hosting import (
    get_effective_bearer_token,
    get_hosting_info,
    handle_hosting_action,
    is_loopback_request,
    load_hosting_config,
    reveal_bearer_token,
    set_hosting_mode,
    verify_bearer_token,
)
from .policy import PolicyStore
from .roshi_ecosystem import ecosystem_status, register_with_server_manager
from .setup_window import render_standalone_setup_html
from .vault import DocketVault
from .watcher import WatchRuleStore, sync_and_evaluate_watches

_ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"


def _logo_data_uri() -> str:
    logo = _ASSETS_DIR / "logo.png"
    if not logo.exists():
        return ""
    b64 = base64.b64encode(logo.read_bytes()).decode("ascii")
    return f"data:image/png;base64,{b64}"


def render_dashboard_html(port: int = DEFAULT_DASHBOARD_PORT) -> str:
    """Render the Court Clerk Sanctuary dashboard HTML (delegates to `sanctuary_ui`)."""
    _ = port
    return render_sanctuary_html(
        logo_uri=_logo_data_uri(),
        crypto_desc=active_crypto_backend(),
    )


class OneLegalDashboardServer:
    """Thread-safe localhost HTTP + SSE dashboard daemon."""

    def __init__(
        self,
        *,
        host: str = "127.0.0.1",
        port: int = DEFAULT_DASHBOARD_PORT,
        store: AccountStore | None = None,
        vault: DocketVault | None = None,
        policy_store: PolicyStore | None = None,
        rule_store: WatchRuleStore | None = None,
        bearer_token: str = "",
    ) -> None:
        self.host = host
        self.port = int(port)
        self.store = store or AccountStore()
        self.vault = vault or DocketVault()
        self.policy_store = policy_store or PolicyStore(self.store.config_dir)
        self.rule_store = rule_store or WatchRuleStore(self.store.config_dir)
        self.bearer_token = bearer_token or os.environ.get("ONE_LEGAL_MCP_TOKEN", "")
        if self.host not in ("127.0.0.1", "localhost", "::1") and not self.bearer_token:
            raise ValueError(
                "Binding Roshi's One Legal dashboard to a non-loopback address requires "
                "ONE_LEGAL_MCP_TOKEN (Bearer authentication)."
            )
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.heartbeat = SessionHeartbeatWorker(self.store)
        self._conv_lock = threading.Lock()
        self._conv_state: dict[str, Any] = {"status": "idle"}
        self._conv_thread: threading.Thread | None = None
        self._conv_cancel = threading.Event()
        self._sse_lock = threading.Lock()
        self._sse_clients: list[queue.Queue[str]] = []
        self._sse_shutdown = threading.Event()

    def broadcast_event(self, payload: dict[str, Any]) -> None:
        """Push a real-time JSON event to every connected `/api/v1/stream` SSE subscriber."""
        encoded = f"data: {json.dumps(payload, default=str)}\n\n"
        with self._sse_lock:
            dead: list[queue.Queue[str]] = []
            for q in self._sse_clients:
                try:
                    q.put_nowait(encoded)
                except queue.Full:
                    dead.append(q)
            for q in dead:
                try:
                    self._sse_clients.remove(q)
                except ValueError:
                    pass

    @property
    def is_running(self) -> bool:
        return self._httpd is not None and self._thread is not None and self._thread.is_alive()

    def _make_handler(self) -> type[BaseHTTPRequestHandler]:
        srv = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def _check_auth(self) -> bool:
                is_local = is_loopback_request(self.client_address[0], self.headers)
                h_cfg = load_hosting_config(srv.store.config_dir)
                if not is_local:
                    if h_cfg["mode"] != "intranet":
                        self._send_json(
                            {"error": "Service is in local_only mode; LAN access is disabled."},
                            status=HTTPStatus.FORBIDDEN,
                        )
                        return False
                    if h_cfg.get("require_auth", True):
                        expected = get_effective_bearer_token(srv.store.config_dir, srv.bearer_token)
                        if not verify_bearer_token(self.headers.get("Authorization", ""), expected):
                            self._send_json(
                                {"error": "unauthorized"},
                                status=HTTPStatus.UNAUTHORIZED,
                                extra_headers={"WWW-Authenticate": "Bearer"},
                            )
                            return False
                    return True
                if not srv.bearer_token:
                    return True
                if verify_bearer_token(self.headers.get("Authorization", ""), srv.bearer_token):
                    return True
                self._send_json(
                    {"error": "unauthorized"},
                    status=HTTPStatus.UNAUTHORIZED,
                    extra_headers={"WWW-Authenticate": "Bearer"},
                )
                return False

            def _send_json(
                self,
                payload: Any,
                status: int = HTTPStatus.OK,
                extra_headers: dict[str, str] | None = None,
            ) -> None:
                body = json.dumps(payload, default=str).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                if extra_headers:
                    for k, v in extra_headers.items():
                        self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def _read_json_body(self) -> dict[str, Any]:
                length = int(self.headers.get("Content-Length") or "0")
                raw = self.rfile.read(min(length, 65536)).decode("utf-8") if length > 0 else "{}"
                return json.loads(raw or "{}")

            def do_GET(self) -> None:
                parsed = urlparse(self.path)
                path = parsed.path
                qs = parse_qs(parsed.query)

                if path in ("/api/v1/health", "/health"):
                    self._send_json(
                        {
                            "status": "ok",
                            "service": SERVICE_ID,
                            "name": SERVICE_NAME,
                            "version": __version__,
                            "url": CANONICAL_URL,
                            "hostname": CANONICAL_HOSTNAME,
                            "port": srv.port,
                        }
                    )
                    return

                if not self._check_auth():
                    return

                if (
                    path not in ("/api/v1/heartbeat", "/api/v1/events", "/api/v1/stream", "/sw.js", "/manifest.webmanifest", "/favicon.ico")
                    and not path.startswith("/assets/")
                ):
                    srv.heartbeat.touch_activity(f"GET {path}")

                if path == "/":
                    html_doc = render_dashboard_html(srv.port).encode("utf-8")
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(html_doc)))
                    self.end_headers()
                    self.wfile.write(html_doc)
                    return

                if path == "/setup":
                    reason = (qs.get("reason") or ["account"])[0]
                    alias = (qs.get("account") or [srv.store.get_default_alias()])[0]
                    email = ""
                    err_msg = ""
                    try:
                        prof = srv.store.get_account(alias)
                        email = prof.email
                        if prof.auth_state == "credentials_invalid":
                            reason = "reauth"
                            err_msg = prof.last_auth_error
                    except Exception:
                        pass
                    setup_doc = render_standalone_setup_html(
                        reason=reason,
                        account=alias,
                        email=email,
                        error_message=err_msg,
                    ).encode("utf-8")
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(setup_doc)))
                    self.end_headers()
                    self.wfile.write(setup_doc)
                    return

                if path == "/manifest.webmanifest":
                    manifest_bytes = json.dumps(build_manifest_json(), indent=2).encode("utf-8")
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "application/manifest+json; charset=utf-8")
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Content-Length", str(len(manifest_bytes)))
                    self.end_headers()
                    self.wfile.write(manifest_bytes)
                    return

                if path == "/sw.js":
                    sw_bytes = SERVICE_WORKER_JS.encode("utf-8")
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "application/javascript; charset=utf-8")
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Service-Worker-Allowed", "/")
                    self.send_header("Content-Length", str(len(sw_bytes)))
                    self.end_headers()
                    self.wfile.write(sw_bytes)
                    return

                if path == "/api/v1/app/status":
                    self._send_json(get_app_status(state_dir=srv.store.config_dir))
                    return

                if path.startswith("/assets/"):
                    fname = Path(path).name
                    if fname in ("logo.png", "mokugyo.png", "mokugyo-mallet.png", "roshi-one-legal-mcp-header.png"):
                        asset_path = _ASSETS_DIR / fname
                        if asset_path.exists():
                            data = asset_path.read_bytes()
                            self.send_response(HTTPStatus.OK)
                            self.send_header("Content-Type", "image/png")
                            self.send_header("Cache-Control", "public, max-age=3600")
                            self.send_header("Content-Length", str(len(data)))
                            self.end_headers()
                            self.wfile.write(data)
                            return
                    self._send_json({"error": "asset_not_found"}, status=HTTPStatus.NOT_FOUND)
                    return

                if path == "/api/v1/hosting":
                    want_reveal = (qs.get("reveal_token") or ["0"])[0].strip().lower() in ("1", "true", "yes")
                    if want_reveal:
                        try:
                            info = reveal_bearer_token(
                                srv.store.config_dir,
                                client_ip=self.client_address[0],
                                headers=self.headers,
                                port=srv.port,
                            )
                            self._send_json(info)
                        except PermissionError as exc:
                            self._send_json({"error": str(exc)}, status=HTTPStatus.FORBIDDEN)
                        return
                    self._send_json(get_hosting_info(srv.store.config_dir, port=srv.port))
                    return

                if path == "/api/v1/summary":
                    pol = srv.policy_store.load()
                    accounts = [a.safe_dict() for a in srv.store.list_accounts()]
                    self._send_json(
                        {
                            "service": SERVICE_ID,
                            "version": __version__,
                            "account_setup_required": len(accounts) == 0,
                            "accounts": accounts,
                            "vault_stats": srv.vault.stats(),
                            "watch_rules": [r.to_dict() for r in srv.rule_store.list_rules()],
                            "policy": pol.to_dict(),
                            "ecosystem": ecosystem_status(),
                        }
                    )
                    return

                if path == "/api/v1/orders":
                    limit = int((qs.get("limit") or ["100"])[0])
                    status = (qs.get("status") or [""])[0]
                    case_no = (qs.get("case_number") or [""])[0]
                    pol = srv.policy_store.load()
                    orders = [
                        pol.redact_obj(o)
                        for o in srv.vault.list_orders(status=status, case_number=case_no, limit=limit)
                        if not pol.is_ignored(
                            account=o.get("account_alias", ""),
                            case_number=o.get("case_number", ""),
                            matter_number=o.get("matter_billing_code", ""),
                            order_id=o.get("order_id", ""),
                        )
                    ]
                    self._send_json({"orders": orders})
                    return

                if path.startswith("/api/v1/orders/"):
                    oid = path.split("/")[-1]
                    pol = srv.policy_store.load()
                    bundle = srv.vault.get_order_bundle(oid)
                    if not bundle or pol.is_ignored(
                        order_id=oid,
                        case_number=bundle.get("case_number", ""),
                        matter_number=bundle.get("matter_billing_code", ""),
                    ):
                        self._send_json({"error": "order_not_found"}, status=HTTPStatus.NOT_FOUND)
                        return
                    self._send_json(pol.redact_obj(bundle))
                    return

                if path == "/api/v1/heartbeat":
                    self._send_json(srv.heartbeat.status())
                    return

                if path == "/api/v1/convert/status":
                    with srv._conv_lock:
                        snap = dict(srv._conv_state)
                    snap["doctor"] = converter_doctor()
                    self._send_json(snap)
                    return

                if path == "/api/v1/decisions/models":
                    self._send_json(discover_local_decision_models())
                    return

                if path.startswith("/api/v1/documents/") and path.endswith("/pages"):
                    parts = path.strip("/").split("/")
                    if len(parts) == 5:
                        did = parts[3]
                        rec = srv.vault.get_document_record(did)
                        pol = srv.policy_store.load()
                        if not rec or pol.is_ignored(
                            account=rec.get("account_alias", ""),
                            case_number=rec.get("case_number", ""),
                            matter_number=rec.get("matter_billing_code", ""),
                            order_id=rec.get("order_id", ""),
                        ):
                            self._send_json({"error": "document_not_found"}, status=HTTPStatus.NOT_FOUND)
                            return
                        pages = [pol.redact_obj(p) for p in srv.vault.list_document_pages(did, order_id=str(rec.get("order_id") or ""))]
                        self._send_json({"doc_id": did, "order_id": rec.get("order_id"), "pages": pages})
                        return

                if path.startswith("/api/v1/documents/") and path.endswith("/image"):
                    parts = path.strip("/").split("/")
                    if len(parts) == 7 and parts[4] == "pages":
                        did = parts[3]
                        try:
                            pg_num = int(parts[5])
                        except ValueError:
                            self._send_json({"error": "invalid_page_number"}, status=HTTPStatus.BAD_REQUEST)
                            return
                        rec = srv.vault.get_document_record(did)
                        pol = srv.policy_store.load()
                        if not rec or pol.is_ignored(
                            account=rec.get("account_alias", ""),
                            case_number=rec.get("case_number", ""),
                            matter_number=rec.get("matter_billing_code", ""),
                            order_id=rec.get("order_id", ""),
                        ):
                            self._send_json({"error": "document_not_found"}, status=HTTPStatus.NOT_FOUND)
                            return
                        pages = srv.vault.list_document_pages(did, order_id=str(rec.get("order_id") or ""))
                        hit = next((p for p in pages if int(p.get("page_number") or 0) == pg_num), None)
                        vault_root = srv.vault.vault_dir.resolve()
                        raw_png = str((hit or {}).get("rendered_png_path") or "")
                        data: bytes | None = None
                        if raw_png:
                            png_path = Path(raw_png).resolve()
                            try:
                                png_path.relative_to(vault_root)
                            except ValueError:
                                self._send_json({"error": "forbidden_path"}, status=HTTPStatus.FORBIDDEN)
                                return
                            if png_path.is_file():
                                data = png_path.read_bytes()
                        # On-demand single-page PyMuPDF render fallback so PDF-first view works for 100% of vaulted PDFs
                        if data is None and pg_num >= 1:
                            raw_pdf = str(rec.get("local_path") or "")
                            if raw_pdf:
                                pdf_path = Path(raw_pdf).resolve()
                                try:
                                    pdf_path.relative_to(vault_root)
                                except ValueError:
                                    self._send_json({"error": "forbidden_path"}, status=HTTPStatus.FORBIDDEN)
                                    return
                                if pdf_path.is_file():
                                    try:
                                        import fitz  # type: ignore

                                        with fitz.open(str(pdf_path)) as doc_pdf:
                                            if 1 <= pg_num <= len(doc_pdf):
                                                pg = doc_pdf[pg_num - 1]
                                                scale = min(150.0 / 72.0, 1600.0 / max(1.0, float(pg.rect.width)))
                                                pix = pg.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
                                                data = pix.tobytes("png")
                                    except Exception:
                                        data = None
                        if data is None:
                            self._send_json({"error": "page_image_not_found"}, status=HTTPStatus.NOT_FOUND)
                            return
                        self.send_response(HTTPStatus.OK)
                        self.send_header("Content-Type", "image/png")
                        self.send_header("Content-Length", str(len(data)))
                        self.send_header("Cache-Control", "private, max-age=3600")
                        self.end_headers()
                        self.wfile.write(data)
                        return

                if path.startswith("/api/v1/documents/") and (path.endswith("/markdown") or path.endswith("/pdf")):
                    parts = path.strip("/").split("/")
                    if len(parts) == 5:
                        did = parts[3]
                        kind = parts[4]
                        rec = srv.vault.get_document_record(did)
                        pol = srv.policy_store.load()
                        if not rec or pol.is_ignored(
                            account=rec.get("account_alias", ""),
                            case_number=rec.get("case_number", ""),
                            matter_number=rec.get("matter_billing_code", ""),
                            order_id=rec.get("order_id", ""),
                        ):
                            self._send_json({"error": "document_not_found"}, status=HTTPStatus.NOT_FOUND)
                            return
                        fpath = Path(rec.get("markdown_path") or "") if kind == "markdown" else Path(rec.get("local_path") or "")
                        if not fpath.is_file():
                            self._send_json({"error": f"{kind}_not_available"}, status=HTTPStatus.NOT_FOUND)
                            return
                        raw = fpath.read_bytes()
                        if kind == "markdown":
                            raw = pol.redact_text(raw.decode("utf-8", errors="replace")).encode("utf-8")
                            ctype = "text/markdown; charset=utf-8"
                        else:
                            ctype = "application/pdf"
                        self.send_response(HTTPStatus.OK)
                        self.send_header("Content-Type", ctype)
                        self.send_header("Content-Length", str(len(raw)))
                        self.send_header("Cache-Control", "no-store")
                        self.end_headers()
                        self.wfile.write(raw)
                        return

                if path == "/api/v1/matters":
                    limit = int((qs.get("limit") or ["100"])[0])
                    self._send_json({"matters": srv.vault.list_matters(limit=limit)})
                    return

                if path == "/api/v1/events":
                    limit = int((qs.get("limit") or ["50"])[0])
                    self._send_json({"events": srv.vault.list_watch_events(limit=limit)})
                    return

                if path == "/api/v1/stream":
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Connection", "keep-alive")
                    self.send_header("X-Accel-Buffering", "no")
                    self.end_headers()
                    q_sub: queue.Queue[str] = queue.Queue(maxsize=64)
                    with srv._sse_lock:
                        srv._sse_clients.append(q_sub)
                    try:
                        hello = json.dumps(
                            {
                                "type": "heartbeat",
                                "stats": srv.vault.stats(),
                                "heartbeat": srv.heartbeat.status(),
                            },
                            default=str,
                        )
                        self.wfile.write(f"data: {hello}\n\n".encode("utf-8"))
                        self.wfile.flush()
                        with srv._conv_lock:
                            if srv._conv_state.get("status") == "running":
                                cp = json.dumps({"type": "convert_progress", "state": srv._conv_state}, default=str)
                                self.wfile.write(f"data: {cp}\n\n".encode("utf-8"))
                                self.wfile.flush()
                        while not srv._sse_shutdown.is_set():
                            try:
                                chunk = q_sub.get(timeout=20.0)
                                self.wfile.write(chunk.encode("utf-8"))
                                self.wfile.flush()
                            except queue.Empty:
                                hb_msg = json.dumps(
                                    {"type": "heartbeat", "heartbeat": srv.heartbeat.status()},
                                    default=str,
                                )
                                self.wfile.write(f"data: {hb_msg}\n\n".encode("utf-8"))
                                self.wfile.flush()
                    except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                        pass
                    finally:
                        with srv._sse_lock:
                            try:
                                srv._sse_clients.remove(q_sub)
                            except ValueError:
                                pass
                    return

                self._send_json({"error": "not_found"}, status=HTTPStatus.NOT_FOUND)

            def do_POST(self) -> None:
                parsed = urlparse(self.path)
                if not self._check_auth():
                    return
                if parsed.path != "/api/v1/heartbeat":
                    srv.heartbeat.touch_activity(f"POST {parsed.path}")
                if parsed.path == "/api/v1/hosting":
                    try:
                        body = self._read_json_body()
                        action = str(body.get("action") or "").strip().lower().replace("-", "_")
                        want_reveal = action == "reveal_token" or bool(body.get("reveal_token", False))
                        if want_reveal:
                            try:
                                info = reveal_bearer_token(
                                    srv.store.config_dir,
                                    client_ip=self.client_address[0],
                                    headers=self.headers,
                                    port=srv.port,
                                )
                                self._send_json(info)
                            except PermissionError as exc:
                                self._send_json({"error": str(exc)}, status=HTTPStatus.FORBIDDEN)
                            return
                        if action:
                            res = handle_hosting_action(
                                action=action,
                                require_auth=bool(body.get("require_auth", True)),
                                state_dir=srv.store.config_dir,
                                port=srv.port,
                            )
                        elif "mode" in body:
                            res = set_hosting_mode(
                                mode=str(body.get("mode") or "local_only"),
                                require_auth=bool(body.get("require_auth", True)),
                                rotate_token=bool(body.get("rotate_token", False)),
                                state_dir=srv.store.config_dir,
                                port=srv.port,
                            )
                        elif body.get("rotate_token"):
                            res = handle_hosting_action(
                                action="rotate_token",
                                require_auth=bool(body.get("require_auth", True)),
                                state_dir=srv.store.config_dir,
                                port=srv.port,
                            )
                        else:
                            res = get_hosting_info(srv.store.config_dir, port=srv.port)
                        self._send_json(res)
                    except ValueError as exc:
                        self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                    except Exception as exc:
                        self._send_json({"error": str(exc)}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
                    return

                if parsed.path == "/api/v1/accounts":
                    try:
                        body = self._read_json_body()
                        alias = str(body.get("account") or "default").strip()
                        email = str(body.get("email") or "").strip()
                        password = str(body.get("password") or "")
                        verify_login = bool(body.get("verify_login", False))
                        draft_only = body.get("draft_only_mode")

                        prof = srv.store.save_credentials(alias, email, password)
                        srv.store.set_default_alias(prof.alias)

                        if isinstance(draft_only, bool):
                            pol = srv.policy_store.load()
                            if not pol.locked:
                                pol.draft_only_mode = draft_only
                                srv.policy_store.save(pol, from_cli=False)

                        resp_payload: dict[str, Any] = {
                            "status": "credentials_stored",
                            "crypto_scheme": prof.crypto_scheme,
                            "account": prof.safe_dict(),
                        }
                        if verify_login:
                            try:
                                resp_payload["login"] = srv.store.login_via_browser(
                                    prof.alias,
                                    headless=True,
                                    use_stored_credentials=True,
                                )
                                with OneLegalClient(store=srv.store, alias=prof.alias, auto_refresh=False) as client:
                                    resp_payload["verified"] = client.verify_session()
                                resp_payload["account"] = srv.store.get_account(prof.alias).safe_dict()
                            except Exception as exc:
                                srv.store.mark_auth_state(prof.alias, "credentials_invalid", str(exc))
                                resp_payload["verification_error"] = str(exc)
                                resp_payload["account"] = srv.store.get_account(prof.alias).safe_dict()

                        self._send_json(resp_payload)
                    except Exception as exc:
                        self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                    return

                if parsed.path == "/api/v1/accounts/connect-browser":
                    try:
                        body = self._read_json_body()
                        alias = str(body.get("account") or "default").strip()
                        login_res = srv.store.login_via_browser(alias, headless=False, use_stored_credentials=False)
                        srv.store.set_default_alias(alias)
                        with OneLegalClient(store=srv.store, alias=alias, auto_refresh=False) as client:
                            ver = client.verify_session()
                        self._send_json(
                            {
                                "status": "authenticated",
                                "login": login_res,
                                "verified": ver,
                                "account": srv.store.get_account(alias).safe_dict(),
                            }
                        )
                    except Exception as exc:
                        self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                    return

                if parsed.path == "/api/v1/app/install":
                    if not is_loopback_request(self.client_address[0], self.headers):
                        self._send_json(
                            {"error": "Desktop app installation is strictly restricted to loopback (local machine) requests."},
                            status=HTTPStatus.FORBIDDEN,
                        )
                        return
                    try:
                        body = self._read_json_body()
                        create_desktop = bool(body.get("create_desktop_shortcut", True))
                        res = install_local_desktop_app(
                            port=srv.port,
                            state_dir=srv.store.config_dir,
                            create_desktop_shortcut=create_desktop,
                        )
                        self._send_json(res)
                    except Exception as exc:
                        self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                    return

                if parsed.path == "/api/v1/app/dismiss-install":
                    if not is_loopback_request(self.client_address[0], self.headers):
                        self._send_json(
                            {"error": "Dismissing the local app install prompt is strictly restricted to loopback requests."},
                            status=HTTPStatus.FORBIDDEN,
                        )
                        return
                    try:
                        res = dismiss_app_install_prompt(state_dir=srv.store.config_dir)
                        self._send_json(res)
                    except Exception as exc:
                        self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                    return

                if parsed.path == "/api/v1/app/open":
                    if not is_loopback_request(self.client_address[0], self.headers):
                        self._send_json(
                            {"error": "Opening a local desktop window is strictly restricted to loopback requests."},
                            status=HTTPStatus.FORBIDDEN,
                        )
                        return
                    try:
                        body = self._read_json_body()
                        prefer_installed = bool(body.get("prefer_installed_app", True))
                        res = open_dashboard_window(
                            port=srv.port,
                            state_dir=srv.store.config_dir,
                            ensure_running_fn=lambda: True,
                            allow_daemon_delegation=False,
                            prefer_installed_app=prefer_installed,
                        )
                        self._send_json(res)
                    except Exception as exc:
                        self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                    return

                if parsed.path == "/api/v1/setup/launch":
                    try:
                        from .setup_window import spawn_standalone_setup_window

                        body = self._read_json_body()
                        reason = str(body.get("reason") or "account").strip()
                        alias = str(body.get("account") or srv.store.get_default_alias()).strip()
                        ok_app, method, app_url = spawn_standalone_setup_window(
                            reason=reason,
                            account=alias,
                            config_dir=srv.store.config_dir,
                            port=srv.port,
                            prefer_https=False,
                        )
                        self._send_json(
                            {
                                "opened": ok_app,
                                "launch_method": method,
                                "url": app_url,
                                "reason": reason,
                                "account": alias,
                            },
                            status=HTTPStatus.OK if ok_app else HTTPStatus.INTERNAL_SERVER_ERROR,
                        )
                    except Exception as exc:
                        self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                    return

                if parsed.path == "/api/v1/heartbeat":
                    try:
                        body = self._read_json_body()
                        act = str(body.get("action") or "status").strip().lower().replace("-", "_")
                        if act == "pulse":
                            res = srv.heartbeat.pulse_now(account=str(body.get("account") or ""))
                        elif act == "configure":
                            res = srv.heartbeat.configure(body)
                        elif act == "start":
                            res = srv.heartbeat.configure({"enabled": True})
                        elif act == "stop":
                            srv.heartbeat.stop()
                            res = srv.heartbeat.status()
                        else:
                            res = srv.heartbeat.status()
                        self._send_json(res)
                    except Exception as exc:
                        self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                    return

                if parsed.path == "/api/v1/convert/stop":
                    srv._conv_cancel.set()
                    with srv._conv_lock:
                        st = dict(srv._conv_state)
                        st["cancel_requested"] = True
                    self._send_json(st)
                    return

                if parsed.path == "/api/v1/convert/start":
                    with srv._conv_lock:
                        if srv._conv_thread is not None and srv._conv_thread.is_alive():
                            self._send_json(dict(srv._conv_state))
                            return
                        body = self._read_json_body()
                        srv._conv_cancel.clear()
                        rprof = str(body.get("resource_profile") or "balanced").strip().lower()
                        srv._conv_state = {"status": "running", "resource_profile": rprof, "processed": 0, "total_target_docs": 0, "current_doc": "Starting..."}

                        def _run_job() -> None:
                            def _cb(st: dict[str, Any]) -> None:
                                with srv._conv_lock:
                                    srv._conv_state = st
                                srv.broadcast_event({"type": "convert_progress", "state": st})

                            try:
                                dl_miss = bool(body.get("download_missing", True))
                                if dl_miss:
                                    with OneLegalClient(store=srv.store, alias=str(body.get("account") or "").strip() or None) as client:
                                        final = download_and_convert_vault_documents(
                                            client, srv.vault, srv.policy_store,
                                            include_filed=bool(body.get("include_filed", True)),
                                            include_returned=bool(body.get("include_returned", True)),
                                            download_missing=True,
                                            convert_to_markdown=bool(body.get("convert_to_markdown", True)),
                                            case_number=str(body.get("case_number") or ""),
                                            engine=str(body.get("engine") or "hybrid"),
                                            vlm_model=str(body.get("vlm_model") or ""),
                                            render_dpi=int(body.get("render_dpi") or 160),
                                            ocr_all_pages=bool(body.get("ocr_all_pages", False)),
                                            overwrite=bool(body.get("overwrite", False)),
                                            limit_docs=int(body.get("limit_docs") or 0),
                                            resource_profile=rprof,
                                            cancel_event=srv._conv_cancel,
                                            progress_cb=_cb,
                                        )
                                else:
                                    final = download_and_convert_vault_documents(
                                        None, srv.vault, srv.policy_store,
                                        include_filed=bool(body.get("include_filed", True)),
                                        include_returned=bool(body.get("include_returned", True)),
                                        download_missing=False,
                                        convert_to_markdown=True,
                                        case_number=str(body.get("case_number") or ""),
                                        engine=str(body.get("engine") or "hybrid"),
                                        vlm_model=str(body.get("vlm_model") or ""),
                                        render_dpi=int(body.get("render_dpi") or 160),
                                        ocr_all_pages=bool(body.get("ocr_all_pages", False)),
                                        overwrite=bool(body.get("overwrite", False)),
                                        limit_docs=int(body.get("limit_docs") or 0),
                                        resource_profile=rprof,
                                        cancel_event=srv._conv_cancel,
                                        progress_cb=_cb,
                                    )
                                with srv._conv_lock:
                                    srv._conv_state = final
                                srv.broadcast_event({"type": "convert_progress", "state": final})
                            except Exception as exc:
                                err_st = {"status": "error", "error": str(exc)}
                                with srv._conv_lock:
                                    srv._conv_state = err_st
                                srv.broadcast_event({"type": "convert_progress", "state": err_st})

                        srv._conv_thread = threading.Thread(target=_run_job, name="one-legal-bulk-convert", daemon=True)
                        srv._conv_thread.start()
                    self._send_json(dict(srv._conv_state))
                    return

                if parsed.path == "/api/v1/convert/verify":
                    try:
                        body = self._read_json_body()
                        self._send_json(verify_vault_markdown(srv.vault, case_number=str(body.get("case_number") or ""), limit=int(body.get("limit") or 0)))
                    except Exception as exc:
                        self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                    return

                if parsed.path == "/api/v1/enrich":
                    try:
                        body = self._read_json_body()
                        res = enrich_vault_orders_and_docs(
                            srv.vault,
                            order_id=str(body.get("order_id") or ""),
                            overwrite_ai_summaries=bool(body.get("overwrite_ai_summaries", False)),
                        )
                        srv.broadcast_event({"type": "docket_updated", "message": f"Refreshed EFM clerk notes & summaries ({res['orders_updated']} orders)."})
                        self._send_json(res)
                    except Exception as exc:
                        self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                    return

                if parsed.path.startswith("/api/v1/documents/") and parsed.path.endswith("/summarize"):
                    parts = parsed.path.strip("/").split("/")
                    if len(parts) == 5:
                        did = parts[3]
                        try:
                            rec = srv.vault.get_document_record(did)
                            pol = srv.policy_store.load()
                            if not rec or pol.is_ignored(
                                account=rec.get("account_alias", ""),
                                case_number=rec.get("case_number", ""),
                                matter_number=rec.get("matter_billing_code", ""),
                                order_id=rec.get("order_id", ""),
                            ):
                                self._send_json({"error": "document_not_found"}, status=HTTPStatus.NOT_FOUND)
                                return
                            body = self._read_json_body()
                            res = summarize_document_with_local_llm(
                                srv.vault,
                                did,
                                model=str(body.get("model") or ""),
                                base_url=str(body.get("base_url") or ""),
                            )
                            if res.get("summary_text"):
                                res["summary_text"] = pol.redact_text(str(res["summary_text"]))
                            if res.get("status") == "ok":
                                srv.broadcast_event(
                                    {
                                        "type": "summary_updated",
                                        "doc_id": did,
                                        "summary_text": res["summary_text"],
                                        "summary_source": res["summary_source"],
                                    }
                                )
                            self._send_json(res)
                        except Exception as exc:
                            self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                        return

                if parsed.path == "/api/v1/decisions/search/stream":
                    try:
                        body = self._read_json_body()
                        pol = srv.policy_store.load()
                    except Exception as exc:
                        self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                        return
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("X-Accel-Buffering", "no")
                    self.end_headers()
                    cancel_ev = threading.Event()
                    try:
                        for ev in stream_decisions_search_documents(
                            srv.vault,
                            str(body.get("question") or ""),
                            keyword_query=str(body.get("keyword_query") or ""),
                            criteria=body.get("criteria") if isinstance(body.get("criteria"), dict) else None,
                            case_number=str(body.get("case_number") or ""),
                            order_id=str(body.get("order_id") or ""),
                            order_status=str(body.get("order_status") or ""),
                            category=str(body.get("category") or ""),
                            doc_status=str(body.get("doc_status") or ""),
                            model=str(body.get("model") or ""),
                            llm_model=str(body.get("llm_model") or ""),
                            backend=str(body.get("backend") or "auto"),
                            base_url=str(body.get("base_url") or ""),
                            fuzzy_expand=bool(body.get("fuzzy_expand", True)),
                            synthesize=bool(body.get("synthesize", True)),
                            threshold=float(body.get("threshold", 0.5)),
                            max_candidates=int(body.get("max_candidates", 35)),
                            include_negative=bool(body.get("include_negative", False)),
                            cancel_event=cancel_ev,
                        ):
                            if ev.get("type") == "hit" and isinstance(ev.get("hit"), dict):
                                h = ev["hit"]
                                if pol.is_ignored(order_id=h.get("order_id", ""), case_number=h.get("case_number", "")):
                                    continue
                                ev = {**ev, "hit": pol.redact_obj(h)}
                            elif ev.get("type") == "synthesis" and isinstance(ev.get("synthesis"), dict):
                                ev = {**ev, "synthesis": pol.redact_obj(ev["synthesis"])}
                            elif ev.get("type") == "done" and isinstance(ev.get("result"), dict):
                                r = dict(ev["result"])
                                r["hits"] = [
                                    pol.redact_obj(h)
                                    for h in r.get("hits") or []
                                    if not pol.is_ignored(order_id=h.get("order_id", ""), case_number=h.get("case_number", ""))
                                ]
                                r["matches_returned"] = len(r["hits"])
                                if r.get("synthesis"):
                                    r["synthesis"] = pol.redact_obj(r["synthesis"])
                                ev = {**ev, "result": r}
                            line = (json.dumps(ev, default=str) + "\n").encode("utf-8")
                            self.wfile.write(line)
                            self.wfile.flush()
                    except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                        cancel_ev.set()
                    except Exception as exc:
                        try:
                            self.wfile.write((json.dumps({"type": "error", "error": str(exc)}) + "\n").encode("utf-8"))
                            self.wfile.flush()
                        except Exception:
                            pass
                    return

                if parsed.path == "/api/v1/decisions/search":
                    try:
                        body = self._read_json_body()
                        pol = srv.policy_store.load()
                        res = decisions_search_documents(
                            srv.vault,
                            str(body.get("question") or ""),
                            keyword_query=str(body.get("keyword_query") or ""),
                            criteria=body.get("criteria") if isinstance(body.get("criteria"), dict) else None,
                            case_number=str(body.get("case_number") or ""),
                            order_id=str(body.get("order_id") or ""),
                            order_status=str(body.get("order_status") or ""),
                            category=str(body.get("category") or ""),
                            doc_status=str(body.get("doc_status") or ""),
                            model=str(body.get("model") or ""),
                            llm_model=str(body.get("llm_model") or ""),
                            backend=str(body.get("backend") or "auto"),
                            base_url=str(body.get("base_url") or ""),
                            fuzzy_expand=bool(body.get("fuzzy_expand", True)),
                            synthesize=bool(body.get("synthesize", True)),
                            threshold=float(body.get("threshold", 0.5)),
                            max_candidates=int(body.get("max_candidates", 25)),
                            include_negative=bool(body.get("include_negative", False)),
                        )
                        res["hits"] = [
                            pol.redact_obj(h)
                            for h in res.get("hits") or []
                            if not pol.is_ignored(order_id=h.get("order_id", ""), case_number=h.get("case_number", ""))
                        ]
                        res["matches_returned"] = len(res["hits"])
                        self._send_json(res)
                    except Exception as exc:
                        self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                    return

                if parsed.path == "/api/v1/sync":
                    try:
                        body = self._read_json_body()
                        alias = str(body.get("account") or "").strip() or None
                        dl_docs = bool(body.get("download_conformed_docs", False))
                        with OneLegalClient(store=srv.store, alias=alias) as client:
                            res = sync_and_evaluate_watches(
                                client,
                                srv.vault,
                                srv.rule_store,
                                srv.policy_store,
                                download_conformed_docs=dl_docs,
                                limit=1000,
                            )
                        try:
                            enrich_vault_orders_and_docs(srv.vault)
                        except Exception:
                            pass
                        srv.broadcast_event(
                            {
                                "type": "docket_updated",
                                "message": f"Synced {res.get('synced_orders', 0)} orders from One Legal.",
                            }
                        )
                        self._send_json(res)
                    except Exception as exc:
                        self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                    return

                self._send_json({"error": "not_found"}, status=HTTPStatus.NOT_FOUND)

        return Handler

    def start(self, *, background: bool = True) -> dict[str, Any]:
        if self.is_running:
            return self.status()
        self._sse_shutdown.clear()
        requested_port = int(self.port)
        from .hosting import LOCAL_HOSTNAME as _LAN_CANON_HOST, get_effective_bearer_token
        from .lan_share import wrap_handler_with_lan_share

        def _lan_state(_h: Any) -> dict[str, Any]:
            hc = load_hosting_config(self.store.config_dir)
            tok = str(get_effective_bearer_token(self.store.config_dir) or hc.get("bearer_token") or "").strip()
            return {
                "intranet_enabled": str(hc.get("mode") or "local_only") == "intranet" or self.host in ("0.0.0.0", "::"),
                "require_auth": bool(hc.get("require_auth", True)),
                "bearer_token": tok,
                "port": int(self.port),
            }

        wrapped_handler = wrap_handler_with_lan_share(
            self._make_handler(),
            service_name="Roshi's One Legal",
            local_hostname=_LAN_CANON_HOST,
            get_state_fn=_lan_state,
        )
        from .lan_share import bind_http_server_with_fallback

        self._httpd, _actual_p, _fell_back = bind_http_server_with_fallback(
            ThreadingHTTPServer, self.host, self.port, wrapped_handler
        )
        self._httpd.daemon_threads = True
        self.port = int(self._httpd.server_address[1])
        h_cfg = load_hosting_config(self.store.config_dir)
        # Never overwrite the live Server Manager reverse-proxy port from ephemeral (port=0) or pytest instances!
        is_ephemeral_or_test = requested_port == 0 or bool(os.environ.get("PYTEST_CURRENT_TEST"))
        if is_ephemeral_or_test:
            reg: dict[str, Any] = {
                "registered": False,
                "skipped_ephemeral": True,
                "port": self.port,
                "url": CANONICAL_URL,
            }
        else:
            reg = register_with_server_manager(
                port=self.port,
                bind_host=self.host,
                expected_exposure=h_cfg["mode"],
                health_url=f"{CANONICAL_URL}/api/v1/health",
            )
        self.heartbeat.start()
        if background:
            self._thread = threading.Thread(
                target=self._httpd.serve_forever,
                name="roshi-onelegal-dashboard",
                daemon=True,
            )
            self._thread.start()
            return {**self.status(), "server_manager": reg}
        try:
            self._httpd.serve_forever()
        except KeyboardInterrupt:
            self.stop()
        return self.status()

    def stop(self) -> dict[str, Any]:
        self._sse_shutdown.set()
        self.broadcast_event({"type": "shutdown"})
        self.heartbeat.stop()
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        return self.status()

    def status(self) -> dict[str, Any]:
        return {
            "running": self.is_running,
            "url": CANONICAL_URL,
            "dashboard_url": CANONICAL_URL,
            "canonical_hostname": CANONICAL_HOSTNAME,
            "host": self.host,
            "port": self.port,
            "auth_required": bool(self.bearer_token),
        }


_DASHBOARD_SINGLETON: OneLegalDashboardServer | None = None


def get_dashboard_singleton(
    *,
    host: str = "127.0.0.1",
    port: int = DEFAULT_DASHBOARD_PORT,
) -> OneLegalDashboardServer:
    global _DASHBOARD_SINGLETON
    if _DASHBOARD_SINGLETON is None:
        _DASHBOARD_SINGLETON = OneLegalDashboardServer(host=host, port=port)
    return _DASHBOARD_SINGLETON
