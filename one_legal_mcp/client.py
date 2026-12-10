"""Direct HTTP/JSON client for One Legal (`platform.onelegal.com` MVC + Matters/Downloads BFF).

Architecture grounded in live portal analysis:
  - Identity: `POST /Proxy/Info`, `GET /PlatformUi/GetUiConfigs`, `POST /ConciergeHeader/Info`
  - Orders JSON: `POST /MattersOrderStatus/GetSearchResults`
  - Order Details & Docs: `GET /OrderStatus/Details/{id}`, `GET /Document/Index/{docId}`,
    `GET /Document/DownloadAll/{id}`, `GET /OrderReceipt/Index/{receiptId}`,
    `POST /OrderStatus/RetrieveInvoicePdf`
  - Drafts JSON: `GET /Drafts/GetDraftListItems`
  - Case Portfolio: `GET /CasePortfolio`, `GET /Autocomplete/ServerFiltering_GetCases`
  - Matters & Downloads BFF (`OlPlatformBffUrlBase`, default `https://prod-s2-ol-platform-bff.onelegal.com/api/v1`):
    `/Matter/MatterSearch`, `/Matter/MatterById`, `/Matter/MatterCaseSummaryList`,
    `/Matter/MatterContactsForCustomer`, `/Matter/MatterCaseCourtsForCustomer`,
    `/Matter/{id}/BillingSummary`, `/Matter/{id}/Invoices`, `/Matter/{id}/CaseNumbers`,
    `/DownloadJobProxy/SearchJobs`
  - Billing Center Kendo grids: `/BillingCenter/*Grid_ReadAsync`
  - Court & Filing Lookup APIs: `/CourtInfo/*`, `/SheriffInfo/*`, `/JtiOrderCase/*`,
    `/CourtesyCopy/*`, `/OrderInfo/*`, `/JtiOrderDocumentAdd/*`, `/Autocomplete/*`

CONCURRENCY SAFETY:
  One Legal stores active order wizard state in server-side ASP.NET Session. We expose a
  per-account `RLock` (`account_wizard_lock`) so multi-step order wizards are strictly serialized.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import os
import re
import sys
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any, Iterator

import httpx

from .auth import (
    AccountProfile,
    AccountStore,
    is_one_legal_reachable,
    open_account_setup_browser,
    slugify_account,
)
from .config import (
    DEFAULT_CONFIG_DIR,
    ONE_LEGAL_DEFAULT_BFF,
    ONE_LEGAL_IDP_ORIGIN,
    ONE_LEGAL_ORIGIN,
    ensure_private_dir,
)
from .parsers import (
    mask_payment_method,
    normalize_order_search_row,
    parse_case_portfolio_html,
    parse_catalog_items,
    parse_document_types,
    parse_order_details_html,
    parse_order_receipt_html,
)
from .roshi_ecosystem import publish_agent_board_event

_WIZARD_LOCKS_GUARD = threading.Lock()
_WIZARD_LOCKS: dict[str, threading.RLock] = {}
_WIZARD_LOCK_DEPTH: dict[tuple[int, str], int] = {}


class WizardLockTimeoutError(TimeoutError):
    """Raised when another agent process holds the One Legal account wizard lock past timeout."""


def _acquire_os_lock(fd: int) -> bool:
    if sys.platform == "win32":
        import msvcrt

        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False
    import fcntl

    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _release_os_lock(fd: int) -> None:
    if sys.platform == "win32":
        import msvcrt

        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
    else:
        import fcntl

        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass


@contextlib.contextmanager
def account_wizard_lock(
    alias: str,
    *,
    config_dir: Path | None = None,
    timeout_seconds: float = 180.0,
) -> Iterator[Path]:
    """Cross-process + thread-safe re-entrant per-account lock for One Legal wizard & browser sessions.

    Serializes stateful ASP.NET Session order wizards and persistent Chrome/Edge profile access
    across Antigravity, Codex, Hermes, VS Code, and CLI processes for the same account, while
    allowing read-only docket queries and operations on different accounts to run in parallel.
    OS kernel automatically releases the lock if a holder exits or crashes.
    """
    slug = slugify_account(alias)
    cfg = Path(config_dir or DEFAULT_CONFIG_DIR)
    lock_dir = ensure_private_dir(cfg / "accounts" / slug)
    lock_path = lock_dir / ".wizard.lock"
    key = str(lock_path.resolve())

    with _WIZARD_LOCKS_GUARD:
        tlock = _WIZARD_LOCKS.get(key)
        if tlock is None:
            tlock = threading.RLock()
            _WIZARD_LOCKS[key] = tlock

    tlock.acquire()
    tid = threading.get_ident()
    depth_key = (tid, key)
    fd: int | None = None
    acquired_os = False
    try:
        depth = _WIZARD_LOCK_DEPTH.get(depth_key, 0)
        if depth == 0:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
            # Ensure at least 1 byte exists for Windows msvcrt.locking byte-range lock
            if os.fstat(fd).st_size == 0:
                os.write(fd, b" ")
            deadline = time.monotonic() + max(0.0, float(timeout_seconds))
            while not _acquire_os_lock(fd):
                if time.monotonic() >= deadline:
                    os.close(fd)
                    fd = None
                    raise WizardLockTimeoutError(
                        f"Timed out waiting ({timeout_seconds}s) for another AI runner to finish "
                        f"its One Legal browser/wizard session on account '{slug}'."
                    )
                time.sleep(0.08)
            acquired_os = True
            try:
                os.lseek(fd, 0, os.SEEK_SET)
                os.write(fd, f"{os.getpid()}\n".encode("ascii"))
            except OSError:
                pass
        _WIZARD_LOCK_DEPTH[depth_key] = depth + 1
        yield lock_path
    finally:
        cur = _WIZARD_LOCK_DEPTH.get(depth_key, 1) - 1
        if cur <= 0:
            _WIZARD_LOCK_DEPTH.pop(depth_key, None)
        else:
            _WIZARD_LOCK_DEPTH[depth_key] = cur
        if acquired_os and fd is not None:
            _release_os_lock(fd)
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        tlock.release()


class SessionExpiredError(RuntimeError):
    """Raised when One Legal redirects an API call to `idp.onelegal.com`."""


class OneLegalUnreachableError(RuntimeError):
    """Raised when One Legal itself (`idp.onelegal.com`) is unreachable due to network/outage."""


def _safe_filename(name: str, fallback: str = "document.pdf") -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", (name or "").strip()).strip(". ")
    return cleaned[:180] or fallback


def _filename_from_disposition(header_val: str, fallback: str) -> str:
    if not header_val:
        return _safe_filename(fallback)
    m_star = re.search(r"filename\*\s*=\s*(?:UTF-8''|utf-8'')([^;\r\n]+)", header_val)
    if m_star:
        return _safe_filename(urllib.parse.unquote(m_star.group(1).strip('"')))
    m_plain = re.search(r'filename\s*=\s*"?([^";\r\n]+)"?', header_val)
    if m_plain:
        return _safe_filename(m_plain.group(1))
    return _safe_filename(fallback)


class OneLegalClient:
    """Authenticated HTTP client for One Legal portal MVC and BFF APIs."""

    def __init__(
        self,
        store: AccountStore | None = None,
        alias: str | None = None,
        *,
        auto_refresh: bool = True,
        prompt_on_auth_failure: bool = True,
        timeout: float = 45.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.store = store or AccountStore()
        self.auto_refresh = auto_refresh
        self.prompt_on_auth_failure = prompt_on_auth_failure
        self.timeout = timeout
        self._owns_client = http_client is None
        try:
            self.profile: AccountProfile = self.store.get_account(alias)
        except FileNotFoundError:
            if prompt_on_auth_failure and self._owns_client:
                open_account_setup_browser(
                    reason="account",
                    account=alias or "default",
                    config_dir=self.store.config_dir,
                )
            raise
        self._http = http_client or self._build_http_client()
        self._warmed_wizard_paths: set[str] = set()

    def _build_http_client(self) -> httpx.Client:
        # Preserve exact cookie domain & path scoping so idp.onelegal.com cookies
        # never overwrite platform.onelegal.com or BFF cookies with identical names!
        jar = httpx.Cookies()
        for c in self.store.load_cookies(self.profile.alias):
            name = str(c.get("name") or "")
            val = str(c.get("value") or "")
            domain = str(c.get("domain") or "platform.onelegal.com")
            path = str(c.get("path") or "/")
            if name and "onelegal.com" in domain.lower():
                jar.set(name, val, domain=domain, path=path)
        return httpx.Client(
            cookies=jar,
            timeout=self.timeout,
            follow_redirects=False,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36"
                ),
                "Accept": "application/json, text/plain, */*",
            },
        )

    def _persist_sliding_cookies(self) -> None:
        """Persist refreshed ASP.NET sliding-expiration Set-Cookie updates back into encrypted cookies.enc."""
        if not self._owns_client:
            return
        try:
            updated: list[dict[str, Any]] = []
            for cookie in self._http.cookies.jar:
                dom = str(cookie.domain or "platform.onelegal.com")
                if "onelegal.com" not in dom.lower():
                    continue
                updated.append(
                    {
                        "name": cookie.name,
                        "value": cookie.value or "",
                        "domain": dom,
                        "path": cookie.path or "/",
                        "secure": bool(cookie.secure),
                    }
                )
            if updated:
                self.store.save_cookies(self.profile.alias, updated)
        except Exception:
            pass

    def close(self) -> None:
        if self._owns_client:
            self._http.close()

    def __enter__(self) -> "OneLegalClient":
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    @property
    def bff_base(self) -> str:
        return (self.profile.bff_url or ONE_LEGAL_DEFAULT_BFF).rstrip("/")

    def _is_login_redirect(self, resp: httpx.Response) -> bool:
        if resp.status_code == 401:
            return True
        if resp.status_code in (301, 302, 303, 307, 308):
            loc = resp.headers.get("location", "").lower()
            if "idp.onelegal.com" in loc or "/account/login" in loc:
                return True
        if resp.status_code == 200 and "text/html" in resp.headers.get("content-type", "").lower():
            snippet = resp.text[:1500].lower()
            if "idp.onelegal.com" in snippet and "log in to your account" in snippet:
                return True
        return False

    def _attempt_session_refresh(self) -> bool:
        if not self.auto_refresh or not self._owns_client:
            return False
        creds_path = Path(self.profile.credentials_file) if self.profile.credentials_file else None
        has_creds = bool(creds_path and creds_path.exists())
        has_profile = bool(self.profile.profile_dir and Path(self.profile.profile_dir).exists())
        has_bridge = False
        try:
            from .twin_bridge_client import get_twin_bridge_status

            has_bridge = bool(get_twin_bridge_status(mcp_id="roshi-one-legal-mcp").get("connected"))
        except Exception:
            has_bridge = False
        if not (has_creds or has_profile or has_bridge):
            return False
        try:
            self.store.login_via_browser(
                self.profile.alias,
                headless=True,
                timeout_seconds=60,
                use_stored_credentials=has_creds,
            )
            self._http.close()
            self._http = self._build_http_client()
            return True
        except Exception:
            return False

    def _request(
        self,
        method: str,
        url: str,
        *,
        is_bff: bool = False,
        xhr: bool = True,
        retry_auth: bool = True,
        **kwargs: Any,
    ) -> httpx.Response:
        headers = dict(kwargs.pop("headers", {}) or {})
        if is_bff:
            headers.setdefault("Origin", ONE_LEGAL_ORIGIN)
            headers.setdefault("Referer", f"{ONE_LEGAL_ORIGIN}/app/Matters")
        elif xhr:
            headers.setdefault("X-Requested-With", "XMLHttpRequest")
            headers.setdefault("Referer", f"{ONE_LEGAL_ORIGIN}/Dashboard")

        resp = self._http.request(method, url, headers=headers, **kwargs)
        # Follow internal platform redirects (not IDP redirects)
        hops = 0
        while resp.status_code in (301, 302, 303, 307, 308) and hops < 5:
            if self._is_login_redirect(resp):
                break
            loc = resp.headers.get("location", "")
            if not loc:
                break
            next_url = urllib.parse.urljoin(str(resp.url), loc)
            resp = self._http.get(next_url, headers=headers)
            hops += 1

        if self._is_login_redirect(resp):
            if retry_auth and self._attempt_session_refresh():
                return self._request(
                    method,
                    url,
                    is_bff=is_bff,
                    xhr=xhr,
                    retry_auth=False,
                    headers=headers,
                    **kwargs,
                )
            # Only trigger credential re-entry if One Legal itself is actually reachable!
            if self.prompt_on_auth_failure and self._owns_client:
                if not is_one_legal_reachable():
                    raise OneLegalUnreachableError(
                        "One Legal (idp.onelegal.com) is currently unreachable due to a network or "
                        "service outage. Stored credentials were not invalidated."
                    )
                err_msg = (
                    f"One Legal authentication failed for account '{self.profile.alias}' while "
                    "One Legal (idp.onelegal.com) is online and reachable. Please update your "
                    "credentials or complete sign-in in the Account Access Setup modal."
                )
                self.store.mark_auth_state(self.profile.alias, "credentials_invalid", err_msg)
                prompt_info = open_account_setup_browser(
                    reason="reauth",
                    account=self.profile.alias,
                    config_dir=self.store.config_dir,
                )
                publish_agent_board_event(
                    subject=f"[One Legal] Credentials need update ({self.profile.alias})",
                    body=f"{err_msg} Setup URL: {prompt_info.get('canonical_url', 'https://roshi.onelegal.local/?setup=reauth')}",
                    topic="onelegal.auth.reauth_required",
                    priority="urgent",
                )
                raise SessionExpiredError(
                    f"{err_msg} Opened Account Access Setup at {prompt_info.get('canonical_url')}."
                )
            raise SessionExpiredError(
                f"One Legal session for account '{self.profile.alias}' has expired. "
                "Re-authenticate via https://roshi.onelegal.local/?setup=reauth or `connect_account`."
            )
        resp.raise_for_status()
        if resp.headers.get("set-cookie"):
            self._persist_sliding_cookies()
        return resp

    # --- Identity & Portal Configuration ---

    def get_proxy_info(self) -> dict[str, Any]:
        resp = self._request("POST", f"{ONE_LEGAL_ORIGIN}/Proxy/Info")
        return resp.json()

    def get_ui_configs(self) -> dict[str, Any]:
        resp = self._request("GET", f"{ONE_LEGAL_ORIGIN}/PlatformUi/GetUiConfigs")
        return resp.json()

    def get_concierge_info(self) -> dict[str, Any]:
        resp = self._request("POST", f"{ONE_LEGAL_ORIGIN}/ConciergeHeader/Info")
        return resp.json()

    def verify_session(self) -> dict[str, Any]:
        """Verify live session via `/Proxy/Info` + `/PlatformUi/GetUiConfigs` and update cached profile."""
        proxy = self.get_proxy_info()
        ui = self.get_ui_configs()
        user = proxy.get("user") or {}
        results = ui.get("Results") or {}

        self.profile.contact_id = str(results.get("UserContactId") or user.get("ContactId") or self.profile.contact_id)
        self.profile.contact_name = str(user.get("ContactName") or results.get("UserName") or self.profile.contact_name)
        self.profile.customer_id = str(results.get("UserCustomerId") or user.get("CustomerId") or self.profile.customer_id)
        self.profile.customer_name = str(user.get("CustomerName") or self.profile.customer_name)
        self.profile.customer_number = str(user.get("CustomerNumber") or self.profile.customer_number)
        self.profile.customer_type = str(results.get("CustomerType") or self.profile.customer_type)
        if results.get("OlPlatformBffUrlBase"):
            base = str(results["OlPlatformBffUrlBase"]).rstrip("/")
            if not base.endswith("/api/v1"):
                base = f"{base}/api/v1"
            self.profile.bff_url = base
        flags_csv = str(results.get("FeatureFlagCSV") or "")
        if flags_csv:
            self.profile.feature_flags = [f.strip() for f in flags_csv.split(",") if f.strip()]
        self.profile.last_verified_at = dt.datetime.now(dt.timezone.utc).isoformat()
        self.profile.auth_state = "ok"
        self.profile.last_auth_error = ""
        self.store.save_account(self.profile)

        return {
            "authenticated": True,
            "account": self.profile.safe_dict(),
            "cccf_percentage": results.get("CccfPercentage"),
            "feature_flag_count": len(self.profile.feature_flags),
        }

    # --- Orders & Monitoring ---

    def get_order_types(self) -> list[dict[str, Any]]:
        return self._request("GET", f"{ONE_LEGAL_ORIGIN}/OrderStatus/GetSearchOrderType").json()

    def get_order_statuses(self) -> list[dict[str, Any]]:
        return self._request("GET", f"{ONE_LEGAL_ORIGIN}/OrderStatus/GetSearchStatusFields").json()

    def get_order_courts(self) -> list[Any]:
        return self._request("GET", f"{ONE_LEGAL_ORIGIN}/OrderStatus/GetCourts").json()

    def get_firm_contacts(self) -> list[dict[str, Any]]:
        return self._request("GET", f"{ONE_LEGAL_ORIGIN}/OrderStatus/GetFirmContacts").json()

    def search_orders(
        self,
        *,
        search_text: str = "",
        order_number: str = "",
        matter_number: str = "",
        order_type: str = "",
        status: str = "",
        court_name: str = "",
        party_served: str = "",
        submitted_by: str = "",
        date_from: str = "01/01/2000",
        date_to: str = "12/31/2099",
        date_range: str = "Custom",
        only_user_orders: bool = False,
        results_limit: int = 1000,
    ) -> dict[str, Any]:
        """Query structured order list via `POST /MattersOrderStatus/GetSearchResults`.

        Defaults to a wide Custom date range (`01/01/2000`–`12/31/2099`) because One Legal
        otherwise limits empty date queries to the last 30 days.
        """
        payload = {
            "SearchOrderCaseInformation": search_text,
            "SearchOrderNumber": order_number,
            "SearchMatterNumber": matter_number,
            "SearchOrderType": order_type,
            "SearchStatusType": status,
            "SearchCourtName": court_name,
            "SearchPartyServed": party_served,
            "SearchSubmittedBy": submitted_by,
            "DateFrom": date_from,
            "DateTo": date_to,
            "SearchDateRange": date_range,
            "SearchOnlyUserOrders": only_user_orders,
            "ResultsLimit": results_limit,
        }
        resp = self._request(
            "POST",
            f"{ONE_LEGAL_ORIGIN}/MattersOrderStatus/GetSearchResults",
            json=payload,
        )
        data = resp.json()
        raw_rows = data.get("OrderStatusSearchResults") or []
        return {
            "total_of_products": data.get("TotalOfProducts", len(raw_rows)),
            "has_orders": bool(data.get("HasOrders", bool(raw_rows))),
            "orders": [normalize_order_search_row(r) for r in raw_rows],
        }

    def get_order_details(self, order_or_product_id: str, *, product_id: str = "") -> dict[str, Any]:
        """Fetch and parse `/OrderStatus/Details/{productId}` (embedded `var model` JSON + HTML fallback).

        Note: One Legal's `/OrderStatus/Details/{id}` route expects `ProductId` (passing an
        `OrderId` redirects to `/Dashboard`). Pass `product_id` when known.
        """
        target_id = str(product_id or order_or_product_id)
        resp = self._request(
            "GET",
            f"{ONE_LEGAL_ORIGIN}/OrderStatus/Details/{urllib.parse.quote(target_id)}",
            xhr=False,
        )
        parsed = parse_order_details_html(str(order_or_product_id), resp.text)
        parsed["portal_url"] = f"{ONE_LEGAL_ORIGIN}/OrderStatus/Details/{parsed.get('product_id') or target_id}"
        return parsed

    def get_order_receipt(self, receipt_id: str) -> dict[str, Any]:
        resp = self._request(
            "GET",
            f"{ONE_LEGAL_ORIGIN}/OrderReceipt/Index/{urllib.parse.quote(str(receipt_id))}",
            xhr=False,
        )
        parsed = parse_order_receipt_html(str(receipt_id), resp.text)
        parsed["portal_url"] = f"{ONE_LEGAL_ORIGIN}/OrderReceipt/Index/{receipt_id}"
        return parsed

    # --- Documents, Conformed Copies, ZIP & Invoice Downloads ---

    def _write_download(
        self,
        resp: httpx.Response,
        dest_dir: Path,
        fallback_name: str,
    ) -> dict[str, Any]:
        dest_dir.mkdir(parents=True, exist_ok=True)
        fname = _filename_from_disposition(
            resp.headers.get("content-disposition", ""),
            fallback_name,
        )
        content = resp.content
        sha256 = hashlib.sha256(content).hexdigest()
        out_path = dest_dir / fname
        if out_path.exists():
            existing_hash = hashlib.sha256(out_path.read_bytes()).hexdigest()
            if existing_hash != sha256:
                stem = out_path.stem
                suffix = out_path.suffix
                out_path = dest_dir / f"{stem}_{sha256[:8]}{suffix}"
        out_path.write_bytes(content)
        return {
            "path": str(out_path),
            "filename": out_path.name,
            "size_bytes": len(content),
            "sha256": sha256,
            "content_type": resp.headers.get("content-type", ""),
            "downloaded_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        }

    def download_document(
        self,
        doc_id: str,
        dest_dir: Path,
        *,
        suggested_name: str = "",
    ) -> dict[str, Any]:
        """Download a single returned/uploaded document via `GET /Document/Index/{docId}`."""
        resp = self._request(
            "GET",
            f"{ONE_LEGAL_ORIGIN}/Document/Index/{urllib.parse.quote(str(doc_id))}",
            xhr=False,
        )
        fallback = suggested_name or f"onelegal_doc_{doc_id}.pdf"
        if "." not in fallback:
            fallback += ".pdf"
        result = self._write_download(resp, dest_dir, fallback)
        result["doc_id"] = str(doc_id)
        return result

    def download_all_documents(self, order_id: str, dest_dir: Path) -> dict[str, Any]:
        """Download full order ZIP archive via `GET /Document/DownloadAll/{orderId}`."""
        resp = self._request(
            "GET",
            f"{ONE_LEGAL_ORIGIN}/Document/DownloadAll/{urllib.parse.quote(str(order_id))}",
            xhr=False,
        )
        result = self._write_download(resp, dest_dir, f"onelegal_order_{order_id}_docs.zip")
        result["order_id"] = str(order_id)
        return result

    def download_invoice_pdf(self, order_id: str, dest_dir: Path) -> dict[str, Any]:
        """Download order invoice PDF via `POST /OrderStatus/RetrieveInvoicePdf`."""
        resp = self._request(
            "POST",
            f"{ONE_LEGAL_ORIGIN}/OrderStatus/RetrieveInvoicePdf",
            data={"orderId": str(order_id)},
        )
        result = self._write_download(resp, dest_dir, f"onelegal_invoice_{order_id}.pdf")
        result["order_id"] = str(order_id)
        return result

    # --- Drafts ---

    def list_drafts(
        self,
        *,
        all_contacts: bool = False,
        page: int = 1,
        page_size: int = 25,
        filter_text: str = "",
        sort: str = "",
    ) -> dict[str, Any]:
        params = {
            "allContacts": str(all_contacts).lower(),
            "page": page,
            "pageSize": page_size,
            "filter": filter_text,
            "sort": sort,
        }
        return self._request(
            "GET",
            f"{ONE_LEGAL_ORIGIN}/Drafts/GetDraftListItems",
            params=params,
        ).json()

    def find_draft(self, draft_id: str, *, all_contacts: bool = False) -> dict[str, Any] | None:
        """Look up a specific saved draft record by its GUID from `/Drafts/GetDraftListItems`."""
        target = (draft_id or "").strip().lower()
        if not target:
            return None
        data = self.list_drafts(all_contacts=all_contacts, page=1, page_size=100)
        for item in (data.get("Items") or []) if isinstance(data, dict) else []:
            if str(item.get("Id") or "").strip().lower() == target:
                return dict(item)
        return None

    def remove_draft(self, draft_id: str) -> dict[str, Any]:
        """Permanently remove a saved One Legal draft via `POST /Drafts/RemoveDraft/{draft_id}`."""
        did = (draft_id or "").strip()
        if not did or not re.fullmatch(r"[0-9a-fA-F-]{8,64}", did):
            raise ValueError(f"Invalid One Legal draft_id {draft_id!r}.")
        resp = self._request("POST", f"{ONE_LEGAL_ORIGIN}/Drafts/RemoveDraft/{did}")
        return {
            "status": "removed" if 200 <= resp.status_code < 300 else "error",
            "draft_id": did,
            "http_status": resp.status_code,
        }

    # --- Case Portfolio & Matters BFF ---

    def list_case_portfolio(self) -> list[dict[str, Any]]:
        resp = self._request("GET", f"{ONE_LEGAL_ORIGIN}/CasePortfolio", xhr=False)
        return parse_case_portfolio_html(resp.text)

    def autocomplete_cases(self, text: str) -> list[Any]:
        return self._request(
            "GET",
            f"{ONE_LEGAL_ORIGIN}/Autocomplete/ServerFiltering_GetCases",
            params={"text": text},
        ).json()

    def search_matters(
        self,
        *,
        search_text: str = "",
        page_number: int = 1,
        page_size: int = 25,
    ) -> dict[str, Any]:
        if not self.profile.customer_id:
            self.verify_session()
        payload: dict[str, Any] = {
            "customerId": int(self.profile.customer_id) if self.profile.customer_id.isdigit() else self.profile.customer_id,
            "pageNumber": page_number,
            "pageSize": page_size,
        }
        if search_text:
            payload["searchText"] = search_text
        return self._request(
            "POST",
            f"{self.bff_base}/Matter/MatterSearch",
            is_bff=True,
            json=payload,
        ).json()

    def get_matter_cases(self, matter_number: str) -> dict[str, Any]:
        if not self.profile.customer_id:
            self.verify_session()
        return self._request(
            "GET",
            f"{self.bff_base}/Matter/MatterCaseSummaryList",
            is_bff=True,
            params={"customerId": self.profile.customer_id, "matterNumber": matter_number},
        ).json()

    def get_matter_billing_summary(self, matter_id: str) -> dict[str, Any]:
        if not self.profile.customer_id:
            self.verify_session()
        return self._request(
            "GET",
            f"{self.bff_base}/Matter/{urllib.parse.quote(str(matter_id))}/BillingSummary",
            is_bff=True,
            params={"customerId": self.profile.customer_id},
        ).json()

    def get_matter_invoices(self, matter_id: str, *, page_number: int = 1, page_size: int = 50) -> dict[str, Any]:
        if not self.profile.customer_id:
            self.verify_session()
        return self._request(
            "POST",
            f"{self.bff_base}/Matter/{urllib.parse.quote(str(matter_id))}/Invoices",
            is_bff=True,
            json={
                "customerId": int(self.profile.customer_id) if self.profile.customer_id.isdigit() else self.profile.customer_id,
                "pageNumber": page_number,
                "pageSize": page_size,
            },
        ).json()

    def search_download_jobs(self, *, page_number: int = 1, page_size: int = 25) -> dict[str, Any]:
        return self._request(
            "POST",
            f"{self.bff_base}/DownloadJobProxy/SearchJobs",
            is_bff=True,
            json={"pageNumber": page_number, "pageSize": page_size},
        ).json()

    # --- Billing Center ---

    def get_billing_invoices(self, *, page: int = 1, page_size: int = 25) -> dict[str, Any]:
        return self._request(
            "POST",
            f"{ONE_LEGAL_ORIGIN}/BillingCenter/DashBoardInvoicesGrid_ReadAsync",
            data={"page": page, "pageSize": page_size},
        ).json()

    def get_billing_statements(self, *, page: int = 1, page_size: int = 25) -> dict[str, Any]:
        return self._request(
            "POST",
            f"{ONE_LEGAL_ORIGIN}/BillingCenter/RecentStatementsGrid_ReadAsync",
            data={"page": page, "pageSize": page_size},
        ).json()

    def get_billing_payments(self, *, page: int = 1, page_size: int = 25) -> dict[str, Any]:
        return self._request(
            "POST",
            f"{ONE_LEGAL_ORIGIN}/BillingCenter/RecentPaymentsGrid_ReadAsync",
            data={"page": page, "pageSize": page_size},
        ).json()

    def get_payment_methods(self) -> list[dict[str, Any]]:
        data = self._request(
            "POST",
            f"{ONE_LEGAL_ORIGIN}/BillingCenter/CreditCardsByCustomersGrid_ReadAsync",
            data={"page": 1, "pageSize": 25},
        ).json()
        return [mask_payment_method(c) for c in (data.get("Data") or [])]

    # --- Court & Filing Reference Lookups ---

    def _warm_wizard_session(self, entry_path: str = "/CreateOrder/DeliveryOrder") -> bool:
        """Warm One Legal's ASP.NET Session state via a read-only GET when a catalog endpoint needs it."""
        if not self._owns_client or entry_path in self._warmed_wizard_paths:
            return False
        try:
            self._request("GET", f"{ONE_LEGAL_ORIGIN}{entry_path}", xhr=False)
            self._warmed_wizard_paths.add(entry_path)
            return True
        except Exception:
            return False

    def _get_json_with_warmup(
        self,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        warmup_path: str = "/CreateOrder/DeliveryOrder",
        retry_if_empty: bool = False,
        pre_retry: Any = None,
    ) -> Any:
        url = f"{ONE_LEGAL_ORIGIN}{path}"
        try:
            data = self._request("GET", url, params=params).json()
            if not (retry_if_empty and isinstance(data, list) and len(data) == 0):
                return data
        except (ValueError, httpx.HTTPStatusError):
            data = None
            if not self._owns_client:
                raise
        if self._warm_wizard_session(warmup_path):
            if pre_retry is not None:
                try:
                    pre_retry()
                except Exception:
                    pass
            return self._request("GET", url, params=params).json()
        if data is not None:
            return data
        return self._request("GET", url, params=params).json()

    def get_jurisdictions(self) -> list[str]:
        return self._get_json_with_warmup(
            "/CourtInfo/GetJurisdictions",
            warmup_path="/CreateOrder/Filing",
        )

    def get_states(self, jurisdiction: str = "State") -> list[str]:
        return self._get_json_with_warmup(
            "/CourtInfo/GetStates",
            params={"jurisdiction": jurisdiction},
            warmup_path="/CreateOrder/DeliveryOrder",
            retry_if_empty=True,
        )

    def get_courts(self, state: str = "California", *, jurisdiction: str = "State") -> list[str]:
        """List courts for a state, auto-warming ASP.NET Session and falling back to `/OrderStatus/GetCourts`."""
        try:
            rows = self._get_json_with_warmup(
                "/CourtInfo/GetCourts",
                params={"state": state},
                warmup_path="/CreateOrder/DeliveryOrder",
                retry_if_empty=True,
                pre_retry=lambda: self._request(
                    "GET",
                    f"{ONE_LEGAL_ORIGIN}/CourtInfo/GetStates",
                    params={"jurisdiction": jurisdiction},
                ),
            )
            if rows:
                return rows
        except Exception:
            if not self._owns_client:
                raise
        st_low = (state or "").strip().lower()
        fallback: list[str] = []
        for item in self.get_order_courts() or []:
            if not isinstance(item, dict):
                continue
            txt = str(item.get("Text") or item.get("Value") or "").strip()
            if not txt or txt.lower() == "any court":
                continue
            if not st_low or st_low in txt.lower():
                fallback.append(txt)
        return fallback

    def get_court_locations(self, court: str) -> Any:
        return self._get_json_with_warmup(
            "/CourtInfo/GetLocations",
            params={"court": court},
            warmup_path="/CreateOrder/DeliveryOrder",
            retry_if_empty=True,
        )

    def get_location_codes(self, court: str = "", *, court_id: int | None = None) -> Any:
        """Query court location codes via `/CourtInfo/GetLocationCodes?courtId=...` (live portal contract)."""
        if court_id is not None and int(court_id) > 0:
            return self._get_json_with_warmup(
                "/CourtInfo/GetLocationCodes",
                params={"courtId": int(court_id)},
                warmup_path="/CreateOrder/Filing",
            )
        if not self._owns_client:
            return self._request(
                "GET",
                f"{ONE_LEGAL_ORIGIN}/CourtInfo/GetLocationCodesByCourt",
                params={"court": court},
            ).json()
        results: list[dict[str, Any]] = []
        if court:
            try:
                locs = self.get_court_locations(court)
                for loc in locs if isinstance(locs, list) else []:
                    cid = loc.get("CourtId") if isinstance(loc, dict) else None
                    if cid:
                        try:
                            codes = self._request(
                                "GET",
                                f"{ONE_LEGAL_ORIGIN}/CourtInfo/GetLocationCodes",
                                params={"courtId": int(cid)},
                            ).json()
                            results.append(
                                {
                                    "court_id": int(cid),
                                    "court_location": str(loc.get("CourtLocation") or ""),
                                    "location_codes": codes if isinstance(codes, list) else [],
                                }
                            )
                        except Exception:
                            results.append(
                                {
                                    "court_id": int(cid),
                                    "court_location": str(loc.get("CourtLocation") or ""),
                                    "location_codes": [],
                                }
                            )
            except Exception:
                pass
        if results:
            return results
        return self._request(
            "GET",
            f"{ONE_LEGAL_ORIGIN}/CourtInfo/GetLocationCodesByCourt",
            params={"court": court},
        ).json()

    def get_sheriff_states(self) -> list[str]:
        return self._get_json_with_warmup(
            "/SheriffInfo/GetStates",
            warmup_path="/CreateOrder/DeliveryOrder",
        )

    def get_sheriff_courts(self, state: str = "California") -> list[str]:
        return self._get_json_with_warmup(
            "/SheriffInfo/GetCourts",
            params={"state": state},
            warmup_path="/CreateOrder/DeliveryOrder",
            retry_if_empty=True,
        )

    def get_case_categories(self) -> Any:
        return self._request("GET", f"{ONE_LEGAL_ORIGIN}/JtiOrderCase/GetCaseCategories").json()

    def get_case_types(self, case_category_code: str, case_category: str = "") -> Any:
        return self._request(
            "GET",
            f"{ONE_LEGAL_ORIGIN}/JtiOrderCase/GetCaseTypes",
            params={"caseCategoryCode": case_category_code, "caseCategory": case_category},
        ).json()

    def get_courtesy_copy_locations(self) -> Any:
        return self._request("GET", f"{ONE_LEGAL_ORIGIN}/CourtesyCopy/GetCourtLocations").json()

    def get_courtesy_copy_service_levels(self) -> Any:
        return self._request("GET", f"{ONE_LEGAL_ORIGIN}/CourtesyCopy/GetServiceLevelOptions").json()

    def get_delivery_service_levels(self) -> Any:
        return self._request("GET", f"{ONE_LEGAL_ORIGIN}/OrderInfo/GetServiceLevels").json()

    def get_document_types(
        self,
        document_label: str = "Lead Document",
        *,
        search: str = "",
        no_fee_only: bool = False,
        normalized: bool = False,
    ) -> Any:
        raw = self._request(
            "GET",
            f"{ONE_LEGAL_ORIGIN}/JtiOrderDocumentAdd/GetDocumentTypes",
            params={"documentLabel": document_label},
        ).json()
        if normalized or search or no_fee_only:
            return parse_document_types(raw, search=search, no_fee_only=no_fee_only, source="live_jti")
        return raw

    def get_optional_services(self, *, search: str = "") -> list[dict[str, Any]]:
        """Return optional services if supported (One Legal binds optional services per-document inside the JTI wizard)."""
        return parse_catalog_items([], search=search)

    def get_party_types(self, *, search: str = "") -> list[dict[str, Any]]:
        """Return standard California court party types/roles used on One Legal's Add Filed By Party screen."""
        standard_roles = [
            {"code": "PET", "name": "Petitioner"},
            {"code": "RESP", "name": "Respondent"},
            {"code": "PLTF", "name": "Plaintiff"},
            {"code": "DEF", "name": "Defendant"},
            {"code": "CLMT", "name": "Claimant"},
            {"code": "INTV", "name": "Intervenor"},
            {"code": "XCOMP", "name": "Cross-Complainant"},
            {"code": "XDEF", "name": "Cross-Defendant"},
            {"code": "OTHER", "name": "Other Party / Real Party in Interest"},
        ]
        return parse_catalog_items(standard_roles, search=search)

    @staticmethod
    def get_fee_exemption_types() -> list[dict[str, Any]]:
        """Documented One Legal `Add Filed By Party` -> `Party is exempt from fees` dropdown options."""
        return [
            {
                "exemption_type": "fee_waiver",
                "portal_checkbox": "Party is exempt from fees",
                "portal_dropdown_label": "Fee Waiver",
                "forms": ["FW-001", "FW-003"],
                "one_legal_service_fee_waived": True,
                "applies_to": ["eFiling", "eService"],
                "excluded_services": ["Physical Filing", "Courtesy Copy Delivery", "Service of Process", "Sheriff Delivery"],
                "notes": (
                    "Covers approved fee waivers on file (FW-003) or concurrent applications (FW-001 & FW-003). "
                    "Warning: Initial California fee waivers expire 60 days after Judgment entry (Gov. Code § 68634 / CRC 3.55)."
                ),
            },
            {
                "exemption_type": "government_agency",
                "portal_checkbox": "Party is exempt from fees",
                "portal_dropdown_label": "Government Agency",
                "forms": [],
                "statute": "Cal. Gov. Code § 6103",
                "one_legal_service_fee_waived": False,
                "applies_to": ["eFiling", "Physical Filing"],
                "notes": "Exempts public/government agencies from court statutory filing fees.",
            },
            {
                "exemption_type": "statutory",
                "portal_checkbox": "Party is exempt from fees",
                "portal_dropdown_label": "Fee Waiver",
                "forms": [],
                "statute": "Applicable statute / Domestic Violence Prevention Act (Fam. Code § 6222)",
                "one_legal_service_fee_waived": False,
                "applies_to": ["eFiling"],
                "notes": "For statutorily $0 filings (e.g., DVRO petitions/responses, POS-050, Declarations), pick the court's No-Fee document type.",
            },
        ]

    @staticmethod
    def get_service_catalog() -> list[dict[str, Any]]:
        """Full catalog of One Legal portal services (`platform.onelegal.com`) & MCP coverage status."""
        return [
            {"order_type": "Filing", "route": "/CreateOrder/Filing", "mcp_tool": "create_filing_order", "status": "supported", "notes": "eFiling, Physical Filing, Case Initiation, Subsequent, bundled eService / SOP / CCD, multi-document & fee waivers"},
            {"order_type": "eServe", "route": "/CreateOrder/EService", "mcp_tool": "create_eservice_order", "status": "supported", "notes": "Standalone eService with trackable sent/retrieved/viewed recipient receipts"},
            {"order_type": "Courtesy Copy", "route": "/CreateOrder/DeliveryOrder", "mcp_tool": "create_courtesy_copy_order", "status": "supported", "notes": "Courtesy Copy Delivery (CCD) & Other Court Delivery (OCD)"},
            {"order_type": "Process Serve", "route": "/CreateOrder/ProcessServing", "mcp_tool": "create_service_of_process_order", "status": "supported", "notes": "Personal, Registered Agent, Posting, Mail, Rush, Nationwide/International"},
            {"order_type": "Sheriff Delivery", "route": "/CreateOrder/DeliveryOrder", "mcp_tool": "create_service_of_process_order(order_kind='sheriff_delivery')", "status": "supported", "notes": "57 CA courts + NV Sheriff Civil Division delivery"},
            {"order_type": "Re-File Rejected Order", "route": "/OrderStatus/Details/{id}", "mcp_tool": "refile_rejected_order", "status": "supported", "notes": "Clones rejected filing with replacement docs & fee/clerk-note guardrails"},
            {"order_type": "Person & Business Locator", "route": "/LocatorAppView/Index/{casePortfolioId}", "mcp_tool": "list_cases_and_matters (start_locator_path)", "status": "monitored_and_linked", "notes": "Orders synced/filtered via list_orders; direct per-case Locate route parsed in Case Portfolio"},
            {"order_type": "Research & Retrieval", "route": "/OrderStatus (OrderType='Research & Retrieval')", "mcp_tool": "list_orders / sync_docket / download_order_documents", "status": "monitored_and_vaulted", "notes": "Order monitoring, quote status tracking & document download supported; order creation requires portal quote intake"},
            {"order_type": "Address Research", "route": "/OrderStatus (OrderType='Address Research')", "mcp_tool": "list_orders / sync_docket", "status": "monitored_and_vaulted", "notes": "Skip trace / address research tracking supported (`Pending Skip Trace` status)"},
            {"order_type": "Concierge", "route": "/ConciergeHeader/Info", "mcp_tool": "list_orders / sync_docket", "status": "monitored_and_vaulted", "notes": "White-glove manual court compliance review orders synced & monitored"},
        ]

    def get_court_catalog_summary(
        self,
        *,
        court: str = "",
        state: str = "California",
        jurisdiction: str = "State",
        case_category_code: str = "",
        case_category: str = "",
        document_label: str = "Lead Document",
        search: str = "",
        no_fee_only: bool = False,
        vault_doc_titles: list[str] | None = None,
    ) -> dict[str, Any]:
        """Unified court discovery summary (parity with `roshi-tyler-tech-mcp` `get_location_rules`)."""
        courts: list[str] = []
        try:
            courts = self.get_courts(state, jurisdiction=jurisdiction)
        except Exception:
            pass
        matched_court = court
        if court and courts and court not in courts:
            c_low = court.strip().lower()
            for candidate in courts:
                if c_low in candidate.lower():
                    matched_court = candidate
                    break

        locations: list[Any] = []
        if matched_court:
            try:
                raw_locs = self.get_court_locations(matched_court)
                if isinstance(raw_locs, list):
                    locations = raw_locs
            except Exception:
                pass

        location_codes: Any = []
        if matched_court and locations:
            if not self._owns_client:
                try:
                    location_codes = self.get_location_codes(matched_court)
                except Exception:
                    pass
            else:
                out_codes: list[dict[str, Any]] = []
                for loc in locations:
                    cid = loc.get("CourtId") if isinstance(loc, dict) else None
                    if not cid:
                        continue
                    try:
                        codes = self.get_location_codes(court_id=int(cid))
                    except Exception:
                        codes = []
                    out_codes.append(
                        {
                            "court_id": int(cid),
                            "court_location": str(loc.get("CourtLocation") or ""),
                            "location_codes": codes if isinstance(codes, list) else [],
                        }
                    )
                location_codes = out_codes

        case_categories: list[dict[str, Any]] = []
        try:
            case_categories = parse_catalog_items(self.get_case_categories(), search=search)
        except Exception:
            pass

        case_types: list[dict[str, Any]] = []
        if case_category_code or case_category:
            try:
                case_types = parse_catalog_items(
                    self.get_case_types(case_category_code, case_category),
                    search=search,
                )
            except Exception:
                pass

        doc_types: list[dict[str, Any]] = []
        doc_source = "live_jti"
        try:
            doc_types = self.get_document_types(
                document_label,
                search=search,
                no_fee_only=no_fee_only,
                normalized=True,
            )
        except Exception:
            doc_types = []

        session_note = ""
        if not doc_types and vault_doc_titles:
            doc_types = parse_document_types(
                vault_doc_titles,
                search=search,
                no_fee_only=no_fee_only,
                source="vault_observed",
            )
            doc_source = "vault_observed"
            session_note = (
                "One Legal's `/JtiOrderDocumentAdd/GetDocumentTypes` requires an active ASP.NET wizard session "
                "on Step 2 (Documents). Returned real document types observed across your synced docket vault "
                "(flagged for Fee vs No-Fee). Stage a draft to populate the full live per-court JTI dropdown."
            )
        elif not doc_types:
            session_note = (
                "One Legal's `/JtiOrderDocumentAdd/GetDocumentTypes` returns empty outside an active ASP.NET "
                "filing wizard session for a selected court/case."
            )

        optional_services = self.get_optional_services(search=search)
        party_types = self.get_party_types(search=search)

        service_levels: list[dict[str, Any]] = []
        for fn in (self.get_courtesy_copy_service_levels, self.get_delivery_service_levels):
            try:
                lvls = parse_catalog_items(fn(), search=search)
                if lvls:
                    service_levels = lvls
                    break
            except Exception:
                continue

        return {
            "jurisdiction": jurisdiction,
            "state": state,
            "court": matched_court or court,
            "courts_count": len(courts),
            "courts_sample": [c for c in courts if not search or search.lower() in c.lower()][:50],
            "locations": locations,
            "location_codes": location_codes,
            "default_limits": {
                "max_document_mb": 25,
                "max_order_mb": 35,
                "appellate_max_document_mb": 100,
                "clerk_message_max_chars": 255,
                "post_judgment_waiver_expiry_days": 60,
                "password_protected_pdfs_allowed": False,
                "text_searchable_pdf_recommended": True,
            },
            "case_categories": case_categories[:150],
            "case_types": case_types[:150],
            "document_types_source": doc_source,
            "filing_codes_count": len(doc_types),
            "no_fee_filing_codes_count": sum(1 for d in doc_types if d.get("is_no_fee")),
            "filing_codes": doc_types[:200],
            "document_types": doc_types[:200],
            "optional_services": optional_services[:100],
            "party_types": party_types[:100],
            "fee_exemption_types": self.get_fee_exemption_types(),
            "service_levels": service_levels[:50],
            "session_note": session_note,
        }

    def autocomplete_contacts(self, text: str) -> list[dict[str, Any]]:
        return self._request(
            "GET",
            f"{ONE_LEGAL_ORIGIN}/Autocomplete/ServerFiltering_GetOldbContacts",
            params={"text": text},
        ).json()

    def get_customer_locations(self) -> Any:
        return self._request("GET", f"{ONE_LEGAL_ORIGIN}/Profile/GetCustomerLocations").json()
