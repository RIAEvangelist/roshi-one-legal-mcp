"""Keisaku-style standalone chromeless desktop popup for One Legal Account Access Setup.

Launches an always-on-top Chrome/Edge `--app=` native desktop window (no tabs, no URL bar)
whenever:
  1. Roshi's One Legal MCP is installed / started with no stored credentials, OR
  2. Stored One Legal credentials fail while One Legal (`idp.onelegal.com`) is online & reachable.

Matches the exact cross-platform window-launch and promotion architecture of
`roshi-server-manager-mcp/server_manager_mcp/keisaku.py`.
"""

from __future__ import annotations

import base64
import html
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any

from . import CANONICAL_HOSTNAME, DEFAULT_DASHBOARD_PORT, __version__
from .crypto import active_crypto_backend

_ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"
WINDOW_TITLE_MARKER = "ROSHI'S ONE LEGAL ACCOUNT SETUP"


def _logo_data_uri() -> str:
    logo = _ASSETS_DIR / "logo.png"
    if not logo.exists():
        return ""
    return f"data:image/png;base64,{base64.b64encode(logo.read_bytes()).decode('ascii')}"


def get_desktop_session_info() -> dict[str, Any]:
    """Detect whether the current process runs on the real interactive Windows `Default` desktop vs an isolated sandbox desktop."""
    info: dict[str, Any] = {
        "os": sys.platform,
        "desktop_name": "Default",
        "is_interactive_default": True,
        "warning": "",
    }
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            u = ctypes.windll.user32
            k = ctypes.windll.kernel32
            hdesk = u.GetThreadDesktop(k.GetCurrentThreadId())
            buf = ctypes.create_unicode_buffer(256)
            needed = wintypes.DWORD()
            if u.GetUserObjectInformationW(hdesk, 2, buf, ctypes.sizeof(buf), ctypes.byref(needed)):
                dname = buf.value or "Default"
                info["desktop_name"] = dname
                if dname.lower() != "default":
                    info["is_interactive_default"] = False
                    info["warning"] = (
                        f"Process is running inside an isolated Windows desktop ('{dname}'), "
                        "so GUI windows spawned here cannot appear on your main Default desktop."
                    )
        except Exception:
            pass
    elif sys.platform.startswith("linux") and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        info["desktop_name"] = "headless"
        info["is_interactive_default"] = False
        info["warning"] = "No DISPLAY/WAYLAND_DISPLAY detected (headless Linux session)."
    return info


