"""Multi-account credential vault, OIDC/ASP.NET session manager, and persistent browser profiles.

SECURITY CONTRACT:
- Never log, return, or print raw passwords, session cookies, or OIDC tokens in tool outputs.
- Credentials and cookies are encrypted at rest via `crypto.py` (Windows DPAPI on Windows,
  PBKDF2-HMAC-SHA256 + owner-only 0600 keyfile on POSIX) under `~/.roshi-one-legal-mcp/accounts/<slug>/`.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import webbrowser
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import CANONICAL_HOSTNAME, DEFAULT_DASHBOARD_PORT
from .config import (
    DEFAULT_CONFIG_DIR,
    ONE_LEGAL_DEFAULT_BFF,
    ONE_LEGAL_IDP_ORIGIN,
    ONE_LEGAL_OIDC_DISCOVERY,
    ONE_LEGAL_ORIGIN,
    ensure_private_dir,
    tighten_file_permissions,
)
from .crypto import active_crypto_backend, read_encrypted_file, write_encrypted_file
from .roshi_ecosystem import is_server_manager_running, register_with_server_manager


def slugify_account(name: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9._-]+", "_", (name or "").strip().lower()).strip("_.")
    return slug or "default"


def detect_system_browser_channel() -> tuple[str | None, str | None]:
    """Detect installed Chrome or Edge so Playwright doesn't require a huge browser download."""
    candidates: list[tuple[str, list[str]]] = [
        (
            "chrome",
            [
                r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                str(Path.home() / r"AppData\Local\Google\Chrome\Application\chrome.exe"),
                "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                "/usr/bin/google-chrome",
                "/usr/bin/google-chrome-stable",
            ],
        ),
        (
            "msedge",
            [
                r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
                "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                "/usr/bin/microsoft-edge",
            ],
        ),
    ]
    for channel, paths in candidates:
        for p in paths:
            if Path(p).exists():
                return channel, p
    for cmd, channel in (("google-chrome", "chrome"), ("chrome", "chrome"), ("msedge", "msedge")):
        found = shutil.which(cmd)
        if found:
            return channel, found
    return None, None


def parse_cookie_header_string(
    cookie_header: str,
    domain: str = "platform.onelegal.com",
) -> list[dict[str, Any]]:
    """Parse an HTTP `Cookie: a=b; c=d` header into Playwright/httpx cookie dicts."""
    out: list[dict[str, Any]] = []
    for chunk in cookie_header.split(";"):
        chunk = chunk.strip()
        if "=" not in chunk:
            continue
        name, val = chunk.split("=", 1)
        name = name.strip()
        val = val.strip()
        if not name:
            continue
        out.append(
            {
                "name": name,
                "value": val,
                "domain": domain,
                "path": "/",
                "secure": True,
                "httpOnly": False,
            }
        )
    return out


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


@dataclass
class AccountProfile:
    alias: str
    email: str = ""
    contact_id: str = ""
    contact_name: str = ""
    customer_id: str = ""
    customer_name: str = ""
    customer_number: str = ""
    customer_type: str = ""
    bff_url: str = ONE_LEGAL_DEFAULT_BFF
    feature_flags: list[str] = field(default_factory=list)
    profile_dir: str = ""
    cookies_file: str = ""
    credentials_file: str = ""
    crypto_scheme: str = ""
    last_verified_at: str = ""
    last_sync_at: str = ""
    auth_state: str = "unknown"
    last_auth_error: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def safe_dict(self) -> dict[str, Any]:
        """Return safe account metadata for agents/users (ZERO passwords/cookies/tokens)."""
        cookies_path = Path(self.cookies_file) if self.cookies_file else None
        creds_path = Path(self.credentials_file) if self.credentials_file else None
        return {
            "alias": self.alias,
            "email": self.email,
            "contact_id": self.contact_id,
            "contact_name": self.contact_name,
            "customer_id": self.customer_id,
            "customer_name": self.customer_name,
            "customer_number": self.customer_number,
            "customer_type": self.customer_type,
            "bff_url": self.bff_url,
            "has_stored_credentials": bool(creds_path and creds_path.exists()),
            "has_session_cookies": bool(cookies_path and cookies_path.exists()),
            "has_browser_profile": bool(self.profile_dir and Path(self.profile_dir).exists()),
            "crypto_scheme": self.crypto_scheme or active_crypto_backend(),
            "auth_state": self.auth_state or "unknown",
            "last_auth_error": self.last_auth_error,
            "last_verified_at": self.last_verified_at,
            "last_sync_at": self.last_sync_at,
        }


