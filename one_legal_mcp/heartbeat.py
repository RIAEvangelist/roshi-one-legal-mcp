"""Proactive session keep-alive heartbeat for One Legal accounts.

Keeps `platform.onelegal.com` (`olp-hybrid-prod`, `ASP.NET_SessionId`) and
`idp.onelegal.com` (`.AspNetCore.Identity.Application`, `idsrv.session`) warm so
interactive docket syncs, downloads, and MCP tool calls rarely need a full
headless Playwright password re-login.

Modes:
  - `http_with_playwright_fallback` (default): ~0 MB idle RAM. Periodically sends
    lightweight HTTP pings to `/PlatformUi/GetUiConfigs` and
    `idp.onelegal.com/connect/checksession`, persisting any sliding `Set-Cookie`
    headers. If the platform cookie expires while `idp.onelegal.com` is reachable,
    attempts a silent OIDC redirect first (no password submit while the IdP cookie
    is live), falling back to headless Playwright DPAPI re-login under
    `account_wizard_lock` only if the IdP session itself hard-expired.
  - `playwright_persistent`: Opt-in persistent headless Playwright context kept open
    on `/Dashboard`, syncing fresh browser cookies back into `cookies.enc` on each pulse.
  - `off`: Disabled (re-authenticates lazily on demand).
"""

from __future__ import annotations

import datetime as dt
import json
import threading
import time
from pathlib import Path
from typing import Any

from .auth import AccountStore, is_one_legal_reachable
from .client import OneLegalClient, account_wizard_lock
from .config import DEFAULT_CONFIG_DIR, ONE_LEGAL_IDP_ORIGIN, ONE_LEGAL_ORIGIN

VALID_HEARTBEAT_MODES = ("http_with_playwright_fallback", "playwright_persistent", "off")
DEFAULT_HEARTBEAT_INTERVAL_SECONDS = 720  # 12 minutes
MIN_HEARTBEAT_INTERVAL_SECONDS = 60
MAX_HEARTBEAT_INTERVAL_SECONDS = 7200
DEFAULT_IDLE_TIMEOUT_SECONDS = 1800  # 30 minutes of inactivity pauses outbound pings
MIN_IDLE_TIMEOUT_SECONDS = 120
MAX_IDLE_TIMEOUT_SECONDS = 14400


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def _heartbeat_config_path(config_dir: Path | None = None) -> Path:
    base = Path(config_dir or DEFAULT_CONFIG_DIR)
    base.mkdir(parents=True, exist_ok=True)
    return base / "heartbeat.json"


def load_heartbeat_config(config_dir: Path | None = None) -> dict[str, Any]:
    path = _heartbeat_config_path(config_dir)
    default = {
        "enabled": True,
        "mode": "http_with_playwright_fallback",
        "interval_seconds": DEFAULT_HEARTBEAT_INTERVAL_SECONDS,
        "allow_auto_relogin": True,
        "only_when_active": True,
        "idle_timeout_seconds": DEFAULT_IDLE_TIMEOUT_SECONDS,
    }
    if not path.exists():
        return default
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return default
        mode = str(raw.get("mode") or default["mode"])
        if mode not in VALID_HEARTBEAT_MODES:
            mode = default["mode"]
        interval = int(raw.get("interval_seconds") or default["interval_seconds"])
        interval = max(MIN_HEARTBEAT_INTERVAL_SECONDS, min(MAX_HEARTBEAT_INTERVAL_SECONDS, interval))
        idle_timeout = int(raw.get("idle_timeout_seconds") or default["idle_timeout_seconds"])
        idle_timeout = max(MIN_IDLE_TIMEOUT_SECONDS, min(MAX_IDLE_TIMEOUT_SECONDS, idle_timeout))
        return {
            "enabled": bool(raw.get("enabled", True)) and mode != "off",
            "mode": mode,
            "interval_seconds": interval,
            "allow_auto_relogin": bool(raw.get("allow_auto_relogin", True)),
            "only_when_active": bool(raw.get("only_when_active", True)),
            "idle_timeout_seconds": idle_timeout,
        }
    except Exception:
        return default


