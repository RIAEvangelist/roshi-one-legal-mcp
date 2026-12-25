"""Roshi's One Legal MCP · Hybrid Sanctuary Studio Web UI renderer.

Implements the approved Hybrid Sanctuary Studio architecture:
  - Locked full-viewport (100dvh) desktop studio shell with zero unintended outer scroll
  - Far-left 56px vertical icon dock (solves top-nav clipping across all desktop widths)
  - Ultra-slim top command bar with case switcher, inline envelope status counts, Ctrl+K
    quick search/AI bar, live SSE pulse, Sync CTA, and full Studio Layout Controls:
      * Draggable 6px `.pane-resizer` splitters (`role="separator"`, keyboard ArrowLeft/Right,
        double-click reset, `localStorage` persistence)
      * Independently collapsible/minimizable left & right rails (right rail minimizes cleanly
        to a 40px vertical icon strip with one-click tab restore)
      * Theater Mode (`T` outside text inputs) — expands active workspace to 100% width
      * Immersive Fullscreen Mode (`F` outside text inputs) — browser Fullscreen API +
        `fullscreenchange` sync + obvious Exit Fullscreen pill + Escape state restore
  - Submitted Envelopes left rail (`Tree` | `Table` switch): collapsed ratio pills +
    stacked accepted/rejected mini-bars; expanded nested tree grouped by court outcome
    (`Accepted / Conformed`, `Rejected by Court`, `Court Return Packet`)
  - Default click flows:
      * Clicking an envelope header opens **Envelope Manifest** (4-step lifecycle tracker +
        deduplicated clerk/submitter callouts + Submitted-vs-Returned document status table)
      * Clicking any document opens **PDF / Page Scan first** (rendered white court page PNGs
        with bottom lazy thumbnail strip + zoom + invert + native PDF link — avoiding Chromium's
        modal PDF iframe compositor glitch), with 1-click tabs to Split PDF|MD, Markdown,
        Checkboxes, and Raw MD
  - Concept 3 **AI Evidence Workbench** on the `AI Search` tab: 3-pane resizable streaming
    NDJSON pipeline (FTS5 Recall -> local Decision Model -> Deep LLM synthesis), client-side
    duplicate-page clustering, calibrated probability bars, and pinned ground-truth page preview
  - Native `<dialog closedby="any">` Hosting/LAN dialog & pop-out inspector (`overscroll-behavior: contain`)
  - Streamlined native runner priority hints (`llama.cpp` via Roshi Model Manager first;
    Ollama as passive fallback only) and Zero-PII generic sample prompts
"""

from __future__ import annotations

import html

from . import CANONICAL_URL, __version__
from .desktop_app import APP_CANONICAL_URL, APP_NAME, render_app_install_widget