class AccountStore:
    """Manages one or more One Legal accounts, encrypted credentials, cookies, and browser profiles."""

    def __init__(self, config_dir: Path | None = None, *, hydrate_from_env: bool = True) -> None:
        self.config_dir = Path(config_dir or DEFAULT_CONFIG_DIR)
        self.accounts_dir = self.config_dir / "accounts"
        self.meta_path = self.config_dir / "meta.json"
        ensure_private_dir(self.accounts_dir)
        if hydrate_from_env:
            self.hydrate_from_environment()

    def hydrate_from_environment(self) -> list[str]:
        """Import credentials/cookies injected by Antigravity's Accounts tab (`auth.json`) into local encrypted storage."""
        imported: list[str] = []
        raw_creds = (os.environ.get("ONE_LEGAL_CREDENTIALS") or "").strip()
        alias = slugify_account(os.environ.get("AGY_ACCOUNT") or os.environ.get("ONE_LEGAL_ACCOUNT") or "default")

        if raw_creds:
            email = ""
            password = ""
            if raw_creds.startswith("{"):
                try:
                    parsed = json.loads(raw_creds)
                    email = str(parsed.get("email") or "").strip()
                    password = str(parsed.get("password") or "")
                except Exception:
                    pass
            elif ":" in raw_creds:
                email, password = raw_creds.split(":", 1)
                email = email.strip()
            if email and password:
                existing_ok = False
                try:
                    cur_e, cur_p = self.load_credentials(alias)
                    existing_ok = (cur_e == email and cur_p == password)
                except Exception:
                    existing_ok = False
                if not existing_ok:
                    self.save_credentials(alias, email, password)
                    imported.append(f"credentials:{alias}")

        return imported

    def _account_dir(self, alias: str) -> Path:
        return self.accounts_dir / slugify_account(alias)

    def _profile_json(self, alias: str) -> Path:
        return self._account_dir(alias) / "profile.json"

    def get_default_alias(self) -> str:
        if self.meta_path.exists():
            try:
                meta = json.loads(self.meta_path.read_text(encoding="utf-8"))
                default = meta.get("default_account")
                if default and self._profile_json(default).exists():
                    return slugify_account(default)
            except Exception:
                pass
        accounts = self.list_accounts()
        return accounts[0].alias if accounts else "default"

    def set_default_alias(self, alias: str) -> None:
        slug = slugify_account(alias)
        ensure_private_dir(self.config_dir)
        meta: dict[str, Any] = {}
        if self.meta_path.exists():
            try:
                meta = json.loads(self.meta_path.read_text(encoding="utf-8"))
            except Exception:
                meta = {}
        meta["default_account"] = slug
        self.meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
        tighten_file_permissions(self.meta_path)

    def list_accounts(self) -> list[AccountProfile]:
        out: list[AccountProfile] = []
        if not self.accounts_dir.exists():
            return out
        for child in sorted(self.accounts_dir.iterdir()):
            p = child / "profile.json"
            if child.is_dir() and p.exists():
                try:
                    data = json.loads(p.read_text(encoding="utf-8"))
                    out.append(AccountProfile(**data))
                except Exception:
                    continue
        return out

    def get_account(self, alias: str | None = None) -> AccountProfile:
        slug = slugify_account(alias) if alias else self.get_default_alias()
        p = self._profile_json(slug)
        if not p.exists():
            raise FileNotFoundError(
                f"One Legal account '{slug}' is not configured yet. "
                "Call connect_account or store_credentials first."
            )
        data = json.loads(p.read_text(encoding="utf-8"))
        return AccountProfile(**data)

    def get_or_create_account(self, alias: str = "default") -> AccountProfile:
        slug = slugify_account(alias)
        acc_dir = ensure_private_dir(self._account_dir(slug))
        p = self._profile_json(slug)
        if p.exists():
            data = json.loads(p.read_text(encoding="utf-8"))
            return AccountProfile(**data)
        prof = AccountProfile(
            alias=slug,
            profile_dir=str(acc_dir / "browser_profile"),
            cookies_file=str(acc_dir / "cookies.enc"),
            credentials_file=str(acc_dir / "credentials.enc"),
        )
        self.save_account(prof)
        if not self.meta_path.exists():
            self.set_default_alias(slug)
        return prof

    def save_account(self, profile: AccountProfile) -> None:
        acc_dir = ensure_private_dir(self._account_dir(profile.alias))
        if not profile.profile_dir:
            profile.profile_dir = str(acc_dir / "browser_profile")
        if not profile.cookies_file:
            profile.cookies_file = str(acc_dir / "cookies.enc")
        if not profile.credentials_file:
            profile.credentials_file = str(acc_dir / "credentials.enc")
        p = self._profile_json(profile.alias)
        p.write_text(json.dumps(profile.__dict__, indent=2) + "\n", encoding="utf-8")
        tighten_file_permissions(p)

    # --- Encrypted Credentials ---

    def save_credentials(self, alias: str, email: str, password: str) -> AccountProfile:
        """Encrypt and persist One Legal email & password locally (never stored in plaintext)."""
        if not email or not email.strip():
            raise ValueError("Email is required.")
        if not password:
            raise ValueError("Password is required.")
        prof = self.get_or_create_account(alias)
        prof.email = email.strip()
        creds_path = Path(prof.credentials_file)
        scheme = write_encrypted_file(
            creds_path,
            {"email": email.strip(), "password": password, "updated_at": _now_iso()},
            config_dir=self.config_dir,
        )
        prof.crypto_scheme = scheme
        prof.auth_state = "stored"
        prof.last_auth_error = ""
        self.save_account(prof)
        return prof

    def mark_auth_state(self, alias: str, state: str, error: str = "") -> AccountProfile:
        """Record whether credentials verified cleanly (`ok`) or failed while One Legal was reachable (`credentials_invalid`)."""
        prof = self.get_or_create_account(alias)
        prof.auth_state = state
        prof.last_auth_error = error
        self.save_account(prof)
        return prof

    def load_credentials(self, alias: str | None = None) -> tuple[str, str]:
        """Decrypt stored (email, password) for internal login automation only."""
        prof = self.get_account(alias)
        creds_path = Path(prof.credentials_file)
        if not creds_path.exists():
            raise FileNotFoundError(
                f"No stored credentials for One Legal account '{prof.alias}'. "
                "Use store_credentials or connect_account(mode='browser')."
            )
        data = read_encrypted_file(creds_path, config_dir=self.config_dir)
        return str(data["email"]), str(data["password"])

    def delete_credentials(self, alias: str) -> bool:
        prof = self.get_account(alias)
        creds_path = Path(prof.credentials_file)
        if creds_path.exists():
            creds_path.unlink()
            return True
        return False

    def remove_account(self, alias: str) -> bool:
        """Delete an account's profile, encrypted credentials, cookies, and browser profile."""
        slug = slugify_account(alias)
        acc_dir = self._account_dir(slug)
        if not acc_dir.exists():
            return False
        shutil.rmtree(acc_dir, ignore_errors=True)
        # Update default alias if we removed the current default
        remaining = self.list_accounts()
        if remaining:
            self.set_default_alias(remaining[0].alias)
        elif self.meta_path.exists():
            self.meta_path.unlink(missing_ok=True)
        return True

    # --- Encrypted Session Cookies ---

    def save_cookies(self, alias: str, cookies: list[dict[str, Any]]) -> AccountProfile:
        prof = self.get_or_create_account(alias)
        cookies_path = Path(prof.cookies_file)
        scheme = write_encrypted_file(
            cookies_path,
            {"cookies": cookies, "saved_at": _now_iso()},
            config_dir=self.config_dir,
        )
        prof.crypto_scheme = scheme
        prof.auth_state = "stored"
        prof.last_auth_error = ""
        self.save_account(prof)
        return prof

    def mark_auth_state(self, alias: str, state: str, error: str = "") -> AccountProfile:
        """Record whether credentials verified cleanly (`ok`) or failed while One Legal was reachable (`credentials_invalid`)."""
        prof = self.get_or_create_account(alias)
        prof.auth_state = state
        prof.last_auth_error = error
        self.save_account(prof)
        return prof

    def load_cookies(self, alias: str | None = None) -> list[dict[str, Any]]:
        prof = self.get_account(alias)
        cookies_path = Path(prof.cookies_file)
        if not cookies_path.exists():
            return []
        data = read_encrypted_file(cookies_path, config_dir=self.config_dir)
        raw = data.get("cookies", [])
        return raw if isinstance(raw, list) else []

    def load_cookie_map(self, alias: str | None = None) -> dict[str, str]:
        """Return {name: value} map filtered to One Legal domains for httpx."""
        out: dict[str, str] = {}
        for c in self.load_cookies(alias):
            domain = str(c.get("domain", "")).lower()
            name = str(c.get("name", ""))
            val = str(c.get("value", ""))
            if name and (not domain or "onelegal.com" in domain):
                out[name] = val
        return out

    # --- Interactive & Automated Browser Login via Playwright ---

    def login_via_browser(
        self,
        alias: str = "default",
        *,
        headless: bool = False,
        timeout_seconds: int = 240,
        use_stored_credentials: bool = False,
        use_live_browser: bool | None = None,
        browser_id: str | None = None,
        profile_directory: str | None = None,
    ) -> dict[str, Any]:
        """Open One Legal sign-in via TWiN's Bridge (preferred) or Playwright fallback.

        Flow verified on One Legal:
          1. Navigate to https://platform.onelegal.com/Dashboard
          2. Redirects to https://idp.onelegal.com/Account/Login (email-first form -> Continue -> password)
          3. On successful OIDC callback, lands on https://platform.onelegal.com/Dashboard
          4. Captures all onelegal.com cookies into encrypted cookies.enc and keeps persistent browser_profile.
        """
        prof = self.get_or_create_account(alias)
        ensure_private_dir(Path(prof.profile_dir))

        email_cred = ""
        pass_cred = ""
        if use_stored_credentials:
            email_cred, pass_cred = self.load_credentials(prof.alias)

        # Primary zero-prompt path: TWiN's Bridge MV3 extension
        if use_live_browser is not False:
            try:
                import httpx
                from .twin_bridge_client import (
                    TwinBridgeClient,
                    TwinBridgeInstalledButUnavailableError,
                    TwinBridgeUnavailableError,
                    build_httpx_cookies,
                    ensure_twin_bridge_session,
                )

                saved_prof_dir = (
                    str(prof.extra.get("chrome_profile_directory") or "").strip()
                    if isinstance(prof.extra, dict)
                    else ""
                )
                eff_browser = (
                    browser_id
                    or (str(prof.extra.get("browser") or "") if isinstance(prof.extra, dict) else "")
                    or "chrome"
                ).strip().lower()
                acct_hint = prof.email or prof.alias
                tb_sess = ensure_twin_bridge_session(
                    f"{ONE_LEGAL_ORIGIN}/Dashboard",
                    browser_id=eff_browser,
                    profile_directory=profile_directory or saved_prof_dir or None,
                    account_hint=acct_hint,
                    mcp_id="roshi-one-legal-mcp",
                    wake_if_closed=True,
                    raise_if_installed=True,
                )
                if tb_sess is not None:
                    tb_client = TwinBridgeClient(
                        mcp_id="roshi-one-legal-mcp",
                        session_id=str(tb_sess.get("session_id") or ""),
                        browser_id=str(tb_sess.get("browser") or eff_browser),
                        profile_directory=str(tb_sess.get("profile_directory") or profile_directory or saved_prof_dir or ""),
                        account_hint=acct_hint,
                    )
                    ol_domains = [
                        "platform.onelegal.com",
                        "idp.onelegal.com",
                        "prod-s2-ol-platform-bff.onelegal.com",
                        "onelegal.com",
                    ]
                    captured_cookies = tb_client.get_cookies(domains=ol_domains)
                    validated_silent = False
                    if captured_cookies:
                        try:
                            jar = build_httpx_cookies(captured_cookies)
                            with httpx.Client(cookies=jar, timeout=10.0, follow_redirects=False) as hc:
                                probe = hc.post(
                                    f"{ONE_LEGAL_ORIGIN}/Proxy/Info",
                                    headers={
                                        "X-Requested-With": "XMLHttpRequest",
                                        "Referer": f"{ONE_LEGAL_ORIGIN}/Dashboard",
                                    },
                                )
                                if probe.status_code == 200 and "application/json" in (probe.headers.get("content-type") or "").lower():
                                    validated_silent = True
                        except Exception:
                            validated_silent = False

                    if validated_silent:
                        prof.last_verified_at = _now_iso()
                        prof.extra = dict(prof.extra or {})
                        prof.extra["auth_source"] = "twin_bridge"
                        prof.extra["browser"] = tb_sess.get("browser") or eff_browser
                        if tb_sess.get("profile_directory"):
                            prof.extra["chrome_profile_directory"] = str(tb_sess["profile_directory"])
                        self.save_cookies(prof.alias, captured_cookies)
                        return {
                            "status": "authenticated",
                            "auth_source": "twin_bridge",
                            "browser_channel": prof.extra["browser"],
                            "browser_executable": "",
                            "cookie_count": len(captured_cookies),
                            "crypto_scheme": prof.crypto_scheme,
                            "alias": prof.alias,
                        }

                    if not headless:
                        _ctx, tb_page, opened_new = tb_client.open_context_and_page(
                            f"{ONE_LEGAL_ORIGIN}/Dashboard",
                            match_prefixes=[ONE_LEGAL_ORIGIN, ONE_LEGAL_IDP_ORIGIN],
                            activate=True,
                            service_name="Roshi One Legal",
                            status_text="Waiting for One Legal sign-in…",
                        )
                        try:
                            if use_stored_credentials and email_cred and pass_cred and ONE_LEGAL_IDP_ORIGIN in (tb_page.url or ""):
                                try:
                                    e_loc = tb_page.locator('input[type="email"], input[name*="Email" i], input[id*="Email" i]').first
                                    e_loc.wait_for(state="visible", timeout=10_000)
                                    e_loc.fill(email_cred)
                                    tb_page.locator('button[type="submit"], input[type="submit"], button:has-text("Continue")').first.click()
                                    p_loc = tb_page.locator('input[type="password"]').first
                                    p_loc.wait_for(state="visible", timeout=12_000)
                                    p_loc.fill(pass_cred)
                                    tb_page.locator('button[type="submit"], input[type="submit"], button:has-text("Log in"), button:has-text("Sign in")').first.click()
                                except Exception:
                                    pass

                            tb_page.wait_for_url(
                                re.compile(r"^https://platform\.onelegal\.com/(?!Logout)", re.IGNORECASE),
                                timeout=timeout_seconds * 1000,
                            )
                            tb_page.set_indicator("Verified! Capturing session…", mode="active", service_name="Roshi One Legal")
                            tb_page.wait_for_timeout(1200)
                            all_cookies = tb_client.get_cookies(domains=ol_domains)
                            prof.last_verified_at = _now_iso()
                            prof.extra = dict(prof.extra or {})
                            prof.extra["auth_source"] = "twin_bridge"
                            prof.extra["browser"] = tb_sess.get("browser") or eff_browser
                            if tb_sess.get("profile_directory"):
                                prof.extra["chrome_profile_directory"] = str(tb_sess["profile_directory"])
                            self.save_cookies(prof.alias, all_cookies)
                            return {
                                "status": "authenticated",
                                "auth_source": "twin_bridge",
                                "browser_channel": prof.extra["browser"],
                                "browser_executable": "",
                                "cookie_count": len(all_cookies),
                                "crypto_scheme": prof.crypto_scheme,
                                "alias": prof.alias,
                            }
                        finally:
                            tb_page.clear_indicator()
                            if opened_new:
                                tb_page.close()
            except TwinBridgeInstalledButUnavailableError:
                raise
            except TwinBridgeUnavailableError:
                pass
            except Exception:
                pass

        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise RuntimeError(
                "Playwright is not installed. Run `pip install playwright` or reinstall roshi-one-legal-mcp."
            ) from exc

        channel, browser_exe = detect_system_browser_channel()

        launch_kwargs: dict[str, Any] = {
            "user_data_dir": prof.profile_dir,
            "headless": headless,
            "viewport": {"width": 1280, "height": 860},
            "ignore_default_args": ["--enable-automation", "--no-sandbox"],
        }
        if channel:
            launch_kwargs["channel"] = channel

        from .client import account_wizard_lock

        with account_wizard_lock(prof.alias, config_dir=self.config_dir):
            with sync_playwright() as pw:
                try:
                    context = pw.chromium.launch_persistent_context(**launch_kwargs)
                except Exception:
                    launch_kwargs.pop("channel", None)
                    context = pw.chromium.launch_persistent_context(**launch_kwargs)

                try:
                    page = context.pages[0] if context.pages else context.new_page()
                    page.goto(f"{ONE_LEGAL_ORIGIN}/Dashboard", wait_until="domcontentloaded", timeout=45_000)

                    # Give OIDC redirect a brief moment to settle if landing on platform -> idp
                    try:
                        page.wait_for_url(
                            re.compile(r"^https://(idp|platform)\.onelegal\.com/", re.IGNORECASE),
                            timeout=15_000,
                        )
                    except Exception:
                        pass

                    if use_stored_credentials and ONE_LEGAL_IDP_ORIGIN in page.url:
                        # Step 1: Email-first screen on idp.onelegal.com (use wait_for, NOT instant is_visible!)
                        email_input = page.locator(
                            'input[type="email"], input[name*="Email" i], input[id*="Email" i], input[placeholder*="Email" i]'
                        ).first
                        try:
                            email_input.wait_for(state="visible", timeout=12_000)
                            email_input.fill(email_cred)
                            cont_btn = page.locator(
                                'button[type="submit"], input[type="submit"], button:has-text("Continue")'
                            ).first
                            cont_btn.click()
                        except Exception:
                            pass

                        # Step 2: Password screen (if not SSO-only)
                        pwd_input = page.locator('input[type="password"]').first
                        try:
                            pwd_input.wait_for(state="visible", timeout=15_000)
                            pwd_input.fill(pass_cred)
                            login_btn = page.locator(
                                'button[type="submit"], input[type="submit"], button:has-text("Log in"), button:has-text("Sign in"), button:has-text("Continue")'
                            ).first
                            login_btn.click()
                        except Exception:
                            if headless and ONE_LEGAL_IDP_ORIGIN in page.url:
                                raise RuntimeError(
                                    "One Legal did not display the password form on idp.onelegal.com "
                                    "(possible SSO/MFA prompt or page change)."
                                )

                    # Wait until authenticated on platform.onelegal.com (avoid brittle networkidle due to WalkMe/LogRocket!)
                    page.wait_for_url(
                        re.compile(r"^https://platform\.onelegal\.com/(?!Logout)", re.IGNORECASE),
                        timeout=timeout_seconds * 1000,
                    )
                    page.wait_for_load_state("domcontentloaded", timeout=20_000)
                    page.wait_for_timeout(1_200)

                    # Also touch /app/Matters briefly so BFF cookies are guaranteed fresh
                    all_cookies = context.cookies([ONE_LEGAL_ORIGIN, ONE_LEGAL_IDP_ORIGIN, ONE_LEGAL_DEFAULT_BFF])
                    self.save_cookies(prof.alias, all_cookies)
                finally:
                    context.close()

        return {
            "status": "authenticated",
            "alias": prof.alias,
            "browser_channel": channel or "bundled-chromium",
            "browser_executable": browser_exe or "",
            "cookie_count": len(all_cookies),
            "crypto_scheme": prof.crypto_scheme,
        }