def save_heartbeat_config(cfg: dict[str, Any], config_dir: Path | None = None) -> dict[str, Any]:
    cur = load_heartbeat_config(config_dir)
    mode = str(cfg.get("mode", cur["mode"]))
    if mode not in VALID_HEARTBEAT_MODES:
        raise ValueError(f"Invalid heartbeat mode {mode!r}; expected one of {VALID_HEARTBEAT_MODES}")
    interval = int(cfg.get("interval_seconds", cur["interval_seconds"]))
    interval = max(MIN_HEARTBEAT_INTERVAL_SECONDS, min(MAX_HEARTBEAT_INTERVAL_SECONDS, interval))
    idle_timeout = int(cfg.get("idle_timeout_seconds", cur["idle_timeout_seconds"]))
    idle_timeout = max(MIN_IDLE_TIMEOUT_SECONDS, min(MAX_IDLE_TIMEOUT_SECONDS, idle_timeout))
    enabled = bool(cfg.get("enabled", cur["enabled"]))
    if mode == "off":
        enabled = False
    merged = {
        "enabled": enabled,
        "mode": mode,
        "interval_seconds": interval,
        "allow_auto_relogin": bool(cfg.get("allow_auto_relogin", cur["allow_auto_relogin"])),
        "only_when_active": bool(cfg.get("only_when_active", cur["only_when_active"])),
        "idle_timeout_seconds": idle_timeout,
        "updated_at": _now_iso(),
    }
    path = _heartbeat_config_path(config_dir)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(merged, indent=2), encoding="utf-8")
    tmp.replace(path)
    return merged


def inspect_cookie_metadata(store: AccountStore, alias: str) -> list[dict[str, Any]]:
    """Return safe cookie metadata (domain, name, flags, expiry delta — NEVER values)."""
    cookies = store.load_cookies(alias)
    now = time.time()
    out: list[dict[str, Any]] = []
    for c in sorted(cookies, key=lambda x: (str(x.get("domain") or ""), str(x.get("name") or ""))):
        exp = c.get("expires")
        if isinstance(exp, (int, float)) and exp > 0:
            exp_min: float | None = round((exp - now) / 60.0, 1)
            kind = "persistent"
        else:
            exp_min = None
            kind = "session"
        out.append(
            {
                "domain": str(c.get("domain") or ""),
                "name": str(c.get("name") or ""),
                "http_only": bool(c.get("httpOnly")),
                "secure": bool(c.get("secure")),
                "kind": kind,
                "expires_in_minutes": exp_min,
            }
        )
    return out