def find_app_mode_browser() -> tuple[str | None, str]:
    """Locate Edge/Chrome/Brave/Chromium supporting chromeless `--app=<url>` windows."""
    if sys.platform == "win32":
        candidates = [
            (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", "Microsoft Edge"),
            (r"C:\Program Files\Microsoft\Edge\Application\msedge.exe", "Microsoft Edge"),
            (r"C:\Program Files\Google\Chrome\Application\chrome.exe", "Google Chrome"),
            (r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe", "Google Chrome"),
            (str(Path.home() / r"AppData\Local\Google\Chrome\Application\chrome.exe"), "Google Chrome"),
            (r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe", "Brave"),
        ]
        for exe, label in candidates:
            if Path(exe).exists():
                return (exe, label)
    elif sys.platform == "darwin":
        candidates = [
            ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "Google Chrome"),
            ("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge", "Microsoft Edge"),
            ("/Applications/Brave Browser.app/Contents/MacOS/Brave Browser", "Brave"),
        ]
        for exe, label in candidates:
            if Path(exe).exists():
                return (exe, label)
    else:
        for bin_name, label in (
            ("google-chrome", "Google Chrome"),
            ("google-chrome-stable", "Google Chrome"),
            ("chromium", "Chromium"),
            ("chromium-browser", "Chromium"),
            ("microsoft-edge", "Microsoft Edge"),
            ("brave-browser", "Brave"),
        ):
            found = shutil.which(bin_name)
            if found:
                return (found, label)
    return (None, "")


def _win32_promote_setup_window() -> None:
    """Center the standalone One Legal Setup window and set HWND_TOPMOST on Windows."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        for _ in range(32):
            time.sleep(0.25)
            found: list[int] = []

            def _cb(hwnd: int, _lparam: int) -> bool:
                if not user32.IsWindowVisible(hwnd):
                    return True
                n = user32.GetWindowTextLengthW(hwnd)
                if n <= 0:
                    return True
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                if WINDOW_TITLE_MARKER in buf.value.upper():
                    found.append(hwnd)
                return True

            user32.EnumWindows(EnumWindowsProc(_cb), 0)
            if found:
                hwnd = found[0]
                sw = user32.GetSystemMetrics(0)
                sh = user32.GetSystemMetrics(1)
                w, h = 680, 690
                x = max(20, (sw - w) // 2)
                y = max(20, (sh - h) // 3)
                # Ensure foreground promotion works even when launched from a background daemon
                fg = user32.GetForegroundWindow()
                fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
                cur_tid = ctypes.windll.kernel32.GetCurrentThreadId()
                attached = False
                if fg_tid and fg_tid != cur_tid:
                    attached = bool(user32.AttachThreadInput(fg_tid, cur_tid, True))
                try:
                    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                    user32.SetWindowPos(hwnd, -1, x, y, w, h, 0x0040)  # HWND_TOPMOST | SWP_SHOWWINDOW
                    user32.BringWindowToTop(hwnd)
                    user32.SetForegroundWindow(hwnd)
                finally:
                    if attached:
                        user32.AttachThreadInput(fg_tid, cur_tid, False)
                return
    except Exception:
        pass


def _promote_setup_window(proc_pid: int) -> None:
    if sys.platform == "win32":
        _win32_promote_setup_window()
        return
    if sys.platform == "darwin" and shutil.which("osascript"):
        for _ in range(12):
            time.sleep(0.3)
            try:
                res = subprocess.run(
                    [
                        "osascript",
                        "-e",
                        f'tell application "System Events" to set frontmost of first process whose unix id is {int(proc_pid)} to true',
                    ],
                    capture_output=True,
                    timeout=2.0,
                )
                if res.returncode == 0:
                    return
            except Exception:
                return
        return
    if sys.platform.startswith("linux"):
        wmctrl = shutil.which("wmctrl")
        xdotool = shutil.which("xdotool")
        for _ in range(15):
            time.sleep(0.3)
            try:
                if wmctrl:
                    r = subprocess.run([wmctrl, "-r", WINDOW_TITLE_MARKER, "-b", "add,above"], capture_output=True, timeout=2.0)
                    if r.returncode == 0:
                        subprocess.run([wmctrl, "-a", WINDOW_TITLE_MARKER], capture_output=True, timeout=2.0)
                        return
                elif xdotool:
                    r = subprocess.run([xdotool, "search", "--name", WINDOW_TITLE_MARKER, "windowactivate"], capture_output=True, timeout=2.0)
                    if r.returncode == 0:
                        return
            except Exception:
                return


def _hostname_resolves(hostname: str) -> bool:
    try:
        socket.getaddrinfo(hostname, None)
        return True
    except OSError:
        return False


def spawn_standalone_setup_window(
    *,
    reason: str = "account",
    account: str = "default",
    config_dir: Path,
    port: int = DEFAULT_DASHBOARD_PORT,
    prefer_https: bool = False,
    wait_for_promote: bool = False,
) -> tuple[bool, str, str]:
    """Launch the standalone chromeless One Legal Account Setup desktop window (like Keisaku)."""
    desk = get_desktop_session_info()
    if not desk.get("is_interactive_default", True):
        return (False, f"isolated_desktop:{desk.get('desktop_name', 'unknown')}", "")

    exe, browser_name = find_app_mode_browser()
    if not exe:
        return (False, "no_app_browser_found", "")

    qs = urllib.parse.urlencode({"reason": reason, "account": account})
    if prefer_https and _hostname_resolves(CANONICAL_HOSTNAME):
        url = f"https://{CANONICAL_HOSTNAME}/setup?{qs}"
    else:
        # Reliable loopback binding for the local chromeless app window (never fails on unsynced hosts)
        url = f"http://127.0.0.1:{int(port)}/setup?{qs}"

    profile_dir = config_dir / "setup_app_profile"
    profile_dir.mkdir(parents=True, exist_ok=True)

    cmd = [
        exe,
        f"--app={url}",
        f"--user-data-dir={profile_dir}",
        "--window-size=680,690",
        "--new-window",
        "--no-first-run",
        "--no-default-browser-check",
        "--no-proxy-server",
        "--disable-extensions",
    ]
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper() not in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY")
    }
    kwargs: dict[str, Any] = {
        "env": env,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "stdin": subprocess.DEVNULL,
    }
    if sys.platform == "win32":
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 1
        kwargs["startupinfo"] = si
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        kwargs["start_new_session"] = True

    try:
        proc = subprocess.Popen(cmd, **kwargs)
        promo = threading.Thread(
            target=_promote_setup_window,
            args=(proc.pid,),
            daemon=True,
            name="roshi-onelegal-promote-setup",
        )
        promo.start()
        if wait_for_promote:
            promo.join(timeout=5.0)
        return (True, f"standalone_browser:{browser_name}", url)
    except Exception:
        return (False, "browser_launch_failed", url)


def render_standalone_setup_html(
    *,
    reason: str = "account",
    account: str = "default",
    email: str = "",
    error_message: str = "",
) -> str:
    """Render the dedicated Arcane-OS-style standalone desktop Account Access Setup app window."""
    esc = lambda s: html.escape(str(s or ""), quote=True)
    is_reauth = reason.strip().lower() in ("reauth", "credentials_invalid")
    accent_border = "#ef4444" if is_reauth else "#d4a853"
    badge_text = "CREDENTIALS FAILED · ONE LEGAL IS ONLINE" if is_reauth else "ACCOUNT ACCESS SETUP REQUIRED"
    badge_cls = "sev" if is_reauth else "gold"
    heading = "Update Your One Legal Credentials" if is_reauth else "Save Your One Legal Account Credentials"
    subtitle = (
        "One Legal (idp.onelegal.com) is online and reachable, but your stored credentials were rejected. "
        "Update your password below so all your AI runners can re-authenticate automatically."
        if is_reauth
        else "One Legal sessions expire quickly, so Roshi's One Legal MCP encrypts your login locally via OS protection and re-authenticates automatically across Antigravity, Codex, Hermes, VS Code, and CLI."
    )
    logo_uri = _logo_data_uri()
    logo_tag = f'<img src="{logo_uri}" alt="Roshi One Legal MCP" />' if logo_uri else ""
    crypto_desc = esc(active_crypto_backend())
    err_block = (
        f'<div class="alert-err">{esc(error_message)}</div>'
        if error_message
        else ""
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{WINDOW_TITLE_MARKER} — Roshi's One Legal MCP</title>
  <link rel="icon" type="image/png" href="/assets/logo.png" />
  <style>
    :root {{
      --bg: #08101c; --card: #0e192b; --border: #263854; --gold: #d4a853;
      --gold-soft: #f2cf83; --cyan: #38bdf8; --text: #eef4fc; --muted: #9fb2c9;
      --ok: #34d399; --err: #f87171; --ring: {accent_border};
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0; min-height: 100vh; font-family: Inter, system-ui, -apple-system, "Segoe UI", sans-serif;
      background: radial-gradient(circle at 15% 0%, rgba(56,189,248,.12), transparent 28rem), var(--bg);
      color: var(--text); border: 3px solid var(--ring);
      animation: borderGlow 2.2s ease-in-out infinite alternate;
      display: flex; flex-direction: column;
    }}
    @keyframes borderGlow {{ from {{ border-color: var(--ring); }} to {{ border-color: var(--cyan); }} }}
    .head {{
      display: flex; align-items: center; gap: 14px; padding: 16px 20px;
      background: linear-gradient(90deg, rgba(212,168,83,.16), rgba(14,25,43,.96));
      border-bottom: 1px solid var(--border);
    }}
    .head img {{ width: 58px; height: 58px; object-fit: contain; flex: none; }}
    .pill {{
      display: inline-block; font-size: 11px; font-weight: 700; padding: 2px 10px;
      border-radius: 999px; font-family: ui-monospace, Consolas, monospace; margin-bottom: 6px;
    }}
    .pill.gold {{ background: rgba(212,168,83,.18); color: var(--gold-soft); border: 1px solid var(--gold); }}
    .pill.sev {{ background: rgba(239,68,68,.2); color: #fecaca; border: 1px solid #ef4444; }}
    h1 {{ margin: 0; font-size: 18px; color: var(--gold-soft); line-height: 1.25; }}
    .sub {{ margin: 4px 0 0; font-size: 12.8px; color: var(--muted); line-height: 1.45; }}
    main {{ padding: 16px 20px; display: grid; gap: 12px; flex: 1; }}
    .facts {{
      background: #0a1322; border: 1px solid var(--border); border-radius: 10px;
      padding: 10px 13px; display: grid; gap: 6px;
    }}
    .fact-row {{
      display: grid; grid-template-columns: 82px 1fr; gap: 8px; align-items: baseline;
      font-size: 12.2px; color: var(--muted); line-height: 1.45;
    }}
    .fact-lbl {{
      color: var(--cyan); font-size: 10.5px; font-weight: 700; text-transform: uppercase; letter-spacing: .06em;
    }}
    .fact-row strong {{ color: var(--text); font-weight: 600; }}
    .fact-row code {{ color: var(--gold-soft); font-size: 11.8px; }}
    .alert-err {{
      background: rgba(248,113,113,.13); border: 1px solid rgba(248,113,113,.45);
      border-radius: 10px; padding: 10px 12px; font-size: 12.8px; color: #fecaca;
    }}
    .row2 {{ display: grid; grid-template-columns: 0.75fr 1.25fr; gap: 10px; }}
    label.fl {{ display: block; font-size: 12px; font-weight: 600; color: var(--gold-soft); margin-bottom: 4px; }}
    input.field {{
      width: 100%; padding: 10px 12px; border-radius: 9px; border: 1px solid var(--border);
      background: #07101e; color: var(--text); font-size: 13.5px; outline: none;
    }}
    input.field:focus {{ border-color: var(--cyan); }}
    a:focus-visible, button:focus-visible, input:focus-visible, [tabindex]:focus-visible {{
      outline: 2px solid var(--cyan); outline-offset: 2px;
    }}
    .skip-link {{
      position: absolute; top: -64px; inset-inline-start: 16px; z-index: 100;
      padding: 8px 14px; background: var(--gold); color: #08101c; border-radius: 8px;
      font-weight: 700; text-decoration: none;
    }}
    .skip-link:focus, .skip-link:focus-visible {{ top: 12px; }}
    .chk {{ display: flex; align-items: flex-start; gap: 8px; font-size: 12.5px; color: var(--muted); cursor: pointer; }}
    .chk input {{ margin-top: 2px; }}
    .actions {{ display: flex; gap: 10px; align-items: center; margin-top: 2px; }}
    button.primary {{
      flex: 1; padding: 12px 16px; border-radius: 10px; font-size: 14px; font-weight: 700; cursor: pointer;
      background: linear-gradient(135deg, #9a6d1c, #d4a853); border: 1px solid var(--gold-soft); color: #08101c;
    }}
    button.primary:hover {{ filter: brightness(1.08); }}
    button.primary:disabled {{ opacity: 0.55; cursor: wait; }}
    .mokugyo-loader {{
      display: none; align-items: center; gap: 12px; padding: 10px 12px;
      border-radius: 10px; background: #0a1322; border: 1px solid rgba(212,168,83,.4);
    }}
    .mokugyo-loader.show {{ display: flex; }}
    .mokugyo-stage {{ position: relative; width: 46px; height: 38px; flex: none; }}
    .mokugyo-drum {{ position: absolute; bottom: 0; left: 4px; width: 36px; height: 28px; object-fit: contain; animation: mkRes 1.15s ease-in-out infinite; }}
    .mokugyo-mallet {{ position: absolute; top: -4px; right: -2px; width: 32px; height: 26px; object-fit: contain; transform-origin: 85% 65%; animation: mkHit 1.15s ease-in-out infinite; }}
    .mokugyo-ripple {{ position: absolute; top: 6px; left: 10px; width: 24px; height: 24px; border-radius: 50%; border: 1.5px solid var(--gold); opacity: 0; animation: mkRip 1.15s ease-out infinite; }}
    .mokugyo-ripple.r2 {{ border-color: var(--cyan); animation-delay: .14s; }}
    @keyframes mkHit {{ 0%,100% {{ transform: rotate(22deg); }} 38% {{ transform: rotate(-16deg); }} 52% {{ transform: rotate(10deg); }} }}
    @keyframes mkRes {{ 0%,35%,100% {{ transform: scale(1); }} 42% {{ transform: scale(1.06,.95); }} }}
    @keyframes mkRip {{ 0%,36% {{ transform: scale(.4); opacity: 0; }} 42% {{ opacity: .85; }} 100% {{ transform: scale(1.85); opacity: 0; }} }}
    #status {{ font-size: 13px; font-weight: 600; min-height: 20px; color: var(--cyan); }}
    footer {{
      padding: 10px 20px; border-top: 1px solid var(--border);
      display: flex; justify-content: space-between; align-items: center; font-size: 11.5px; color: var(--muted);
    }}
    footer a {{ color: var(--cyan); text-decoration: none; }}
  </style>
</head>
<body>
  <a class="skip-link" href="#main-content">Skip to main content</a>
  <div class="head">
    {logo_tag}
    <div>
      <span class="pill {badge_cls}">{badge_text}</span>
      <h1>{heading}</h1>
      <p class="sub">{subtitle}</p>
    </div>
  </div>
  <main id="main-content" tabindex="-1">
    {err_block}
    <div class="facts">
      <div class="fact-row">
        <span class="fact-lbl">Portal</span>
        <span><code>platform.onelegal.com</code> &amp; <code>idp.onelegal.com</code> — Orders, Clerk Messages, Conformed Copies &amp; Filing.</span>
      </div>
      <div class="fact-row">
        <span class="fact-lbl">Security</span>
        <span>Local <strong>{crypto_desc}</strong> at <code>~/.roshi-one-legal-mcp/</code> — never sent to any AI model.</span>
      </div>
      <div class="fact-row">
        <span class="fact-lbl">Shared</span>
        <span>Works automatically across <strong>Antigravity</strong>, <strong>Codex</strong>, <strong>Hermes</strong>, <strong>Claude Code</strong>, <strong>VS Code</strong> &amp; CLI.</span>
      </div>
    </div>

    <form id="setupForm" onsubmit="saveCredentials(event)" style="display:grid;gap:11px;">
      <div class="row2">
        <div>
          <label class="fl" for="alias">Account Alias</label>
          <input class="field" id="alias" value="{esc(account)}" placeholder="default" required />
        </div>
        <div>
          <label class="fl" for="email">One Legal Email</label>
          <input class="field" id="email" type="email" value="{esc(email)}" placeholder="clerk@yourfirm.com" required autofocus />
        </div>
      </div>
      <div>
        <label class="fl" for="password">One Legal Password</label>
        <input class="field" id="password" type="password" placeholder="Enter your One Legal password" required />
      </div>

      <label class="chk">
        <input type="checkbox" id="verify" checked />
        <span><strong>Verify login immediately</strong> via <code>idp.onelegal.com</code> and cache fresh session cookies.</span>
      </label>
      <label class="chk">
        <input type="checkbox" id="draftOnly" />
        <span><strong>Enable Draft-Only Safety Mode</strong> — AI agents can prepare &amp; save drafts ($0 charged) but cannot submit paid filings.</span>
      </label>

      <div class="actions">
        <button class="primary" id="saveBtn" type="submit">Encrypt, Save &amp; Verify Credentials</button>
      </div>
    </form>

    <div id="loader" class="mokugyo-loader">
      <div class="mokugyo-stage">
        <div class="mokugyo-ripple"></div>
        <div class="mokugyo-ripple r2"></div>
        <img class="mokugyo-drum" src="/assets/mokugyo.png" alt="" />
        <img class="mokugyo-mallet" src="/assets/mokugyo-mallet.png" alt="" />
      </div>
      <span id="loaderTxt" style="font-size:12.8px;color:var(--muted);">Encrypting locally and signing in to idp.onelegal.com...</span>
    </div>
    <div id="status" role="status" aria-live="polite"></div>
  </main>
  <footer>
    <a href="/" target="_blank" rel="noopener">Open Full Court-Clerk Dashboard</a>
    <span>Roshi's One Legal MCP v{__version__} · {esc(CANONICAL_HOSTNAME)}</span>
  </footer>
  <script>
    (function syncSetupDocumentLocale() {{
      try {{
        const prefs = Array.isArray(navigator.languages) && navigator.languages.length ? navigator.languages : [navigator.language || 'en'];
        const raw = String(prefs[0] || 'en').trim().replace(/_/g, '-');
        let base = raw.toLowerCase().split('-')[0] || 'en';
        if (typeof Intl !== 'undefined' && typeof Intl.Locale === 'function') {{
          try {{ base = String((new Intl.Locale(raw)).language || base).toLowerCase(); }} catch (_) {{}}
        }}
        document.documentElement.lang = base;
        document.documentElement.dir = base === 'ar' ? 'rtl' : 'ltr';
      }} catch (_) {{}}
    }})();
    window.focus();
    async function saveCredentials(ev) {{
      ev.preventDefault();
      const btn = document.getElementById('saveBtn');
      const loader = document.getElementById('loader');
      const loaderTxt = document.getElementById('loaderTxt');
      const st = document.getElementById('status');
      const verify = document.getElementById('verify').checked;
      btn.disabled = true;
      st.textContent = '';
      loaderTxt.textContent = verify
        ? 'Encrypting locally (DPAPI) and verifying sign-in via idp.onelegal.com...'
        : 'Encrypting credentials locally...';
      loader.classList.add('show');
      try {{
        const res = await fetch('/api/v1/accounts', {{
          method: 'POST',
          headers: {{ 'Content-Type': 'application/json' }},
          body: JSON.stringify({{
            account: document.getElementById('alias').value,
            email: document.getElementById('email').value,
            password: document.getElementById('password').value,
            verify_login: verify,
            draft_only_mode: document.getElementById('draftOnly').checked
          }})
        }});
        const data = await res.json().catch(() => ({{}}));
        document.getElementById('password').value = '';
        if (!res.ok) throw new Error(data.error || ('HTTP ' + res.status));
        if (data.verification_error) {{
          st.style.color = '#f87171';
          st.textContent = 'Credentials saved, but One Legal sign-in failed: ' + data.verification_error;
          btn.disabled = false;
          return;
        }}
        st.style.color = '#34d399';
        st.textContent = 'Encrypted & verified! Shared across Antigravity, Codex, Hermes, VS Code & CLI. Closing...';
        setTimeout(() => window.close(), 1200);
      }} catch (e) {{
        st.style.color = '#f87171';
        st.textContent = 'Error: ' + e.message;
        btn.disabled = false;
      }} finally {{
        loader.classList.remove('show');
      }}
    }}
  </script>
</body>
</html>"""