def render_sanctuary_html(
    *,
    logo_uri: str,
    crypto_desc: str,
) -> str:
    dock_logo_img = (
        f'<img src="{logo_uri}" alt="Roshi One Legal MCP" width="36" height="36" '
        'onerror="this.onerror=null;this.style.display=\'none\';" '
        'style="width:36px;height:36px;object-fit:contain;display:block;flex-shrink:0;">'
        if logo_uri
        else '<span style="font-weight:800;color:#f0d08a;font-size:.9rem;">OL</span>'
    )
    modal_logo_img = (
        f'<img src="{logo_uri}" alt="Roshi One Legal MCP" width="60" height="60" '
        'onerror="this.onerror=null;this.style.display=\'none\';" '
        'style="width:60px;height:60px;object-fit:contain;flex-shrink:0;">'
        if logo_uri
        else ""
    )
    c_url = html.escape(CANONICAL_URL)
    c_desc = html.escape(crypto_desc)
    ver = html.escape(__version__)
    install_widget = render_app_install_widget(APP_NAME, APP_CANONICAL_URL)

    template = r"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <meta name="theme-color" content="#08101c" />
  <meta name="color-scheme" content="dark" />
  <title>Roshi's One Legal MCP · Court Clerk Sanctuary</title>
  <link rel="icon" type="image/png" href="/assets/logo.png" />
  <link rel="manifest" href="/manifest.webmanifest" />
  <style>
    :root {
      color-scheme: dark;
      --bg: #08101c;
      --dock: #060c16;
      --panel: #0d1829;
      --panel-2: #112036;
      --panel-elev: #142640;
      --surface-deep: #060c16;
      --border: rgba(56, 189, 248, 0.19);
      --border-soft: rgba(148, 163, 184, 0.14);
      --border-strong: rgba(56, 189, 248, 0.44);
      --gold: #d4a853;
      --gold-soft: #f0d08a;
      --cyan: #38bdf8;
      --green: #34d399;
      --red: #f87171;
      --orange: #fb923c;
      --amber: #fbbf24;
      --text: #edf3fb;
      --muted: #93a9c4;
      --muted-dim: #69809c;
      --mono: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;

      --dock-w: 58px;
      --topbar-h: 48px;
      --left-pane-w: 326px;
      --right-pane-w: 304px;
      --split-left-pct: 52%;
      --ai-left-w: 306px;
      --ai-right-w: 420px;
      --strip-w: 40px;
    }

    * { box-sizing: border-box; }
    html, body { margin: 0; padding: 0; height: 100%; }
    body {
      font-family: Inter, system-ui, -apple-system, Segoe UI, sans-serif;
      background:
        radial-gradient(circle at 6% -6%, rgba(56,189,248,.11), transparent 30rem),
        radial-gradient(circle at 94% 2%, rgba(212,168,83,.09), transparent 28rem),
        var(--bg);
      color: var(--text);
      line-height: 1.42;
      overflow: hidden;
    }
    body.is-resizing { user-select: none !important; cursor: col-resize !important; }
    body.is-resizing * { pointer-events: none !important; }
    body.is-resizing .pane-resizer { pointer-events: auto !important; }
    body.modal-locked .studio-shell { filter: blur(6px); pointer-events: none; user-select: none; }

    a { color: var(--cyan); }
    a:focus-visible, button:focus-visible, input:focus-visible, select:focus-visible, [tabindex]:focus-visible {
      outline: 2px solid var(--cyan); outline-offset: 2px;
    }
    .skip-link {
      position: absolute; top: -64px; inset-inline-start: 16px; z-index: 120;
      padding: 8px 14px; background: var(--gold); color: #08101c; border-radius: 8px;
      font-weight: 700; text-decoration: none;
    }
    .skip-link:focus, .skip-link:focus-visible { top: 12px; }
    code { font-family: var(--mono); font-size: 0.86em; }
    .hidden { display: none !important; }
    .muted { color: var(--muted); }
    .dim { color: var(--muted-dim); }
    .mono { font-family: var(--mono); }
    .sr-only { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0,0,0,0); white-space: nowrap; }

    /* Subtle dark scrollbars */
    ::-webkit-scrollbar { width: 7px; height: 7px; }
    ::-webkit-scrollbar-track { background: transparent; }
    ::-webkit-scrollbar-thumb { background: rgba(148,163,184,.24); border-radius: 999px; }
    ::-webkit-scrollbar-thumb:hover { background: rgba(56,189,248,.45); }

    /* ─── Master Studio Shell (100dvh, zero outer scroll on desktop) ─── */
    .studio-shell {
      display: grid;
      grid-template-columns: var(--dock-w) 1fr;
      height: 100dvh;
      width: 100vw;
      overflow: hidden;
    }
    .studio-shell[data-view-mode="immersive"] {
      grid-template-columns: minmax(0, 1fr);
    }
    .studio-shell[data-view-mode="immersive"] .icon-dock {
      display: none;
    }
    .studio-shell[data-view-mode="immersive"] .top-bar {
      display: none;
    }
    .studio-shell[data-view-mode="immersive"] .studio-main {
      grid-template-rows: 1fr;
    }

    /* Exit Fullscreen floating pill (always obvious in immersive mode!) */
    #exitImmersiveBtn {
      display: none;
      position: fixed; top: 10px; right: 14px; z-index: 95;
      background: rgba(8, 16, 28, 0.94);
      border: 1px solid rgba(212, 168, 83, 0.72);
      color: var(--gold-soft);
      padding: 0.36rem 0.82rem; border-radius: 999px;
      font-size: 0.76rem; font-weight: 700; cursor: pointer;
      box-shadow: 0 10px 28px rgba(0,0,0,.65);
      align-items: center; gap: 0.4rem;
      backdrop-filter: blur(10px);
    }
    #exitImmersiveBtn:hover { background: rgba(212, 168, 83, 0.22); }
    .studio-shell[data-view-mode="immersive"] ~ #exitImmersiveBtn { display: inline-flex; }

    /* ─── Far-Left 58px Vertical Icon Dock ─── */
    aside.icon-dock {
      background: var(--dock);
      border-right: 1px solid var(--border);
      display: flex; flex-direction: column; align-items: center;
      padding: 0.42rem 0.25rem;
      gap: 0.2rem;
      z-index: 30;
      overflow-y: auto; scrollbar-width: none;
    }
    aside.icon-dock::-webkit-scrollbar { display: none; }
    .dock-brand {
      width: 44px; height: 44px;
      display: grid; place-items: center;
      margin-bottom: 0.35rem;
      border-radius: 12px;
      border: none; background: transparent; cursor: pointer; padding: 0;
    }
    .dock-brand:hover { background: rgba(212,168,83,.1); }
    .dock-nav { display: flex; flex-direction: column; align-items: center; gap: 0.2rem; width: 100%; }
    .dock-spacer { flex: 1; min-height: 0.5rem; }
    .dock-btn {
      position: relative;
      width: 50px; padding: 0.38rem 0.1rem 0.32rem;
      border-radius: 10px;
      border: 1px solid transparent;
      background: transparent;
      color: var(--muted);
      cursor: pointer;
      display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 0.16rem;
      font-size: 0.59rem; font-weight: 650; letter-spacing: .01em;
      transition: background .14s, color .14s, border-color .14s;
    }
    .dock-btn svg { width: 18px; height: 18px; stroke: currentColor; fill: none; stroke-width: 1.75; stroke-linecap: round; stroke-linejoin: round; }
    .dock-btn:hover { color: var(--text); background: rgba(56,189,248,.1); }
    .dock-btn[aria-selected="true"], .dock-btn.active {
      color: var(--gold-soft);
      background: rgba(212,168,83,.14);
      border-color: rgba(212,168,83,.35);
    }
    .dock-btn[aria-selected="true"]::before, .dock-btn.active::before {
      content: ""; position: absolute; left: -4px; top: 8px; bottom: 8px;
      width: 3px; border-radius: 0 3px 3px 0; background: var(--gold);
    }
    .dock-btn .dock-badge {
      position: absolute; top: 2px; right: 3px;
      min-width: 16px; height: 15px; padding: 0 3px;
      border-radius: 999px; font-size: 0.56rem; font-weight: 800;
      display: inline-flex; align-items: center; justify-content: center;
      background: var(--amber); color: #08101c; line-height: 1;
    }
    .dock-btn.status-ok { color: var(--green); }
    .dock-btn.status-lan { color: var(--cyan); background: rgba(56,189,248,.12); border-color: rgba(56,189,248,.35); }
    .dock-btn.status-idle { color: var(--muted-dim); }
    .dock-sep { width: 28px; height: 1px; background: var(--border); margin: 0.2rem 0; }

    /* ─── Right of Dock: Top Command Bar + Active Workspace ─── */
    .studio-main {
      display: grid;
      grid-template-rows: var(--topbar-h) 1fr;
      min-width: 0; min-height: 0; height: 100%; overflow: hidden;
    }

    header.top-bar {
      background: rgba(8, 16, 28, 0.94);
      border-bottom: 1px solid var(--border);
      padding: 0 0.72rem;
      display: flex; align-items: center; gap: 0.55rem;
      min-width: 0; overflow: hidden;
      backdrop-filter: blur(12px);
    }
    .tb-brand { display: flex; flex-direction: column; min-width: 0; flex-shrink: 0; line-height: 1.15; }
    .tb-title-row { display: flex; align-items: center; gap: 0.42rem; }
    .tb-title { font-size: 0.88rem; font-weight: 750; color: var(--gold-soft); white-space: nowrap; }
    .tb-case-sel {
      background: rgba(14, 25, 43, 0.95);
      border: 1px solid var(--border);
      color: var(--text); font-size: 0.72rem; font-weight: 600;
      border-radius: 6px; padding: 0.12rem 0.42rem; max-width: 170px;
      cursor: pointer;
    }
    .tb-case-sel:focus { outline: 1px solid var(--cyan); }
    .tb-kpi-line {
      display: flex; align-items: center; gap: 0.34rem;
      font-size: 0.67rem; color: var(--muted); white-space: nowrap; margin-top: 1px;
    }
    .kpi-chip {
      background: transparent; border: none; padding: 0 2px; margin: 0;
      font: inherit; font-weight: 700; cursor: pointer; border-radius: 4px;
      color: var(--muted);
    }
    .kpi-chip:hover { background: rgba(255,255,255,.08); color: var(--text); }
    .kpi-chip.ok { color: var(--green); }
    .kpi-chip.partial { color: var(--orange); }
    .kpi-chip.err { color: var(--red); }
    .kpi-pill-safe {
      font-size: 0.6rem; font-weight: 800; padding: 0 0.38rem; border-radius: 999px;
      border: 1px solid rgba(52,211,153,.4); background: rgba(52,211,153,.11); color: var(--green);
      letter-spacing: .02em;
    }
    .kpi-pill-safe.warn { border-color: rgba(251,191,36,.45); background: rgba(251,191,36,.12); color: var(--amber); }

    /* Center Ctrl+K Command Palette Bar */
    .cmd-bar {
      position: relative;
      flex: 1 1 220px; min-width: 140px; max-width: 440px;
      margin: 0 auto;
    }
    .cmd-bar input {
      width: 100%; height: 31px;
      padding: 0 3.3rem 0 1.85rem;
      border-radius: 8px;
      border: 1px solid var(--border);
      background: #060d18;
      color: var(--text); font-size: 0.78rem;
      transition: border-color .14s, background .14s;
    }
    .cmd-bar input:focus { outline: none; border-color: var(--cyan); background: #081222; box-shadow: 0 0 0 2px rgba(56,189,248,.16); }
    .cmd-bar .cmd-ico {
      position: absolute; left: 0.58rem; top: 50%; transform: translateY(-50%);
      color: var(--muted-dim); font-size: 0.85rem; pointer-events: none;
    }
    .cmd-bar kbd {
      position: absolute; right: 0.42rem; top: 50%; transform: translateY(-50%);
      font-family: var(--mono); font-size: 0.63rem; color: var(--muted);
      background: rgba(148,163,184,.12); border: 1px solid rgba(148,163,184,.25);
      border-radius: 4px; padding: 0.08rem 0.32rem; pointer-events: none;
    }

    .tb-actions { display: flex; align-items: center; gap: 0.32rem; flex-shrink: 0; }
    .sse-pill {
      display: inline-flex; align-items: center; gap: 0.28rem;
      font-size: 0.65rem; font-weight: 800; padding: 0.19rem 0.46rem;
      border-radius: 999px; border: 1px solid rgba(52,211,153,.4);
      background: rgba(52,211,153,.1); color: var(--green);
      letter-spacing: .04em; text-transform: uppercase; white-space: nowrap;
    }
    .sse-pill.reconnecting { border-color: rgba(251,191,36,.45); background: rgba(251,191,36,.1); color: var(--amber); }
    .sse-dot { width: 6px; height: 6px; border-radius: 50%; background: currentColor; animation: livePulse 2.2s ease-in-out infinite; }
    @keyframes livePulse { 0%, 100% { opacity: 1; } 50% { opacity: .35; } }

    .runner-chip {
      display: inline-flex; align-items: center; gap: 0.3rem;
      font-size: 0.68rem; font-weight: 650; padding: 0.19rem 0.5rem;
      border-radius: 8px; border: 1px solid rgba(56,189,248,.3);
      background: rgba(14,25,43,.9); color: #bae6fd; white-space: nowrap;
      cursor: pointer;
    }
    .runner-chip:hover { border-color: var(--cyan); }
    .runner-chip.ready { border-color: rgba(52,211,153,.42); color: #a7f3d0; }

    .tb-divider { width: 1px; height: 22px; background: var(--border); margin: 0 0.08rem; }

    .layout-ctrl-btn {
      display: inline-flex; align-items: center; gap: 0.26rem;
      height: 29px; padding: 0 0.48rem;
      border-radius: 7px; border: 1px solid var(--border);
      background: rgba(14, 25, 43, 0.85); color: var(--muted);
      font-size: 0.72rem; font-weight: 650; cursor: pointer; white-space: nowrap;
      transition: all .13s;
    }
    .layout-ctrl-btn svg { width: 14px; height: 14px; stroke: currentColor; fill: none; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
    .layout-ctrl-btn:hover { color: var(--text); border-color: var(--cyan); background: rgba(56,189,248,.12); }
    .layout-ctrl-btn[aria-pressed="true"], .layout-ctrl-btn.active {
      color: var(--cyan); border-color: rgba(56,189,248,.65); background: rgba(56,189,248,.16);
    }
    .layout-ctrl-btn.gold-active {
      color: var(--gold-soft); border-color: rgba(212,168,83,.75); background: rgba(212,168,83,.18);
    }
    .layout-ctrl-btn.restore-hint {
      color: var(--gold-soft); border-color: rgba(212,168,83,.55); background: rgba(212,168,83,.1);
    }

    /* ─── Buttons, Badges, Inputs ─── */
    .btn {
      background: linear-gradient(135deg, #0e7490, #0284c7);
      border: 1px solid var(--cyan); color: #fff;
      padding: 0.36rem 0.74rem; border-radius: 7px;
      cursor: pointer; font-weight: 650; font-size: 0.77rem;
      display: inline-flex; align-items: center; gap: 0.3rem; text-decoration: none;
      white-space: nowrap; transition: filter .13s, border-color .13s, background .13s;
    }
    .btn:hover:not(:disabled) { filter: brightness(1.09); }
    .btn:disabled { opacity: 0.5; cursor: not-allowed; }
    .btn-gold { background: linear-gradient(135deg, #a87920, #d4a853); border-color: var(--gold-soft); color: #08101c; }
    .btn-ghost { background: rgba(56,189,248,.07); border: 1px solid var(--border); color: var(--text); }
    .btn-ghost:hover:not(:disabled) { border-color: var(--cyan); background: rgba(56,189,248,.14); }
    .btn-gold-ghost { color: var(--gold-soft); border-color: rgba(212,168,83,.45); background: rgba(212,168,83,.1); }
    .btn-gold-ghost:hover:not(:disabled) { border-color: var(--gold-soft); background: rgba(212,168,83,.19); }
    .btn-danger { color: var(--red); border-color: rgba(248,113,113,.45); background: rgba(248,113,113,.09); }
    .btn-sm { padding: 0.24rem 0.54rem; font-size: 0.72rem; border-radius: 6px; height: 28px; }
    .btn-xs { padding: 0.14rem 0.42rem; font-size: 0.68rem; border-radius: 5px; }

    .badge {
      display: inline-flex; align-items: center; gap: 0.22rem;
      padding: 0.11rem 0.45rem; border-radius: 999px;
      font-size: 0.66rem; font-weight: 700; border: 1px solid var(--border);
      white-space: nowrap; line-height: 1.3;
    }
    .badge.ok { color: var(--green); border-color: rgba(52,211,153,.45); background: rgba(52,211,153,.11); }
    .badge.err { color: var(--red); border-color: rgba(248,113,113,.5); background: rgba(248,113,113,.13); }
    .badge.partial { color: var(--orange); border-color: rgba(251,146,60,.55); background: rgba(251,146,60,.15); }
    .badge.warn { color: var(--amber); border-color: rgba(251,191,36,.5); background: rgba(251,191,36,.13); }
    .badge.info { color: var(--cyan); border-color: rgba(56,189,248,.42); background: rgba(56,189,248,.11); }
    .badge.gold { color: var(--gold-soft); border-color: rgba(212,168,83,.5); background: rgba(212,168,83,.13); }
    .badge.form-code {
      font-family: var(--mono); font-size: 0.62rem; color: #dbeafe;
      border-color: rgba(96,165,250,.4); background: rgba(59,130,246,.15);
      padding: 0.06rem 0.34rem;
    }

    input.field, select.field, textarea.field {
      width: 100%; padding: 0.44rem 0.68rem; border-radius: 8px;
      border: 1px solid var(--border); background: #060e1a; color: var(--text);
      font-size: 0.81rem; font-family: inherit;
    }
    input.field:focus, select.field:focus, textarea.field:focus {
      outline: 2px solid rgba(56,189,248,.35); outline-offset: 0; border-color: var(--cyan);
    }

    .segmented {
      display: inline-flex; border: 1px solid var(--border); border-radius: 7px;
      overflow: hidden; background: #060d18; flex-shrink: 0;
    }
    .segmented button {
      border: none; background: transparent; color: var(--muted);
      padding: 0.2rem 0.56rem; font-size: 0.7rem; font-weight: 650; cursor: pointer;
      white-space: nowrap; transition: background .12s, color .12s;
    }
    .segmented button:hover { color: var(--text); }
    .segmented button[aria-pressed="true"], .segmented button.active {
      background: rgba(212,168,83,.22); color: var(--gold-soft);
    }
    .segmented.cyan button[aria-pressed="true"], .segmented.cyan button.active {
      background: rgba(56,189,248,.22); color: var(--text);
    }

    /* ─── Draggable 6px Pane Resizers (Phase 2 Blueprint) ─── */
    .pane-resizer {
      position: relative;
      width: 6px;
      cursor: col-resize;
      background: transparent;
      flex-shrink: 0;
      display: flex; align-items: center; justify-content: center;
      z-index: 10;
      outline: none;
    }
    .pane-resizer::before {
      content: "";
      position: absolute; top: 0; bottom: 0; left: 2px; width: 2px;
      background: rgba(56, 189, 248, 0.14);
      transition: background .14s, box-shadow .14s;
    }
    .pane-resizer::after {
      content: "⋮";
      color: rgba(148,163,184,.36); font-size: 11px; line-height: 1;
      pointer-events: none; transition: color .14s;
    }
    .pane-resizer:hover::before, .pane-resizer:focus-visible::before, .pane-resizer.dragging::before {
      background: var(--cyan);
      box-shadow: 0 0 8px rgba(56, 189, 248, 0.65);
    }
    .pane-resizer.gold:hover::before, .pane-resizer.gold:focus-visible::before, .pane-resizer.gold.dragging::before {
      background: var(--gold);
      box-shadow: 0 0 8px rgba(212, 168, 83, 0.65);
    }
    .pane-resizer:hover::after, .pane-resizer.dragging::after { color: var(--text); }

    /* ─── Active Workspace Container ─── */
    .workspace-host {
      min-width: 0; min-height: 0; height: 100%; overflow: hidden;
      position: relative;
    }
    .view-section {
      height: 100%; width: 100%; min-width: 0; min-height: 0; overflow: hidden;
    }
    .view-section.scroll-view {
      overflow-y: auto; padding: 1.05rem 1.35rem 2.2rem;
    }
    .view-inner-wide { max-width: 1320px; margin: 0 auto; }

    /* ─── Tri-Pane Studio Grid (Envelopes / Docket) ─── */
    .tri-pane {
      display: grid;
      grid-template-columns: var(--left-pane-w) 6px minmax(0, 1fr) 6px var(--right-pane-w);
      height: 100%; width: 100%; min-height: 0; overflow: hidden;
    }
    .tri-pane[data-left-collapsed="true"] {
      grid-template-columns: minmax(0, 1fr) 6px var(--right-pane-w);
    }
    .tri-pane[data-left-collapsed="true"] .left-rail,
    .tri-pane[data-left-collapsed="true"] #resizerLeft { display: none; }

    .tri-pane[data-right-collapsed="true"] {
      grid-template-columns: var(--left-pane-w) 6px minmax(0, 1fr) var(--strip-w);
    }
    .tri-pane[data-left-collapsed="true"][data-right-collapsed="true"] {
      grid-template-columns: minmax(0, 1fr) var(--strip-w);
    }
    .tri-pane[data-right-collapsed="true"] #resizerRight,
    .tri-pane[data-right-collapsed="true"] .right-rail-full { display: none; }
    .tri-pane[data-right-collapsed="true"] .right-rail-strip { display: flex; }

    /* Full 100% Theater / Immersive collapse (hides even the 40px strip!) */
    .studio-shell[data-view-mode="theater"] .tri-pane,
    .studio-shell[data-view-mode="immersive"] .tri-pane {
      grid-template-columns: minmax(0, 1fr) !important;
    }
    .studio-shell[data-view-mode="theater"] .tri-pane .left-rail,
    .studio-shell[data-view-mode="theater"] .tri-pane .right-rail,
    .studio-shell[data-view-mode="theater"] .tri-pane .pane-resizer:not(.internal-resizer),
    .studio-shell[data-view-mode="immersive"] .tri-pane .left-rail,
    .studio-shell[data-view-mode="immersive"] .tri-pane .right-rail,
    .studio-shell[data-view-mode="immersive"] .tri-pane .pane-resizer:not(.internal-resizer) {
      display: none !important;
    }

    /* Full-width All-Envelopes Table Mode */
    .tri-pane[data-docket-mode="table"] {
      grid-template-columns: minmax(0, 1fr) !important;
    }
    .tri-pane[data-docket-mode="table"] .left-rail,
    .tri-pane[data-docket-mode="table"] .right-rail,
    .tri-pane[data-docket-mode="table"] #resizerLeft,
    .tri-pane[data-docket-mode="table"] #resizerRight { display: none !important; }

    /* ─── Left Rail: Submitted Envelopes Tree ─── */
    .left-rail {
      background: var(--panel);
      border-right: 1px solid var(--border-soft);
      display: flex; flex-direction: column;
      min-width: 0; min-height: 0; overflow: hidden;
    }
    .rail-head {
      padding: 0.52rem 0.65rem 0.42rem;
      border-bottom: 1px solid var(--border-soft);
      display: flex; align-items: center; justify-content: space-between; gap: 0.35rem;
      flex-shrink: 0;
    }
    .rail-title {
      font-size: 0.69rem; font-weight: 800; text-transform: uppercase;
      letter-spacing: .07em; color: var(--muted); white-space: nowrap;
      overflow: hidden; text-overflow: ellipsis;
    }
    .icon-btn {
      width: 24px; height: 24px; border-radius: 6px;
      border: 1px solid transparent; background: transparent;
      color: var(--muted); cursor: pointer; display: inline-grid; place-items: center;
      font-size: 0.9rem; line-height: 1; flex-shrink: 0;
    }
    .icon-btn:hover { color: var(--text); background: rgba(56,189,248,.12); border-color: var(--border); }

    .rail-filters {
      padding: 0.42rem 0.58rem;
      border-bottom: 1px solid var(--border-soft);
      display: grid; gap: 0.36rem;
      flex-shrink: 0;
      background: rgba(7, 14, 25, 0.45);
    }
    .rail-search-row { display: flex; gap: 0.3rem; align-items: center; }
    .rail-search-row input {
      flex: 1; min-width: 0; height: 27px; padding: 0 0.52rem;
      border-radius: 6px; border: 1px solid var(--border);
      background: #060d18; color: var(--text); font-size: 0.74rem;
    }
    .rail-search-row select {
      width: auto; max-width: 108px; height: 27px; padding: 0 0.3rem;
      border-radius: 6px; border: 1px solid var(--border);
      background: #060d18; color: var(--muted); font-size: 0.68rem; cursor: pointer;
    }
    .pill-wrap { display: flex; flex-wrap: wrap; gap: 0.24rem; }
    .pill-btn {
      background: rgba(6, 13, 24, 0.9); border: 1px solid var(--border-soft); color: var(--muted);
      padding: 0.14rem 0.44rem; border-radius: 999px; cursor: pointer;
      font-size: 0.66rem; font-weight: 650; white-space: nowrap; transition: all .12s;
    }
    .pill-btn:hover { color: var(--text); border-color: var(--cyan); }
    .pill-btn.active { color: var(--text); border-color: var(--cyan); background: rgba(56,189,248,.18); }
    .pill-btn.active.ok { border-color: var(--green); background: rgba(52,211,153,.15); color: #a7f3d0; }
    .pill-btn.active.orange { border-color: var(--orange); background: rgba(251,146,60,.18); color: #fed7aa; }
    .pill-btn.active.red { border-color: var(--red); background: rgba(248,113,113,.16); color: #fecaca; }
    .pill-btn.active.amber { border-color: var(--amber); background: rgba(251,191,36,.16); color: #fde68a; }
    .pill-btn .cnt { opacity: .76; margin-left: 2px; font-weight: 550; }

    .rail-scroll {
      flex: 1; min-height: 0; overflow-y: auto;
      padding: 0.45rem 0.5rem 1.2rem;
    }
    .month-lbl {
      font-size: 0.63rem; font-weight: 800; text-transform: uppercase; letter-spacing: .09em;
      color: var(--gold); margin: 0.72rem 0.15rem 0.34rem;
      display: flex; align-items: center; gap: 0.4rem;
    }
    .month-lbl::after { content: ""; flex: 1; height: 1px; background: linear-gradient(90deg, rgba(212,168,83,.32), transparent); }
    .month-lbl:first-child { margin-top: 0.12rem; }

    /* Envelope Cards in Left Tree */
    .env-card {
      background: linear-gradient(180deg, rgba(16,30,51,.9), rgba(10,20,35,.94));
      border: 1px solid var(--border-soft);
      border-left: 3px solid var(--green);
      border-radius: 9px;
      margin-bottom: 0.38rem;
      transition: border-color .14s, box-shadow .14s, background .14s;
      overflow: hidden;
    }
    .env-card.st-rejected { border-left-color: var(--red); }
    .env-card.st-partial { border-left-color: var(--orange); }
    .env-card.st-warn { border-left-color: var(--amber); }
    .env-card.st-info { border-left-color: var(--cyan); }
    .env-card:hover { border-color: rgba(56,189,248,.38); }
    .env-card.selected {
      border-color: rgba(212,168,83,.72);
      box-shadow: 0 0 0 1px rgba(212,168,83,.25), 0 8px 20px rgba(0,0,0,.35);
      background: linear-gradient(180deg, rgba(22,38,63,.98), rgba(12,23,40,.98));
    }
    .env-head {
      width: 100%; text-align: left; border: none; background: transparent; color: inherit;
      padding: 0.48rem 0.56rem; cursor: pointer; display: grid; gap: 0.22rem;
    }
    .env-top-row {
      display: flex; align-items: center; gap: 0.28rem; flex-wrap: wrap;
      font-size: 0.67rem;
    }
    .env-id { font-family: var(--mono); font-weight: 750; color: var(--text); font-size: 0.7rem; }
    .env-date { margin-left: auto; color: var(--muted-dim); font-size: 0.63rem; white-space: nowrap; }
    .env-title {
      font-size: 0.77rem; font-weight: 680; color: var(--text); line-height: 1.28;
      display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
    }
    .env-sub-row {
      display: flex; align-items: center; gap: 0.28rem; flex-wrap: wrap;
      font-size: 0.63rem; color: var(--muted);
    }
    .ratio-bar {
      display: flex; height: 4px; border-radius: 999px; overflow: hidden;
      background: rgba(255,255,255,.08); margin-top: 0.14rem; gap: 1px;
    }
    .ratio-bar .seg-ok { background: var(--green); }
    .ratio-bar .seg-rej { background: var(--red); }
    .ratio-bar .seg-pend { background: var(--cyan); }

    /* Nested Document Tree inside Active Envelope */
    .env-tree {
      padding: 0.28rem 0.42rem 0.46rem 0.5rem;
      border-top: 1px solid rgba(56,189,248,.14);
      background: rgba(5, 11, 20, 0.55);
      display: grid; grid-template-columns: minmax(0, 1fr); gap: 0.18rem;
      min-width: 0;
    }
    .tree-grp-lbl {
      font-size: 0.58rem; font-weight: 800; text-transform: uppercase; letter-spacing: .06em;
      padding: 0.22rem 0.22rem 0.06rem; display: flex; align-items: center; justify-content: space-between;
    }
    .tree-grp-lbl.ok { color: var(--green); }
    .tree-grp-lbl.rej { color: var(--red); }
    .tree-grp-lbl.efm { color: var(--amber); }
    .tree-grp-lbl.orig { color: var(--muted-dim); }
    .tree-doc-btn {
      width: 100%; text-align: left; border: 1px solid transparent;
      background: transparent; color: var(--text);
      padding: 0.28rem 0.4rem; border-radius: 6px;
      cursor: pointer; display: flex; align-items: center; gap: 0.34rem;
      font-size: 0.7rem; line-height: 1.25; transition: background .12s, border-color .12s;
    }
    .tree-doc-btn:hover { background: rgba(56,189,248,.11); }
    .tree-doc-btn.is-rej { background: rgba(248,113,113,.09); color: #fecaca; }
    .tree-doc-btn.is-efm { background: rgba(251,191,36,.09); color: #fde68a; }
    .tree-doc-btn.active {
      background: rgba(212,168,83,.2); border-color: rgba(212,168,83,.6);
      color: var(--gold-soft); font-weight: 700;
    }
    .tree-doc-name { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .tree-doc-meta { font-family: var(--mono); font-size: 0.61rem; opacity: .82; white-space: nowrap; flex-shrink: 0; }
    .tree-toggle-orig {
      border: none; background: transparent; color: var(--muted-dim);
      font-size: 0.62rem; text-align: left; padding: 0.18rem 0.35rem; cursor: pointer;
    }
    .tree-toggle-orig:hover { color: var(--cyan); }

    .rail-foot {
      padding: 0.32rem 0.6rem; border-top: 1px solid var(--border-soft);
      font-size: 0.66rem; color: var(--muted-dim);
      display: flex; align-items: center; justify-content: space-between;
      flex-shrink: 0; background: rgba(6,12,22,.7);
    }

    /* ─── Center Stage (Manifest + PDF-first Reader + Table) ─── */
    .center-stage {
      display: flex; flex-direction: column;
      min-width: 0; min-height: 0; overflow: hidden;
      background: rgba(7, 13, 24, 0.55);
    }
    .stage-banner {
      padding: 0.38rem 0.85rem;
      background: rgba(11, 21, 36, 0.92);
      border-bottom: 1px solid var(--border-soft);
      display: flex; align-items: center; gap: 0.5rem; flex-wrap: wrap;
      flex-shrink: 0;
    }
    .stage-title {
      font-size: 0.88rem; font-weight: 730; color: var(--text);
      white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 100%;
    }
    .stage-sub { font-size: 0.69rem; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

    .stage-toolbar {
      padding: 0.32rem 0.85rem;
      background: rgba(9, 17, 30, 0.94);
      border-bottom: 1px solid var(--border);
      display: flex; align-items: center; justify-content: space-between; gap: 0.45rem; flex-wrap: wrap;
      flex-shrink: 0;
    }
    .mode-tabs {
      display: flex; align-items: center; gap: 0.12rem; flex-wrap: nowrap;
      overflow-x: auto; scrollbar-width: none; min-width: 0; max-width: 100%;
    }
    .mode-tabs::-webkit-scrollbar { display: none; }
    .mode-tab {
      border: 1px solid transparent; background: transparent; color: var(--muted);
      padding: 0.22rem 0.44rem; border-radius: 6px;
      font-size: 0.7rem; font-weight: 650; cursor: pointer; white-space: nowrap; flex-shrink: 0;
      transition: all .12s;
    }
    .mode-tab:hover { color: var(--text); background: rgba(56,189,248,.1); }
    .mode-tab[aria-selected="true"] {
      background: rgba(212,168,83,.2); border-color: rgba(212,168,83,.58); color: var(--gold-soft);
    }
    .doc-tools { display: flex; align-items: center; gap: 0.3rem; flex-wrap: wrap; }
    .stepper {
      display: inline-flex; align-items: center; gap: 0.15rem;
      background: #060d18; border: 1px solid var(--border); border-radius: 6px;
      padding: 0.08rem 0.25rem; font-size: 0.71rem; font-family: var(--mono);
    }
    .stepper button {
      border: none; background: transparent; color: var(--muted);
      cursor: pointer; padding: 0.08rem 0.3rem; border-radius: 4px; font-weight: 700;
    }
    .stepper button:hover:not(:disabled) { color: var(--text); background: rgba(56,189,248,.14); }
    .stepper button:disabled { opacity: .35; cursor: not-allowed; }

    .stage-body {
      flex: 1; min-height: 0; min-width: 0; overflow: hidden;
      display: flex; flex-direction: column;
    }
    .stage-scroll {
      flex: 1; min-height: 0; overflow-y: auto; padding: 0.9rem 1.05rem 1.6rem;
    }
    .stage-foot {
      height: 26px; padding: 0 0.85rem;
      border-top: 1px solid var(--border-soft);
      background: rgba(6, 12, 22, 0.88);
      display: flex; align-items: center; justify-content: space-between; gap: 0.6rem;
      font-size: 0.65rem; color: var(--muted-dim); font-family: var(--mono);
      flex-shrink: 0; overflow: hidden; white-space: nowrap;
    }

    /* ─── View B: Envelope Manifest ─── */
    .manifest-hero {
      background: linear-gradient(135deg, rgba(16,30,52,.96), rgba(10,20,36,.96));
      border: 1px solid var(--border);
      border-radius: 12px; padding: 0.88rem 1.05rem; margin-bottom: 0.75rem;
      display: flex; align-items: flex-start; justify-content: space-between; gap: 0.8rem; flex-wrap: wrap;
    }
    .manifest-hero h1 { margin: 0.28rem 0 0.14rem; font-size: 1.12rem; color: var(--text); line-height: 1.25; }
    .manifest-actions { display: flex; gap: 0.36rem; flex-wrap: wrap; align-items: center; }

    /* 4-Step Lifecycle Track */
    .lifecycle-track {
      display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 0.45rem;
      background: rgba(9, 17, 30, 0.85); border: 1px solid var(--border-soft);
      border-radius: 10px; padding: 0.56rem 0.78rem; margin-bottom: 0.75rem;
    }
    .lc-step { position: relative; display: grid; gap: 0.08rem; padding-left: 1.3rem; }
    .lc-dot {
      position: absolute; left: 0; top: 2px;
      width: 15px; height: 15px; border-radius: 50%; font-size: 0.6rem; font-weight: 800;
      display: grid; place-items: center;
      border: 1px solid var(--green); background: rgba(52,211,153,.16); color: var(--green);
    }
    .lc-step.partial .lc-dot { border-color: var(--orange); background: rgba(251,146,60,.18); color: var(--orange); }
    .lc-step.rej .lc-dot { border-color: var(--red); background: rgba(248,113,113,.18); color: var(--red); }
    .lc-step.muted-step .lc-dot { border-color: var(--muted-dim); background: rgba(148,163,184,.1); color: var(--muted-dim); }
    .lc-lbl { font-size: 0.72rem; font-weight: 720; color: var(--text); }
    .lc-sub { font-size: 0.64rem; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

    .manifest-callouts {
      display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
      gap: 0.65rem; margin-bottom: 0.8rem;
    }
    .callout-card {
      border-radius: 10px; padding: 0.65rem 0.82rem; font-size: 0.76rem;
      border: 1px solid rgba(56,189,248,.28); background: rgba(56,189,248,.07);
      display: grid; gap: 0.34rem; align-content: start;
    }
    .callout-card.clerk-warn { border-color: rgba(251,191,36,.44); background: rgba(251,191,36,.07); }
    .callout-card.clerk-rej { border-color: rgba(248,113,113,.48); background: rgba(248,113,113,.09); }
    .callout-head {
      display: flex; align-items: center; justify-content: space-between; gap: 0.4rem; flex-wrap: wrap;
      font-size: 0.67rem; font-weight: 800; text-transform: uppercase; letter-spacing: .05em;
      color: var(--cyan);
    }
    .callout-card.clerk-warn .callout-head { color: var(--amber); }
    .callout-card.clerk-rej .callout-head { color: #fca5a5; }
    .callout-list { margin: 0; padding-left: 1.1rem; display: grid; gap: 0.2rem; color: var(--text); }

    .manifest-table-card {
      background: var(--panel); border: 1px solid var(--border);
      border-radius: 11px; overflow: hidden;
    }
    .manifest-table-head {
      padding: 0.52rem 0.82rem; border-bottom: 1px solid var(--border-soft);
      display: flex; align-items: center; justify-content: space-between; gap: 0.5rem; flex-wrap: wrap;
      font-size: 0.69rem; font-weight: 800; text-transform: uppercase; letter-spacing: .06em;
      color: var(--gold-soft); background: rgba(6,12,22,.5);
    }
    .table-wrap { overflow-x: auto; max-width: 100%; }
    table { width: 100%; border-collapse: collapse; font-size: 0.76rem; }
    th, td { text-align: left; padding: 0.46rem 0.52rem; border-bottom: 1px solid rgba(255,255,255,.06); vertical-align: middle; }
    table.manifest-table { table-layout: fixed; width: 100%; }
    table.manifest-table th, table.manifest-table td { padding: 0.42rem 0.42rem; overflow-wrap: anywhere; }
    table.manifest-table td.m-actions-cell { white-space: nowrap; overflow-wrap: normal; text-align: right; }
    table.manifest-table td.m-actions-cell .btn-xs { padding: 0.14rem 0.32rem; font-size: 0.66rem; }
    th { color: var(--muted); font-size: 0.65rem; font-weight: 750; text-transform: uppercase; letter-spacing: .04em; white-space: nowrap; background: rgba(6,12,22,.35); }
    tbody tr.m-row { transition: background .12s; cursor: pointer; }
    tbody tr.m-row:hover td { background: rgba(56,189,248,.06); }
    tbody tr.m-row.row-rej td { background: rgba(248,113,113,.07); }
    tbody tr.m-row.row-rej:hover td { background: rgba(248,113,113,.13); }
    tbody tr.m-row.row-efm td { background: rgba(251,191,36,.07); }
    tbody tr.m-row.row-efm:hover td { background: rgba(251,191,36,.13); }
    .dot-ind { display: inline-block; width: 7px; height: 7px; border-radius: 50%; margin-right: 0.42rem; flex-shrink: 0; }
    .dot-ind.ok { background: var(--green); }
    .dot-ind.rej { background: var(--red); }
    .dot-ind.efm { background: var(--amber); }
    .dot-ind.pend { background: var(--cyan); }
    .doc-row-title { font-weight: 680; color: var(--text); font-size: 0.79rem; }
    .doc-row-sub { font-size: 0.69rem; color: var(--muted); margin-top: 0.12rem; line-height: 1.32; max-width: 430px; }

    /* ─── Document Reader (PDF-First Canvas + Split View + Editorial MD) ─── */
    .split-deck {
      display: grid;
      grid-template-columns: var(--split-left-pct) 6px minmax(0, 1fr);
      flex: 1; min-height: 0; overflow: hidden;
    }
    .split-deck.single-pane { grid-template-columns: minmax(0, 1fr); }
    .pdf-pane {
      display: flex; flex-direction: column;
      background: var(--surface-deep);
      min-width: 0; min-height: 0; overflow: hidden;
    }
    .pdf-canvas-scroll {
      flex: 1 1 0; min-height: 0; overflow: auto;
      padding: 0.55rem 0.7rem;
      display: flex; flex-direction: column; align-items: center; gap: 0.45rem;
    }
    .pdf-page-frame {
      background: #fff;
      border-radius: 4px;
      box-shadow: 0 12px 38px rgba(0, 0, 0, 0.72), 0 0 0 1px rgba(255,255,255,.12);
      max-width: 100%;
      display: block;
      transition: width .15s ease, filter .15s ease;
    }
    .pdf-page-frame.zoom-fit { width: auto; height: auto; max-width: 100%; max-height: 100%; min-height: 0; object-fit: contain; margin: auto; }
    .pdf-page-frame.zoom-100 { width: min(860px, 98%); max-height: none; }
    .pdf-page-frame.zoom-135 { width: 1160px; max-width: none; max-height: none; }
    .pdf-page-frame.inverted { filter: invert(0.92) hue-rotate(180deg); }
    .pdf-fallback-box {
      padding: 1.6rem; border-radius: 12px; border: 1px dashed var(--border-strong);
      background: rgba(14,25,43,.85); text-align: center; max-width: 460px;
      display: grid; gap: 0.6rem; margin: auto;
    }
    .thumb-strip {
      display: flex; align-items: center; gap: 0.36rem;
      padding: 0.36rem 0.65rem;
      background: rgba(8, 15, 27, 0.96);
      border-top: 1px solid var(--border-soft);
      overflow-x: auto; flex-shrink: 0;
    }
    .thumb-btn {
      flex: none; border: 1.5px solid rgba(148,163,184,.25);
      background: #0d1829; border-radius: 5px; padding: 2px;
      cursor: pointer; display: flex; flex-direction: column; align-items: center; gap: 1px;
      color: var(--muted); font-family: var(--mono); font-size: 0.58rem;
      transition: border-color .12s, transform .12s;
    }
    .thumb-btn:hover { border-color: var(--cyan); color: var(--text); }
    .thumb-btn.active { border-color: var(--gold); color: var(--gold-soft); box-shadow: 0 0 0 1px rgba(212,168,83,.45); }
    .thumb-btn img { width: 34px; height: 44px; object-fit: cover; background: #fff; border-radius: 2px; display: block; }

    /* Editorial Markdown Deck */
    .md-pane {
      display: flex; flex-direction: column;
      background: #0a1423;
      min-width: 0; min-height: 0; overflow: hidden;
    }
    .md-subbar {
      padding: 0.28rem 0.68rem; border-bottom: 1px solid var(--border-soft);
      background: rgba(11, 22, 38, 0.92);
      display: flex; align-items: center; gap: 0.4rem; flex-wrap: wrap;
      font-size: 0.69rem; flex-shrink: 0;
    }
    .md-scroll { flex: 1; min-height: 0; overflow-y: auto; padding: 0.72rem 0.88rem 1.4rem; }
    .md-page-card {
      background: #07101d; border: 1px solid rgba(56,189,248,.16);
      border-radius: 9px; margin-bottom: 0.78rem; overflow: hidden;
    }
    .md-page-card.target { border-color: var(--gold); box-shadow: 0 0 0 1px rgba(212,168,83,.35); }
    .md-stamp-pill {
      padding: 0.3rem 0.72rem;
      background: linear-gradient(90deg, rgba(212,168,83,.2), rgba(212,168,83,.08));
      border-bottom: 1px solid rgba(212,168,83,.32);
      color: var(--gold-soft); font-family: var(--mono); font-size: 0.67rem; font-weight: 700;
      display: flex; align-items: center; justify-content: space-between; gap: 0.4rem; flex-wrap: wrap;
    }
    .md-page-pre {
      margin: 0; padding: 0.68rem 0.85rem;
      font-family: var(--mono); font-size: 0.76rem; line-height: 1.56;
      white-space: pre-wrap; word-break: break-word; color: #e2ecf8;
      background: transparent; border: none;
    }
    .md-page-pre.pleading-paper {
      border-left: 3px double rgba(56,189,248,.28);
      margin-left: 0.45rem; padding-left: 0.75rem;
    }
    .cb-on {
      display: inline-block; padding: 0 4px; border-radius: 3px; font-weight: 800;
      background: rgba(52,211,153,.22); color: #6ee7b7; border: 1px solid rgba(52,211,153,.52);
    }
    .cb-off { color: #64748b; }
    .ln-num { color: #5f7591; user-select: none; margin-right: 0.45rem; }
    mark.hl { background: rgba(251,191,36,.34); color: #fef3c7; border-radius: 3px; padding: 0 2px; }

    /* ─── Right Rail: Expandable Inspector + 40px Minimized Strip ─── */
    .right-rail {
      background: var(--panel);
      border-left: 1px solid var(--border-soft);
      min-width: 0; min-height: 0; overflow: hidden;
      display: flex; flex-direction: column;
    }
    .right-rail-full { display: flex; flex-direction: column; height: 100%; min-height: 0; }
    .rail-tabs {
      display: flex; border-bottom: 1px solid var(--border-soft);
      padding: 0 0.45rem; gap: 0.15rem; flex-shrink: 0;
      background: rgba(6,12,22,.4);
    }
    .rail-tab {
      position: relative; border: none; background: transparent; color: var(--muted);
      padding: 0.42rem 0.52rem; font-size: 0.71rem; font-weight: 680; cursor: pointer;
      white-space: nowrap;
    }
    .rail-tab:hover { color: var(--text); }
    .rail-tab[aria-selected="true"] { color: var(--text); }
    .rail-tab[aria-selected="true"]::after {
      content: ""; position: absolute; left: 0.3rem; right: 0.3rem; bottom: 0;
      height: 2px; background: var(--cyan); border-radius: 2px;
    }
    .insp-scroll { flex: 1; min-height: 0; overflow-y: auto; padding: 0.65rem; display: grid; gap: 0.62rem; align-content: start; }
    .insp-card {
      background: rgba(7, 14, 26, 0.85); border: 1px solid var(--border-soft);
      border-radius: 9px; padding: 0.62rem 0.72rem; font-size: 0.74rem;
      display: grid; gap: 0.36rem;
    }
    .insp-card.rej { border-color: rgba(248,113,113,.45); background: rgba(248,113,113,.08); }
    .insp-card.warn { border-color: rgba(251,191,36,.42); background: rgba(251,191,36,.07); }
    .insp-card.cyan { border-color: rgba(56,189,248,.34); background: rgba(56,189,248,.07); }
    .insp-card.gold { border-color: rgba(212,168,83,.42); background: rgba(212,168,83,.07); }
    .insp-head {
      display: flex; align-items: center; justify-content: space-between; gap: 0.3rem;
      font-size: 0.64rem; font-weight: 800; text-transform: uppercase; letter-spacing: .06em;
      color: var(--muted);
    }
    .insp-card.rej .insp-head { color: #fca5a5; }
    .insp-card.warn .insp-head { color: var(--amber); }
    .insp-card.cyan .insp-head { color: var(--cyan); }
    .insp-card.gold .insp-head { color: var(--gold-soft); }
    .kv-grid { display: grid; grid-template-columns: 82px 1fr; gap: 0.24rem 0.45rem; font-size: 0.7rem; }
    .kv-k { color: var(--muted-dim); }
    .kv-v { color: var(--text); font-family: var(--mono); word-break: break-word; }

    /* Minimized 40px Vertical Strip (Concept 2 / Hybrid View B) */
    .right-rail-strip {
      display: none;
      flex-direction: column; align-items: center;
      padding: 0.4rem 0.15rem; gap: 0.38rem;
      height: 100%; background: var(--dock);
    }
    .strip-btn {
      width: 34px; padding: 0.38rem 0.08rem;
      border-radius: 7px; border: 1px solid transparent;
      background: transparent; color: var(--muted); cursor: pointer;
      display: flex; flex-direction: column; align-items: center; gap: 0.14rem;
      font-size: 0.54rem; font-weight: 700; line-height: 1.1; text-align: center;
    }
    .strip-btn svg { width: 15px; height: 15px; stroke: currentColor; fill: none; stroke-width: 1.75; }
    .strip-btn:hover { color: var(--gold-soft); background: rgba(212,168,83,.14); border-color: rgba(212,168,83,.35); }
    .strip-btn.has-alert { color: var(--amber); }

    /* ─── Concept 3: AI Evidence Workbench (3-Pane Resizable) ─── */
    .ai-pane {
      display: grid;
      grid-template-columns: var(--ai-left-w) 6px minmax(0, 1fr) 6px var(--ai-right-w);
      height: 100%; width: 100%; min-height: 0; overflow: hidden;
    }
    .ai-pane[data-left-collapsed="true"] {
      grid-template-columns: minmax(0, 1fr) 6px var(--ai-right-w);
    }
    .ai-pane[data-left-collapsed="true"] .ai-left,
    .ai-pane[data-left-collapsed="true"] #aiResizerLeft { display: none; }
    .ai-pane[data-right-collapsed="true"] {
      grid-template-columns: var(--ai-left-w) 6px minmax(0, 1fr) var(--strip-w);
    }
    .ai-pane[data-left-collapsed="true"][data-right-collapsed="true"] {
      grid-template-columns: minmax(0, 1fr) var(--strip-w);
    }
    .ai-pane[data-right-collapsed="true"] #aiResizerRight,
    .ai-pane[data-right-collapsed="true"] .ai-right-full { display: none; }
    .ai-pane[data-right-collapsed="true"] .ai-right-strip { display: flex; }
    .studio-shell[data-view-mode="theater"] .ai-pane,
    .studio-shell[data-view-mode="immersive"] .ai-pane {
      grid-template-columns: minmax(0, 1fr) !important;
    }
    .studio-shell[data-view-mode="theater"] .ai-pane .ai-left,
    .studio-shell[data-view-mode="theater"] .ai-pane .ai-right,
    .studio-shell[data-view-mode="theater"] .ai-pane .pane-resizer,
    .studio-shell[data-view-mode="immersive"] .ai-pane .ai-left,
    .studio-shell[data-view-mode="immersive"] .ai-pane .ai-right,
    .studio-shell[data-view-mode="immersive"] .ai-pane .pane-resizer { display: none !important; }

    .pipe-stepper { display: grid; gap: 0.36rem; }
    .pipe-step {
      padding: 0.42rem 0.56rem; border-radius: 8px;
      border: 1px solid var(--border-soft); background: rgba(6,12,22,.78);
      font-size: 0.7rem; display: grid; gap: 0.08rem;
    }
    .pipe-step.active { border-color: var(--cyan); background: rgba(56,189,248,.11); }
    .pipe-step.done { border-color: rgba(52,211,153,.45); background: rgba(52,211,153,.08); }
    .pipe-step .ps-t { font-weight: 750; color: var(--gold-soft); font-size: 0.67rem; text-transform: uppercase; letter-spacing: .04em; }
    .prompt-chip {
      background: rgba(212,168,83,.09); border: 1px solid rgba(212,168,83,.3);
      color: #f3e0b0; padding: 0.18rem 0.48rem; border-radius: 999px;
      font-size: 0.66rem; cursor: pointer; transition: all .12s;
    }
    .prompt-chip:hover { background: rgba(212,168,83,.22); border-color: var(--gold-soft); }
    .exp-chip {
      display: inline-block; padding: 0.08rem 0.38rem; border-radius: 999px;
      font-family: var(--mono); font-size: 0.63rem;
    }
    .exp-chip.base { background: rgba(212,168,83,.18); color: var(--gold-soft); border: 1px solid rgba(212,168,83,.45); }
    .exp-chip.syn { background: rgba(56,189,248,.13); color: #bae6fd; border: 1px solid rgba(56,189,248,.32); }

    .synthesis-card {
      background: linear-gradient(135deg, rgba(16,32,56,.96), rgba(22,29,44,.96));
      border: 1px solid rgba(212,168,83,.6); border-radius: 11px;
      padding: 0.78rem 0.92rem; margin-bottom: 0.75rem; display: grid; gap: 0.42rem;
    }
    .hit-card {
      border: 1px solid var(--border-soft); border-left: 3px solid var(--cyan);
      border-radius: 10px; padding: 0.66rem 0.8rem;
      background: rgba(12, 23, 39, 0.92); display: grid; gap: 0.32rem;
      cursor: pointer; transition: border-color .13s, box-shadow .13s;
    }
    .hit-card:hover { border-color: rgba(56,189,248,.45); }
    .hit-card.strong { border-left-color: var(--green); }
    .hit-card.uncertain { border-left-color: var(--amber); }
    .hit-card.active {
      border-color: rgba(212,168,83,.78);
      box-shadow: 0 0 0 1px rgba(212,168,83,.3);
      background: rgba(19, 34, 57, 0.98);
    }
    .conf-bar { width: 68px; height: 5px; border-radius: 999px; background: rgba(255,255,255,.1); overflow: hidden; display: inline-block; vertical-align: middle; }
    .conf-bar > span { display: block; height: 100%; background: var(--green); }
    .conf-bar.warn > span { background: var(--amber); }
    .hit-quote {
      margin: 0.1rem 0; padding: 0.34rem 0.6rem; border-left: 3px solid var(--gold);
      background: rgba(212,168,83,.09); border-radius: 0 6px 6px 0;
      font-size: 0.77rem; color: #fef3c7; line-height: 1.4;
    }
    .hit-snippet {
      font-family: var(--mono); font-size: 0.71rem; color: var(--muted);
      background: rgba(6,12,22,.68); padding: 0.38rem 0.56rem; border-radius: 6px;
      line-height: 1.42; white-space: pre-wrap; word-break: break-word;
    }

    /* ─── Generic Secondary Panels ─── */
    .panel {
      background: var(--panel); border: 1px solid var(--border);
      border-radius: 12px; padding: 0.95rem 1.05rem; margin-bottom: 0.9rem;
    }
    .panel-head {
      display: flex; align-items: center; justify-content: space-between;
      gap: 0.65rem; flex-wrap: wrap; margin-bottom: 0.75rem;
    }
    .panel-head h2 { margin: 0; font-size: 1.02rem; color: var(--gold-soft); display: flex; align-items: center; gap: 0.45rem; }
    .status-box {
      padding: 0.52rem 0.78rem; border-radius: 8px; font-size: 0.78rem;
      background: rgba(56,189,248,.1); border: 1px solid var(--border); color: var(--text);
      margin-bottom: 0.6rem;
    }
    .status-box.err { background: rgba(248,113,113,.12); border-color: rgba(248,113,113,.45); color: #fecaca; }
    .status-box.ok { background: rgba(52,211,153,.12); border-color: rgba(52,211,153,.45); color: #a7f3d0; }
    pre {
      background: #060c16; border: 1px solid var(--border); border-radius: 9px;
      padding: 0.72rem 0.88rem; overflow-x: auto; font-size: 0.76rem; color: #c7ebff;
    }
    .prog-track { width: 100%; height: 5px; border-radius: 999px; background: rgba(255,255,255,.08); overflow: hidden; margin-top: 0.25rem; }
    .prog-fill { height: 100%; width: 0%; background: linear-gradient(90deg, var(--cyan), var(--gold)); transition: width .2s ease; }

    /* Zen Mokugyo & Mallet Loader */
    .mokugyo-loader {
      display: flex; align-items: center; gap: 0.7rem; padding: 0.45rem 0.78rem;
      border-radius: 10px; background: rgba(8, 16, 28, 0.94);
      border: 1px solid rgba(212, 168, 83, 0.42); margin: 0.45rem 0.75rem 0;
    }
    .mokugyo-stage { position: relative; width: 40px; height: 32px; flex-shrink: 0; }
    .mokugyo-drum { position: absolute; bottom: 0; left: 3px; width: 30px; height: 24px; object-fit: contain; animation: mkResonate 1.15s ease-in-out infinite; }
    .mokugyo-mallet { position: absolute; top: -4px; right: -2px; width: 26px; height: 21px; object-fit: contain; transform-origin: 85% 65%; animation: mkStrike 1.15s ease-in-out infinite; }
    .mokugyo-ripple { position: absolute; top: 5px; left: 8px; width: 20px; height: 20px; border-radius: 50%; border: 1.5px solid var(--gold); opacity: 0; animation: mkRipple 1.15s ease-out infinite; }
    .mokugyo-ripple.r2 { border-color: var(--cyan); animation-delay: 0.14s; }
    @keyframes mkStrike { 0%, 100% { transform: rotate(22deg); } 38% { transform: rotate(-16deg); } 52% { transform: rotate(10deg); } }
    @keyframes mkResonate { 0%, 35%, 100% { transform: scale(1); } 42% { transform: scale(1.06, 0.95); } 60% { transform: scale(0.99, 1.02); } }
    @keyframes mkRipple { 0%, 36% { transform: scale(0.4); opacity: 0; } 42% { opacity: 0.85; } 100% { transform: scale(1.85); opacity: 0; } }

    /* Native <dialog closedby="any"> Popovers & Quick Inspector */
    dialog.doc-dialog {
      border: 1px solid rgba(212, 168, 83, 0.48);
      border-radius: 15px; padding: 0;
      width: min(860px, 94vw); max-height: 88vh;
      background: linear-gradient(180deg, #0f1d32 0%, #08101c 100%);
      color: var(--text);
      box-shadow: 0 32px 96px rgba(0,0,0,.82);
    }
    dialog.doc-dialog[open] { display: flex; flex-direction: column; overflow: hidden; }
    dialog.doc-dialog:modal { overscroll-behavior: contain; }
    dialog.doc-dialog::backdrop {
      overflow: hidden; overscroll-behavior: contain;
      background: rgba(4, 9, 18, 0.78); backdrop-filter: blur(5px);
    }
    .dlg-head {
      padding: 0.68rem 0.95rem; border-bottom: 1px solid var(--border);
      display: flex; align-items: center; justify-content: space-between; gap: 0.6rem;
      background: rgba(8,16,28,.9);
    }
    .dlg-head h2 { margin: 0; font-size: 0.96rem; color: var(--gold-soft); }
    .dlg-body { padding: 0.9rem 1rem; overflow-y: auto; min-height: 0; }
    .hosting-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 0.6rem; margin-top: 0.65rem; }
    .hosting-box {
      background: rgba(6, 13, 24, 0.8); border: 1px solid var(--border);
      border-radius: 9px; padding: 0.62rem 0.76rem; font-size: 0.76rem;
      min-width: 0; overflow: hidden;
    }
    .hosting-box strong { display: block; color: var(--cyan); font-size: 0.67rem; text-transform: uppercase; letter-spacing: .05em; margin-bottom: 0.25rem; }

    /* Non-blocking Toast Region */
    #toastRegion {
      position: fixed; right: 0.9rem; bottom: 2.1rem; z-index: 92;
      display: grid; gap: 0.36rem; max-width: 340px; pointer-events: none;
    }
    .toast {
      pointer-events: auto; padding: 0.5rem 0.78rem; border-radius: 9px;
      background: rgba(11, 22, 38, 0.96); border: 1px solid rgba(56,189,248,.48);
      box-shadow: 0 12px 30px rgba(0,0,0,.55); font-size: 0.75rem; color: var(--text);
    }
    .toast.gold { border-color: rgba(212,168,83,.65); }
    .toast.ok { border-color: rgba(52,211,153,.55); }

    /* Blocking Account Access Setup Modal (exact unit-test contract preserved) */
    .modal-backdrop {
      position: fixed; inset: 0; z-index: 100;
      background: rgba(4, 9, 18, 0.86); backdrop-filter: blur(8px);
      display: flex; align-items: center; justify-content: center; padding: 1.25rem; overflow-y: auto;
    }
    .modal-card {
      width: 100%; max-width: 660px;
      background: linear-gradient(180deg, #101f36 0%, #0b1526 100%);
      border: 1px solid rgba(212, 168, 83, 0.45); border-radius: 20px;
      box-shadow: 0 30px 90px rgba(0, 0, 0, 0.72); padding: 1.65rem 1.8rem;
    }
    .modal-head { display: flex; align-items: center; gap: 1rem; margin-bottom: 1rem; }
    .modal-head h2 { margin: 0; font-size: 1.3rem; color: var(--gold-soft); }
    .modal-head p { margin: 0.25rem 0 0; color: var(--muted); font-size: 0.88rem; }
    .summary-strip {
      background: rgba(6, 13, 24, 0.78); border: 1px solid var(--border); border-radius: 12px;
      padding: 0.7rem 0.95rem; margin: 0.85rem 0 1.1rem; display: grid; gap: 0.42rem;
    }
    .summary-row { display: grid; grid-template-columns: 88px 1fr; gap: 0.65rem; align-items: baseline; font-size: 0.83rem; color: var(--muted); }
    .summary-label { font-size: 0.7rem; font-weight: 700; text-transform: uppercase; letter-spacing: .06em; color: var(--cyan); }
    .summary-row strong { color: var(--text); }
    .summary-row code { color: var(--gold-soft); }
    .form-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 0.75rem; }
    .form-row { margin-bottom: 0.75rem; }
    .form-row label { display: block; font-size: 0.78rem; color: var(--gold-soft); margin-bottom: 0.28rem; font-weight: 600; }
    .check-row { display: flex; align-items: flex-start; gap: 0.55rem; margin: 0.5rem 0; font-size: 0.84rem; color: var(--muted); }
    .check-row input { margin-top: 0.2rem; }
    .modal-actions { display: flex; gap: 0.7rem; flex-wrap: wrap; align-items: center; margin-top: 1.05rem; }

    /* Responsive fallback on narrow screens */
    @media (max-width: 959px) {
      body { overflow: auto; }
      .studio-shell { height: auto; min-height: 100dvh; grid-template-columns: 1fr; max-width: 100%; }
      aside.icon-dock { flex-direction: row; height: auto; border-right: none; border-bottom: 1px solid var(--border); justify-content: flex-start; padding: 0.3rem 0.5rem; overflow-x: auto; max-width: 100%; }
      .dock-nav { flex-direction: row; width: auto; }
      .dock-spacer, .dock-sep { display: none; }
      .studio-main { height: auto; grid-template-rows: auto 1fr; }
      .tri-pane, .ai-pane { display: flex; flex-direction: column; height: auto; }
      .pane-resizer { display: none !important; }
      .left-rail, .right-rail { max-height: 46vh; }
      .split-deck { grid-template-columns: 1fr; }
      .lifecycle-track { grid-template-columns: 1fr 1fr; }
      .tb-kpi-line, .cmd-bar kbd { display: none; }
    }
  </style>
</head>
<body>
  <a class="skip-link" href="#centerStage">Skip to main content</a>
  <!-- Blocking Account Access Setup Modal (preserves exact test/setup contract) -->
  <div id="setupModal" class="modal-backdrop hidden" role="dialog" aria-modal="true" aria-labelledby="setupTitle">
    <div class="modal-card">
      <div class="modal-head">
        __MODAL_LOGO_IMG__
        <div>
          <span id="setupBadge" class="badge warn" style="margin-bottom:.35rem;">ACCOUNT ACCESS SETUP REQUIRED</span>
          <h2 id="setupTitle">Connect Your One Legal Account</h2>
          <p id="setupSubtitle">Link your firm or personal One Legal account to monitor court clerks, download conformed copies, and stage court filings safely.</p>
        </div>
      </div>
      <div id="reauthAlert" class="status-box err hidden"></div>
      <div class="summary-strip">
        <div class="summary-row">
          <span class="summary-label">Portal</span>
          <span><code>platform.onelegal.com</code> &amp; <code>idp.onelegal.com</code> — Orders, Clerk Messages, Conformed Copies, Filing &amp; Service.</span>
        </div>
        <div class="summary-row">
          <span class="summary-label">Encryption</span>
          <span>Local <strong>__CRYPTO_DESC__</strong> at <code>~/.roshi-one-legal-mcp/</code> — never sent to any AI model.</span>
        </div>
        <div class="summary-row">
          <span class="summary-label">Shared</span>
          <span>One setup unlocks <strong>Antigravity</strong>, <strong>Codex</strong>, <strong>Hermes</strong>, <strong>Claude Code</strong>, <strong>VS Code</strong> &amp; CLI.</span>
        </div>
      </div>
      <form id="modalAccountForm" onsubmit="submitModalAccount(event)">
        <div class="form-grid">
          <div class="form-row">
            <label for="mAlias">Account Alias</label>
            <input class="field" id="mAlias" value="default" placeholder="e.g. default or firm-ca" required />
          </div>
          <div class="form-row">
            <label for="mEmail">One Legal Email</label>
            <input class="field" id="mEmail" type="email" placeholder="clerk@example.com" required />
          </div>
        </div>
        <div class="form-row">
          <label for="mPassword">One Legal Password</label>
          <input class="field" id="mPassword" type="password" placeholder="Enter your One Legal password" required />
        </div>
        <label class="check-row">
          <input type="checkbox" id="mVerify" checked />
          <span><strong>Sign in &amp; verify session now</strong> via <code>idp.onelegal.com</code> (caches encrypted session cookies for instant docket sync).</span>
        </label>
        <label class="check-row">
          <input type="checkbox" id="mDraftOnly" />
          <span><strong>Enable Draft-Only Safety Mode</strong> — AI agents can prepare &amp; save One Legal drafts ($0 charged) but cannot submit paid court filings.</span>
        </label>
        <div class="modal-actions">
          <button class="btn btn-gold" id="mSubmitBtn" type="submit">Encrypt, Save &amp; Connect Account</button>
        </div>
      </form>
      <div id="modalLoader" class="mokugyo-loader hidden" style="margin:.8rem 0 0;">
        <div class="mokugyo-stage">
          <div class="mokugyo-ripple"></div><div class="mokugyo-ripple r2"></div>
          <img class="mokugyo-drum" src="/assets/mokugyo.png" alt="Loading" onerror="this.onerror=null;this.style.display='none';" />
          <img class="mokugyo-mallet" src="/assets/mokugyo-mallet.png" alt="" onerror="this.onerror=null;this.style.display='none';" />
        </div>
        <span id="modalLoaderText" class="muted" style="font-size:.82rem;">Verifying with idp.onelegal.com…</span>
      </div>
      <div id="modalStatus" class="status-box hidden" style="margin-top:.7rem;"></div>
    </div>
  </div>

  <!-- Master 100dvh Hybrid Sanctuary Studio Shell -->
  <div id="studioShell" class="studio-shell" data-view-mode="normal">
    <!-- Far-Left 58px Vertical Icon Dock (zero top-nav clipping!) -->
    <aside class="icon-dock" aria-label="Sanctuary navigation">
      <button type="button" class="dock-brand" title="Roshi's One Legal · Sanctuary Studio v__VERSION__" onclick="showTab('docket')">
        __LOGO_IMG__
      </button>

      <nav class="dock-nav" role="tablist" aria-orientation="vertical">
        <button type="button" class="dock-btn active" id="nav-docket" role="tab" aria-selected="true" onclick="showTab('docket')" title="Submitted Envelopes &amp; Docket">
          <svg viewBox="0 0 24 24"><rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 7l9 6 9-6"/></svg>
          <span>Envelopes</span>
        </button>
        <button type="button" class="dock-btn" id="nav-decisions" role="tab" aria-selected="false" onclick="showTab('decisions')" title="AI &amp; Calibrated Decisions Search Workbench">
          <svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3"/><path d="M11 8v6M8 11h6"/></svg>
          <span>AI Search</span>
        </button>
        <button type="button" class="dock-btn" id="nav-clerknotes" role="tab" aria-selected="false" onclick="showTab('clerknotes')" title="Court Clerk Notes &amp; EFM Return Notices">
          <svg viewBox="0 0 24 24"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/><path d="M8 13h8M8 17h5"/></svg>
          <span>Notes</span>
          <span id="navClerkCnt" class="dock-badge hidden">0</span>
        </button>
        <button type="button" class="dock-btn" id="nav-matters" role="tab" aria-selected="false" onclick="showTab('matters')" title="Synced Matters">
          <svg viewBox="0 0 24 24"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/></svg>
          <span>Matters</span>
        </button>
        <button type="button" class="dock-btn" id="nav-events" role="tab" aria-selected="false" onclick="showTab('events')" title="Watch &amp; Clerk Alert Feed">
          <svg viewBox="0 0 24 24"><path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/></svg>
          <span>Watch</span>
        </button>
        <button type="button" class="dock-btn" id="nav-accounts" role="tab" aria-selected="false" onclick="showTab('accounts')" title="Encrypted Local Accounts &amp; Filing Policy">
          <svg viewBox="0 0 24 24"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>
          <span>Accounts</span>
        </button>
        <button type="button" class="dock-btn" id="nav-connect" role="tab" aria-selected="false" onclick="showTab('connect')" title="Connect Hermes, Codex, Claude Code, VS Code &amp; CLI">
          <svg viewBox="0 0 24 24"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/></svg>
          <span>Connect</span>
        </button>
      </nav>

      <div class="dock-spacer"></div>
      <div class="dock-sep"></div>

      <button type="button" class="dock-btn status-ok" id="dockLanBtn" onclick="openHostingDialog()" title="Hosting &amp; Intranet (LAN) Access">
        <svg viewBox="0 0 24 24"><rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></svg>
        <span id="dockLanLabel">Local</span>
      </button>
      <button type="button" class="dock-btn" id="dockHbBtn" onclick="pulseHeartbeat()" title="Session keep-alive heartbeat (click to pulse now)">
        <svg viewBox="0 0 24 24"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></svg>
        <span id="dockHbLabel">Pulse</span>
      </button>
    </aside>

    <!-- Main Right Area: Top Slim Command Bar + View Host -->
    <div class="studio-main">
      <header class="top-bar">
        <div class="tb-brand">
          <div class="tb-title-row">
            <span class="tb-title">Roshi's One Legal</span>
            <select id="topCaseSelect" class="tb-case-sel" aria-label="Filter by case number" onchange="setCaseFilter(this.value)">
              <option value="">All Cases</option>
            </select>
          </div>
          <div class="tb-kpi-line" id="topKpiLine">
            <span class="muted">Loading vault…</span>
          </div>
        </div>

        <div class="cmd-bar">
          <span class="cmd-ico" aria-hidden="true">⌕</span>
          <input id="globalSearchInput" type="search" placeholder="Search envelopes, form codes, clerk notes, or ask AI…" aria-label="Quick search envelopes or press Enter for AI search" oninput="onGlobalSearchInput(this.value)" onkeydown="onGlobalSearchKey(event)" />
          <kbd>Ctrl+K</kbd>
        </div>

        <div class="tb-actions">
          <button type="button" id="topRunnerChip" class="runner-chip hidden" onclick="showTab('decisions')" title="Detected local AI runner status">⚡ Local AI</button>
          <span id="sseBadge" class="sse-pill" title="Real-time Server-Sent Events stream"><span class="sse-dot"></span><span id="sseLabel">Live</span></span>
          <button type="button" id="headerHeartbeatBadge" class="badge info" style="cursor:pointer;display:none;" onclick="pulseHeartbeat()">Heartbeat: Idle (Paused)</button>
          <button type="button" class="btn btn-gold btn-sm" id="syncBtn" onclick="syncNow()" title="Sync live orders, clerk notes &amp; conformed copies from One Legal">↻ Sync</button>

          <div class="tb-divider" aria-hidden="true"></div>

          <button type="button" id="btnToggleLeft" class="layout-ctrl-btn" aria-pressed="true" onclick="toggleLeftPane()" title="Hide / Restore left panel">
            <svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="2"/><line x1="9" y1="4" x2="9" y2="20"/></svg>
          </button>
          <button type="button" id="btnToggleRight" class="layout-ctrl-btn" aria-pressed="false" onclick="toggleRightPane()" title="Hide / Restore right inspector panel">
            <svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="2"/><line x1="15" y1="4" x2="15" y2="20"/></svg>
          </button>
          <button type="button" id="btnTheater" class="layout-ctrl-btn" aria-pressed="false" onclick="toggleTheaterMode()" title="Theater Mode — expand active workspace to 100% width (Shortcut: T)">
            <svg viewBox="0 0 24 24"><rect x="2" y="5" width="20" height="14" rx="2"/></svg>
            <span>Theater</span>
          </button>
          <button type="button" id="btnFullscreen" class="layout-ctrl-btn" aria-pressed="false" onclick="toggleImmersiveMode()" title="Immersive Fullscreen Mode (Shortcut: F)">
            <svg viewBox="0 0 24 24"><polyline points="15 3 21 3 21 9"/><polyline points="9 21 3 21 3 15"/><line x1="21" y1="3" x2="14" y2="10"/><line x1="3" y1="21" x2="10" y2="14"/></svg>
            <span>Fullscreen</span>
          </button>
        </div>
      </header>

      <!-- Async Bulk Operation Loaders (inline compact bars when active) -->
      <div class="workspace-host">
        <!-- ═══════════ TAB 1: SUBMITTED ENVELOPES (HYBRID STUDIO) ═══════════ -->
        <section id="tab-docket" class="view-section">
          <div id="docketTriPane" class="tri-pane" data-left-collapsed="false" data-right-collapsed="true" data-docket-mode="tree">
            <!-- LEFT RAIL: Submitted Envelopes Tree -->
            <aside class="left-rail" aria-label="Submitted envelopes list">
              <div class="rail-head">
                <span class="rail-title">Submitted Envelopes</span>
                <div style="display:flex;align-items:center;gap:.26rem;">
                  <div class="segmented" role="group" aria-label="Envelopes display mode">
                    <button type="button" id="viewBtnTree" aria-pressed="true" onclick="setDocketMode('tree')">Tree</button>
                    <button type="button" id="viewBtnTable" aria-pressed="false" onclick="setDocketMode('table')">Table</button>
                  </div>
                  <button type="button" class="icon-btn" onclick="toggleLeftPane()" title="Collapse envelopes rail" aria-label="Collapse envelopes rail">‹</button>
                </div>
              </div>

              <div class="rail-filters">
                <div class="rail-search-row">
                  <input id="orderFilter" type="search" placeholder="Filter #, FL-300, clerk note…" oninput="syncFilterFromRail(this.value)" aria-label="Filter submitted envelopes" />
                  <select id="orderSort" onchange="renderOrders()" aria-label="Sort envelopes">
                    <option value="filed_desc">Newest</option>
                    <option value="filed_asc">Oldest</option>
                    <option value="outcome_desc">Outcome</option>
                    <option value="docs_desc">Most Docs</option>
                    <option value="notes_first">Notes First</option>
                  </select>
                </div>
                <div class="pill-wrap" id="statusPills">
                  <button type="button" class="pill-btn active" data-st="" onclick="setStatusFilter('', this)">All</button>
                  <button type="button" class="pill-btn ok" data-st="complete" onclick="setStatusFilter('complete', this)">Accepted</button>
                  <button type="button" class="pill-btn orange" data-st="partial" onclick="setStatusFilter('partial', this)">Partial</button>
                  <button type="button" class="pill-btn red" data-st="rejected" onclick="setStatusFilter('rejected', this)">Rejected</button>
                  <button type="button" class="pill-btn amber" data-st="has_clerk_note" onclick="setStatusFilter('has_clerk_note', this)">★ Notes</button>
                  <button type="button" class="pill-btn" data-st="has_submitter" onclick="setStatusFilter('has_submitter', this)">Submitter</button>
                </div>
              </div>

              <div id="timelineWrap" class="rail-scroll" aria-label="Chronological submitted envelopes"></div>

              <div class="rail-foot">
                <span id="orderCountSummary">0 envelopes</span>
                <div style="display:flex;gap:.28rem;">
                  <button type="button" class="btn btn-ghost btn-xs" id="convBtn" onclick="startBulkConvert()" title="Download missing PDFs &amp; convert to Markdown (balanced 50/20 cap)">↓ OCR</button>
                  <button type="button" class="btn btn-ghost btn-xs" id="enrichBtn" onclick="runEnrichNow()" title="Refresh extracted EFM clerk notes &amp; summaries">↻ Notes</button>
                </div>
              </div>
            </aside>

            <!-- RESIZER #1 -->
            <div id="resizerLeft" class="pane-resizer" role="separator" aria-orientation="vertical" aria-label="Resize envelopes rail" tabindex="0" data-target="left" title="Drag to resize · Double-click to reset · Arrow keys"></div>

            <!-- CENTER PRIMARY STAGE -->
            <main class="center-stage" id="centerStage" tabindex="-1">
              <div id="convLoader" class="mokugyo-loader hidden">
                <div class="mokugyo-stage">
                  <div class="mokugyo-ripple"></div><div class="mokugyo-ripple r2"></div>
                  <img class="mokugyo-drum" src="/assets/mokugyo.png" alt="Converting" onerror="this.onerror=null;this.style.display='none';" />
                  <img class="mokugyo-mallet" src="/assets/mokugyo-mallet.png" alt="" onerror="this.onerror=null;this.style.display='none';" />
                </div>
                <div style="flex:1;min-width:0;">
                  <div id="convLoaderText" style="font-size:.76rem;">Downloading PDFs &amp; converting court filings to Markdown…</div>
                  <div class="prog-track"><div id="convProgFill" class="prog-fill"></div></div>
                </div>
                <button type="button" class="btn btn-ghost btn-xs btn-danger" onclick="stopBulkConvert()">Stop</button>
              </div>
              <div id="syncLoader" class="mokugyo-loader hidden">
                <div class="mokugyo-stage">
                  <div class="mokugyo-ripple"></div><div class="mokugyo-ripple r2"></div>
                  <img class="mokugyo-drum" src="/assets/mokugyo.png" alt="Syncing" onerror="this.onerror=null;this.style.display='none';" />
                  <img class="mokugyo-mallet" src="/assets/mokugyo-mallet.png" alt="" onerror="this.onerror=null;this.style.display='none';" />
                </div>
                <span class="muted" style="font-size:.77rem;">Syncing orders, court clerk messages &amp; conformed copies from One Legal…</span>
              </div>

              <!-- Full-Width All-Envelopes Table Mode -->
              <div id="allEnvelopesTableWrap" class="stage-body hidden">
                <div class="stage-toolbar">
                  <div style="display:flex;align-items:center;gap:.5rem;flex-wrap:wrap;">
                    <strong style="color:var(--gold-soft);font-size:.86rem;">All Submitted Envelopes</strong>
                    <span id="tableCountBadge" class="badge info">0</span>
                  </div>
                  <div style="display:flex;align-items:center;gap:.36rem;flex-wrap:wrap;">
                    <button type="button" class="btn btn-ghost btn-sm" onclick="startBulkConvert()">↓ Download &amp; Convert → MD</button>
                    <button type="button" class="btn btn-ghost btn-sm" onclick="runEnrichNow()">↻ Refresh Notes</button>
                    <button type="button" class="btn btn-gold-ghost btn-sm" onclick="setDocketMode('tree')">◧ Back to Studio Tree</button>
                  </div>
                </div>
                <div class="stage-scroll">
                  <div class="manifest-table-card">
                    <div class="table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>Envelope # &amp; Filing</th>
                            <th>Status &amp; Ratio</th>
                            <th>Filed / Outcome</th>
                            <th>Case #</th>
                            <th>Contents (Filed / Returned)</th>
                            <th>Clerk / EFM Note</th>
                            <th>Open</th>
                          </tr>
                        </thead>
                        <tbody id="ordersTableBody"></tbody>
                      </table>
                    </div>
                  </div>
                </div>
              </div>

              <!-- Active Envelope / Document Studio Container -->
              <div id="envelopeStudioWrap" class="stage-body">
                <!-- Context Header (shown during doc reading modes) -->
                <div id="docStageBanner" class="stage-banner hidden">
                  <div style="min-width:0;flex:1;">
                    <div style="display:flex;align-items:center;gap:.42rem;flex-wrap:wrap;">
                      <span id="stageDocTitle" class="stage-title">Select a document</span>
                      <span id="stageDocBadge" class="badge ok"></span>
                    </div>
                    <div id="stageDocSub" class="stage-sub"></div>
                  </div>
                  <div style="display:flex;align-items:center;gap:.3rem;flex-wrap:wrap;">
                    <button type="button" class="btn btn-gold-ghost btn-xs" id="stageAiSumBtn" onclick="summarizeActiveDoc()" title="Upgrade summary using local LLM">✦ AI Summary</button>
                    <button type="button" class="btn btn-ghost btn-xs" onclick="copyActiveMd()">Copy MD</button>
                    <a id="stageMdDl" class="btn btn-ghost btn-xs" href="#" download>↓ MD</a>
                    <a id="stagePdfExt" class="btn btn-ghost btn-xs" href="#" target="_blank" rel="noopener">Native PDF ↗</a>
                  </div>
                </div>

                <!-- Unified Mode Switcher Bar -->
                <div id="stageToolbar" class="stage-toolbar hidden">
                  <div class="mode-tabs" role="tablist" aria-label="Envelope and document views">
                    <button type="button" class="mode-tab" id="mt-manifest" role="tab" aria-selected="true" onclick="setStageMode('manifest')">Manifest</button>
                    <button type="button" class="mode-tab" id="mt-pdf" role="tab" aria-selected="false" onclick="setStageMode('pdf')">PDF / Scan</button>
                    <button type="button" class="mode-tab" id="mt-split" role="tab" aria-selected="false" onclick="setStageMode('split')">Split View</button>
                    <button type="button" class="mode-tab" id="mt-md" role="tab" aria-selected="false" onclick="setStageMode('md')">Markdown</button>
                    <button type="button" class="mode-tab" id="mt-boxes" role="tab" aria-selected="false" onclick="setStageMode('boxes')">Checkboxes</button>
                    <button type="button" class="mode-tab" id="mt-raw" role="tab" aria-selected="false" onclick="setStageMode('raw')">Raw</button>
                    <button type="button" class="mode-tab" id="mt-eserve" role="tab" aria-selected="false" onclick="setStageMode('eserve')">eServe &amp; History</button>
                  </div>
                  <div id="docReadingTools" class="doc-tools hidden">
                    <div class="stepper" aria-label="Page navigation">
                      <button type="button" id="pgPrevBtn" onclick="stepPage(-1)" title="Previous page (Left arrow)">‹</button>
                      <span id="pgLabel">1 / 1</span>
                      <button type="button" id="pgNextBtn" onclick="stepPage(1)" title="Next page (Right arrow)">›</button>
                    </div>
                    <div class="segmented cyan" id="zoomSeg" role="group" aria-label="PDF zoom">
                      <button type="button" data-zoom="fit" aria-pressed="true" onclick="setPdfZoom('fit')">Fit</button>
                      <button type="button" data-zoom="100" aria-pressed="false" onclick="setPdfZoom('100')">100%</button>
                      <button type="button" data-zoom="135" aria-pressed="false" onclick="setPdfZoom('135')">135%</button>
                    </div>
                    <button type="button" id="btnInvertPdf" class="btn btn-ghost btn-xs" onclick="togglePdfInvert()" title="Invert white court PDF page for low-glare reading">Invert</button>
                    <button type="button" id="btnNativePdfToggle" class="btn btn-ghost btn-xs" onclick="toggleInlineNativePdf()" title="Switch between crisp rendered PNG canvas and browser native PDF">Native Embed</button>
                  </div>
                </div>

                <!-- View B: Envelope Manifest -->
                <div id="paneManifest" class="stage-scroll"></div>

                <!-- View A: Document Reader (PDF-First / Split / Markdown / Boxes / Raw) -->
                <div id="paneReader" class="stage-body hidden">
                  <div id="splitDeck" class="split-deck">
                    <!-- Left: Rendered White Court Page PDF Canvas + Bottom Thumbnails -->
                    <div id="readerPdfPane" class="pdf-pane">
                      <div id="pdfCanvasScroll" class="pdf-canvas-scroll"></div>
                      <div id="pdfThumbStrip" class="thumb-strip" aria-label="Page thumbnails"></div>
                    </div>

                    <!-- Internal Split Resizer -->
                    <div id="resizerSplit" class="pane-resizer internal-resizer" role="separator" aria-orientation="vertical" aria-label="Resize PDF and Markdown split" tabindex="0" data-target="split" title="Drag to adjust PDF | Markdown split · Double-click to reset"></div>

                    <!-- Right: Editorial Formatted Markdown / Checkboxes / Raw -->
                    <div id="readerMdPane" class="md-pane">
                      <div class="md-subbar" id="mdSubbar">
                        <span class="dim" style="font-weight:700;">Show:</span>
                        <div class="segmented cyan" role="group">
                          <button type="button" id="mdFilterAll" aria-pressed="true" onclick="setMdBoxFilter(false)">All Lines</button>
                          <button type="button" id="mdFilterChecked" aria-pressed="false" onclick="setMdBoxFilter(true)">Only [X] Checked</button>
                        </div>
                        <input id="stageFindInput" type="search" class="field" style="width:140px;height:24px;padding:0 .45rem;font-size:.7rem;margin-left:auto;" placeholder="Find in doc…" oninput="renderActiveDocMd()" aria-label="Find text in document" />
                        <span id="stageFindCnt" class="dim mono" style="font-size:.64rem;"></span>
                      </div>
                      <div id="mdContentScroll" class="md-scroll"></div>
                    </div>
                  </div>
                </div>

                <!-- eServe & Status History Tab -->
                <div id="paneEserve" class="stage-scroll hidden"></div>
              </div>

              <div class="stage-foot">
                <span id="stageFootLeft">Ready</span>
                <span>T Theater · F Fullscreen · ←/→ Pages · Ctrl+K Search</span>
              </div>
            </main>

            <!-- RESIZER #2 -->
            <div id="resizerRight" class="pane-resizer gold" role="separator" aria-orientation="vertical" aria-label="Resize right inspector rail" tabindex="0" data-target="right" title="Drag to resize · Double-click to reset · Arrow keys"></div>

            <!-- RIGHT RAIL: Expandable Context Inspector + 40px Minimized Strip -->
            <aside class="right-rail" aria-label="Envelope and document inspector">
              <div class="right-rail-full">
                <div class="rail-head">
                  <span class="rail-title">Inspector</span>
                  <button type="button" class="icon-btn" onclick="toggleRightPane()" title="Minimize inspector to slim icon strip" aria-label="Minimize inspector">›</button>
                </div>
                <div class="rail-tabs" role="tablist">
                  <button type="button" class="rail-tab" id="it-notes" role="tab" aria-selected="true" onclick="setInspectorTab('notes')">Clerk Notes</button>
                  <button type="button" class="rail-tab" id="it-summary" role="tab" aria-selected="false" onclick="setInspectorTab('summary')">AI Summary</button>
                  <button type="button" class="rail-tab" id="it-audit" role="tab" aria-selected="false" onclick="setInspectorTab('audit')">Audit</button>
                </div>
                <div id="inspectorBody" class="insp-scroll"></div>
              </div>

              <!-- 40px Minimized Vertical Strip (Hybrid View B) -->
              <div class="right-rail-strip" aria-label="Minimized inspector shortcuts">
                <button type="button" class="icon-btn" onclick="toggleRightPane()" title="Expand Inspector" aria-label="Expand Inspector">‹</button>
                <div class="dock-sep"></div>
                <button type="button" class="strip-btn" id="stripNotesBtn" onclick="openInspectorTab('notes')" title="Open Clerk Notes">
                  <svg viewBox="0 0 24 24"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/><path d="M8 13h8"/></svg>
                  <span id="stripNotesLbl">Notes</span>
                </button>
                <button type="button" class="strip-btn" onclick="openInspectorTab('summary')" title="Open AI Summary">
                  <svg viewBox="0 0 24 24"><path d="M12 3l2.2 5.8L20 11l-5.8 2.2L12 19l-2.2-5.8L4 11l5.8-2.2z"/></svg>
                  <span>AI Sum</span>
                </button>
                <button type="button" class="strip-btn" onclick="openInspectorTab('audit')" title="Open eServe &amp; Audit">
                  <svg viewBox="0 0 24 24"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="M9 12l2 2 4-4"/></svg>
                  <span>Audit</span>
                </button>
              </div>
            </aside>
          </div>
        </section>

        <!-- ═══════════ TAB 2: AI EVIDENCE WORKBENCH (CONCEPT 3) ═══════════ -->
        <section id="tab-decisions" class="view-section hidden">
          <div id="aiTriPane" class="ai-pane" data-left-collapsed="false" data-right-collapsed="false">
            <!-- Left Query & 3-Stage Pipeline Rail -->
            <aside class="left-rail ai-left" aria-label="AI fuzzy search query and filters">
              <div class="rail-head">
                <span class="rail-title">Fuzzy AI Query</span>
                <div style="display:flex;gap:.2rem;align-items:center;">
                  <button type="button" class="icon-btn" onclick="loadHeartbeatAndModels()" title="Re-scan local AI models via Roshi Model Manager">↻</button>
                  <button type="button" class="icon-btn" onclick="toggleLeftPane()" title="Collapse query rail">‹</button>
                </div>
              </div>
              <div class="insp-scroll">
                <form onsubmit="runDecisionSearch(event)" style="display:grid;gap:.48rem;">
                  <textarea class="field" id="decQuestion" rows="3" placeholder="Ask naturally — e.g. 'Where did opposing party acknowledge financial hardship or contradict earlier income statements?'" required></textarea>
                  <div style="display:flex;gap:.35rem;">
                    <button class="btn btn-gold" id="decBtn" type="submit" style="flex:1;justify-content:center;">✦ Stream Live Search</button>
                    <button class="btn btn-ghost btn-danger hidden" id="decStopBtn" type="button" onclick="stopDecisionSearch()">Stop</button>
                  </div>
                </form>

                <div style="display:flex;flex-wrap:wrap;gap:.26rem;" aria-label="Sample legal queries">
                  <button type="button" class="prompt-chip" onclick="useSampleQuery(this.dataset.q)" data-q="Where did a party acknowledge financial hardship, fee waiver eligibility, or inability to pay?">Financial hardship</button>
                  <button type="button" class="prompt-chip" onclick="useSampleQuery(this.dataset.q)" data-q="Where are contradictory, inconsistent, or disputed factual statements across filings?">Contradictions</button>
                  <button type="button" class="prompt-chip" onclick="useSampleQuery(this.dataset.q)" data-q="Where are travel restrictions, passport orders, or relocation requests addressed?">Travel / passport</button>
                  <button type="button" class="prompt-chip" onclick="useSampleQuery(this.dataset.q)" data-q="Where did the court clerk comment about a fee waiver, unsigned declaration, or rejection reason?">Clerk waiver notes</button>
                  <button type="button" class="prompt-chip" onclick="useSampleQuery(this.dataset.q)" data-q="Statements about custody schedules, supervised exchanges, or withholding parenting access">Custody / exchanges</button>
                </div>

                <div class="insp-card">
                  <div class="insp-head"><span>3-Stage Live Pipeline</span><span id="decModelBadge" class="badge info" style="font-size:.58rem;">Scanning…</span></div>
                  <div class="pipe-stepper">
                    <div class="pipe-step" id="pipeStage1">
                      <div class="ps-t">Stage 1 · Fuzzy Recall</div>
                      <div class="muted" id="pipeStage1Desc">Legal concept expansion + FTS5 BM25</div>
                    </div>
                    <div class="pipe-step" id="pipeStage2">
                      <div class="ps-t">Stage 2 · Decision Model</div>
                      <div class="muted" id="pipeStage2Desc">Native llama.cpp /v1/systemone (Mammoth / Karpo)</div>
                    </div>
                    <div class="pipe-step" id="pipeStage3">
                      <div class="ps-t">Stage 3 · Deep LLM Analyst</div>
                      <div class="muted" id="pipeStage3Desc">Cross-filing synthesis &amp; pinpoint quotes (Gemma 4)</div>
                    </div>
                  </div>
                  <div id="decLoader" class="hidden" style="margin-top:.2rem;">
                    <div id="decLoaderText" class="muted" style="font-size:.69rem;">Streaming…</div>
                    <div class="prog-track"><div id="decProgFill" class="prog-fill"></div></div>
                  </div>
                </div>

                <div id="decExpansionCard" class="insp-card hidden">
                  <div class="insp-head"><span>Concept Expansion</span></div>
                  <div id="decExpansion" style="display:flex;flex-wrap:wrap;gap:.24rem;"></div>
                </div>

                <div class="insp-card">
                  <div class="insp-head"><span>Scope &amp; Models</span></div>
                  <input class="field" id="decQuery" style="font-size:.73rem;padding:.32rem .5rem;" placeholder="Optional exact keyword override" />
                  <div style="display:grid;grid-template-columns:1fr 1fr;gap:.32rem;">
                    <select class="field" id="decCase" style="font-size:.71rem;padding:.28rem .4rem;" aria-label="Filter by case">
                      <option value="">All cases</option>
                    </select>
                    <select class="field" id="decCategory" style="font-size:.71rem;padding:.28rem .4rem;" aria-label="Filter by category">
                      <option value="">Filed &amp; Returned</option>
                      <option value="returned">Returned</option>
                      <option value="filed">Filed Only</option>
                    </select>
                  </div>
                  <select class="field" id="decLimit" style="font-size:.71rem;padding:.28rem .4rem;" aria-label="Max candidate pages">
                    <option value="20">Top 20 candidate pages</option>
                    <option value="35" selected>Top 35 candidate pages</option>
                    <option value="60">Top 60 candidate pages</option>
                    <option value="100">Top 100 candidate pages</option>
                  </select>
                  <select class="field" id="decModel" style="font-size:.71rem;padding:.28rem .4rem;" aria-label="Decision model">
                    <option value="">Stage 2: Auto (streamlined first)</option>
                  </select>
                  <select class="field" id="decLlmModel" style="font-size:.71rem;padding:.28rem .4rem;" aria-label="Synthesis LLM">
                    <option value="">Stage 3 LLM: Auto (if running)</option>
                  </select>
                  <label style="display:flex;align-items:center;justify-content:space-between;font-size:.69rem;color:var(--muted);">
                    <span>Min score</span>
                    <strong id="decThreshVal" class="mono" style="color:var(--gold-soft);">≥ 0.50</strong>
                  </label>
                  <input id="decThresh" type="range" min="0" max="0.95" step="0.05" value="0.5" oninput="document.getElementById('decThreshVal').textContent='≥ '+Number(this.value).toFixed(2);renderDecisionHits();" style="width:100%;accent-color:var(--cyan);" />
                  <label style="display:flex;align-items:center;gap:.35rem;font-size:.7rem;color:var(--muted);cursor:pointer;">
                    <input type="checkbox" id="decDedup" checked onchange="renderDecisionHits()" /> Deduplicate identical pages
                  </label>
                  <label style="display:flex;align-items:center;gap:.35rem;font-size:.7rem;color:var(--muted);cursor:pointer;">
                    <input type="checkbox" id="decFuzzy" checked /> Fuzzy concept expansion
                  </label>
                  <label style="display:flex;align-items:center;gap:.35rem;font-size:.7rem;color:var(--muted);cursor:pointer;">
                    <input type="checkbox" id="decSynth" checked /> Deep LLM synthesis
                  </label>
                </div>
              </div>
            </aside>

            <div id="aiResizerLeft" class="pane-resizer" role="separator" aria-orientation="vertical" aria-label="Resize AI query rail" tabindex="0" data-target="aiLeft" title="Drag to resize · Double-click to reset"></div>

            <!-- Center Ranked Evidence Stream -->
            <div class="center-stage">
              <div class="stage-toolbar">
                <div style="display:flex;align-items:center;gap:.45rem;flex-wrap:wrap;">
                  <strong style="color:var(--gold-soft);font-size:.82rem;">Synthesis &amp; Ranked Calibrated Hits</strong>
                  <span id="decMeta" class="muted" style="font-size:.7rem;">Run a natural-language query to stream results.</span>
                </div>
                <div id="decHitFilters" class="pill-wrap hidden">
                  <button type="button" class="pill-btn active" onclick="setHitFilter('all', this)">All</button>
                  <button type="button" class="pill-btn ok" onclick="setHitFilter('yes', this)">Strong</button>
                  <button type="button" class="pill-btn amber" onclick="setHitFilter('uncertain', this)">Review</button>
                </div>
              </div>
              <div class="stage-scroll" id="aiCenterScroll">
                <div id="noModelBanner" class="insp-card gold hidden" style="margin-bottom:.7rem;"></div>
                <div id="decSynthesis" class="hidden"></div>
                <div id="decResults" style="display:grid;gap:.55rem;">
                  <div class="insp-card" style="text-align:center;padding:1.8rem 1.2rem;">
                    <div style="color:var(--gold-soft);font-weight:750;font-size:.92rem;">Local Zero-Cloud AI Evidence Workbench</div>
                    <div class="muted" style="font-size:.78rem;max-width:460px;margin:.2rem auto;">
                      Ask any natural-language question on the left (or pick a sample chip). Identical exhibit pages are automatically clustered, and clicking any hit pins the exact court page on the right with highlighted verbatim text.
                    </div>
                  </div>
                </div>
              </div>
            </div>

            <div id="aiResizerRight" class="pane-resizer gold" role="separator" aria-orientation="vertical" aria-label="Resize evidence preview rail" tabindex="0" data-target="aiRight" title="Drag to resize · Double-click to reset"></div>

            <!-- Right Pinned Ground-Truth Evidence Preview -->
            <aside class="right-rail ai-right" aria-label="Pinned ground-truth evidence preview">
              <div class="right-rail-full ai-right-full">
                <div class="rail-head">
                  <span class="rail-title" id="aiPrevTitle">Ground-Truth Evidence</span>
                  <div style="display:flex;align-items:center;gap:.24rem;">
                    <div class="segmented" role="group">
                      <button type="button" id="aiPrevBtnPdf" aria-pressed="false" onclick="setAiPreviewMode('pdf')">PDF</button>
                      <button type="button" id="aiPrevBtnSplit" aria-pressed="true" onclick="setAiPreviewMode('split')">Split</button>
                      <button type="button" id="aiPrevBtnMd" aria-pressed="false" onclick="setAiPreviewMode('md')">MD</button>
                    </div>
                    <button type="button" class="icon-btn" onclick="toggleRightPane()" title="Minimize evidence preview">›</button>
                  </div>
                </div>
                <div id="aiPreviewBody" class="insp-scroll" style="padding:.58rem;">
                  <div class="muted" style="font-size:.76rem;text-align:center;padding:2.2rem .8rem;">
                    Click any search hit to verify the exact rendered court PDF page and pleading-paper Markdown lines side-by-side.
                  </div>
                </div>
              </div>
              <div class="right-rail-strip ai-right-strip">
                <button type="button" class="icon-btn" onclick="toggleRightPane()" title="Expand Evidence Preview">‹</button>
                <div class="dock-sep"></div>
                <button type="button" class="strip-btn" onclick="toggleRightPane()" title="Ground-Truth Evidence">
                  <svg viewBox="0 0 24 24"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg>
                  <span>Page</span>
                </button>
              </div>
            </aside>
          </div>
        </section>

        <!-- ═══════════ TAB 3: CLERK NOTES TRIAGE ═══════════ -->
        <section id="tab-clerknotes" class="view-section scroll-view hidden">
          <div class="view-inner-wide">
            <div class="panel">
              <div class="panel-head">
                <h2>
                  <span>Court Clerk Notes &amp; EFM Return Notices</span>
                  <span id="cnTotalBadge" class="badge warn">0</span>
                </h2>
                <div style="display:flex;gap:.35rem;align-items:center;flex-wrap:wrap;">
                  <input id="cnFilterInput" type="search" class="field" style="width:220px;height:29px;font-size:.75rem;" placeholder="Filter clerk notes…" oninput="renderClerkNotesTab()" />
                  <button type="button" class="btn btn-ghost btn-sm" onclick="runEnrichNow()">↻ Re-Parse Notices</button>
                </div>
              </div>
              <div class="pill-wrap" id="cnFilterPills" style="margin-bottom:.75rem;">
                <button type="button" class="pill-btn active" data-cn="all" onclick="setClerkNoteFilter('all', this)">All Clerk / EFM Notes</button>
                <button type="button" class="pill-btn red" data-cn="rejects" onclick="setClerkNoteFilter('rejects', this)">Rejections &amp; Partial</button>
                <button type="button" class="pill-btn amber" data-cn="hidden" onclick="setClerkNoteFilter('hidden', this)">★ Hidden on Complete Orders</button>
                <button type="button" class="pill-btn" data-cn="submitter" onclick="setClerkNoteFilter('submitter', this)">Submitter Notes</button>
              </div>
              <div id="clerkNotesList" style="display:grid;gap:.6rem;"></div>
            </div>
          </div>
        </section>

        <!-- ═══════════ TAB 4: MATTERS ═══════════ -->
        <section id="tab-matters" class="view-section scroll-view hidden">
          <div class="view-inner-wide">
            <div class="panel">
              <div class="panel-head"><h2><span>Synced Matters</span></h2></div>
              <div class="table-wrap">
                <table>
                  <thead><tr><th>Matter #</th><th>Case #</th><th>Case Name</th><th>Court</th><th>Status</th></tr></thead>
                  <tbody id="mattersBody"></tbody>
                </table>
              </div>
            </div>
          </div>
        </section>

        <!-- ═══════════ TAB 5: WATCH FEED ═══════════ -->
        <section id="tab-events" class="view-section scroll-view hidden">
          <div class="view-inner-wide">
            <div class="panel">
              <div class="panel-head"><h2><span>Watch &amp; Clerk Alert Feed</span></h2></div>
              <div class="table-wrap">
                <table>
                  <thead><tr><th>Time</th><th>Severity</th><th>Order #</th><th>Case #</th><th>Summary</th></tr></thead>
                  <tbody id="eventsBody"></tbody>
                </table>
              </div>
            </div>
          </div>
        </section>

        <!-- ═══════════ TAB 6: ACCOUNTS ═══════════ -->
        <section id="tab-accounts" class="view-section scroll-view hidden">
          <div class="view-inner-wide">
            <div class="panel">
              <div class="panel-head"><h2><span>Add / Manage One Legal Accounts (Local Encrypted Vault)</span></h2></div>
              <p class="muted" style="font-size:.82rem;margin-top:0;">Credentials stay 100% on this machine encrypted via __CRYPTO_DESC__ — never sent to any AI model, and shared across Antigravity, Codex, Hermes, VS Code, and CLI.</p>
              <form id="addAccountForm" onsubmit="addAccount(event)" style="display:flex;gap:.5rem;flex-wrap:wrap;align-items:center;margin-bottom:1rem;">
                <input class="field" style="max-width:155px;" id="accAlias" placeholder="Alias (default)" value="default" required />
                <input class="field" style="max-width:235px;" id="accEmail" type="email" placeholder="One Legal Email" required />
                <input class="field" style="max-width:195px;" id="accPassword" type="password" placeholder="One Legal Password" required />
                <button class="btn btn-gold" type="submit">Encrypt &amp; Save Account</button>
                <span id="accMsg" class="muted" style="font-size:.78rem;"></span>
              </form>
              <h3 style="color:var(--gold-soft);font-size:.9rem;margin:.4rem 0;">Connected Accounts &amp; Filing Safety Policy</h3>
              <pre id="accountsJson">Loading…</pre>
            </div>
          </div>
        </section>

        <!-- ═══════════ TAB 7: CONNECT AI HOSTS ═══════════ -->
        <section id="tab-connect" class="view-section scroll-view hidden">
          <div class="view-inner-wide">
            <div class="panel">
              <div class="panel-head">
                <h2><span>Connect Any AI Agent or Local Stack</span></h2>
                <button type="button" class="btn btn-ghost btn-sm" onclick="openHostingDialog()">🔒 Hosting &amp; LAN Access</button>
              </div>
              <p class="muted" style="font-size:.82rem;margin-top:0;">First-class support for Hermes, OpenClaw, goose, Cline, Continue, VS Code, Antigravity, Claude Code, OpenAI Codex, and standalone CLI/REST/SSE scripts.</p>
              <h3 style="color:var(--cyan);font-size:.85rem;">Hermes / OpenClaw / goose / MCP Stdio</h3>
              <pre>{"mcpServers": {"roshi-one-legal-mcp": {"command": "roshi-one-legal-mcp"}}}</pre>
              <h3 style="color:var(--cyan);font-size:.85rem;">Standalone CLI &amp; Local REST / SSE API</h3>
              <pre>roshi-one-legal-cli doctor
roshi-one-legal-cli orders --status "Partially Rejected"
roshi-one-legal-cli decide "financial hardship and fee waiver" --max-candidates 40
curl __CANONICAL_URL__/api/v1/summary</pre>
            </div>
          </div>
        </section>
      </div>
    </div>
  </div>

  <!-- Always-Accessible Exit Fullscreen Pill (shown in immersive mode) -->
  <button type="button" id="exitImmersiveBtn" onclick="exitImmersiveMode()" title="Exit Fullscreen and restore prior panels (Esc)">
    <span>✕ Exit Fullscreen</span>
    <span class="dim mono" style="font-size:.66rem;">Esc</span>
  </button>

  <!-- Hosting & Intranet (LAN) Access Native Dialog (opened from left dock LAN icon) -->
  <dialog id="hostingDialog" class="doc-dialog" closedby="any" aria-labelledby="hostingDlgTitle">
    <div class="dlg-head">
      <div style="display:flex;align-items:center;gap:.45rem;flex-wrap:wrap;">
        <h2 id="hostingDlgTitle">Hosting &amp; Intranet (LAN) Access</h2>
        <span id="hostingModeBadge" class="badge ok">LOCAL ONLY</span>
        <span id="hostingSmBadge" class="badge info">Server Manager: Checking…</span>
      </div>
      <form method="dialog" style="margin:0;">
        <button type="submit" class="btn btn-ghost btn-xs" autofocus>✕ Close</button>
      </form>
    </div>
    <div class="dlg-body">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:.6rem;flex-wrap:wrap;">
        <div id="hostingSummary" class="muted" style="font-size:.79rem;">Loading hosting status…</div>
        <div style="display:flex;gap:.38rem;flex-wrap:wrap;">
          <button type="button" id="hostingToggleBtn" class="btn btn-gold btn-sm" onclick="toggleHostingMode()">Enable Intranet (LAN)</button>
          <button type="button" class="btn btn-ghost btn-sm" onclick="rotateHostingToken()">Rotate Token</button>
          <button type="button" class="btn btn-ghost btn-sm" onclick="revealHostingToken()">Reveal Token</button>
        </div>
      </div>
      <div class="hosting-grid">
        <div class="hosting-box">
          <strong>Canonical &amp; LAN URLs</strong>
          <div id="hostingUrls" class="mono" style="display:grid;gap:.2rem;font-size:.73rem;"><a href="__CANONICAL_URL__/">__CANONICAL_URL__/</a></div>
        </div>
        <div class="hosting-box">
          <strong>Authentication &amp; Token</strong>
          <div id="hostingTokenInfo" class="muted">Not configured yet</div>
          <div id="hostingTokenRevealed" class="hidden" style="margin-top:.32rem;"></div>
        </div>
        <div class="hosting-box">
          <strong>Multi-Device Connect</strong>
          <pre id="hostingConnectCmd" style="margin:0;padding:.4rem .55rem;font-size:.7rem;max-width:100%;overflow-x:auto;white-space:pre-wrap;word-break:break-all;"></pre>
        </div>
      </div>
      <div style="margin-top:.75rem;display:flex;align-items:center;justify-content:space-between;gap:.5rem;flex-wrap:wrap;padding-top:.65rem;border-top:1px solid var(--border-soft);font-size:.75rem;">
        <span id="hostingHbLine" class="muted">Heartbeat: checking…</span>
        <button type="button" class="btn btn-ghost btn-xs" onclick="pulseHeartbeat()">↻ Pulse Session Now</button>
      </div>
    </div>
  </dialog>

  <!-- Native Quick-Popout Document Dialog (also retains Modern Web Guidance dialog contract) -->
  <dialog id="docViewerDialog" class="doc-dialog" closedby="any" aria-labelledby="dvTitle" style="width:min(1100px,95vw);height:min(88vh,860px);">
    <div class="dlg-head">
      <h2 id="dvTitle">Document Quick View</h2>
      <div style="display:flex;gap:.32rem;align-items:center;">
        <button type="button" class="btn btn-gold-ghost btn-xs" id="dvOpenStudioBtn">Open in Studio</button>
        <a id="dvPdfExtLink" class="btn btn-ghost btn-xs" href="#" target="_blank" rel="noopener">Native PDF ↗</a>
        <form method="dialog" style="margin:0;">
          <button type="submit" class="btn btn-ghost btn-xs">✕ Close</button>
        </form>
      </div>
    </div>
    <div id="dvBody" class="dlg-body" style="padding:0;flex:1;display:flex;flex-direction:column;background:var(--surface-deep);"></div>
  </dialog>

  <div id="toastRegion" aria-live="polite" aria-atomic="false"></div>

  <script>
    const LS_KEY = 'roshi_onelegal_studio_v2';
    const DEFAULTS = {
      leftW: 326,
      rightW: 304,
      splitPct: 52,
      aiLeftW: 306,
      aiRightW: 420,
      leftCollapsed: false,
      rightManualPref: null, // null => smart auto (minimized in Manifest, expanded in reader >=1440px)
      aiLeftCollapsed: false,
      aiRightCollapsed: false,
      pdfZoom: 'fit',
      pdfInvert: false,
      docketMode: 'tree',
    };

    function loadLayoutPrefs() {
      try {
        return Object.assign({}, DEFAULTS, JSON.parse(localStorage.getItem(LS_KEY) || '{}'));
      } catch (_) {
        return Object.assign({}, DEFAULTS);
      }
    }
    function saveLayoutPrefs() {
      try { localStorage.setItem(LS_KEY, JSON.stringify(STATE.prefs)); } catch (_) {}
    }

    const STATE = {
      prefs: loadLayoutPrefs(),
      activeTab: 'docket',
      viewMode: 'normal', // 'normal' | 'theater' | 'immersive'
      preModeSnap: null,
      orders: [],
      orderIndex: {},
      orderBundles: {}, // lazy /api/v1/orders/<id> cache (eserve + status_history)
      docIndex: {},
      pageCache: {}, // doc_id -> { pages, mdText }
      summary: null,
      hosting: null,
      heartbeat: null,
      models: null,
      caseFilter: '',
      statusFilter: '',
      searchText: '',
      selectedOrderId: null,
      expandedOrders: new Set(),
      showOrigForOrder: new Set(),
      stageMode: 'manifest', // 'manifest' | 'pdf' | 'split' | 'md' | 'boxes' | 'raw' | 'eserve'
      activeDocId: null,
      activePage: 1,
      inlineNativePdf: false,
      mdOnlyChecked: false,
      inspectorTab: 'notes', // 'notes' | 'summary' | 'audit'
      clerkNoteFilter: 'all',
      // AI Workbench
      aiHits: [],
      aiHitFilter: 'all',
      aiAbort: null,
      aiActiveHitKey: null,
      aiPreviewMode: 'split', // 'pdf' | 'split' | 'md'
      aiQueryTerms: [],
      expandedDups: new Set(),
      sse: null,
    };

    const CANONICAL_URL = '__CANONICAL_URL__';
    const esc = (s) => String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
    const escRe = (s) => String(s).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

    function toast(msg, kind = '') {
      const reg = document.getElementById('toastRegion');
      if (!reg) return;
      const el = document.createElement('div');
      el.className = 'toast ' + kind;
      el.textContent = msg;
      reg.appendChild(el);
      setTimeout(() => { el.style.opacity = '0'; el.style.transition = 'opacity .25s'; setTimeout(() => el.remove(), 260); }, 3800);
    }

    function trimWord(str, maxLen) {
      const s = String(str || '').replace(/\s+/g, ' ').trim();
      if (s.length <= maxLen) return s;
      const cut = s.slice(0, maxLen - 1);
      const sp = cut.lastIndexOf(' ');
      return (sp > maxLen * 0.45 ? cut.slice(0, sp) : cut).replace(/[\s,;:\-(]+$/, '') + '…';
    }

    // Safari / fallback backdrop light-dismiss for native <dialog>
    document.querySelectorAll('dialog[closedby="any"]').forEach((dlg) => {
      dlg.addEventListener('pointerdown', (e) => {
        if (e.target === dlg) dlg.close();
      });
    });

    // ─── Apply CSS Custom Properties & Panel States ───
    function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }

    function effectiveRightCollapsed() {
      if (STATE.prefs.rightManualPref !== null) return !!STATE.prefs.rightManualPref;
      if (STATE.stageMode === 'manifest' || STATE.stageMode === 'eserve') return true;
      return window.innerWidth < 1360;
    }

    function applyLayout() {
      const r = document.documentElement.style;
      r.setProperty('--left-pane-w', clamp(STATE.prefs.leftW, 235, 480) + 'px');
      r.setProperty('--right-pane-w', clamp(STATE.prefs.rightW, 245, 480) + 'px');
      r.setProperty('--split-left-pct', clamp(STATE.prefs.splitPct, 28, 72) + '%');
      r.setProperty('--ai-left-w', clamp(STATE.prefs.aiLeftW, 240, 440) + 'px');
      r.setProperty('--ai-right-w', clamp(STATE.prefs.aiRightW, 280, 640) + 'px');

      const dPane = document.getElementById('docketTriPane');
      const rCol = effectiveRightCollapsed();
      dPane.dataset.leftCollapsed = String(!!STATE.prefs.leftCollapsed);
      dPane.dataset.rightCollapsed = String(rCol);
      dPane.dataset.docketMode = STATE.prefs.docketMode || 'tree';

      const aPane = document.getElementById('aiTriPane');
      aPane.dataset.leftCollapsed = String(!!STATE.prefs.aiLeftCollapsed);
      aPane.dataset.rightCollapsed = String(!!STATE.prefs.aiRightCollapsed);

      const shell = document.getElementById('studioShell');
      shell.dataset.viewMode = STATE.viewMode;

      // Sync header toggle buttons to active workspace
      const isAi = STATE.activeTab === 'decisions';
      const curL = isAi ? !!STATE.prefs.aiLeftCollapsed : !!STATE.prefs.leftCollapsed;
      const curR = isAi ? !!STATE.prefs.aiRightCollapsed : rCol;
      const bl = document.getElementById('btnToggleLeft');
      const br = document.getElementById('btnToggleRight');
      bl.setAttribute('aria-pressed', String(!curL));
      bl.classList.toggle('restore-hint', curL && STATE.viewMode === 'normal');
      bl.title = curL ? 'Restore left panel' : 'Minimize left panel';
      br.setAttribute('aria-pressed', String(!curR));
      br.classList.toggle('restore-hint', curR && STATE.viewMode === 'normal');
      br.title = curR ? 'Restore right inspector panel' : 'Minimize right inspector panel';

      const bt = document.getElementById('btnTheater');
      const bf = document.getElementById('btnFullscreen');
      bt.setAttribute('aria-pressed', String(STATE.viewMode === 'theater'));
      bt.classList.toggle('gold-active', STATE.viewMode === 'theater');
      bf.setAttribute('aria-pressed', String(STATE.viewMode === 'immersive'));
      bf.classList.toggle('gold-active', STATE.viewMode === 'immersive');

      document.getElementById('viewBtnTree').setAttribute('aria-pressed', String(STATE.prefs.docketMode !== 'table'));
      document.getElementById('viewBtnTable').setAttribute('aria-pressed', String(STATE.prefs.docketMode === 'table'));
      document.getElementById('allEnvelopesTableWrap').classList.toggle('hidden', STATE.prefs.docketMode !== 'table');
      document.getElementById('envelopeStudioWrap').classList.toggle('hidden', STATE.prefs.docketMode === 'table');
    }

    function toggleLeftPane() {
      if (STATE.viewMode !== 'normal') exitSpecialViewMode();
      if (STATE.activeTab === 'decisions') {
        STATE.prefs.aiLeftCollapsed = !STATE.prefs.aiLeftCollapsed;
      } else {
        if (STATE.prefs.docketMode === 'table') STATE.prefs.docketMode = 'tree';
        STATE.prefs.leftCollapsed = !STATE.prefs.leftCollapsed;
      }
      saveLayoutPrefs();
      applyLayout();
    }

    function toggleRightPane() {
      if (STATE.viewMode !== 'normal') exitSpecialViewMode();
      if (STATE.activeTab === 'decisions') {
        STATE.prefs.aiRightCollapsed = !STATE.prefs.aiRightCollapsed;
      } else {
        STATE.prefs.rightManualPref = !effectiveRightCollapsed();
      }
      saveLayoutPrefs();
      applyLayout();
    }

    function openInspectorTab(tab) {
      STATE.inspectorTab = tab;
      STATE.prefs.rightManualPref = false;
      saveLayoutPrefs();
      applyLayout();
      renderInspector();
    }

    function setInspectorTab(tab) {
      STATE.inspectorTab = tab;
      renderInspector();
    }

    function saveModeSnapshot() {
      if (!STATE.preModeSnap) {
        STATE.preModeSnap = {
          leftCollapsed: STATE.prefs.leftCollapsed,
          rightManualPref: STATE.prefs.rightManualPref,
          aiLeftCollapsed: STATE.prefs.aiLeftCollapsed,
          aiRightCollapsed: STATE.prefs.aiRightCollapsed,
        };
      }
    }
    function restoreModeSnapshot() {
      if (STATE.preModeSnap) {
        Object.assign(STATE.prefs, STATE.preModeSnap);
        STATE.preModeSnap = null;
      }
    }
    function exitSpecialViewMode() {
      if (document.fullscreenElement) {
        document.exitFullscreen().catch(() => {});
      }
      STATE.viewMode = 'normal';
      restoreModeSnapshot();
      applyLayout();
    }

    function toggleTheaterMode() {
      if (STATE.viewMode === 'theater') {
        STATE.viewMode = 'normal';
        restoreModeSnapshot();
      } else {
        if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
        saveModeSnapshot();
        STATE.viewMode = 'theater';
      }
      applyLayout();
    }

    function toggleImmersiveMode() {
      if (STATE.viewMode === 'immersive') {
        exitImmersiveMode();
        return;
      }
      saveModeSnapshot();
      STATE.viewMode = 'immersive';
      applyLayout();
      const el = document.documentElement;
      if (el.requestFullscreen) {
        el.requestFullscreen().catch(() => {});
      }
    }

    function exitImmersiveMode() {
      if (document.fullscreenElement) {
        document.exitFullscreen().catch(() => {});
      }
      STATE.viewMode = 'normal';
      restoreModeSnapshot();
      applyLayout();
    }

    document.addEventListener('fullscreenchange', () => {
      if (!document.fullscreenElement && STATE.viewMode === 'immersive') {
        STATE.viewMode = 'normal';
        restoreModeSnapshot();
        applyLayout();
      }
    });

    // Global keyboard shortcuts (strictly ignored inside editable inputs!)
    document.addEventListener('keydown', (e) => {
      const k = (e.key || '').toLowerCase();
      if ((e.ctrlKey || e.metaKey) && k === 'k') {
        e.preventDefault();
        const inp = document.getElementById('globalSearchInput');
        if (inp) { inp.focus(); inp.select(); }
        return;
      }
      if (k === 'escape' && STATE.viewMode === 'immersive' && !document.fullscreenElement) {
        exitImmersiveMode();
        return;
      }
      const tag = (e.target && e.target.tagName || '').toLowerCase();
      if (tag === 'input' || tag === 'textarea' || tag === 'select' || (e.target && e.target.isContentEditable)) return;
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      if (document.querySelector('dialog[open]') || !document.getElementById('setupModal').classList.contains('hidden')) return;

      if (k === 't') { e.preventDefault(); toggleTheaterMode(); }
      else if (k === 'f') { e.preventDefault(); toggleImmersiveMode(); }
      else if (STATE.activeTab === 'docket' && STATE.stageMode !== 'manifest' && STATE.stageMode !== 'eserve') {
        if (e.key === 'ArrowLeft') { e.preventDefault(); stepPage(-1); }
        else if (e.key === 'ArrowRight') { e.preventDefault(); stepPage(1); }
      }
    });

    // Draggable & keyboard-accessible .pane-resizer setup
    function initResizers() {
      document.querySelectorAll('.pane-resizer').forEach((handle) => {
        const target = handle.dataset.target;
        const reset = () => {
          if (target === 'left') STATE.prefs.leftW = DEFAULTS.leftW;
          else if (target === 'right') STATE.prefs.rightW = DEFAULTS.rightW;
          else if (target === 'split') STATE.prefs.splitPct = DEFAULTS.splitPct;
          else if (target === 'aiLeft') STATE.prefs.aiLeftW = DEFAULTS.aiLeftW;
          else if (target === 'aiRight') STATE.prefs.aiRightW = DEFAULTS.aiRightW;
          saveLayoutPrefs(); applyLayout();
        };
        handle.addEventListener('dblclick', reset);
        handle.addEventListener('keydown', (e) => {
          if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
          e.preventDefault();
          const d = e.key === 'ArrowRight' ? 20 : -20;
          if (target === 'left') STATE.prefs.leftW = clamp(STATE.prefs.leftW + d, 235, 480);
          else if (target === 'right') STATE.prefs.rightW = clamp(STATE.prefs.rightW - d, 245, 480);
          else if (target === 'split') STATE.prefs.splitPct = clamp(STATE.prefs.splitPct + (d > 0 ? 3 : -3), 28, 72);
          else if (target === 'aiLeft') STATE.prefs.aiLeftW = clamp(STATE.prefs.aiLeftW + d, 240, 440);
          else if (target === 'aiRight') STATE.prefs.aiRightW = clamp(STATE.prefs.aiRightW - d, 280, 640);
          saveLayoutPrefs(); applyLayout();
        });
        handle.addEventListener('pointerdown', (e) => {
          e.preventDefault();
          handle.setPointerCapture(e.pointerId);
          handle.classList.add('dragging');
          document.body.classList.add('is-resizing');
          const startX = e.clientX;
          const startVal = target === 'left' ? STATE.prefs.leftW
            : target === 'right' ? STATE.prefs.rightW
            : target === 'aiLeft' ? STATE.prefs.aiLeftW
            : target === 'aiRight' ? STATE.prefs.aiRightW
            : STATE.prefs.splitPct;
          const deckW = target === 'split' ? (document.getElementById('splitDeck').getBoundingClientRect().width || 800) : 1;

          const onMove = (ev) => {
            const dx = ev.clientX - startX;
            if (target === 'left') STATE.prefs.leftW = clamp(startVal + dx, 235, 480);
            else if (target === 'right') STATE.prefs.rightW = clamp(startVal - dx, 245, 480);
            else if (target === 'aiLeft') STATE.prefs.aiLeftW = clamp(startVal + dx, 240, 440);
            else if (target === 'aiRight') STATE.prefs.aiRightW = clamp(startVal - dx, 280, 640);
            else if (target === 'split') STATE.prefs.splitPct = clamp(Math.round((startVal + (dx / deckW) * 100) * 10) / 10, 28, 72);
            applyLayout();
          };
          const onUp = () => {
            handle.classList.remove('dragging');
            document.body.classList.remove('is-resizing');
            handle.removeEventListener('pointermove', onMove);
            handle.removeEventListener('pointerup', onUp);
            handle.removeEventListener('pointercancel', onUp);
            saveLayoutPrefs();
          };
          handle.addEventListener('pointermove', onMove);
          handle.addEventListener('pointerup', onUp);
          handle.addEventListener('pointercancel', onUp);
        });
      });
    }

    // ─── Navigation ───
    function showTab(name) {
      STATE.activeTab = name;
      document.querySelectorAll('.view-section').forEach((s) => s.classList.add('hidden'));
      const tgt = document.getElementById('tab-' + name);
      if (tgt) tgt.classList.remove('hidden');
      document.querySelectorAll('.dock-btn[role="tab"]').forEach((b) => {
        const on = b.id === 'nav-' + name;
        b.classList.toggle('active', on);
        b.setAttribute('aria-selected', String(on));
      });
      if (name === 'clerknotes') renderClerkNotesTab();
      applyLayout();
    }

    function setDocketMode(mode) {
      STATE.prefs.docketMode = mode === 'table' ? 'table' : 'tree';
      saveLayoutPrefs();
      applyLayout();
      if (STATE.prefs.docketMode === 'table') renderAllEnvelopesTable();
    }

    function onGlobalSearchInput(val) {
      STATE.searchText = val;
      const railInp = document.getElementById('orderFilter');
      if (railInp && railInp.value !== val) railInp.value = val;
      if (STATE.activeTab === 'docket') {
        renderOrders();
        if (STATE.prefs.docketMode === 'table') renderAllEnvelopesTable();
      } else if (STATE.activeTab === 'clerknotes') {
        const cn = document.getElementById('cnFilterInput');
        if (cn) cn.value = val;
        renderClerkNotesTab();
      }
    }
    function syncFilterFromRail(val) {
      STATE.searchText = val;
      const g = document.getElementById('globalSearchInput');
      if (g && g.value !== val) g.value = val;
      renderOrders();
    }
    function onGlobalSearchKey(e) {
      if (e.key === 'Enter' && STATE.searchText.trim().split(/\s+/).length >= 4) {
        e.preventDefault();
        useSampleQuery(STATE.searchText.trim());
        showTab('decisions');
      }
    }

    // ─── Envelope & Status Classification Helpers ───
    function statusKind(st) {
      const s = String(st || '').toLowerCase();
      if (s.includes('partial')) return 'partial';
      if (s.includes('reject') || s.includes('fail')) return 'rejected';
      if (s.includes('complete') || s.includes('accept') || s.includes('served') || s.includes('deliver')) return 'ok';
      if (s.includes('action') || s.includes('quote') || s.includes('skip')) return 'warn';
      return 'info';
    }

    function shortStatusLabel(o) {
      const k = statusKind(o.status);
      if (k === 'partial') return '◐ Partial';
      if (k === 'rejected') return '✕ Rejected';
      if (k === 'ok') return '✓ Accepted';
      return o.status || 'In Progress';
    }

    function isEfmNoticeDoc(d, o) {
      const tl = String(d.title || d.filename || '').toLowerCase();
      if (o && o.efm_source_doc_id && String(d.doc_id) === String(o.efm_source_doc_id)) return true;
      return tl.includes('notice of e-filing') || tl.includes('efiling confirmation') || tl.includes('efiling rejection') || tl.includes('rejection notice') || tl.includes('confirmation notice');
    }

    function docOutcome(d, o) {
      const ds = String(d.doc_status || '').toLowerCase();
      if (ds.includes('reject') || (d.clerk_reject_reason && d.clerk_reject_reason.trim())) return 'rejected';
      if (ds.includes('accept') || ds.includes('conform') || ds.includes('stamped')) return 'accepted';
      const ok = statusKind(o.status);
      if (ok === 'rejected' && d.category === 'your_files') return 'rejected';
      if (ok === 'ok') return 'accepted';
      if (d.category === 'returned' && !isEfmNoticeDoc(d, o)) return 'accepted';
      return 'pending';
    }

    function normDocKey(s) {
      return String(s || '').toLowerCase().replace(/\ba\/t\s+\d{2}\/\d{2}\/\d{4}\b/g, '').replace(/[^a-z0-9]+/g, ' ').trim();
    }

    function buildEnvelopeContents(o) {
      const filed = o.filed_documents || [];
      const ret = o.returned_documents || [];
      const efmDocs = [];
      const retConformed = [];
      ret.forEach((d) => {
        if (isEfmNoticeDoc(d, o)) efmDocs.push(d);
        else retConformed.push(d);
      });

      // Pair each returned conformed copy with its submitted `your_files` counterpart
      const matchedFiledIds = new Set();
      const acceptedItems = [];
      const rejectedItems = [];
      const pendingItems = [];

      retConformed.forEach((rd) => {
        const rk = normDocKey(rd.title);
        const fMatch = filed.find((fd) => !matchedFiledIds.has(fd.doc_id) && (
          normDocKey(fd.title) === rk ||
          (rk.length >= 8 && (normDocKey(fd.title).includes(rk.slice(0, 12)) || rk.includes(normDocKey(fd.title).slice(0, 12))))
        ));
        if (fMatch) matchedFiledIds.add(fMatch.doc_id);
        const out = docOutcome(rd, o);
        const row = { primary: rd, submitted: fMatch || null, returned: rd, outcome: out, kind: 'doc' };
        if (out === 'rejected') rejectedItems.push(row);
        else acceptedItems.push(row);
      });

      filed.forEach((fd) => {
        if (matchedFiledIds.has(fd.doc_id)) return;
        const out = docOutcome(fd, o);
        const row = { primary: fd, submitted: fd, returned: null, outcome: out, kind: 'doc' };
        if (out === 'rejected') rejectedItems.push(row);
        else if (out === 'accepted') acceptedItems.push(row);
        else pendingItems.push(row);
      });

      const totalCore = acceptedItems.length + rejectedItems.length + pendingItems.length;
      const allManifestRows = [
        ...acceptedItems,
        ...pendingItems,
        ...rejectedItems,
        ...efmDocs.map((ed) => ({ primary: ed, submitted: null, returned: ed, outcome: 'efm', kind: 'efm' })),
      ];
      return {
        filed, ret, efmDocs, acceptedItems, rejectedItems, pendingItems,
        totalCore, allManifestRows,
        acceptedCount: acceptedItems.length,
        rejectedCount: rejectedItems.length,
        pendingCount: pendingItems.length,
      };
    }

    function parseDateMs(s) {
      if (!s) return 0;
      const m = String(s).match(/(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{1,2}):(\d{2})(?:\s*(AM|PM))?)?/i);
      if (m) {
        let hh = Number(m[4] || 0);
        const ap = (m[6] || '').toUpperCase();
        if (ap === 'PM' && hh < 12) hh += 12;
        if (ap === 'AM' && hh === 12) hh = 0;
        return new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]), hh, Number(m[5] || 0)).getTime();
      }
      const t = Date.parse(s);
      return Number.isNaN(t) ? 0 : t;
    }

    function fmtShortDate(s) {
      const ms = parseDateMs(s);
      if (!ms) return s ? String(s).slice(0, 10) : '—';
      const d = new Date(ms);
      return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
    }

    function fmtMonthYear(s) {
      const ms = parseDateMs(s);
      if (!ms) return 'EARLIER';
      const d = new Date(ms);
      return d.toLocaleDateString('en-US', { month: 'long', year: 'numeric' }).toUpperCase();
    }

    function turnaroundText(o) {
      const a = parseDateMs(o.filed_at || o.created_at);
      const b = parseDateMs(o.outcome_date);
      if (!a || !b || b < a) return '';
      const hrs = Math.round((b - a) / 3600000);
      if (hrs < 1) return '<1h';
      if (hrs < 48) return hrs + 'h';
      return Math.round(hrs / 24) + 'd review';
    }

    function parseJsonList(val) {
      if (Array.isArray(val)) return val;
      if (!val || typeof val !== 'string') return [];
      try { const p = JSON.parse(val); return Array.isArray(p) ? p : []; } catch (_) { return []; }
    }

    function hasClerkNote(o) {
      return !!(o.has_efm_note || (o.efm_clerk_comments || '').trim() || parseJsonList(o.efm_reject_reasons).length || (o.message_from_court_clerk || '').trim());
    }

    function collectClerkReasons(o) {
      const out = [];
      const push = (t) => {
        const clean = String(t || '').replace(/\s+/g, ' ').trim();
        if (clean && !out.some((x) => x.toLowerCase() === clean.toLowerCase())) out.push(clean);
      };
      parseJsonList(o.efm_reject_reasons).forEach(push);
      if (o.efm_clerk_comments) push(o.efm_clerk_comments);
      if (o.message_from_court_clerk) {
        String(o.message_from_court_clerk).split('|').forEach(push);
      }
      return out;
    }

    function orderFormCodes(o) {
      const set = new Set();
      [...(o.filed_documents || []), ...(o.returned_documents || [])].forEach((d) => {
        (d.form_codes_list || parseJsonList(d.form_codes)).forEach((c) => {
          if (c) set.add(String(c));
        });
      });
      return Array.from(set);
    }

    function getFilteredOrders() {
      const q = (STATE.searchText || '').trim().toLowerCase();
      const sort = (document.getElementById('orderSort') || {}).value || 'filed_desc';
      const list = STATE.orders.filter((o) => {
        if (STATE.caseFilter) {
          const cn = o.case_number || '__unassigned__';
          if (cn !== STATE.caseFilter) return false;
        }
        const k = statusKind(o.status);
        if (STATE.statusFilter === 'complete' && k !== 'ok') return false;
        if (STATE.statusFilter === 'partial' && k !== 'partial') return false;
        if (STATE.statusFilter === 'rejected' && k !== 'rejected') return false;
        if (STATE.statusFilter === 'has_clerk_note' && !hasClerkNote(o)) return false;
        if (STATE.statusFilter === 'has_submitter' && !(o.efm_submitter_comments || '').trim()) return false;
        if (q) {
          const docs = [...(o.filed_documents || []), ...(o.returned_documents || [])];
          const blob = [
            o.order_id, o.case_number, o.filing_headline, o.status, o.product_type,
            o.court_transaction_number, o.efm_clerk_comments, o.efm_submitter_comments,
            o.message_from_court_clerk, ...parseJsonList(o.efm_reject_reasons),
            ...docs.map((d) => `${d.title || ''} ${d.filename || ''} ${d.summary_text || ''} ${d.stamp_summary || ''} ${(d.form_codes_list || []).join(' ')}`),
          ].join(' ').toLowerCase();
          if (!blob.includes(q)) return false;
        }
        return true;
      });
      list.sort((a, b) => {
        if (sort === 'filed_asc') return parseDateMs(a.filed_at || a.created_at) - parseDateMs(b.filed_at || b.created_at);
        if (sort === 'outcome_desc') return parseDateMs(b.outcome_date || b.filed_at) - parseDateMs(a.outcome_date || a.filed_at);
        if (sort === 'docs_desc') return ((b.filed_documents || []).length + (b.returned_documents || []).length) - ((a.filed_documents || []).length + (a.returned_documents || []).length);
        if (sort === 'notes_first') {
          const na = hasClerkNote(a) ? 1 : 0, nb = hasClerkNote(b) ? 1 : 0;
          if (nb !== na) return nb - na;
        }
        const dt = parseDateMs(b.filed_at || b.created_at) - parseDateMs(a.filed_at || a.created_at);
        return dt !== 0 ? dt : (Number(b.order_id || 0) - Number(a.order_id || 0));
      });
      return list;
    }

    function setCaseFilter(val) {
      STATE.caseFilter = val;
      const sel = document.getElementById('topCaseSelect');
      if (sel && sel.value !== val) sel.value = val;
      renderOrders();
      if (STATE.prefs.docketMode === 'table') renderAllEnvelopesTable();
    }

    function setStatusFilter(st, btn) {
      STATE.statusFilter = st;
      document.querySelectorAll('#statusPills .pill-btn').forEach((b) => {
        b.classList.toggle('active', b.dataset.st === st);
      });
      if (STATE.activeTab !== 'docket') showTab('docket');
      renderOrders();
      if (STATE.prefs.docketMode === 'table') renderAllEnvelopesTable();
    }

    // ─── Top Bar KPI Strip & Pill Counters ───
    function renderTopChrome() {
      const ords = STATE.orders;
      let ok = 0, part = 0, rej = 0, notes = 0, sub = 0, hiddenNotes = 0;
      const caseCounts = {};
      ords.forEach((o) => {
        const k = statusKind(o.status);
        if (k === 'ok') ok++;
        else if (k === 'partial') part++;
        else if (k === 'rejected') rej++;
        const hn = hasClerkNote(o);
        if (hn) {
          notes++;
          if (k === 'ok') hiddenNotes++;
        }
        if ((o.efm_submitter_comments || '').trim()) sub++;
        const ck = o.case_number || '__unassigned__';
        caseCounts[ck] = (caseCounts[ck] || 0) + 1;
      });

      const pol = (STATE.summary && STATE.summary.policy) || {};
      const safeLbl = pol.draft_only_mode !== false ? 'DRAFT ONLY $0' : `CAP $${pol.max_order_fee_usd || 0}`;
      const safeCls = pol.draft_only_mode !== false ? '' : 'warn';

      document.getElementById('topKpiLine').innerHTML = `
        <button type="button" class="kpi-chip" onclick="setStatusFilter('')">${ords.length} Env</button>
        <span>·</span>
        <button type="button" class="kpi-chip ok" onclick="setStatusFilter('complete')" title="Filter accepted envelopes">${ok} ✓</button>
        <span>·</span>
        <button type="button" class="kpi-chip partial" onclick="setStatusFilter('partial')" title="Filter partially rejected envelopes">${part} ◐</button>
        <span>·</span>
        <button type="button" class="kpi-chip err" onclick="setStatusFilter('rejected')" title="Filter rejected envelopes">${rej} ✕</button>
        <span class="kpi-pill-safe ${safeCls}" title="Local filing safety mode">${esc(safeLbl)}</span>
      `;

      // Clerk notes dock badge
      const nb = document.getElementById('navClerkCnt');
      if (notes > 0) { nb.textContent = String(notes); nb.classList.remove('hidden'); }
      else nb.classList.add('hidden');
      const cnBadge = document.getElementById('cnTotalBadge');
      if (cnBadge) cnBadge.textContent = `${notes} · ${hiddenNotes} hidden on Complete`;

      // Update status pill counts
      const map = { '': ords.length, complete: ok, partial: part, rejected: rej, has_clerk_note: notes, has_submitter: sub };
      const labels = { '': 'All', complete: 'Accepted', partial: 'Partial', rejected: 'Rejected', has_clerk_note: '★ Notes', has_submitter: 'Submitter' };
      document.querySelectorAll('#statusPills .pill-btn').forEach((b) => {
        const k = b.dataset.st;
        b.innerHTML = `${labels[k]}<span class="cnt">${map[k] ?? 0}</span>`;
      });

      // Populate top & AI case dropdowns
      const entries = Object.entries(caseCounts).sort((a, b) => b[1] - a[1]);
      const topSel = document.getElementById('topCaseSelect');
      const decSel = document.getElementById('decCase');
      const opts = `<option value="">All Cases (${ords.length})</option>` + entries.map(([k, cnt]) => {
        const lbl = k === '__unassigned__' ? `Unassigned (${cnt})` : `${k} (${cnt})`;
        return `<option value="${esc(k)}"${STATE.caseFilter === k ? ' selected' : ''}>${esc(lbl)}</option>`;
      }).join('');
      topSel.innerHTML = opts;
      if (decSel) {
        const prev = decSel.value;
        decSel.innerHTML = `<option value="">All cases</option>` + entries.filter(([k]) => k !== '__unassigned__').map(([k, cnt]) =>
          `<option value="${esc(k)}">${esc(k)} (${cnt})</option>`
        ).join('');
        decSel.value = prev;
      }
    }

    // ─── Left Rail: Submitted Envelopes Tree ───
    function renderOrders() {
      const wrap = document.getElementById('timelineWrap');
      const filtered = getFilteredOrders();
      const totalDocs = filtered.reduce((acc, o) => acc + (o.filed_documents || []).length + (o.returned_documents || []).length, 0);
      document.getElementById('orderCountSummary').textContent = `${filtered.length} of ${STATE.orders.length} env · ${totalDocs} files`;
      const tb = document.getElementById('tableCountBadge');
      if (tb) tb.textContent = `${filtered.length} envelopes`;

      if (!filtered.length) {
        wrap.innerHTML = `<div class="muted" style="padding:1.6rem .7rem;text-align:center;font-size:.76rem;">No envelopes match the current filter.</div>`;
        return;
      }

      let htmlOut = '';
      let lastMonth = '';
      filtered.forEach((o) => {
        const mLbl = fmtMonthYear(o.filed_at || o.created_at);
        if (mLbl !== lastMonth) {
          lastMonth = mLbl;
          htmlOut += `<div class="month-lbl">${esc(mLbl)}</div>`;
        }
        const oid = String(o.order_id);
        const k = statusKind(o.status);
        const isSel = STATE.selectedOrderId === oid;
        const isExp = STATE.expandedOrders.has(oid);
        const contents = buildEnvelopeContents(o);
        const reasons = collectClerkReasons(o);
        const isHiddenOnOk = k === 'ok' && reasons.length > 0;
        const codes = orderFormCodes(o).slice(0, 3);
        const fDate = fmtShortDate(o.filed_at || o.created_at);
        const oDate = o.outcome_date ? fmtShortDate(o.outcome_date) : '';
        const dateStr = oDate && oDate !== fDate ? `${fDate} → ${oDate}` : fDate;
        const trn = turnaroundText(o);
        const headline = o.filing_headline || (o.filed_documents && o.filed_documents[0] && o.filed_documents[0].title) || o.product_type || `Order #${oid}`;

        let ratioPill = '';
        if (contents.totalCore > 0) {
          if (k === 'partial') ratioPill = ` · ${contents.acceptedCount}/${contents.totalCore}`;
          else if (k === 'rejected') ratioPill = ` · 0/${contents.totalCore}`;
          else if (k === 'ok') ratioPill = ` · ${contents.acceptedCount}/${contents.totalCore}`;
        }
        const badgeCls = k === 'ok' ? 'ok' : k === 'partial' ? 'partial' : k === 'rejected' ? 'err' : k === 'warn' ? 'warn' : 'info';

        let ratioBarHtml = '';
        if (contents.totalCore > 0) {
          const pOk = (contents.acceptedCount / contents.totalCore) * 100;
          const pRej = (contents.rejectedCount / contents.totalCore) * 100;
          const pPend = (contents.pendingCount / contents.totalCore) * 100;
          ratioBarHtml = `<div class="ratio-bar" title="${contents.acceptedCount} accepted · ${contents.rejectedCount} rejected · ${contents.pendingCount} pending">
            ${pOk ? `<span class="seg-ok" style="width:${pOk}%"></span>` : ''}
            ${pPend ? `<span class="seg-pend" style="width:${pPend}%"></span>` : ''}
            ${pRej ? `<span class="seg-rej" style="width:${pRej}%"></span>` : ''}
          </div>`;
        }

        let treeHtml = '';
        if (isExp) {
          const mkBtn = (doc, extraCls = '') => {
            const did = String(doc.doc_id);
            const active = STATE.activeDocId === did && STATE.stageMode !== 'manifest' && STATE.stageMode !== 'eserve';
            const pg = doc.page_count ? `${doc.page_count}p` : '';
            const c = (doc.form_codes_list && doc.form_codes_list[0]) ? `${doc.form_codes_list[0]} ` : '';
            const label = doc.title || doc.filename || `Doc ${did}`;
            return `<button type="button" class="tree-doc-btn ${extraCls} ${active ? 'active' : ''}" onclick="openDocument('${esc(oid)}','${esc(did)}','pdf')" title="Click to open PDF first · ${esc(label)}${doc.clerk_reject_reason ? ' — ' + esc(doc.clerk_reject_reason) : ''}">
              <span>${active ? '▸' : '·'}</span>
              <span class="tree-doc-name">${esc(c && !label.toUpperCase().startsWith(c.trim().toUpperCase()) ? c + label : label)}</span>
              <span class="tree-doc-meta">${esc(pg)}</span>
            </button>`;
          };
          const showOrig = STATE.showOrigForOrder.has(oid);
          const origDiff = contents.filed.filter((fd) => !contents.rejectedItems.some((r) => r.primary.doc_id === fd.doc_id) && !contents.pendingItems.some((r) => r.primary.doc_id === fd.doc_id) && !contents.acceptedItems.some((r) => r.primary.doc_id === fd.doc_id));
          treeHtml = `<div class="env-tree">
            ${contents.acceptedItems.length ? `<div class="tree-grp-lbl ok"><span>✓ Accepted / Conformed (${contents.acceptedItems.length})</span></div>${contents.acceptedItems.map((r) => mkBtn(r.primary)).join('')}` : ''}
            ${contents.pendingItems.length ? `<div class="tree-grp-lbl orig"><span>• Filed (${contents.pendingItems.length})</span></div>${contents.pendingItems.map((r) => mkBtn(r.primary)).join('')}` : ''}
            ${contents.rejectedItems.length ? `<div class="tree-grp-lbl rej"><span>✕ Rejected by Court (${contents.rejectedItems.length})</span></div>${contents.rejectedItems.map((r) => mkBtn(r.primary, 'is-rej')).join('')}` : ''}
            ${contents.efmDocs.length ? `<div class="tree-grp-lbl efm"><span>★ Court Return Packet (${contents.efmDocs.length})</span></div>${contents.efmDocs.map((d) => mkBtn(d, 'is-efm')).join('')}` : ''}
            ${origDiff.length ? `<button type="button" class="tree-toggle-orig" onclick="toggleOrigFiles('${esc(oid)}')">${showOrig ? '▾ Hide' : '▸ Show'} original filed copies (${origDiff.length})</button>${showOrig ? origDiff.map((d) => mkBtn(d)).join('') : ''}` : ''}
          </div>`;
        }

        htmlOut += `<div class="env-card st-${k} ${isSel ? 'selected' : ''}" data-oid="${esc(oid)}">
          <button type="button" class="env-head" onclick="selectEnvelope('${esc(oid)}')" aria-expanded="${isExp}">
            <div class="env-top-row">
              <span class="env-id">#${esc(oid)}</span>
              <span class="badge ${badgeCls}">${esc(shortStatusLabel(o))}${esc(ratioPill)}</span>
              ${isHiddenOnOk ? `<span class="badge warn" title="Hidden clerk comment on Complete order">★ Hidden Note</span>` : (reasons.length ? `<span class="badge warn">★ ${reasons.length}</span>` : '')}
              <span class="env-date">${esc(dateStr)}</span>
            </div>
            <div class="env-title">${esc(headline)}</div>
            <div class="env-sub-row">
              ${o.case_number ? `<span class="mono">${esc(o.case_number)}</span>` : '<span>Unassigned</span>'}
              ${o.product_type ? `<span>· ${esc(o.product_type)}</span>` : ''}
              ${trn ? `<span>· ${esc(trn)}</span>` : ''}
              ${codes.map((c) => `<span class="badge form-code">${esc(c)}</span>`).join('')}
            </div>
            ${ratioBarHtml}
          </button>
          ${treeHtml}
        </div>`;
      });
      wrap.innerHTML = htmlOut;
    }

    function toggleOrigFiles(oid) {
      if (STATE.showOrigForOrder.has(oid)) STATE.showOrigForOrder.delete(oid);
      else STATE.showOrigForOrder.add(oid);
      renderOrders();
    }

    // ─── Envelope Selection (Opens Manifest View B!) ───
    function selectEnvelope(oid, opts = {}) {
      const id = String(oid);
      const o = STATE.orderIndex[id];
      if (!o) return;
      const wasSelected = STATE.selectedOrderId === id;
      STATE.selectedOrderId = id;
      if (wasSelected && !opts.forceOpen && STATE.stageMode === 'manifest') {
        if (STATE.expandedOrders.has(id)) STATE.expandedOrders.delete(id);
        else STATE.expandedOrders.add(id);
      } else {
        STATE.expandedOrders.add(id);
      }
      if (!opts.keepMode) {
        STATE.stageMode = 'manifest';
        const c = buildEnvelopeContents(o);
        if (c.allManifestRows.length && (!STATE.activeDocId || (STATE.docIndex[STATE.activeDocId] || {}).orderId !== id)) {
          STATE.activeDocId = String(c.allManifestRows[0].primary.doc_id);
          STATE.activePage = 1;
        }
      }
      if (STATE.prefs.docketMode === 'table') {
        STATE.prefs.docketMode = 'tree';
        saveLayoutPrefs();
      }
      renderOrders();
      applyLayout();
      renderStage();
      renderInspector();
      ensureOrderBundle(id);
    }

    async function ensureOrderBundle(oid) {
      if (STATE.orderBundles[oid]) return STATE.orderBundles[oid];
      try {
        const res = await fetch(`/api/v1/orders/${encodeURIComponent(oid)}`);
        if (res.ok) {
          const data = await res.json();
          STATE.orderBundles[oid] = data;
          if (STATE.selectedOrderId === String(oid)) {
            if (STATE.stageMode === 'eserve') renderEservePane();
            if (STATE.stageMode === 'manifest') renderManifestPane();
            if (STATE.inspectorTab === 'audit') renderInspector();
          }
          return data;
        }
      } catch (_) {}
      return null;
    }

    // ─── Document Click -> PDF FIRST (Per User Directive!) ───
    async function openDocument(oid, docId, mode = 'pdf', pageNum = 1) {
      const id = String(oid);
      const did = String(docId);
      STATE.selectedOrderId = id;
      STATE.expandedOrders.add(id);
      STATE.activeDocId = did;
      STATE.activePage = Math.max(1, Number(pageNum) || 1);
      STATE.inlineNativePdf = false;
      STATE.stageMode = mode || 'pdf'; // PDF / Page Scan first!
      if (STATE.activeTab !== 'docket') showTab('docket');
      if (STATE.prefs.docketMode === 'table') {
        STATE.prefs.docketMode = 'tree';
        saveLayoutPrefs();
      }
      renderOrders();
      applyLayout();
      renderStage();
      renderInspector();
      await loadDocPagesAndMd(did);
      if (STATE.activeDocId === did) {
        renderStage();
        renderInspector();
      }
      ensureOrderBundle(id);
    }

    async function loadDocPagesAndMd(docId) {
      const did = String(docId);
      if (STATE.pageCache[did]) return STATE.pageCache[did];
      const [pgRes, mdRes] = await Promise.all([
        fetch(`/api/v1/documents/${encodeURIComponent(did)}/pages`).then((r) => r.ok ? r.json() : { pages: [] }).catch(() => ({ pages: [] })),
        fetch(`/api/v1/documents/${encodeURIComponent(did)}/markdown`).then((r) => r.ok ? r.text() : '').catch(() => ''),
      ]);
      const entry = { pages: pgRes.pages || [], mdText: mdRes || '' };
      STATE.pageCache[did] = entry;
      return entry;
    }

    function setStageMode(mode) {
      const o = STATE.orderIndex[STATE.selectedOrderId];
      if (!o) return;
      STATE.stageMode = mode;
      if (mode !== 'manifest' && mode !== 'eserve' && !STATE.activeDocId) {
        const c = buildEnvelopeContents(o);
        if (c.allManifestRows.length) STATE.activeDocId = String(c.allManifestRows[0].primary.doc_id);
      }
      applyLayout();
      renderOrders();
      renderStage();
      renderInspector();
      if (mode !== 'manifest' && mode !== 'eserve' && STATE.activeDocId && !STATE.pageCache[STATE.activeDocId]) {
        loadDocPagesAndMd(STATE.activeDocId).then(() => { renderStage(); renderInspector(); });
      }
      if (mode === 'eserve') ensureOrderBundle(String(o.order_id));
    }

    // ─── Render Center Stage ───
    function renderStage() {
      const o = STATE.orderIndex[STATE.selectedOrderId];
      const tb = document.getElementById('stageToolbar');
      const banner = document.getElementById('docStageBanner');
      const pMan = document.getElementById('paneManifest');
      const pRead = document.getElementById('paneReader');
      const pEs = document.getElementById('paneEserve');
      const rTools = document.getElementById('docReadingTools');

      if (!o) {
        tb.classList.add('hidden');
        banner.classList.add('hidden');
        pRead.classList.add('hidden');
        pEs.classList.add('hidden');
        pMan.classList.remove('hidden');
        pMan.innerHTML = `<div class="insp-card" style="max-width:460px;margin:3.5rem auto;text-align:center;padding:1.8rem;">
          <div style="color:var(--gold-soft);font-weight:750;font-size:.96rem;">Select a Submitted Envelope</div>
          <div class="muted" style="font-size:.79rem;margin-top:.25rem;">Click any envelope on the left to inspect its Submitted-vs-Returned manifest, or click a nested document to open its PDF immediately.</div>
        </div>`;
        return;
      }

      const c = buildEnvelopeContents(o);
      tb.classList.remove('hidden');
      document.getElementById('mt-manifest').textContent = `Manifest (${c.totalCore})`;
      const docEntry = STATE.activeDocId ? STATE.docIndex[STATE.activeDocId] : null;
      const ad = docEntry ? docEntry.doc : null;
      document.getElementById('mt-boxes').textContent = (ad && ad.checkbox_count) ? `Checkboxes (${ad.checked_count || 0}/${ad.checkbox_count})` : 'Checkboxes';

      ['manifest', 'pdf', 'split', 'md', 'boxes', 'raw', 'eserve'].forEach((m) => {
        const btn = document.getElementById('mt-' + m);
        if (btn) btn.setAttribute('aria-selected', String(STATE.stageMode === m));
      });

      const isReader = !['manifest', 'eserve'].includes(STATE.stageMode);
      banner.classList.toggle('hidden', !isReader);
      rTools.classList.toggle('hidden', !isReader);
      pMan.classList.toggle('hidden', STATE.stageMode !== 'manifest');
      pRead.classList.toggle('hidden', !isReader);
      pEs.classList.toggle('hidden', STATE.stageMode !== 'eserve');

      const footL = document.getElementById('stageFootLeft');
      if (STATE.stageMode === 'manifest') {
        renderManifestPane();
        footL.textContent = `Envelope #${o.order_id} · ${c.filed.length} filed · ${c.ret.length} returned · Txn ${o.court_transaction_number || '—'} · Click any document to open PDF first`;
      } else if (STATE.stageMode === 'eserve') {
        renderEservePane();
        footL.textContent = `Envelope #${o.order_id} · eServe & Clerk Audit Trail`;
      } else {
        renderReaderPane();
        const sha = ad && ad.sha256 ? ad.sha256.slice(0, 12) + '… ✓' : 'local';
        footL.textContent = `Txn ${o.court_transaction_number || '—'} · SHA-256 ${sha} · ${ad && ad.converter_engine ? ad.converter_engine : 'Hybrid OCR'}`;
      }
    }

    // ─── View B: Envelope Manifest Renderer ───
    function renderManifestPane() {
      const o = STATE.orderIndex[STATE.selectedOrderId];
      const host = document.getElementById('paneManifest');
      if (!o) return;
      const c = buildEnvelopeContents(o);
      const k = statusKind(o.status);
      const reasons = collectClerkReasons(o);
      const subNote = (o.efm_submitter_comments || '').trim();
      const headline = o.filing_headline || o.product_type || `Order #${o.order_id}`;
      const badgeCls = k === 'ok' ? 'ok' : k === 'partial' ? 'partial' : k === 'rejected' ? 'err' : k === 'warn' ? 'warn' : 'info';
      const statusSummary = k === 'partial'
        ? `◐ Partially Rejected (${c.acceptedCount} of ${c.totalCore} Accepted)`
        : k === 'rejected'
        ? `✕ Rejected by Court (${c.rejectedCount} of ${c.totalCore})`
        : k === 'ok'
        ? `✓ Accepted / Complete (${c.acceptedCount} of ${c.totalCore})`
        : (o.status || 'In Progress');

      const bundle = STATE.orderBundles[String(o.order_id)];
      const esRecips = (bundle && bundle.eserve_recipients) || [];
      const hasEserve = String(o.product_type || '').toLowerCase().includes('eserv') || !!o.has_serve || esRecips.length > 0;
      const viewedCnt = esRecips.filter((r) => r.viewed_at || r.retrieved_at).length;
      const trn = turnaroundText(o) || '—';
      const efmPrimary = c.efmDocs[0] || (o.efm_source_doc_id && STATE.docIndex[String(o.efm_source_doc_id)] ? STATE.docIndex[String(o.efm_source_doc_id)].doc : null);
      const portalUrl = `https://platform.onelegal.com/OrderStatus/Details/${encodeURIComponent(o.product_id || o.order_id)}`;

      let calloutHtml = '';
      if (reasons.length || subNote || o.court_transaction_number) {
        const clerkCard = reasons.length ? `<div class="callout-card ${k === 'ok' ? 'clerk-warn' : 'clerk-rej'}">
          <div class="callout-head">
            <span>${k === 'ok' ? '★ Hidden Court Clerk / EFM Note' : '⚠ Court Clerk / EFM Return Notice'}${o.efm_notice_generated_at ? ' · ' + esc(o.efm_notice_generated_at) : ''}</span>
            ${efmPrimary ? `<div style="display:flex;gap:.25rem;">
              <button type="button" class="btn btn-ghost btn-xs" onclick="openDocument('${esc(o.order_id)}','${esc(efmPrimary.doc_id)}','pdf')">EFM PDF</button>
              <button type="button" class="btn btn-ghost btn-xs" onclick="openDocument('${esc(o.order_id)}','${esc(efmPrimary.doc_id)}','md')">EFM MD</button>
            </div>` : ''}
          </div>
          <ul class="callout-list">${reasons.map((r) => `<li>${esc(r)}</li>`).join('')}</ul>
        </div>` : `<div class="callout-card" style="border-color:rgba(52,211,153,.3);background:rgba(52,211,153,.06);">
          <div class="callout-head" style="color:var(--green);"><span>✓ No Clerk Rejection Notes</span></div>
          <div class="muted" style="font-size:.74rem;">${o.status_description ? esc(o.status_description) : 'No clerk rejection or warning comments detected on returned EFM packets.'}</div>
        </div>`;

        const subCard = `<div class="callout-card">
          <div class="callout-head"><span>Submitter's Filing Note &amp; Envelope Metadata</span></div>
          <div style="color:${subNote ? '#e2f1ff' : 'var(--muted)'};font-size:.75rem;">${subNote ? '“' + esc(subNote) + '”' : 'No submitter note recorded on this envelope.'}</div>
          <div style="display:flex;gap:.3rem;flex-wrap:wrap;margin-top:.1rem;">
            ${o.court_transaction_number ? `<span class="badge info mono">Txn ${esc(o.court_transaction_number)}</span>` : ''}
            ${o.product_type ? `<span class="badge">${esc(o.product_type)}</span>` : ''}
            ${o.matter_billing_code ? `<span class="badge">Matter ${esc(o.matter_billing_code)}</span>` : ''}
          </div>
        </div>`;
        calloutHtml = `<div class="manifest-callouts">${clerkCard}${subCard}</div>`;
      }

      const rowsHtml = c.allManifestRows.map((row) => {
        const d = row.primary;
        const did = String(d.doc_id);
        const oid = String(o.order_id);
        const isEfm = row.kind === 'efm';
        const isRej = row.outcome === 'rejected';
        const isOk = row.outcome === 'accepted';
        const rCls = isEfm ? 'row-efm' : isRej ? 'row-rej' : '';
        const dotCls = isEfm ? 'efm' : isRej ? 'rej' : isOk ? 'ok' : 'pend';
        const stPill = isEfm
          ? `<span class="badge warn">★ Notice</span>`
          : isRej
          ? `<span class="badge err">✕ Rejected</span>`
          : isOk
          ? `<span class="badge ok">✓ Accepted</span>`
          : `<span class="badge info">• Filed</span>`;
        const forms = (d.form_codes_list || parseJsonList(d.form_codes)).slice(0, 2);
        const pgTxt = d.page_count ? `${d.page_count}p` : '—';
        const bxTxt = d.checkbox_count ? ` · ☑ ${d.checked_count || 0}/${d.checkbox_count}` : '';
        const sumTxt = d.summary_text ? trimWord(d.summary_text, 130) : '';
        const noteCol = isRej && d.clerk_reject_reason
          ? `<span style="color:#fecaca;font-size:.73rem;">${esc(d.clerk_reject_reason)}</span>`
          : isEfm
          ? `<span style="color:#fde68a;font-size:.72rem;">${reasons.length ? `${reasons.length} parsed clerk note(s)` : 'Official EFM return packet'} · SHA-256 ✓</span>`
          : d.stamp_summary
          ? `<span class="mono" style="color:var(--gold-soft);font-size:.67rem;">${esc(trimWord(d.stamp_summary, 78))}</span>`
          : (row.returned ? `<span class="muted" style="font-size:.72rem;">Returned copy · SHA-256 ✓</span>` : `<span class="dim" style="font-size:.71rem;">Submitted copy</span>`);

        return `<tr class="m-row ${rCls}" onclick="openDocument('${esc(oid)}','${esc(did)}','pdf')" title="Click row to open PDF first">
          <td>
            <div style="display:flex;align-items:flex-start;">
              <span class="dot-ind ${dotCls}" style="margin-top:6px;"></span>
              <div>
                <div class="doc-row-title">${esc(d.title || d.filename || 'Document #' + did)}</div>
                ${sumTxt ? `<div class="doc-row-sub">${esc(sumTxt)}</div>` : ''}
              </div>
            </div>
          </td>
          <td style="white-space:nowrap;">${forms.length ? forms.map((f) => `<span class="badge form-code">${esc(f)}</span>`).join(' ') : (isEfm ? '<span class="badge warn">EFM</span>' : '<span class="dim">—</span>')}</td>
          <td>${stPill}</td>
          <td class="mono" style="white-space:nowrap;font-size:.71rem;color:var(--muted);">${esc(pgTxt)}${esc(bxTxt)}</td>
          <td>${noteCol}</td>
          <td class="m-actions-cell" onclick="event.stopPropagation()">
            <button type="button" class="btn btn-gold-ghost btn-xs" onclick="openDocument('${esc(oid)}','${esc(did)}','pdf')">PDF</button>
            <button type="button" class="btn btn-ghost btn-xs" onclick="openDocument('${esc(oid)}','${esc(did)}','split')">Split</button>
            <button type="button" class="btn btn-ghost btn-xs" onclick="openDocument('${esc(oid)}','${esc(did)}','md')">MD</button>
          </td>
        </tr>`;
      }).join('');

      host.innerHTML = `
        <div class="manifest-hero">
          <div style="min-width:0;flex:1;">
            <div style="display:flex;align-items:center;gap:.38rem;flex-wrap:wrap;font-size:.72rem;">
              <span class="badge info mono">Envelope #${esc(o.order_id)}</span>
              <span class="badge ${badgeCls}">${esc(statusSummary)}</span>
              ${o.product_type ? `<span class="badge">${esc(o.product_type)}</span>` : ''}
              ${o.case_number ? `<span class="muted mono">Case ${esc(o.case_number)}</span>` : ''}
              ${o.court ? `<span class="dim">· ${esc(o.court)}</span>` : ''}
            </div>
            <h1>${esc(headline)}</h1>
            <div class="muted" style="font-size:.73rem;">
              Filed <strong style="color:var(--text);">${esc(o.filed_at || o.created_at || '—')}</strong>
              ${o.outcome_date ? ` · Outcome <strong style="color:var(--text);">${esc(o.outcome_date)}</strong>` : ''}
              ${trn !== '—' ? ` · Turnaround <strong style="color:var(--cyan);">${esc(trn)}</strong>` : ''}
            </div>
          </div>
          <div class="manifest-actions">
            ${(k === 'partial' || k === 'rejected') ? `<button type="button" class="btn btn-gold btn-sm" onclick="copyRefileBrief('${esc(o.order_id)}')">↻ Copy Re-File Brief (${c.rejectedCount || c.totalCore})</button>` : ''}
            <a class="btn btn-ghost btn-sm" href="${esc(portalUrl)}" target="_blank" rel="noopener">One Legal ↗</a>
          </div>
        </div>

        <div class="lifecycle-track" aria-label="Envelope status lifecycle">
          <div class="lc-step">
            <span class="lc-dot">✓</span>
            <span class="lc-lbl">1. Submitted</span>
            <span class="lc-sub">${esc(o.filed_at || o.created_at || 'Recorded')}</span>
          </div>
          <div class="lc-step ${hasEserve ? '' : 'muted-step'}">
            <span class="lc-dot">${hasEserve ? '✓' : '–'}</span>
            <span class="lc-lbl">2. eService</span>
            <span class="lc-sub">${esRecips.length ? `${esRecips.length} recipient(s) · ${viewedCnt} viewed` : (hasEserve ? 'Bundled eService' : 'Filing only')}</span>
          </div>
          <div class="lc-step ${o.outcome_date ? '' : 'muted-step'}">
            <span class="lc-dot">${o.outcome_date ? '✓' : '…'}</span>
            <span class="lc-lbl">3. Clerk Review</span>
            <span class="lc-sub">${o.outcome_date ? esc(trn) : 'In progress'}</span>
          </div>
          <div class="lc-step ${k === 'partial' ? 'partial' : k === 'rejected' ? 'rej' : (k === 'ok' ? '' : 'muted-step')}">
            <span class="lc-dot">${k === 'partial' ? '◐' : k === 'rejected' ? '✕' : k === 'ok' ? '✓' : '…'}</span>
            <span class="lc-lbl">4. ${esc(shortStatusLabel(o).replace(/^[^\w]+/, ''))}</span>
            <span class="lc-sub">${esc(o.outcome_date ? fmtShortDate(o.outcome_date) : 'Pending')}${reasons.length ? ` · ${reasons.length} note(s)` : ''}</span>
          </div>
        </div>

        ${calloutHtml}

        <div class="manifest-table-card">
          <div class="manifest-table-head">
            <span>Envelope Contents — Submitted vs. Court Returned (${c.filed.length} Filed · ${c.ret.length} Returned)</span>
            <span class="dim" style="font-weight:550;text-transform:none;letter-spacing:0;">Click any row to open PDF first</span>
          </div>
          <div class="table-wrap">
            <table class="manifest-table">
              <colgroup>
                <col style="width:34%;" />
                <col style="width:9%;" />
                <col style="width:12%;" />
                <col style="width:10%;" />
                <col style="width:19%;" />
                <col style="width:16%;" />
              </colgroup>
              <thead>
                <tr>
                  <th>Document Submitted / Returned</th>
                  <th>Form</th>
                  <th>Status</th>
                  <th>Pages</th>
                  <th>Court Return / Note</th>
                  <th style="text-align:right;">Inspect</th>
                </tr>
              </thead>
              <tbody>${rowsHtml || '<tr><td colspan="6" class="muted" style="text-align:center;padding:1.2rem;">No documents synced for this envelope yet.</td></tr>'}</tbody>
            </table>
          </div>
        </div>
      `;
    }

    function copyRefileBrief(oid) {
      const o = STATE.orderIndex[String(oid)];
      if (!o) return;
      const c = buildEnvelopeContents(o);
      const reasons = collectClerkReasons(o);
      const lines = [
        `Re-File Checklist — One Legal Envelope #${o.order_id} (Case ${o.case_number || 'Unassigned'})`,
        `Status: ${o.status} | Filed: ${o.filed_at || '—'} | Outcome: ${o.outcome_date || '—'}`,
        `Rejected Documents (${c.rejectedItems.length}):`,
        ...c.rejectedItems.map((r) => `  - ${r.primary.title}${r.primary.clerk_reject_reason ? ': ' + r.primary.clerk_reject_reason : ''}`),
        reasons.length ? `EFM / Clerk Notes:\n${reasons.map((r) => '  * ' + r).join('\n')}` : '',
        `Tip: Use MCP tool refile_rejected_order(order_id="${o.order_id}", mode="save_draft", dry_run=False) to stage safely ($0 charged).`,
      ].filter(Boolean).join('\n');
      navigator.clipboard.writeText(lines).then(() => toast('Re-File checklist copied to clipboard.', 'gold')).catch(() => toast('Could not copy to clipboard.'));
    }

    // ─── View A: Document Reader (PDF-First + Split + Markdown + Boxes + Raw) ───
    function renderReaderPane() {
      const entry = STATE.activeDocId ? STATE.docIndex[STATE.activeDocId] : null;
      if (!entry) return;
      const d = entry.doc;
      const o = entry.order;
      const did = String(d.doc_id);
      const out = isEfmNoticeDoc(d, o) ? 'efm' : docOutcome(d, o);

      document.getElementById('stageDocTitle').textContent = d.title || d.filename || `Document #${did}`;
      const b = document.getElementById('stageDocBadge');
      b.className = 'badge ' + (out === 'efm' ? 'warn' : out === 'rejected' ? 'err' : out === 'accepted' ? 'ok' : 'info');
      b.textContent = out === 'efm' ? 'EFM Notice' : out === 'rejected' ? 'Rejected' : out === 'accepted' ? 'Conformed / Accepted' : 'Filed';
      document.getElementById('stageDocSub').textContent =
        `Envelope #${o.order_id} · ${o.case_number || 'Unassigned'} · ${d.category === 'returned' ? 'Returned by Court' : 'Filed by You'} · ${d.page_count || '?'} page(s)${d.checkbox_count ? ` · ☑ ${d.checked_count || 0}/${d.checkbox_count}` : ''}`;

      document.getElementById('stageMdDl').href = `/api/v1/documents/${encodeURIComponent(did)}/markdown`;
      document.getElementById('stagePdfExt').href = `/api/v1/documents/${encodeURIComponent(did)}/pdf#page=${STATE.activePage}`;

      const deck = document.getElementById('splitDeck');
      const pdfPane = document.getElementById('readerPdfPane');
      const mdPane = document.getElementById('readerMdPane');
      const rSplit = document.getElementById('resizerSplit');
      const m = STATE.stageMode;

      const showPdf = m === 'pdf' || m === 'split';
      const showMd = m === 'split' || m === 'md' || m === 'boxes' || m === 'raw';
      pdfPane.classList.toggle('hidden', !showPdf);
      mdPane.classList.toggle('hidden', !showMd);
      rSplit.classList.toggle('hidden', !(showPdf && showMd));
      deck.classList.toggle('single-pane', !(showPdf && showMd));

      document.getElementById('zoomSeg').classList.toggle('hidden', !showPdf);
      document.getElementById('btnInvertPdf').classList.toggle('hidden', !showPdf);
      document.getElementById('btnNativePdfToggle').classList.toggle('hidden', !showPdf);
      document.getElementById('btnNativePdfToggle').classList.toggle('btn-gold-ghost', STATE.inlineNativePdf);
      document.getElementById('btnInvertPdf').classList.toggle('btn-gold-ghost', !!STATE.prefs.pdfInvert);
      document.querySelectorAll('#zoomSeg button').forEach((zb) => {
        zb.setAttribute('aria-pressed', String(zb.dataset.zoom === STATE.prefs.pdfZoom));
      });

      const cached = STATE.pageCache[did];
      const totalPg = Math.max(1, Number(d.page_count || (cached && cached.pages.length) || 1));
      STATE.activePage = clamp(STATE.activePage, 1, totalPg);
      document.getElementById('pgLabel').textContent = `${STATE.activePage} / ${totalPg}`;
      document.getElementById('pgPrevBtn').disabled = STATE.activePage <= 1;
      document.getElementById('pgNextBtn').disabled = STATE.activePage >= totalPg;

      if (showPdf) renderPdfCanvas(d, totalPg);
      if (showMd) renderActiveDocMd();
    }

    function renderPdfCanvas(d, totalPg) {
      const did = String(d.doc_id);
      const scroll = document.getElementById('pdfCanvasScroll');
      const strip = document.getElementById('pdfThumbStrip');

      if (STATE.inlineNativePdf) {
        strip.classList.add('hidden');
        scroll.style.padding = '0';
        const src = `/api/v1/documents/${encodeURIComponent(did)}/pdf#page=${STATE.activePage}`;
        scroll.innerHTML = `<iframe src="${esc(src)}" title="${esc(d.title || 'Court PDF')}" style="width:100%;height:100%;border:0;background:#fff;"></iframe>`;
        return;
      }

      scroll.style.padding = '0.85rem';
      const imgUrl = `/api/v1/documents/${encodeURIComponent(did)}/pages/${STATE.activePage}/image`;
      const pdfUrl = `/api/v1/documents/${encodeURIComponent(did)}/pdf#page=${STATE.activePage}`;
      const zCls = STATE.prefs.pdfZoom === '135' ? 'zoom-135' : STATE.prefs.pdfZoom === '100' ? 'zoom-100' : 'zoom-fit';
      const invCls = STATE.prefs.pdfInvert ? 'inverted' : '';
      scroll.innerHTML = `
        <img id="activePdfPageImg" class="pdf-page-frame ${zCls} ${invCls}" src="${esc(imgUrl)}" alt="Page ${STATE.activePage} of ${esc(d.title || 'court document')}"
          decoding="async"
          onerror="this.onerror=null;this.replaceWith(buildPdfImgFallback('${esc(pdfUrl)}'));" />
      `;

      if (totalPg <= 1) {
        strip.classList.add('hidden');
        return;
      }
      strip.classList.remove('hidden');
      // Window thumbnail rendering to max 24 nearby pages around activePage (anti-fan-out for 150p+ exhibits!)
      const win = 12;
      const start = Math.max(1, STATE.activePage - win);
      const end = Math.min(totalPg, STATE.activePage + win);
      let th = '';
      if (start > 1) th += `<button type="button" class="thumb-btn" onclick="goToPage(1)" style="padding:8px 6px;">p1…</button>`;
      for (let p = start; p <= end; p++) {
        const u = `/api/v1/documents/${encodeURIComponent(did)}/pages/${p}/image`;
        th += `<button type="button" class="thumb-btn ${p === STATE.activePage ? 'active' : ''}" onclick="goToPage(${p})" title="Page ${p}">
          <img loading="lazy" decoding="async" src="${esc(u)}" alt="p${p}" onerror="this.onerror=null;this.style.visibility='hidden';" />
          <span>p${p}</span>
        </button>`;
      }
      if (end < totalPg) th += `<button type="button" class="thumb-btn" onclick="goToPage(${totalPg})" style="padding:8px 6px;">…p${totalPg}</button>`;
      strip.innerHTML = th;
      const actBtn = strip.querySelector('.thumb-btn.active');
      if (actBtn) actBtn.scrollIntoView({ behavior: 'smooth', block: 'nearest', inline: 'center' });
    }

    function buildPdfImgFallback(pdfUrl) {
      const box = document.createElement('div');
      box.className = 'pdf-fallback-box';
      box.innerHTML = `<div style="color:var(--gold-soft);font-weight:750;">Page preview image unavailable</div>
        <div class="muted" style="font-size:.76rem;">Open the original PDF directly or toggle Native Embed.</div>
        <div style="display:flex;gap:.4rem;justify-content:center;">
          <a class="btn btn-gold btn-sm" href="${pdfUrl}" target="_blank" rel="noopener">Open Native PDF ↗</a>
          <button type="button" class="btn btn-ghost btn-sm" onclick="toggleInlineNativePdf()">Embed Native PDF</button>
        </div>`;
      return box;
    }

    function stepPage(delta) {
      STATE.activePage = Math.max(1, STATE.activePage + delta);
      renderReaderPane();
    }
    function goToPage(p) {
      STATE.activePage = Math.max(1, Number(p) || 1);
      renderReaderPane();
    }
    function setPdfZoom(z) {
      STATE.prefs.pdfZoom = z;
      saveLayoutPrefs();
      renderReaderPane();
    }
    function togglePdfInvert() {
      STATE.prefs.pdfInvert = !STATE.prefs.pdfInvert;
      saveLayoutPrefs();
      renderReaderPane();
    }
    function toggleInlineNativePdf() {
      STATE.inlineNativePdf = !STATE.inlineNativePdf;
      renderReaderPane();
    }
    function setMdBoxFilter(only) {
      STATE.mdOnlyChecked = !!only;
      document.getElementById('mdFilterAll').setAttribute('aria-pressed', String(!only));
      document.getElementById('mdFilterChecked').setAttribute('aria-pressed', String(!!only));
      renderActiveDocMd();
    }

    function formatPleadingHtml(rawText, findTerm = '') {
      let s = esc(rawText || '');
      // Highlight margin pleading line numbers (1..28 at line start)
      s = s.replace(/^(\s*)(\d{1,2})(\s{2,})/gm, '$1<span class="ln-num">$2</span>$3');
      // Highlight checked / unchecked Judicial Council boxes
      s = s.replace(/\[[xX]\]/g, '<span class="cb-on">[X]</span>');
      s = s.replace(/\[\s\]/g, '<span class="cb-off">[ ]</span>');
      if (findTerm && findTerm.length >= 2) {
        const re = new RegExp(`(${escRe(esc(findTerm))})`, 'gi');
        s = s.replace(re, '<mark class="hl">$1</mark>');
      }
      return s;
    }

    function renderActiveDocMd() {
      const entry = STATE.activeDocId ? STATE.docIndex[STATE.activeDocId] : null;
      const host = document.getElementById('mdContentScroll');
      const subbar = document.getElementById('mdSubbar');
      if (!entry) return;
      const d = entry.doc;
      const did = String(d.doc_id);
      const cached = STATE.pageCache[did];
      const m = STATE.stageMode;
      subbar.classList.toggle('hidden', m === 'boxes');

      if (!cached) {
        host.innerHTML = `<div class="muted" style="padding:1.5rem;text-align:center;font-size:.78rem;">Loading extracted Markdown &amp; page index…</div>`;
        return;
      }

      const findTerm = ((document.getElementById('stageFindInput') || {}).value || '').trim();
      const cntEl = document.getElementById('stageFindCnt');

      if (m === 'raw') {
        const raw = cached.mdText || '(No Markdown converted for this document yet.)';
        cntEl.textContent = '';
        host.innerHTML = `<pre style="margin:0;white-space:pre-wrap;word-break:break-word;font-size:.74rem;line-height:1.5;">${esc(raw)}</pre>`;
        return;
      }

      if (m === 'boxes') {
        const pages = cached.pages || [];
        let checkedLines = [];
        let stamps = [];
        pages.forEach((p) => {
          if (p.stamp_text) stamps.push({ pg: p.page_number, txt: p.stamp_text });
          String(p.text || '').split(/\r?\n/).forEach((ln) => {
            if (/\[[xX]\]/.test(ln)) checkedLines.push({ pg: p.page_number, txt: ln.trim() });
          });
        });
        host.innerHTML = `
          <div class="insp-card gold" style="margin-bottom:.7rem;">
            <div class="insp-head"><span>Court Filing Stamps Detected (${stamps.length})</span></div>
            ${stamps.length ? stamps.map((st) => `<div style="font-size:.72rem;"><span class="badge gold mono" style="margin-right:.3rem;">p.${st.pg}</span><span class="mono" style="color:var(--gold-soft);">${esc(st.txt)}</span></div>`).join('') : '<div class="muted">No image court stamps indexed on this file.</div>'}
          </div>
          <div class="insp-card">
            <div class="insp-head"><span>Checked Form Boxes (${checkedLines.length} lines · ☑ ${d.checked_count || 0}/${d.checkbox_count || 0})</span></div>
            ${checkedLines.length ? checkedLines.map((cl) => `<div style="padding:.24rem 0;border-bottom:1px solid rgba(255,255,255,.05);font-size:.74rem;cursor:pointer;" onclick="goToPage(${cl.pg});setStageMode('split');">
              <span class="badge info mono" style="margin-right:.35rem;">p.${cl.pg}</span>${formatPleadingHtml(cl.txt)}
            </div>`).join('') : '<div class="muted">No checked Judicial Council boxes detected.</div>'}
          </div>
        `;
        return;
      }

      const pages = cached.pages || [];
      if (!pages.length && cached.mdText) {
        host.innerHTML = `<div class="md-page-card"><pre class="md-page-pre">${formatPleadingHtml(cached.mdText, findTerm)}</pre></div>`;
        cntEl.textContent = '';
        return;
      }

      // In Split View, focus smoothly on active page first (or all pages if finding text!)
      const renderPages = (m === 'split' && !findTerm)
        ? pages.filter((p) => Number(p.page_number) === STATE.activePage)
        : pages;
      const list = renderPages.length ? renderPages : pages;
      let matchCount = 0;
      const cards = list.map((p) => {
        let txt = String(p.text || '');
        if (STATE.mdOnlyChecked) {
          const kept = txt.split(/\r?\n/).filter((ln) => /\[[xX]\]/.test(ln));
          txt = kept.length ? kept.join('\n') : '(No [X] checked boxes on this page.)';
        }
        if (findTerm && findTerm.length >= 2) {
          const hits = txt.match(new RegExp(escRe(findTerm), 'gi'));
          if (hits) matchCount += hits.length;
        }
        const isTgt = Number(p.page_number) === STATE.activePage;
        const bx = p.checkbox_count ? `☑ ${p.checked_count || 0}/${p.checkbox_count}` : '';
        return `<div class="md-page-card ${isTgt ? 'target' : ''}">
          <div class="md-stamp-pill">
            <span>${p.stamp_text ? '🔒 ' + esc(trimWord(p.stamp_text, 92)) : `Page ${p.page_number} of ${pages.length}`}</span>
            <span>${p.stamp_text ? `p.${p.page_number} · ` : ''}${esc(bx)}</span>
          </div>
          <pre class="md-page-pre pleading-paper">${formatPleadingHtml(txt, findTerm)}</pre>
        </div>`;
      }).join('');
      cntEl.textContent = findTerm.length >= 2 ? `${matchCount} hit${matchCount === 1 ? '' : 's'}` : '';
      host.innerHTML = cards || `<div class="muted" style="padding:1.4rem;text-align:center;">No extracted text indexed for this document yet.</div>`;
    }

    function renderEservePane() {
      const o = STATE.orderIndex[STATE.selectedOrderId];
      const host = document.getElementById('paneEserve');
      if (!o) return;
      const b = STATE.orderBundles[String(o.order_id)];
      if (!b) {
        host.innerHTML = `<div class="muted" style="padding:1.5rem;text-align:center;">Loading eServe recipients &amp; clerk status history…</div>`;
        return;
      }
      const recips = b.eserve_recipients || [];
      const hist = b.status_history || [];
      host.innerHTML = `
        <div class="manifest-table-card" style="margin-bottom:.85rem;">
          <div class="manifest-table-head"><span>eServe Recipients (${recips.length})</span></div>
          <div class="table-wrap"><table>
            <thead><tr><th>Recipient</th><th>Email</th><th>Notification Sent</th><th>Retrieved</th><th>Viewed</th></tr></thead>
            <tbody>${recips.length ? recips.map((r) => `<tr>
              <td>${esc(r.name || '—')}</td>
              <td class="mono">${esc(r.email || '—')}</td>
              <td>${esc(r.notification_sent_at || '—')}</td>
              <td>${esc(r.retrieved_at || '—')}</td>
              <td>${r.viewed_at ? `<span class="badge ok">✓ ${esc(r.viewed_at)}</span>` : '<span class="dim">—</span>'}</td>
            </tr>`).join('') : '<tr><td colspan="5" class="muted" style="text-align:center;padding:1rem;">No eServe recipients recorded for this envelope.</td></tr>'}</tbody>
          </table></div>
        </div>
        <div class="manifest-table-card">
          <div class="manifest-table-head"><span>Vault Status History (${hist.length})</span></div>
          <div class="table-wrap"><table>
            <thead><tr><th>Recorded At</th><th>Status</th><th>Note</th></tr></thead>
            <tbody>${hist.length ? hist.map((h) => `<tr>
              <td class="mono">${esc(h.recorded_at || h.changed_at || '—')}</td>
              <td><span class="badge ${statusKind(h.new_status || h.status) === 'ok' ? 'ok' : statusKind(h.new_status || h.status) === 'rejected' ? 'err' : 'info'}">${esc(h.new_status || h.status || '—')}</span></td>
              <td class="muted">${esc(h.note || h.message || '—')}</td>
            </tr>`).join('') : '<tr><td colspan="3" class="muted" style="text-align:center;padding:1rem;">No status transitions recorded yet.</td></tr>'}</tbody>
          </table></div>
        </div>
      `;
    }

    // ─── Right Expandable Context Inspector ───
    function renderInspector() {
      ['notes', 'summary', 'audit'].forEach((t) => {
        const b = document.getElementById('it-' + t);
        if (b) b.setAttribute('aria-selected', String(STATE.inspectorTab === t));
      });
      const host = document.getElementById('inspectorBody');
      const o = STATE.orderIndex[STATE.selectedOrderId];
      if (!o) {
        host.innerHTML = `<div class="muted" style="font-size:.75rem;text-align:center;padding:1.5rem .5rem;">Select an envelope to inspect clerk notes, summaries, and SHA-256 chain of custody.</div>`;
        return;
      }

      const c = buildEnvelopeContents(o);
      const reasons = collectClerkReasons(o);
      const subNote = (o.efm_submitter_comments || '').trim();
      const k = statusKind(o.status);
      const ad = (STATE.activeDocId && STATE.docIndex[STATE.activeDocId]) ? STATE.docIndex[STATE.activeDocId].doc : null;
      const efmDoc = c.efmDocs[0] || (o.efm_source_doc_id && STATE.docIndex[String(o.efm_source_doc_id)] ? STATE.docIndex[String(o.efm_source_doc_id)].doc : null);

      // Update minimized 40px strip badge
      const snb = document.getElementById('stripNotesBtn');
      const snl = document.getElementById('stripNotesLbl');
      snb.classList.toggle('has-alert', reasons.length > 0);
      snl.textContent = reasons.length ? `Notes (${reasons.length})` : 'Notes';

      if (STATE.inspectorTab === 'notes') {
        const rejJumps = c.rejectedItems.map((r) => `
          <div style="padding:.28rem 0;border-top:1px solid rgba(248,113,113,.2);display:grid;gap:.16rem;">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:.3rem;">
              <strong style="color:#fecaca;font-size:.72rem;">${esc(trimWord(r.primary.title, 34))}</strong>
              <button type="button" class="btn btn-ghost btn-xs" onclick="openDocument('${esc(o.order_id)}','${esc(r.primary.doc_id)}','pdf')">Jump →</button>
            </div>
            ${r.primary.clerk_reject_reason ? `<div class="muted" style="font-size:.69rem;color:#fee2e2;">${esc(r.primary.clerk_reject_reason)}</div>` : ''}
          </div>`).join('');

        host.innerHTML = `
          <div class="insp-card ${reasons.length ? (k === 'ok' ? 'warn' : 'rej') : ''}">
            <div class="insp-head">
              <span>${reasons.length ? (k === 'ok' ? '★ Hidden Clerk Note' : '⚠ Court Clerk / EFM Notes') : '✓ Court Clerk Notes'}</span>
              <span>${esc(o.outcome_date ? fmtShortDate(o.outcome_date) : '')}</span>
            </div>
            ${reasons.length
              ? `<ul class="callout-list" style="font-size:.72rem;">${reasons.map((r) => `<li>${esc(r)}</li>`).join('')}</ul>`
              : `<div class="muted" style="font-size:.72rem;">No court clerk rejection comments on this envelope.</div>`}
            ${rejJumps}
            ${efmDoc ? `<div style="display:flex;gap:.3rem;margin-top:.15rem;">
              <button type="button" class="btn btn-ghost btn-xs" style="flex:1;justify-content:center;" onclick="openDocument('${esc(o.order_id)}','${esc(efmDoc.doc_id)}','pdf')">View EFM PDF</button>
              <button type="button" class="btn btn-ghost btn-xs" style="flex:1;justify-content:center;" onclick="openDocument('${esc(o.order_id)}','${esc(efmDoc.doc_id)}','md')">View EFM MD</button>
            </div>` : ''}
            ${(k === 'partial' || k === 'rejected') ? `<button type="button" class="btn btn-gold btn-sm" style="width:100%;justify-content:center;margin-top:.15rem;" onclick="copyRefileBrief('${esc(o.order_id)}')">↻ Copy Re-File Brief</button>` : ''}
          </div>

          <div class="insp-card cyan">
            <div class="insp-head"><span>Submitter's Note</span></div>
            <div style="font-size:.73rem;color:${subNote ? '#dbeafe' : 'var(--muted)'};">${subNote ? '“' + esc(subNote) + '”' : 'No submitter note recorded.'}</div>
          </div>

          ${ad ? `<div class="insp-card gold">
            <div class="insp-head">
              <span>Active Doc Summary</span>
              <span class="badge gold" style="font-size:.58rem;">${ad.summary_source === 'llm' ? '✦ Local LLM' : 'Extractive'}</span>
            </div>
            <div style="font-size:.73rem;line-height:1.42;color:var(--text);">${esc(ad.summary_text || 'No summary generated yet.')}</div>
            <button type="button" class="btn btn-gold-ghost btn-xs" onclick="summarizeActiveDoc()">✦ Upgrade w/ Local LLM</button>
          </div>` : ''}
        `;
        return;
      }

      if (STATE.inspectorTab === 'summary') {
        host.innerHTML = `
          ${ad ? `<div class="insp-card gold">
            <div class="insp-head"><span>${esc(trimWord(ad.title, 28))}</span><span class="badge gold">${ad.summary_source === 'llm' ? '✦ AI' : 'Extractive'}</span></div>
            <div style="font-size:.75rem;line-height:1.48;">${esc(ad.summary_text || 'No summary yet.')}</div>
            <button type="button" class="btn btn-gold btn-sm" style="justify-content:center;" onclick="summarizeActiveDoc()">✦ Summarize w/ Local LLM</button>
          </div>` : ''}
          <div class="insp-card">
            <div class="insp-head"><span>All Documents in Envelope (${c.allManifestRows.length})</span></div>
            ${c.allManifestRows.map((r) => `<div style="padding:.32rem 0;border-bottom:1px solid rgba(255,255,255,.06);cursor:pointer;" onclick="openDocument('${esc(o.order_id)}','${esc(r.primary.doc_id)}','pdf')">
              <div style="display:flex;align-items:center;justify-content:space-between;gap:.25rem;">
                <strong style="font-size:.71rem;color:var(--text);">${esc(trimWord(r.primary.title, 32))}</strong>
                <span class="badge ${r.outcome === 'rejected' ? 'err' : r.outcome === 'efm' ? 'warn' : 'ok'}" style="font-size:.58rem;">${r.outcome === 'rejected' ? 'Rej' : r.outcome === 'efm' ? 'EFM' : 'OK'}</span>
              </div>
              <div class="muted" style="font-size:.68rem;margin-top:.1rem;">${esc(trimWord(r.primary.summary_text || `${r.primary.page_count || '?'}p`, 110))}</div>
            </div>`).join('')}
          </div>
        `;
        return;
      }

      // Audit & eServe tab
      const b = STATE.orderBundles[String(o.order_id)];
      const recips = (b && b.eserve_recipients) || [];
      host.innerHTML = `
        <div class="insp-card">
          <div class="insp-head"><span>Envelope &amp; Chain of Custody</span></div>
          <div class="kv-grid">
            <span class="kv-k">Order #</span><span class="kv-v">${esc(o.order_id)}</span>
            <span class="kv-k">Product ID</span><span class="kv-v">${esc(o.product_id || '—')}</span>
            <span class="kv-k">Status</span><span class="kv-v">${esc(o.status || '—')} (${c.acceptedCount}/${c.totalCore})</span>
            <span class="kv-k">Case #</span><span class="kv-v">${esc(o.case_number || 'Unassigned')}</span>
            <span class="kv-k">Court Txn</span><span class="kv-v">${esc(o.court_transaction_number || '—')}</span>
            <span class="kv-k">Filed</span><span class="kv-v">${esc(o.filed_at || '—')}</span>
            <span class="kv-k">Outcome</span><span class="kv-v">${esc(o.outcome_date || '—')}</span>
            <span class="kv-k">Turnaround</span><span class="kv-v">${esc(turnaroundText(o) || '—')}</span>
            <span class="kv-k">Type</span><span class="kv-v">${esc(o.product_type || '—')}</span>
          </div>
        </div>
        ${ad ? `<div class="insp-card">
          <div class="insp-head"><span>Active Document File</span></div>
          <div class="kv-grid">
            <span class="kv-k">Doc ID</span><span class="kv-v">${esc(ad.doc_id)}</span>
            <span class="kv-k">Category</span><span class="kv-v">${esc(ad.category)}</span>
            <span class="kv-k">Pages</span><span class="kv-v">${esc(ad.page_count || '—')}</span>
            <span class="kv-k">Checkboxes</span><span class="kv-v">${ad.checkbox_count ? `${ad.checked_count || 0} / ${ad.checkbox_count}` : '0'}</span>
            <span class="kv-k">SHA-256</span><span class="kv-v" title="${esc(ad.sha256 || '')}">${ad.sha256 ? esc(ad.sha256.slice(0, 16)) + '… ✓' : '—'}</span>
          </div>
        </div>` : ''}
        <div class="insp-card">
          <div class="insp-head"><span>eServe Receipts (${recips.length})</span><button type="button" class="btn btn-ghost btn-xs" onclick="setStageMode('eserve')">Full Tab</button></div>
          ${recips.length ? recips.map((r) => `<div style="font-size:.69rem;padding:.2rem 0;border-bottom:1px solid rgba(255,255,255,.05);">
            <div class="mono" style="color:var(--text);">${esc(r.email)}</div>
            <div class="muted">${r.viewed_at ? '✓ Viewed ' + esc(r.viewed_at) : (r.notification_sent_at ? 'Sent ' + esc(r.notification_sent_at) : 'Recorded')}</div>
          </div>`).join('') : '<div class="muted" style="font-size:.71rem;">No eServe recipients recorded.</div>'}
        </div>
      `;
    }

    // ─── Full-Width All-Envelopes Table Mode ───
    function renderAllEnvelopesTable() {
      const tbody = document.getElementById('ordersTableBody');
      const filtered = getFilteredOrders();
      document.getElementById('tableCountBadge').textContent = `${filtered.length} envelopes`;
      tbody.innerHTML = filtered.map((o) => {
        const oid = String(o.order_id);
        const k = statusKind(o.status);
        const c = buildEnvelopeContents(o);
        const reasons = collectClerkReasons(o);
        const badgeCls = k === 'ok' ? 'ok' : k === 'partial' ? 'partial' : k === 'rejected' ? 'err' : 'info';
        const topDoc = c.allManifestRows[0] ? c.allManifestRows[0].primary : null;
        return `<tr class="m-row ${k === 'rejected' ? 'row-rej' : ''}" onclick="selectEnvelope('${esc(oid)}')">
          <td>
            <div class="doc-row-title"><span class="mono" style="color:var(--cyan);">#${esc(oid)}</span> · ${esc(o.filing_headline || o.product_type || '')}</div>
            <div class="doc-row-sub">${esc(o.product_type || '')}${o.court_transaction_number ? ' · Txn ' + esc(o.court_transaction_number) : ''}</div>
          </td>
          <td style="white-space:nowrap;">
            <span class="badge ${badgeCls}">${esc(shortStatusLabel(o))}</span>
            <div class="dim mono" style="font-size:.65rem;margin-top:2px;">${c.acceptedCount}✓ / ${c.rejectedCount}✕ of ${c.totalCore}</div>
          </td>
          <td style="white-space:nowrap;font-size:.72rem;">
            <div>${esc(o.filed_at || '—')}</div>
            <div class="dim">${esc(o.outcome_date || '')}</div>
          </td>
          <td class="mono" style="white-space:nowrap;font-size:.72rem;">${esc(o.case_number || '—')}</td>
          <td style="font-size:.71rem;color:var(--muted);">${c.filed.length} filed · ${c.ret.length} returned</td>
          <td style="font-size:.71rem;max-width:260px;">${reasons.length ? `<span style="color:${k === 'ok' ? '#fde68a' : '#fecaca'};">${esc(trimWord(reasons[0], 100))}</span>` : '<span class="dim">—</span>'}</td>
          <td style="white-space:nowrap;" onclick="event.stopPropagation()">
            <button type="button" class="btn btn-ghost btn-xs" onclick="selectEnvelope('${esc(oid)}')">Manifest</button>
            ${topDoc ? `<button type="button" class="btn btn-gold-ghost btn-xs" onclick="openDocument('${esc(oid)}','${esc(topDoc.doc_id)}','pdf')">PDF</button>` : ''}
          </td>
        </tr>`;
      }).join('') || '<tr><td colspan="7" class="muted" style="text-align:center;padding:1.4rem;">No envelopes found.</td></tr>';
    }

    // ─── Tab 3: Clerk Notes Triage ───
    function setClerkNoteFilter(f, btn) {
      STATE.clerkNoteFilter = f;
      document.querySelectorAll('#cnFilterPills .pill-btn').forEach((b) => b.classList.toggle('active', b.dataset.cn === f));
      renderClerkNotesTab();
    }

    function renderClerkNotesTab() {
      const host = document.getElementById('clerkNotesList');
      const q = ((document.getElementById('cnFilterInput') || {}).value || '').trim().toLowerCase();
      const f = STATE.clerkNoteFilter;
      const items = STATE.orders.filter((o) => {
        const k = statusKind(o.status);
        const hn = hasClerkNote(o);
        const hs = !!(o.efm_submitter_comments || '').trim();
        if (f === 'all' && !hn) return false;
        if (f === 'rejects' && !(hn && (k === 'rejected' || k === 'partial'))) return false;
        if (f === 'hidden' && !(hn && k === 'ok')) return false;
        if (f === 'submitter' && !hs) return false;
        if (q) {
          const blob = `${o.order_id} ${o.case_number} ${o.filing_headline} ${o.efm_clerk_comments || ''} ${o.efm_submitter_comments || ''} ${collectClerkReasons(o).join(' ')}`.toLowerCase();
          if (!blob.includes(q)) return false;
        }
        return true;
      });
      host.innerHTML = items.map((o) => {
        const oid = String(o.order_id);
        const k = statusKind(o.status);
        const reasons = collectClerkReasons(o);
        const sub = (o.efm_submitter_comments || '').trim();
        const c = buildEnvelopeContents(o);
        const efm = c.efmDocs[0] || (o.efm_source_doc_id && STATE.docIndex[String(o.efm_source_doc_id)] ? STATE.docIndex[String(o.efm_source_doc_id)].doc : null);
        const badgeCls = k === 'ok' ? 'ok' : k === 'partial' ? 'partial' : 'err';
        return `<div class="insp-card ${k === 'ok' ? 'warn' : (reasons.length ? 'rej' : 'cyan')}">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:.5rem;flex-wrap:wrap;">
            <div style="display:flex;align-items:center;gap:.38rem;flex-wrap:wrap;">
              <strong style="font-size:.84rem;color:var(--text);">${esc(o.filing_headline || 'Envelope #' + oid)}</strong>
              <span class="badge ${badgeCls}">${esc(shortStatusLabel(o))}</span>
              ${k === 'ok' && reasons.length ? '<span class="badge warn">★ Hidden on Complete</span>' : ''}
              <span class="muted mono" style="font-size:.7rem;">#${esc(oid)} · ${esc(o.case_number || 'Unassigned')} · Filed ${esc(o.filed_at || '—')}</span>
            </div>
            <div style="display:flex;gap:.28rem;">
              <button type="button" class="btn btn-ghost btn-xs" onclick="showTab('docket');selectEnvelope('${esc(oid)}',{forceOpen:true});">Open Manifest</button>
              ${efm ? `<button type="button" class="btn btn-gold-ghost btn-xs" onclick="openDocument('${esc(oid)}','${esc(efm.doc_id)}','pdf')">EFM PDF</button>
                <button type="button" class="btn btn-ghost btn-xs" onclick="openDocument('${esc(oid)}','${esc(efm.doc_id)}','split')">Split</button>` : ''}
            </div>
          </div>
          ${reasons.length ? `<ul class="callout-list" style="font-size:.77rem;">${reasons.map((r) => `<li>${esc(r)}</li>`).join('')}</ul>` : ''}
          ${sub ? `<div style="font-size:.74rem;color:#bae6fd;padding:.3rem .52rem;border-radius:6px;background:rgba(56,189,248,.08);border:1px solid rgba(56,189,248,.22);"><strong>Submitter Note:</strong> ${esc(sub)}</div>` : ''}
        </div>`;
      }).join('') || `<div class="muted" style="text-align:center;padding:1.5rem;">No notes match this filter.</div>`;
    }

    // ─── Tab 2: Concept 3 AI Evidence Workbench ───
    function useSampleQuery(q) {
      document.getElementById('decQuestion').value = q;
      runDecisionSearch(new Event('submit'));
    }

    function setPipeState(step, state, desc) {
      const el = document.getElementById('pipeStage' + step);
      const de = document.getElementById('pipeStage' + step + 'Desc');
      if (el) { el.classList.remove('active', 'done'); if (state) el.classList.add(state); }
      if (de && desc) de.textContent = desc;
    }

    function stopDecisionSearch() {
      if (STATE.aiAbort) { try { STATE.aiAbort.abort(); } catch (_) {} STATE.aiAbort = null; }
      document.getElementById('decStopBtn').classList.add('hidden');
      document.getElementById('decBtn').disabled = false;
      document.getElementById('decLoader').classList.add('hidden');
    }

    function setHitFilter(f, btn) {
      STATE.aiHitFilter = f;
      document.querySelectorAll('#decHitFilters .pill-btn').forEach((b) => b.classList.remove('active'));
      if (btn) btn.classList.add('active');
      renderDecisionHits();
    }

    function setAiPreviewMode(mode) {
      STATE.aiPreviewMode = mode;
      ['pdf', 'split', 'md'].forEach((m) => {
        const b = document.getElementById('aiPrevBtn' + m[0].toUpperCase() + m.slice(1));
        if (b) b.setAttribute('aria-pressed', String(m === mode));
      });
      renderAiPreview();
    }

    async function runDecisionSearch(ev) {
      if (ev && ev.preventDefault) ev.preventDefault();
      const q = (document.getElementById('decQuestion').value || '').trim();
      if (!q) return;
      stopDecisionSearch();
      const ac = new AbortController();
      STATE.aiAbort = ac;
      STATE.aiHits = [];
      STATE.aiActiveHitKey = null;
      STATE.aiQueryTerms = q.toLowerCase().split(/[^a-z0-9]+/).filter((w) => w.length >= 3);
      STATE.expandedDups.clear();

      document.getElementById('decBtn').disabled = true;
      document.getElementById('decStopBtn').classList.remove('hidden');
      document.getElementById('decLoader').classList.remove('hidden');
      document.getElementById('decProgFill').style.width = '10%';
      document.getElementById('decLoaderText').textContent = 'Stage 1: Expanding legal concepts & querying FTS5…';
      document.getElementById('decSynthesis').classList.add('hidden');
      document.getElementById('decSynthesis').innerHTML = '';
      document.getElementById('decResults').innerHTML = '';
      document.getElementById('decHitFilters').classList.remove('hidden');
      setPipeState(1, 'active', 'Expanding concepts across indexed pages…');
      setPipeState(2, '', 'Waiting for candidate pages…');
      setPipeState(3, '', 'Waiting for scored matches…');

      const body = {
        question: q,
        keyword_query: (document.getElementById('decQuery').value || '').trim(),
        case_number: document.getElementById('decCase').value || '',
        category: document.getElementById('decCategory').value || '',
        max_candidates: Number(document.getElementById('decLimit').value || 35),
        model: document.getElementById('decModel').value || '',
        llm_model: document.getElementById('decLlmModel').value || '',
        fuzzy_expand: !!document.getElementById('decFuzzy').checked,
        synthesize: !!document.getElementById('decSynth').checked,
        threshold: 0.0, // filter live via client slider!
      };

      try {
        const resp = await fetch('/api/v1/decisions/search/stream', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
          signal: ac.signal,
        });
        if (!resp.ok || !resp.body) throw new Error('Stream failed (' + resp.status + ')');
        const reader = resp.body.getReader();
        const dec = new TextDecoder();
        let buf = '';
        let totalCand = 1;
        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          buf += dec.decode(value, { stream: true });
          const lines = buf.split('\n');
          buf = lines.pop() || '';
          for (const ln of lines) {
            const t = ln.trim();
            if (!t) continue;
            let evObj = null;
            try { evObj = JSON.parse(t); } catch (_) { continue; }
            if (evObj.type === 'expansion') {
              const exp = evObj.expansion || evObj;
              const base = exp.base_terms || [];
              const syn = exp.expanded_terms || [];
              STATE.aiQueryTerms = Array.from(new Set([...base, ...syn].map((x) => String(x).toLowerCase()).filter((w) => w.length >= 3)));
              const ec = document.getElementById('decExpansion');
              ec.innerHTML = base.map((w) => `<span class="exp-chip base">${esc(w)}</span>`).join('')
                + syn.map((w) => `<span class="exp-chip syn">+${esc(w)}</span>`).join('');
              document.getElementById('decExpansionCard').classList.toggle('hidden', !(base.length || syn.length));
            } else if (evObj.type === 'candidates') {
              const candN = Number(evObj.total_candidates ?? evObj.candidate_count ?? 0);
              const idxN = Number(evObj.indexed_pages_total ?? evObj.total_indexed_pages ?? 0);
              const bk = evObj.backend_used || evObj.backend || 'fts_only';
              const mdl = evObj.model_used || evObj.model || '';
              totalCand = Math.max(1, candN);
              setPipeState(1, 'done', `${candN.toLocaleString()} candidate pp / ${idxN ? idxN.toLocaleString() : '?'}`);
              setPipeState(2, bk === 'fts_only' ? 'done' : 'active',
                bk === 'fts_only' ? 'FTS5 BM25 (no local model active)' : `Scoring via ${mdl || bk}…`);
              document.getElementById('decProgFill').style.width = '30%';
            } else if (evObj.type === 'hit' && evObj.hit) {
              STATE.aiHits.push(evObj.hit);
              const pct = clamp(30 + Math.round((STATE.aiHits.length / totalCand) * 55), 32, 85);
              document.getElementById('decProgFill').style.width = pct + '%';
              document.getElementById('decLoaderText').textContent = `Scored ${STATE.aiHits.length} / ${totalCand} candidate pages…`;
              if (!STATE.aiActiveHitKey) {
                STATE.aiActiveHitKey = hitKey(evObj.hit);
                renderAiPreview();
              }
              renderDecisionHits();
            } else if (evObj.type === 'synthesis') {
              setPipeState(3, 'done', `Synthesized via ${evObj.model || 'local LLM'}`);
              const sEl = document.getElementById('decSynthesis');
              sEl.classList.remove('hidden');
              sEl.innerHTML = `<div class="synthesis-card">
                <div style="display:flex;align-items:center;justify-content:space-between;gap:.4rem;">
                  <strong style="color:var(--gold-soft);font-size:.74rem;text-transform:uppercase;letter-spacing:.05em;">✦ ${esc(evObj.model || 'Local LLM')} Contradiction &amp; Evidence Synthesis</strong>
                  <button type="button" class="btn btn-ghost btn-xs" onclick="navigator.clipboard.writeText(this.closest('.synthesis-card').innerText).then(()=>toast('Synthesis copied.','gold'))">Copy Brief</button>
                </div>
                <div style="font-size:.79rem;line-height:1.5;white-space:pre-wrap;color:var(--text);">${esc(evObj.summary || evObj.text || '')}</div>
              </div>`;
            } else if (evObj.type === 'done') {
              const resObj = evObj.result || evObj;
              const bk = resObj.backend_used || evObj.backend || 'fts_only';
              const mdl = resObj.model_used || evObj.model || '';
              const elapsed = resObj.elapsed_seconds ?? evObj.elapsed_seconds;
              setPipeState(2, 'done', bk === 'fts_only' ? `${STATE.aiHits.length} ranked · FTS5 BM25` : `${STATE.aiHits.length} scored · ${mdl || bk}`);
              if (!document.getElementById('decSynthesis').innerHTML) {
                setPipeState(3, 'done', bk === 'fts_only' ? 'Start a local LLM for synthesis' : 'Complete');
              }
              document.getElementById('decProgFill').style.width = '100%';
              const sec = elapsed != null ? Number(elapsed).toFixed(1) + 's' : '';
              document.getElementById('decMeta').textContent =
                `Done${sec ? ' in ' + sec : ''} · ${mdl || bk} · ${STATE.aiHits.length} raw hits`;
            } else if (evObj.type === 'error') {
              toast(evObj.error || 'Search error', 'err');
            }
          }
        }
      } catch (err) {
        if (err && err.name !== 'AbortError') {
          toast('Search failed: ' + err.message);
        }
      } finally {
        stopDecisionSearch();
        renderDecisionHits();
      }
    }

    function hitKey(h) { return `${h.doc_id}:${h.page_number}`; }
    function snippetFp(h) {
      const s = String(h.evidence_quote || h.snippet || h.text || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
      return s.slice(0, 140);
    }

    function renderDecisionHits() {
      const host = document.getElementById('decResults');
      const minScore = Number((document.getElementById('decThresh') || {}).value || 0);
      const dedup = !!(document.getElementById('decDedup') || {}).checked;
      const f = STATE.aiHitFilter;

      const filtered = STATE.aiHits.filter((h) => {
        const isFts = h.backend === 'fts_only' || h.probability == null;
        const prob = Number(h.probability ?? 1);
        if (!isFts && prob < minScore) return false;
        const ch = String(h.choice || '').toLowerCase();
        if (f === 'yes' && ch !== 'yes' && prob < 0.7) return false;
        if (f === 'uncertain' && (ch === 'yes' || prob >= 0.7)) return false;
        return true;
      });

      const groups = [];
      let dupCount = 0;
      if (dedup) {
        const byFp = new Map();
        filtered.forEach((h) => {
          const fp = snippetFp(h);
          if (fp.length >= 24 && byFp.has(fp)) {
            byFp.get(fp).dups.push(h);
            dupCount++;
          } else {
            const g = { primary: h, dups: [] };
            if (fp.length >= 24) byFp.set(fp, g);
            groups.push(g);
          }
        });
      } else {
        filtered.forEach((h) => groups.push({ primary: h, dups: [] }));
      }

      if (STATE.aiHits.length) {
        document.getElementById('decMeta').textContent =
          `Showing ${groups.length} match${groups.length === 1 ? '' : 'es'}${dupCount ? ` (${dupCount} duplicate${dupCount === 1 ? '' : 's'} collapsed)` : ''}`;
      }

      if (!groups.length) {
        host.innerHTML = `<div class="muted" style="text-align:center;padding:1.8rem;font-size:.78rem;">${STATE.aiHits.length ? 'No hits meet the current score / filter settings. Lower the Min Score slider on the left.' : 'No matching pages returned.'}</div>`;
        return;
      }

      host.innerHTML = groups.map((g) => {
        const h = g.primary;
        const k = hitKey(h);
        const isAct = STATE.aiActiveHitKey === k;
        const isFts = h.backend === 'fts_only' || h.probability == null;
        const prob = Number(h.probability ?? 0);
        const cls = isFts ? '' : (prob >= 0.75 || String(h.choice || '').toLowerCase() === 'yes' ? 'strong' : 'uncertain');
        const scoreHtml = isFts
          ? `<span class="badge info">FTS5 Match</span>`
          : `<span style="display:inline-flex;align-items:center;gap:.32rem;white-space:nowrap;">
              <span class="conf-bar ${prob < 0.75 ? 'warn' : ''}"><span style="width:${Math.round(prob * 100)}%"></span></span>
              <strong class="mono" style="font-size:.72rem;color:${prob >= 0.75 ? 'var(--green)' : 'var(--amber)'};">${prob.toFixed(2)} ${esc(String(h.choice || '').toUpperCase())}</strong>
            </span>`;
        const quote = h.evidence_quote ? `<div class="hit-quote">“${esc(h.evidence_quote)}”</div>` : '';
        const snip = highlightTerms(h.snippet || '', STATE.aiQueryTerms);
        const dupOpen = STATE.expandedDups.has(k);
        return `<div class="hit-card ${cls} ${isAct ? 'active' : ''}" onclick="selectAiHit('${esc(k)}')">
          <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:.45rem;">
            <div>
              <strong style="font-size:.82rem;color:var(--text);">${esc(h.doc_title || 'Document #' + h.doc_id)}</strong>
              <div class="muted" style="font-size:.69rem;margin-top:1px;">
                Envelope <span class="mono">#${esc(h.order_id)}</span> · ${esc(h.case_number || 'Unassigned')} · ${esc(h.category === 'returned' ? 'Returned' : 'Filed')} · <strong style="color:var(--gold-soft);">Page ${esc(h.page_number)}</strong>${h.line_hint ? ' · ' + esc(h.line_hint) : ''}
              </div>
            </div>
            ${scoreHtml}
          </div>
          ${quote}
          ${snip ? `<div class="hit-snippet">${snip}</div>` : ''}
          <div style="display:flex;align-items:center;gap:.3rem;flex-wrap:wrap;margin-top:.1rem;" onclick="event.stopPropagation()">
            <button type="button" class="btn btn-gold-ghost btn-xs" onclick="openDocument('${esc(h.order_id)}','${esc(h.doc_id)}','pdf',${Number(h.page_number || 1)})">Open PDF p.${esc(h.page_number)}</button>
            <button type="button" class="btn btn-ghost btn-xs" onclick="openDocument('${esc(h.order_id)}','${esc(h.doc_id)}','split',${Number(h.page_number || 1)})">Split p.${esc(h.page_number)}</button>
            ${g.dups.length ? `<button type="button" class="pill-btn" onclick="toggleDupGroup('${esc(k)}')">Also in ${g.dups.length} other filing${g.dups.length === 1 ? '' : 's'} ${dupOpen ? '▴' : '▾'}</button>` : ''}
            <span class="dim" style="margin-left:auto;font-size:.66rem;">${isAct ? 'Previewing →' : ''}</span>
          </div>
          ${dupOpen && g.dups.length ? `<div style="padding:.3rem .45rem;border-top:1px solid rgba(255,255,255,.07);display:grid;gap:.18rem;font-size:.68rem;" onclick="event.stopPropagation()">
            ${g.dups.map((dh) => `<div style="display:flex;justify-content:space-between;gap:.4rem;">
              <span class="muted">${esc(dh.doc_title)} · #${esc(dh.order_id)} · p.${esc(dh.page_number)}</span>
              <button type="button" class="btn btn-ghost btn-xs" onclick="openDocument('${esc(dh.order_id)}','${esc(dh.doc_id)}','pdf',${Number(dh.page_number || 1)})">PDF</button>
            </div>`).join('')}
          </div>` : ''}
        </div>`;
      }).join('');
    }

    function toggleDupGroup(k) {
      if (STATE.expandedDups.has(k)) STATE.expandedDups.delete(k);
      else STATE.expandedDups.add(k);
      renderDecisionHits();
    }

    function highlightTerms(raw, terms) {
      let s = esc(raw || '');
      const clean = (terms || []).filter((t) => t && t.length >= 3).slice(0, 14);
      if (!clean.length) return s;
      try {
        const re = new RegExp(`(${clean.map((t) => escRe(esc(t))).join('|')})`, 'gi');
        s = s.replace(re, '<mark class="hl">$1</mark>');
      } catch (_) {}
      return s;
    }

    async function selectAiHit(key) {
      STATE.aiActiveHitKey = key;
      if (STATE.prefs.aiRightCollapsed) {
        STATE.prefs.aiRightCollapsed = false;
        saveLayoutPrefs(); applyLayout();
      }
      renderDecisionHits();
      renderAiPreview();
    }

    async function renderAiPreview() {
      const host = document.getElementById('aiPreviewBody');
      const ttl = document.getElementById('aiPrevTitle');
      const hit = STATE.aiHits.find((h) => hitKey(h) === STATE.aiActiveHitKey);
      if (!hit) return;
      const did = String(hit.doc_id);
      const pg = Number(hit.page_number || 1);
      ttl.textContent = `Page ${pg} · ${trimWord(hit.doc_title || 'Evidence', 26)}`;
      const imgUrl = `/api/v1/documents/${encodeURIComponent(did)}/pages/${pg}/image`;
      const cite = `${hit.doc_title || 'Document'} (Envelope #${hit.order_id}, Case ${hit.case_number || 'N/A'}, p. ${pg}${hit.line_hint ? ', ' + hit.line_hint : ''})`;

      const cached = await loadDocPagesAndMd(did);
      if (STATE.aiActiveHitKey !== hitKey(hit)) return;
      const pgObj = (cached.pages || []).find((p) => Number(p.page_number) === pg);
      const pgText = (pgObj && pgObj.text) || hit.snippet || '';
      const mode = STATE.aiPreviewMode;

      const mdBlock = `<div class="md-page-card target" style="margin:0;">
        <div class="md-stamp-pill">
          <span>${pgObj && pgObj.stamp_text ? '🔒 ' + esc(trimWord(pgObj.stamp_text, 64)) : `Page ${pg} · Extracted Pleading Text`}</span>
        </div>
        <pre class="md-page-pre pleading-paper" style="font-size:.7rem;max-height:${mode === 'split' ? '290px' : 'none'};overflow:auto;">${highlightTerms(pgText, hit.evidence_quote ? [hit.evidence_quote, ...STATE.aiQueryTerms] : STATE.aiQueryTerms)}</pre>
      </div>`;
      const pdfBlock = `<div style="background:#050a13;border:1px solid var(--border-soft);border-radius:8px;padding:.4rem;text-align:center;">
        <img src="${esc(imgUrl)}" alt="Rendered page ${pg}" decoding="async" style="width:100%;background:#fff;border-radius:3px;display:block;" onerror="this.onerror=null;this.style.display='none';" />
      </div>`;

      host.innerHTML = `
        <div style="display:flex;gap:.3rem;flex-wrap:wrap;justify-content:space-between;align-items:center;">
          <button type="button" class="btn btn-gold-ghost btn-xs" data-order-id="${esc(hit.order_id)}" data-doc-id="${esc(did)}" onclick="openDocument(this.dataset.orderId,this.dataset.docId,'pdf',${pg})">Open Full Envelope →</button>
          <button type="button" class="btn btn-ghost btn-xs" data-cite="${esc(cite)}" onclick="navigator.clipboard.writeText(this.dataset.cite || '').then(()=>toast('Pinpoint citation copied.','gold')).catch(()=>toast('Could not copy citation.'))">Copy Citation</button>
        </div>
        ${mode === 'pdf' ? pdfBlock : mode === 'md' ? mdBlock : (mdBlock + pdfBlock)}
      `;
    }

    // ─── Pop-out actions, Summarize, Copy MD ───
    function copyActiveMd() {
      const cached = STATE.activeDocId ? STATE.pageCache[STATE.activeDocId] : null;
      const txt = (cached && (cached.mdText || (cached.pages || []).map((p) => p.text).join('\n\n'))) || '';
      if (!txt) { toast('No Markdown available to copy yet.'); return; }
      navigator.clipboard.writeText(txt).then(() => toast('Markdown copied to clipboard.', 'ok')).catch(() => toast('Copy failed.'));
    }

    async function summarizeActiveDoc() {
      if (!STATE.activeDocId) return;
      const did = STATE.activeDocId;
      toast('Requesting local LLM summary…', 'gold');
      try {
        const res = await fetch(`/api/v1/documents/${encodeURIComponent(did)}/summarize`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}',
        }).then((r) => r.json());
        if (res.error) { toast(res.error); return; }
        if (res.summary_text && STATE.docIndex[did]) {
          STATE.docIndex[did].doc.summary_text = res.summary_text;
          STATE.docIndex[did].doc.summary_source = res.summary_source || 'llm';
          renderInspector();
          if (STATE.stageMode === 'manifest') renderManifestPane();
          toast('Document summary updated.', 'ok');
        } else {
          toast('No local LLM running — start Gemma 4 via Roshi Model Manager (https://roshi.models.local/).');
        }
      } catch (e) { toast('Summary failed: ' + e.message); }
    }

    // ─── Hosting & LAN Dialog ───
    function openHostingDialog() {
      document.getElementById('hostingDialog').showModal();
    }

    function applyHostingUi(h) {
      if (!h) return;
      STATE.hosting = h;
      const isLan = !!h.intranet_enabled;
      const dBtn = document.getElementById('dockLanBtn');
      dBtn.className = 'dock-btn ' + (isLan ? 'status-lan' : 'status-ok');
      document.getElementById('dockLanLabel').textContent = isLan ? 'LAN' : 'Local';

      const mb = document.getElementById('hostingModeBadge');
      mb.textContent = isLan ? 'INTRANET (LAN)' : 'LOCAL ONLY';
      mb.className = 'badge ' + (isLan ? 'info' : 'ok');

      // Live Server Manager status (fixes stale "Standalone" display when Server Manager is online!)
      const eco = (STATE.summary && STATE.summary.ecosystem) || {};
      const smOnline = !!(
        h.server_manager_synced
        || (eco.server_manager && eco.server_manager.online)
        || eco.server_manager_online
      );
      const smb = document.getElementById('hostingSmBadge');
      smb.textContent = smOnline ? 'Server Manager: Online' : 'Server Manager: Standalone';
      smb.className = 'badge ' + (smOnline ? 'ok' : 'info');

      document.getElementById('hostingSummary').textContent = (h.connect_instructions && h.connect_instructions.summary) || '';
      document.getElementById('hostingToggleBtn').textContent = isLan ? 'Disable Intranet (Local Only)' : 'Enable Intranet (LAN)';
      const urls = [h.canonical_url || CANONICAL_URL + '/', ...(h.intranet_urls || [])];
      const uniq = Array.from(new Set(urls.filter(Boolean)));
      document.getElementById('hostingUrls').innerHTML = uniq.map((u) => `<a href="${esc(u)}" target="_blank" rel="noopener">${esc(u)}</a>`).join('');
      document.getElementById('hostingTokenInfo').textContent = h.token_configured
        ? `Bearer auth ${h.auth_required ? 'required' : 'optional'} · Preview: ${h.token_preview || 'configured'}`
        : 'Not required on local loopback';
      document.getElementById('hostingConnectCmd').textContent =
        (h.connect_instructions && h.connect_instructions.curl_example) || `curl ${CANONICAL_URL}/api/v1/summary`;
    }

    async function toggleHostingMode() {
      const next = (STATE.hosting && STATE.hosting.intranet_enabled) ? 'disable_intranet' : 'enable_intranet';
      const resp = await fetch('/api/v1/hosting', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: next, require_auth: true }),
      }).then((r) => r.json());
      if (resp.error) { toast(resp.error); return; }
      applyHostingUi(resp);
      toast(resp.intranet_enabled ? 'Intranet (LAN) enabled with Bearer auth.' : 'Returned to Local-Only mode.', 'ok');
    }
    async function rotateHostingToken() {
      const resp = await fetch('/api/v1/hosting', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'rotate_token', require_auth: true }),
      }).then((r) => r.json());
      if (resp.error) { toast(resp.error); return; }
      applyHostingUi(resp);
      toast('LAN Bearer token rotated.', 'gold');
    }
    async function revealHostingToken() {
      const resp = await fetch('/api/v1/hosting', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'reveal_token' }),
      }).then((r) => r.json());
      const box = document.getElementById('hostingTokenRevealed');
      if (resp.bearer_token) {
        box.classList.remove('hidden');
        box.innerHTML = `<code style="word-break:break-all;color:var(--gold-soft);">${esc(resp.bearer_token)}</code>`;
      } else {
        toast(resp.error || 'Token reveal is loopback-only.');
      }
    }

    // ─── Heartbeat & Local AI Runner Discovery (Streamlined llama.cpp First!) ───
    function applyHeartbeatBadge(hb) {
      if (!hb) return;
      STATE.heartbeat = hb;
      const paused = !!hb.paused_idle || hb.state === 'idle_paused';
      const active = !!hb.enabled && !!hb.running && !paused;
      const ivm = Math.round(Number(hb.interval_seconds || 720) / 60);
      const txt = !hb.enabled ? 'Heartbeat: Off' : paused ? 'Heartbeat: Idle (Paused)' : `Heartbeat: Active (${ivm}m)`;
      document.getElementById('headerHeartbeatBadge').textContent = txt;
      const hl = document.getElementById('hostingHbLine');
      if (hl) hl.textContent = txt;
      const db = document.getElementById('dockHbBtn');
      db.className = 'dock-btn ' + (active ? 'status-ok' : 'status-idle');
      db.title = txt + ' — click to pulse session now';
      document.getElementById('dockHbLabel').textContent = paused ? 'Idle' : active ? 'Active' : 'Off';
    }

    async function pulseHeartbeat() {
      toast('Sending lightweight One Legal session pulse…');
      try {
        const res = await fetch('/api/v1/heartbeat', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ action: 'pulse' }),
        }).then((r) => r.json());
        toast(res.all_ok ? 'Session heartbeat OK.' : 'Heartbeat checked — see Accounts for status.', res.all_ok ? 'ok' : '');
        loadHeartbeatAndModels();
      } catch (e) { toast('Heartbeat error: ' + e.message); }
    }

    async function loadHeartbeatAndModels() {
      try {
        const hb = await fetch('/api/v1/heartbeat').then((r) => r.json());
        applyHeartbeatBadge(hb);
      } catch (_) {}
      try {
        const dm = await fetch('/api/v1/decisions/models').then((r) => r.json());
        STATE.models = dm;
        const dMods = dm.decision_models || [];
        const gMods = dm.general_models || [];
        const runningD = dMods.filter((m) => m.running);
        const runningG = gMods.filter((m) => m.running);

        const dmSel = document.getElementById('decModel');
        const lmSel = document.getElementById('decLlmModel');
        dmSel.innerHTML = `<option value="">Stage 2: Auto (streamlined first)</option>` +
          [...dMods, ...gMods].map((m) => `<option value="${esc(m.name)}">${esc(m.name)} (${esc(m.runner || m.source || 'local')}${m.running ? ' · live' : ''})</option>`).join('');
        lmSel.innerHTML = `<option value="">Stage 3 LLM: Auto (if running)</option>` +
          gMods.map((m) => `<option value="${esc(m.name)}">${esc(m.name)} (${esc(m.runner || m.source || 'local')}${m.running ? ' · live' : ''})</option>`).join('');

        const chip = document.getElementById('topRunnerChip');
        const badge = document.getElementById('decModelBadge');
        const banner = document.getElementById('noModelBanner');
        if (runningD.length || runningG.length) {
          const names = [...runningD.slice(0, 1), ...runningG.slice(0, 1)].map((m) => m.name).join(' + ');
          const runner = (runningD[0] || runningG[0]).runner || 'llama.cpp';
          chip.textContent = `⚡ ${runner} · ${trimWord(names, 26)}`;
          chip.classList.add('ready'); chip.classList.remove('hidden');
          badge.textContent = `${runningD.length + runningG.length} live`;
          badge.className = 'badge ok';
          banner.classList.add('hidden');
        } else {
          chip.textContent = '⚡ FTS5 · No LLM running';
          chip.classList.remove('ready'); chip.classList.remove('hidden');
          badge.textContent = 'FTS5 Mode';
          badge.className = 'badge warn';
          banner.classList.remove('hidden');
          banner.innerHTML = `
            <div class="insp-head"><span>FTS5 Instant Recall Active — Ready for Local AI Upgrade</span></div>
            <div class="muted" style="font-size:.74rem;">
              Fuzzy keyword search works immediately with zero models. For calibrated probability scoring &amp; contradiction synthesis, pull a streamlined GGUF pair through <a href="https://roshi.models.local/" target="_blank" rel="noopener">Roshi Model Manager</a> (<code>llama.cpp</code> CUDA native <code>/v1/systemone</code> — e.g., <strong>Mammoth-1 27B</strong> or <strong>Karpo Decision 31B</strong> + <strong>Gemma 4</strong>). Existing Ollama models are auto-discovered passively as a fallback.
            </div>`;
        }
      } catch (_) {}
    }

    // ─── Sync, Convert, Enrich, Account Setup ───
    function applyConvertProgress(st) {
      const box = document.getElementById('convLoader');
      if (!st || st.status !== 'running') { box.classList.add('hidden'); return; }
      box.classList.remove('hidden');
      const done = Number(st.processed || 0), tot = Math.max(1, Number(st.total || 1));
      document.getElementById('convProgFill').style.width = Math.round((done / tot) * 100) + '%';
      document.getElementById('convLoaderText').textContent = `Converting ${done} / ${tot} court PDFs (${st.current_title || ''})…`;
    }

    async function syncNow() {
      const btn = document.getElementById('syncBtn');
      const ldr = document.getElementById('syncLoader');
      btn.disabled = true; ldr.classList.remove('hidden');
      try {
        const res = await fetch('/api/v1/sync', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }).then((r) => r.json());
        if (res.error) toast('Sync error: ' + res.error);
        else { toast(`Synced ${res.synced_orders || 0} envelopes.`, 'ok'); await loadAll(); }
      } catch (e) { toast('Sync failed: ' + e.message); }
      finally { btn.disabled = false; ldr.classList.add('hidden'); }
    }

    async function startBulkConvert() {
      try {
        await fetch('/api/v1/convert/start', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ resource_profile: 'balanced' }) });
        toast('Started balanced (50/20 cap) PDF → Markdown conversion.', 'gold');
      } catch (e) { toast('Convert failed: ' + e.message); }
    }
    async function stopBulkConvert() {
      await fetch('/api/v1/convert/stop', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
      document.getElementById('convLoader').classList.add('hidden');
      toast('Conversion paused cleanly.');
    }

    async function runEnrichNow() {
      toast('Re-parsing EFM clerk notes & word-boundary summaries…');
      try {
        const res = await fetch('/api/v1/enrich', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }).then((r) => r.json());
        toast(`Updated ${res.orders_updated || 0} envelopes & ${res.docs_updated || 0} document summaries.`, 'ok');
        await loadAll();
      } catch (e) { toast('Enrich failed: ' + e.message); }
    }

    function applySetupModal(summary) {
      const modal = document.getElementById('setupModal');
      const params = new URLSearchParams(location.search);
      const setupParam = params.get('setup');
      const accts = (summary && summary.accounts) || [];
      const badAcct = accts.find((a) => a.auth_state === 'credentials_invalid');
      const needs = !!(summary && summary.account_setup_required) || !!badAcct || setupParam === 'reauth' || setupParam === 'account';
      const badge = document.getElementById('setupBadge');
      const alertBox = document.getElementById('reauthAlert');
      if (badAcct || setupParam === 'reauth') {
        badge.textContent = 'CREDENTIALS FAILED — RE-AUTH REQUIRED';
        badge.className = 'badge err';
        alertBox.textContent = (badAcct && badAcct.last_auth_error) || 'Please verify or update your One Legal password.';
        alertBox.classList.remove('hidden');
      } else {
        badge.textContent = 'ACCOUNT ACCESS SETUP REQUIRED';
        badge.className = 'badge warn';
        alertBox.classList.add('hidden');
      }
      modal.classList.toggle('hidden', !needs);
      document.body.classList.toggle('modal-locked', needs);
    }

    async function submitModalAccount(ev) {
      ev.preventDefault();
      const btn = document.getElementById('mSubmitBtn');
      const ldr = document.getElementById('modalLoader');
      const st = document.getElementById('modalStatus');
      btn.disabled = true; ldr.classList.remove('hidden'); st.classList.add('hidden');
      try {
        const res = await fetch('/api/v1/accounts', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            account: document.getElementById('mAlias').value.trim(),
            email: document.getElementById('mEmail').value.trim(),
            password: document.getElementById('mPassword').value,
            verify_login: !!document.getElementById('mVerify').checked,
            draft_only_mode: !!document.getElementById('mDraftOnly').checked,
          }),
        }).then((r) => r.json());
        if (res.error) throw new Error(res.error);
        st.className = 'status-box ok'; st.textContent = 'Account saved & encrypted locally!'; st.classList.remove('hidden');
        document.getElementById('mPassword').value = '';
        history.replaceState({}, '', '/');
        await loadAll();
      } catch (e) {
        st.className = 'status-box err'; st.textContent = e.message; st.classList.remove('hidden');
      } finally { btn.disabled = false; ldr.classList.add('hidden'); }
    }

    async function addAccount(ev) {
      ev.preventDefault();
      const msg = document.getElementById('accMsg');
      msg.textContent = 'Encrypting & saving…';
      try {
        const res = await fetch('/api/v1/accounts', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            account: document.getElementById('accAlias').value.trim(),
            email: document.getElementById('accEmail').value.trim(),
            password: document.getElementById('accPassword').value,
            verify_login: false,
          }),
        }).then((r) => r.json());
        if (res.error) throw new Error(res.error);
        document.getElementById('accPassword').value = '';
        msg.textContent = 'Saved ✓';
        await loadAll();
      } catch (e) { msg.textContent = 'Error: ' + e.message; }
    }

    // ─── Initial Data Hydration ───
    async function loadAll() {
      const [sum, ord, mat, evs, host] = await Promise.all([
        fetch('/api/v1/summary').then((r) => r.json()).catch(() => null),
        fetch('/api/v1/orders?limit=1000').then((r) => r.json()).catch(() => ({ orders: [] })),
        fetch('/api/v1/matters?limit=100').then((r) => r.json()).catch(() => ({ matters: [] })),
        fetch('/api/v1/events?limit=100').then((r) => r.json()).catch(() => ({ events: [] })),
        fetch('/api/v1/hosting').then((r) => r.json()).catch(() => null),
      ]);
      STATE.summary = sum;
      applySetupModal(sum);
      if (host) applyHostingUi(host);

      STATE.orders = (ord && ord.orders) || [];
      STATE.orderIndex = {};
      STATE.docIndex = {};
      STATE.orders.forEach((o) => {
        const oid = String(o.order_id);
        STATE.orderIndex[oid] = o;
        [...(o.filed_documents || []), ...(o.returned_documents || [])].forEach((d) => {
          STATE.docIndex[String(d.doc_id)] = { doc: d, order: o, orderId: oid };
        });
      });

      // Default select first envelope cleanly on initial load (shows Manifest View B immediately!)
      if (!STATE.selectedOrderId && STATE.orders.length) {
        const first = getFilteredOrders()[0] || STATE.orders[0];
        STATE.selectedOrderId = String(first.order_id);
        STATE.expandedOrders.add(STATE.selectedOrderId);
        const c = buildEnvelopeContents(first);
        if (c.allManifestRows.length) STATE.activeDocId = String(c.allManifestRows[0].primary.doc_id);
        ensureOrderBundle(STATE.selectedOrderId);
      }

      renderTopChrome();
      renderOrders();
      applyLayout();
      renderStage();
      renderInspector();
      if (STATE.prefs.docketMode === 'table') renderAllEnvelopesTable();
      if (STATE.activeTab === 'clerknotes') renderClerkNotesTab();

      // Secondary tables
      const mb = document.getElementById('mattersBody');
      const matters = (mat && mat.matters) || [];
      mb.innerHTML = matters.length ? matters.map((m) => `<tr>
        <td class="mono">${esc(m.matter_number || m.matterNumber || '—')}</td>
        <td class="mono">${esc(m.case_number || m.caseNumber || '—')}</td>
        <td>${esc(m.case_name || m.matter_name || m.name || '—')}</td>
        <td>${esc(m.court || '—')}</td>
        <td><span class="badge info">${esc(m.status || 'Active')}</span></td>
      </tr>`).join('') : '<tr><td colspan="5" class="muted" style="text-align:center;padding:1.2rem;">No matters synced yet.</td></tr>';

      const eb = document.getElementById('eventsBody');
      const events = (evs && evs.events) || [];
      eb.innerHTML = events.length ? events.map((e) => `<tr>
        <td class="mono">${esc(e.created_at || '—')}</td>
        <td><span class="badge ${e.severity === 'urgent' ? 'err' : 'info'}">${esc(e.severity || 'info')}</span></td>
        <td class="mono">#${esc(e.order_id || '—')}</td>
        <td class="mono">${esc(e.case_number || '—')}</td>
        <td>${esc(e.summary || e.message || '—')}</td>
      </tr>`).join('') : '<tr><td colspan="5" class="muted" style="text-align:center;padding:1.2rem;">No watch alerts recorded yet.</td></tr>';

      if (sum) {
        document.getElementById('accountsJson').textContent = JSON.stringify({
          accounts: sum.accounts || [],
          policy: sum.policy || {},
          vault_stats: sum.vault_stats || {},
          ecosystem: sum.ecosystem || {},
        }, null, 2);
      }
      loadHeartbeatAndModels();
    }

    // ─── Persistent Real-Time SSE Bus (/api/v1/stream) ───
    function connectSse() {
      const badge = document.getElementById('sseBadge');
      const lbl = document.getElementById('sseLabel');
      try {
        const es = new EventSource('/api/v1/stream');
        STATE.sse = es;
        es.onopen = () => { badge.classList.remove('reconnecting'); lbl.textContent = 'Live'; };
        es.onerror = () => { badge.classList.add('reconnecting'); lbl.textContent = 'Retry'; };
        es.onmessage = (ev) => {
          try {
            const msg = JSON.parse(ev.data);
            if (msg.type === 'heartbeat' && msg.heartbeat) {
              applyHeartbeatBadge(msg.heartbeat);
            } else if (msg.type === 'convert_progress' && msg.state) {
              applyConvertProgress(msg.state);
              if (msg.state.status === 'completed' || msg.state.status === 'cancelled') loadAll();
            } else if (msg.type === 'docket_updated') {
              toast(msg.message || 'Docket updated live.', 'ok');
              loadAll();
            } else if (msg.type === 'summary_updated' && msg.doc_id) {
              const entry = STATE.docIndex[String(msg.doc_id)];
              if (entry) {
                entry.doc.summary_text = msg.summary_text;
                entry.doc.summary_source = msg.summary_source;
                renderInspector();
                if (STATE.stageMode === 'manifest') renderManifestPane();
              }
            }
          } catch (_) {}
        };
      } catch (_) {}
    }

    function syncSanctuaryDocumentLocale() {
      try {
        const prefs = Array.isArray(navigator.languages) && navigator.languages.length ? navigator.languages : [navigator.language || 'en'];
        const raw = String(prefs[0] || 'en').trim().replace(/_/g, '-');
        let base = raw.toLowerCase().split('-')[0] || 'en';
        if (typeof Intl !== 'undefined' && typeof Intl.Locale === 'function') {
          try { base = String((new Intl.Locale(raw)).language || base).toLowerCase(); } catch (_) {}
        }
        document.documentElement.lang = base;
        document.documentElement.dir = base === 'ar' ? 'rtl' : 'ltr';
      } catch (_) {}
    }

    syncSanctuaryDocumentLocale();
    window.addEventListener('resize', applyLayout);
    initResizers();
    applyLayout();
    loadAll();
    connectSse();
  </script>
  __INSTALL_WIDGET__
</body>
</html>
"""
    return (
        template
        .replace("__LOGO_IMG__", dock_logo_img)
        .replace("__MODAL_LOGO_IMG__", modal_logo_img)
        .replace("__CRYPTO_DESC__", c_desc)
        .replace("__CANONICAL_URL__", c_url)
        .replace("__VERSION__", ver)
        .replace("__INSTALL_WIDGET__", install_widget)
    )