def is_one_legal_reachable(timeout: float = 4.0) -> bool:
    """Probe One Legal's public OIDC discovery endpoint to verify One Legal itself is online.

    Returns True only if `idp.onelegal.com` responds with HTTP 200 and valid OIDC metadata,
    so network outages never falsely trigger a 'credentials invalid' prompt.
    """
    req = urllib.request.Request(
        ONE_LEGAL_OIDC_DISCOVERY,
        headers={"Accept": "application/json", "User-Agent": "roshi-one-legal-mcp/0.1"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if 200 <= resp.status < 300:
                data = json.loads(resp.read().decode("utf-8"))
                return isinstance(data, dict) and "issuer" in data
    except Exception:
        return False
    return False


def _is_local_dashboard_up(port: int = DEFAULT_DASHBOARD_PORT) -> bool:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}/api/v1/health", timeout=0.6) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False


def ensure_dashboard_daemon_running(port: int = DEFAULT_DASHBOARD_PORT) -> bool:
    """Start the local Court-Clerk Dashboard daemon detached in the background if not already running."""
    if _is_local_dashboard_up(port):
        return True
    try:
        register_with_server_manager(port=port)
    except Exception:
        pass
    cmd = [sys.executable, "-m", "one_legal_mcp.cli", "dashboard", "--host", "127.0.0.1", "--port", str(port)]
    popen_kwargs: dict[str, Any] = {
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "stdin": subprocess.DEVNULL,
    }
    if sys.platform == "win32":
        popen_kwargs["creationflags"] = (
            getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        )
    else:
        popen_kwargs["start_new_session"] = True
    try:
        subprocess.Popen(cmd, **popen_kwargs)
    except Exception:
        return False
    for _ in range(20):
        if _is_local_dashboard_up(port):
            return True
        time.sleep(0.15)
    return _is_local_dashboard_up(port)


def open_account_setup_browser(
    *,
    reason: str = "account",
    account: str = "default",
    config_dir: Path = DEFAULT_CONFIG_DIR,
    port: int = DEFAULT_DASHBOARD_PORT,
    cooldown_seconds: int = 180,
    force: bool = False,
    open_browser: bool = True,
) -> dict[str, Any]:
    """Ensure the localhost dashboard is running and open the blocking Account Access Setup modal in the user's browser.

    Throttled via a local cooldown file so background polling never spams browser windows.
    Uses canonical `https://roshi.onelegal.local/?setup=...` when Roshi Server Manager is active.
    """
    ensure_private_dir(config_dir)
    marker = config_dir / ".setup_prompt_last.json"
    now = time.time()
    if not force and cooldown_seconds > 0 and marker.exists():
        try:
            prev = json.loads(marker.read_text(encoding="utf-8"))
            if (now - float(prev.get("ts", 0))) < cooldown_seconds:
                return {
                    "opened": False,
                    "throttled": True,
                    "url": prev.get("url", f"https://{CANONICAL_HOSTNAME}/?setup={reason}"),
                    "reason": reason,
                    "account": account,
                }
        except Exception:
            pass

    daemon_up = ensure_dashboard_daemon_running(port=port)
    slug = slugify_account(account)
    qs = urllib.parse.urlencode({"reason": reason, "account": slug})
    canonical_url = f"https://{CANONICAL_HOSTNAME}/setup?{qs}"

    opened = False
    launch_method = "none"
    launched_url = canonical_url
    if open_browser:
        # Delegate spawning to the persistent dashboard daemon (just like Keisaku in Server Manager)
        # so the standalone browser window and HWND_TOPMOST promoter survive after short-lived CLI calls exit!
        if daemon_up:
            try:
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                req = urllib.request.Request(
                    f"http://127.0.0.1:{int(port)}/api/v1/setup/launch",
                    data=json.dumps({"reason": reason, "account": slug}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with opener.open(req, timeout=4.0) as resp:
                    if 200 <= resp.status < 300:
                        data = json.loads(resp.read().decode("utf-8"))
                        if data.get("opened"):
                            opened = True
                            launch_method = f"daemon:{data.get('launch_method', 'standalone_browser')}"
                            launched_url = str(data.get("url") or canonical_url)
            except Exception:
                opened = False

        if not opened:
            from .setup_window import spawn_standalone_setup_window

            ok_app, method, app_url = spawn_standalone_setup_window(
                reason=reason,
                account=slug,
                config_dir=config_dir,
                port=port,
                prefer_https=is_server_manager_running(),
                wait_for_promote=True,
            )
            if ok_app:
                opened = True
                launch_method = method
                launched_url = app_url
            else:
                fallback_url = f"http://127.0.0.1:{int(port)}/setup?{qs}"
                try:
                    opened = bool(webbrowser.open(fallback_url, new=2))
                    launch_method = f"webbrowser_fallback:{method}"
                    launched_url = fallback_url
                except Exception:
                    opened = False

    try:
        marker.write_text(
            json.dumps({"ts": now, "url": launched_url, "canonical_url": canonical_url, "reason": reason, "account": slug}) + "\n",
            encoding="utf-8",
        )
        tighten_file_permissions(marker)
    except Exception:
        pass

    return {
        "opened": opened,
        "launch_method": launch_method,
        "throttled": False,
        "daemon_running": daemon_up,
        "url": launched_url,
        "canonical_url": canonical_url,
        "reason": reason,
        "account": slug,
    }


def open_one_legal_in_user_browser(
    url: str = f"{ONE_LEGAL_ORIGIN}/Dashboard",
    *,
    browser_id: str | None = None,
    profile_directory: str | None = None,
    account_hint: str | None = None,
    new_window: bool = False,
) -> dict[str, Any]:
    """Open One Legal directly in the resolved `--profile-directory` of the user's real Chromium browser."""
    from .browser_profiles import launch_browser_with_profile

    return launch_browser_with_profile(
        url,
        browser_id=browser_id,
        profile_directory=profile_directory,
        account_hint=account_hint,
        mcp_id="roshi-one-legal-mcp",
        new_window=new_window,
        allow_server_manager_delegation=True,
    )