def pulse_account_session(
    store: AccountStore,
    alias: str,
    *,
    allow_auto_relogin: bool = True,
    mode: str = "http_with_playwright_fallback",
) -> dict[str, Any]:
    """Send a single keep-alive heartbeat pulse for one account.

    Never echoes cookie values or passwords. Uses `account_wizard_lock` around any
    re-authentication step so it never collides with an active order wizard.
    """
    t0 = time.perf_counter()
    try:
        profile = store.get_account(alias)
    except FileNotFoundError:
        return {"account": alias, "status": "missing_account", "ok": False}

    if not store.load_cookies(alias) and not store.load_credentials(alias):
        return {
            "account": alias,
            "status": "no_credentials_or_cookies",
            "ok": False,
            "pulsed_at": _now_iso(),
        }

    if mode == "off":
        return {"account": alias, "status": "disabled", "ok": True, "pulsed_at": _now_iso()}

    # Non-blocking check: if an interactive order wizard holds the lock right now, skip gently.
    try:
        client = OneLegalClient(store=store, alias=alias, auto_refresh=False, prompt_on_auth_failure=False)
    except Exception as exc:
        return {
            "account": alias,
            "status": "error",
            "ok": False,
            "error": str(exc),
            "pulsed_at": _now_iso(),
        }

    sliding_cookies_updated: list[str] = []
    platform_status = 0
    idp_status = 0
    method_used = "http_ping"

    try:
        # 1. Lightweight platform ping (keeps olp-hybrid-prod & ASP.NET_SessionId warm)
        r_plat = client._http.get(
            f"{ONE_LEGAL_ORIGIN}/PlatformUi/GetUiConfigs",
            headers={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"},
            follow_redirects=False,
        )
        platform_status = r_plat.status_code
        set_plat = [h.split("=", 1)[0].strip() for h in r_plat.headers.get_list("set-cookie")]
        if set_plat:
            sliding_cookies_updated.extend(set_plat)

        # 2. Lightweight IdP checksession ping (keeps IdentityServer cookie warm)
        try:
            r_idp = client._http.get(
                f"{ONE_LEGAL_IDP_ORIGIN}/connect/checksession",
                follow_redirects=False,
            )
            idp_status = r_idp.status_code
            set_idp = [h.split("=", 1)[0].strip() for h in r_idp.headers.get_list("set-cookie")]
            if set_idp:
                sliding_cookies_updated.extend(set_idp)
        except Exception:
            idp_status = 0

        if sliding_cookies_updated:
            try:
                client._persist_sliding_cookies()
            except Exception:
                pass

        is_alive = platform_status == 200 and not client._is_login_redirect(r_plat)
        if is_alive:
            if profile.auth_state != "ok":
                profile.auth_state = "ok"
                profile.last_auth_error = ""
            profile.last_verified_at = _now_iso()
            store.save_account(profile)
            return {
                "account": alias,
                "status": "alive",
                "ok": True,
                "method": method_used,
                "platform_http": platform_status,
                "idp_http": idp_status,
                "sliding_cookies_refreshed": sorted(set(sliding_cookies_updated)),
                "cookie_count": len(store.load_cookies(alias)),
                "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
                "pulsed_at": _now_iso(),
            }

        # 3. Session expired — verify reachability before attempting refresh
        if not is_one_legal_reachable():
            return {
                "account": alias,
                "status": "one_legal_unreachable",
                "ok": False,
                "method": "reachability_check",
                "platform_http": platform_status,
                "idp_http": idp_status,
                "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
                "pulsed_at": _now_iso(),
            }

        # 4. Try silent OIDC cookie bounce (GET /Dashboard following redirects — re-mints
        #    olp-hybrid-prod without re-typing password whenever IdP cookie is still valid!)
        try:
            r_bounce = client._http.get(f"{ONE_LEGAL_ORIGIN}/Dashboard", follow_redirects=True)
            if r_bounce.status_code == 200 and ONE_LEGAL_ORIGIN in str(r_bounce.url) and not client._is_login_redirect(r_bounce):
                try:
                    client._persist_sliding_cookies()
                except Exception:
                    pass
                profile.auth_state = "ok"
                profile.last_auth_error = ""
                profile.last_verified_at = _now_iso()
                store.save_account(profile)
                return {
                    "account": alias,
                    "status": "refreshed_oidc_silent",
                    "ok": True,
                    "method": "oidc_silent_bounce",
                    "platform_http": r_bounce.status_code,
                    "idp_http": idp_status,
                    "cookie_count": len(store.load_cookies(alias)),
                    "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
                    "pulsed_at": _now_iso(),
                }
        except Exception:
            pass

        # 5. Optional headless Playwright DPAPI re-mint under cross-process wizard lock
        if allow_auto_relogin and store.load_credentials(alias):
            try:
                with account_wizard_lock(alias, config_dir=store.config_dir, timeout_seconds=10.0):
                    store.login_via_browser(alias, headless=True, use_stored_credentials=True)
                profile = store.get_account(alias)
                profile.auth_state = "ok"
                profile.last_auth_error = ""
                profile.last_verified_at = _now_iso()
                store.save_account(profile)
                return {
                    "account": alias,
                    "status": "reauthenticated_playwright",
                    "ok": True,
                    "method": "playwright_dpapi_relogin",
                    "platform_http": platform_status,
                    "idp_http": idp_status,
                    "cookie_count": len(store.load_cookies(alias)),
                    "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
                    "pulsed_at": _now_iso(),
                }
            except Exception as exc:
                return {
                    "account": alias,
                    "status": "reauth_failed",
                    "ok": False,
                    "method": "playwright_dpapi_relogin",
                    "error": str(exc),
                    "platform_http": platform_status,
                    "idp_http": idp_status,
                    "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
                    "pulsed_at": _now_iso(),
                }

        return {
            "account": alias,
            "status": "session_expired",
            "ok": False,
            "method": method_used,
            "platform_http": platform_status,
            "idp_http": idp_status,
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
            "pulsed_at": _now_iso(),
        }
    except Exception as exc:
        return {
            "account": alias,
            "status": "network_error",
            "ok": False,
            "error": str(exc),
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
            "pulsed_at": _now_iso(),
        }
    finally:
        client.close()


class SessionHeartbeatWorker:
    """Background daemon thread keeping configured One Legal sessions warm."""

    def __init__(self, store: AccountStore) -> None:
        self.store = store
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._account_stats: dict[str, dict[str, Any]] = {}
        self._last_cycle_at: str = ""
        self._last_pulse_epoch: float = 0.0
        self._next_cycle_epoch: float = 0.0
        self._last_activity_epoch: float = time.time()
        self._last_activity_source: str = "startup"
        self._paused_for_idle: bool = False
        # Optional persistent Playwright handle (only created if mode == "playwright_persistent")
        self._pw_lock = threading.Lock()

    def touch_activity(self, source: str = "api") -> None:
        """Record interactive activity so activity-gated heartbeat stays warm or wakes from idle."""
        now = time.time()
        wake = False
        with self._lock:
            self._last_activity_epoch = now
            if source:
                self._last_activity_source = str(source)[:120]
            if self._paused_for_idle:
                self._paused_for_idle = False
                wake = True
        if wake and self.is_running:
            self._wake_event.set()

    def is_active(self, cfg: dict[str, Any] | None = None, *, now: float | None = None) -> bool:
        """Return True when the session heartbeat is permitted to send keep-alive pulses."""
        eff = cfg if cfg is not None else load_heartbeat_config(self.store.config_dir)
        if not eff.get("only_when_active", True):
            return True
        cur = time.time() if now is None else float(now)
        with self._lock:
            last_act = self._last_activity_epoch
        idle_limit = float(eff.get("idle_timeout_seconds", DEFAULT_IDLE_TIMEOUT_SECONDS))
        return (cur - last_act) < idle_limit

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.is_running:
            return
        cfg = load_heartbeat_config(self.store.config_dir)
        if not cfg["enabled"]:
            return
        self._stop_event.clear()
        self._wake_event.clear()
        self._thread = threading.Thread(
            target=self._loop,
            name="one-legal-session-heartbeat",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._wake_event.set()
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None

    def _record_result(self, res: dict[str, Any]) -> None:
        alias = str(res.get("account") or "default")
        with self._lock:
            prev = self._account_stats.get(alias) or {
                "consecutive_ok": 0,
                "total_pulses": 0,
                "silent_oidc_refreshes": 0,
                "playwright_reauths": 0,
                "failures": 0,
            }
            prev["total_pulses"] += 1
            if res.get("ok"):
                prev["consecutive_ok"] += 1
            else:
                prev["consecutive_ok"] = 0
                prev["failures"] += 1
            if res.get("status") == "refreshed_oidc_silent":
                prev["silent_oidc_refreshes"] += 1
            elif res.get("status") == "reauthenticated_playwright":
                prev["playwright_reauths"] += 1
            prev["last_result"] = res
            self._account_stats[alias] = prev
            self._last_cycle_at = _now_iso()

    def pulse_now(self, account: str = "", *, mark_active: bool = True) -> dict[str, Any]:
        if mark_active:
            self.touch_activity("manual_pulse")
        cfg = load_heartbeat_config(self.store.config_dir)
        mode = cfg["mode"] if cfg["mode"] != "off" else "http_with_playwright_fallback"
        accounts = (
            [account]
            if account
            else [a.alias for a in self.store.list_accounts()]
        )
        results: list[dict[str, Any]] = []
        for alias in accounts:
            if mode == "playwright_persistent":
                res = self._pulse_via_playwright(alias)
            else:
                res = pulse_account_session(
                    self.store,
                    alias,
                    allow_auto_relogin=cfg.get("allow_auto_relogin", True),
                    mode=mode,
                )
            self._record_result(res)
            results.append(res)
        with self._lock:
            self._last_pulse_epoch = time.time()
        return {
            "pulsed_at": _now_iso(),
            "mode": mode,
            "results": results,
            "all_ok": all(r.get("ok") for r in results) if results else True,
        }

    def _pulse_via_playwright(self, alias: str) -> dict[str, Any]:
        """Run a headless Playwright persistent-profile keep-alive check and export cookies."""
        t0 = time.perf_counter()
        if not is_one_legal_reachable():
            return {
                "account": alias,
                "status": "one_legal_unreachable",
                "ok": False,
                "method": "playwright_persistent",
                "pulsed_at": _now_iso(),
            }
        try:
            with self._pw_lock, account_wizard_lock(alias, config_dir=self.store.config_dir, timeout_seconds=15.0):
                from playwright.sync_api import sync_playwright

                prof = self.store.get_account(alias)
                prof_dir = Path(prof.profile_dir) if prof.profile_dir else (self.store.accounts_dir / alias / "browser_profile")
                prof_dir.mkdir(parents=True, exist_ok=True)
                with sync_playwright() as p:
                    ctx = p.chromium.launch_persistent_context(
                        user_data_dir=str(prof_dir),
                        headless=True,
                        args=["--disable-blink-features=AutomationControlled"],
                    )
                    try:
                        existing = self.store.load_cookies(alias)
                        if existing:
                            try:
                                ctx.add_cookies(existing)
                            except Exception:
                                pass
                        page = ctx.pages[0] if ctx.pages else ctx.new_page()
                        page.goto(f"{ONE_LEGAL_ORIGIN}/Dashboard", wait_until="domcontentloaded", timeout=25_000)
                        page.wait_for_timeout(1500)
                        url_now = page.url or ""
                        if ONE_LEGAL_IDP_ORIGIN in url_now:
                            ctx.close()
                            self.store.login_via_browser(alias, headless=True, use_stored_credentials=True)
                            return {
                                "account": alias,
                                "status": "reauthenticated_playwright",
                                "ok": True,
                                "method": "playwright_persistent",
                                "cookie_count": len(self.store.load_cookies(alias)),
                                "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
                                "pulsed_at": _now_iso(),
                            }
                        fresh_cookies = ctx.cookies()
                        if fresh_cookies:
                            self.store.save_cookies(alias, fresh_cookies)
                    finally:
                        try:
                            ctx.close()
                        except Exception:
                            pass
            prof = self.store.get_account(alias)
            if prof:
                prof.auth_state = "ok"
                prof.last_auth_error = ""
                prof.last_verified_at = _now_iso()
                self.store.save_account(prof)
            return {
                "account": alias,
                "status": "alive",
                "ok": True,
                "method": "playwright_persistent",
                "cookie_count": len(self.store.load_cookies(alias)),
                "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
                "pulsed_at": _now_iso(),
            }
        except Exception as exc:
            return {
                "account": alias,
                "status": "error",
                "ok": False,
                "method": "playwright_persistent",
                "error": str(exc),
                "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
                "pulsed_at": _now_iso(),
            }

    def configure(self, updates: dict[str, Any]) -> dict[str, Any]:
        cfg = save_heartbeat_config(updates, self.store.config_dir)
        if cfg["enabled"]:
            if not self.is_running:
                self.start()
            else:
                self._wake_event.set()
        else:
            self.stop()
        return self.status()

    def status(self) -> dict[str, Any]:
        cfg = load_heartbeat_config(self.store.config_dir)
        now = time.time()
        with self._lock:
            stats_copy = json.loads(json.dumps(self._account_stats, default=str))
            last_at = self._last_cycle_at
            next_ep = self._next_cycle_epoch
            last_act_ep = self._last_activity_epoch
            last_act_src = self._last_activity_source
        idle_secs = round(max(0.0, now - last_act_ep), 1)
        active_now = self.is_active(cfg, now=now)
        if not cfg["enabled"]:
            state = "disabled"
        elif active_now:
            state = "active"
        else:
            state = "idle_paused"
        next_iso = (
            dt.datetime.fromtimestamp(next_ep, tz=dt.timezone.utc).isoformat()
            if (self.is_running and state == "active" and next_ep > now)
            else ""
        )
        last_act_iso = (
            dt.datetime.fromtimestamp(last_act_ep, tz=dt.timezone.utc).isoformat()
            if last_act_ep > 0
            else ""
        )
        accounts_meta = {
            a.alias: {
                "auth_state": a.auth_state,
                "cookies": inspect_cookie_metadata(self.store, a.alias),
                "stats": stats_copy.get(a.alias) or {},
            }
            for a in self.store.list_accounts()
        }
        idle_min = max(1, round(int(cfg["idle_timeout_seconds"]) / 60))
        gate_note = (
            f" Runs only while active (auto-pauses with zero outbound pings after {idle_min}m idle)."
            if cfg.get("only_when_active", True)
            else " Runs continuously while the daemon is up."
        )
        return {
            "running": self.is_running,
            "enabled": cfg["enabled"],
            "state": state,
            "mode": cfg["mode"],
            "interval_seconds": cfg["interval_seconds"],
            "allow_auto_relogin": cfg["allow_auto_relogin"],
            "only_when_active": cfg["only_when_active"],
            "idle_timeout_seconds": cfg["idle_timeout_seconds"],
            "active_now": active_now,
            "idle_seconds": idle_secs,
            "last_activity_at": last_act_iso,
            "last_activity_source": last_act_src,
            "last_cycle_at": last_at,
            "next_cycle_at": next_iso,
            "accounts": accounts_meta,
            "note": (
                "Keeps platform.onelegal.com & idp.onelegal.com cookies warm via lightweight HTTP "
                "pings (~0 MB idle RAM), trying silent OIDC bounce before headless Playwright DPAPI re-login."
                + gate_note
                if cfg["mode"] == "http_with_playwright_fallback"
                else (
                    "Runs periodic headless Playwright persistent-profile visits to /Dashboard." + gate_note
                    if cfg["mode"] == "playwright_persistent"
                    else "Heartbeat disabled; sessions refresh lazily on demand."
                )
            ),
        }

    def _loop(self) -> None:
        # Wait briefly on startup so daemon HTTP port answers immediately before first pulse
        if self._stop_event.wait(timeout=15.0):
            return
        while not self._stop_event.is_set():
            cfg = load_heartbeat_config(self.store.config_dir)
            if not cfg["enabled"]:
                break
            now = time.time()
            if cfg.get("only_when_active", True) and not self.is_active(cfg, now=now):
                with self._lock:
                    self._paused_for_idle = True
                    self._next_cycle_epoch = 0.0
                self._wake_event.clear()
                # Sleep with zero outbound One Legal requests until interactive activity wakes us
                self._wake_event.wait(timeout=60.0)
                continue

            with self._lock:
                self._paused_for_idle = False
                last_pulse = self._last_pulse_epoch
            interval = float(cfg["interval_seconds"])
            since_pulse = now - last_pulse if last_pulse > 0 else interval

            if since_pulse >= interval:
                try:
                    if self.store.list_accounts():
                        self.pulse_now(mark_active=False)
                except Exception:
                    pass
                wait_for = interval
            else:
                wait_for = max(1.0, interval - since_pulse)

            if cfg.get("only_when_active", True):
                with self._lock:
                    last_act = self._last_activity_epoch
                until_idle = max(1.0, (last_act + float(cfg["idle_timeout_seconds"])) - time.time() + 0.5)
                sleep_slice = min(wait_for, until_idle)
            else:
                sleep_slice = wait_for

            with self._lock:
                self._next_cycle_epoch = time.time() + wait_for
            self._wake_event.clear()
            self._wake_event.wait(timeout=sleep_slice)
