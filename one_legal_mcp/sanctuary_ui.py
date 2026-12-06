"""Roshi's One Legal MCP · Court Clerk Sanctuary Web UI renderer.

Follows modern web platform semantics:
  - Content-first layout: compact sticky header + collapsible Hosting/LAN disclosure
  - Native `<details>` / `<summary>` filing timeline accordions (no headings inside `<summary>`,
    smooth `::details-content` transitions, rotated chevron next to title, `Ctrl+F` searchable,
    non-exclusive, synced Expand/Collapse All with `aria-expanded`) + Compact Docket Table toggle
  - Native `<dialog closedby="any">` Document Inspector with Safari pointer fallback,
    `overscroll-behavior: contain` scroll containment, `dialog[open]` display scoping, and
    single-row `aria-selected` tabs (Formatted MD | Raw MD | PDF | Split PDF+MD | PNG Pages | Boxes)
  - Real-time persistent SSE (`/api/v1/stream`) live status indicator + toast updates
  - Real-time NDJSON streaming fuzzy AI search (`/api/v1/decisions/search/stream`) pairing
    query expansion + calibrated Decision Model + deep local LLM contradiction synthesis
  - Zen Mokugyo & Mallet loader for every noticeable async operation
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
    logo_img = (
        f'<img src="{logo_uri}" alt="Roshi One Legal MCP" width="42" height="42" style="width:42px;height:42px;object-fit:contain;flex-shrink:0;">'
        if logo_uri
        else ""
    )
    modal_logo_img = (
        f'<img src="{logo_uri}" alt="Roshi One Legal MCP" width="60" height="60" style="width:60px;height:60px;object-fit:contain;flex-shrink:0;">'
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
      --panel: #0e192b;
      --panel-elev: #122137;
      --surface-deep: #070e19;
      --border: rgba(56, 189, 248, 0.2);
      --border-strong: rgba(56, 189, 248, 0.42);
      --gold: #d4a853;
      --gold-soft: #f0d08a;
      --cyan: #38bdf8;
      --green: #34d399;
      --red: #f87171;
      --orange: #fb923c;
      --amber: #fbbf24;
      --text: #eef4fb;
      --muted: #98aec8;
      --muted-dim: #6f86a3;
      --mono: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    }
    * { box-sizing: border-box; }
    html { scroll-behavior: smooth; }
    body {
      margin: 0;
      font-family: Inter, system-ui, -apple-system, Segoe UI, sans-serif;
      background:
        radial-gradient(circle at 8% -4%, rgba(56,189,248,.13), transparent 34rem),
        radial-gradient(circle at 92% 4%, rgba(212,168,83,.11), transparent 32rem),
        var(--bg);
      color: var(--text);
      min-height: 100vh;
      line-height: 1.45;
    }
    body.modal-locked { overflow: hidden; }
    a { color: var(--cyan); }
    code { font-family: var(--mono); font-size: 0.85em; }
    .hidden { display: none !important; }
    .muted { color: var(--muted); }
    .sr-only { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0,0,0,0); white-space: nowrap; }

    /* Compact Sticky Header */
    header.top-bar {
      position: sticky; top: 0; z-index: 30;
      backdrop-filter: blur(14px);
      background: rgba(8, 16, 28, 0.92);
      border-bottom: 1px solid var(--border);
      padding: 0.55rem 1.25rem;
      display: flex; align-items: center; justify-content: space-between; gap: 0.85rem;
    }
    .brand { display: flex; align-items: center; gap: 0.7rem; min-width: 0; flex-shrink: 0; }
    .brand-title { margin: 0; font-size: 1.02rem; font-weight: 700; color: var(--gold-soft); white-space: nowrap; }
    .brand-sub { color: var(--muted); font-size: 0.72rem; white-space: nowrap; display: block; }

    /* Single-row accessible navigation tabs with border-block-end indicator */
    .main-nav {
      display: flex; align-items: center; gap: 0.25rem;
      overflow-x: auto; flex-wrap: nowrap; scrollbar-width: none;
      scroll-snap-type: inline proximity;
    }
    .main-nav::-webkit-scrollbar { display: none; }
    .nav-tab {
      position: relative; flex: none; scroll-snap-align: start;
      background: transparent; border: 1px solid transparent;
      color: var(--muted); padding: 0.44rem 0.78rem; border-radius: 8px;
      cursor: pointer; font-weight: 600; font-size: 0.83rem; white-space: nowrap;
      transition: color .15s, background .15s;
    }
    .nav-tab:hover { color: var(--text); background: rgba(56,189,248,.1); }
    .nav-tab[aria-selected="true"], .nav-tab.active {
      color: var(--text); background: rgba(56,189,248,.12);
    }
    .nav-tab[aria-selected="true"]::after, .nav-tab.active::after {
      content: ""; position: absolute; inset: auto 0.4rem -2px;
      border-block-end: 3px solid var(--cyan); border-radius: 3px;
    }

    .header-status { display: flex; align-items: center; gap: 0.4rem; flex-shrink: 0; }
    .sse-pill {
      display: inline-flex; align-items: center; gap: 0.35rem;
      font-size: 0.7rem; font-weight: 700; padding: 0.18rem 0.55rem;
      border-radius: 999px; border: 1px solid rgba(52,211,153,.38);
      background: rgba(52,211,153,.09); color: var(--green);
      letter-spacing: .03em; text-transform: uppercase;
    }
    .sse-pill.reconnecting { border-color: rgba(251,191,36,.45); background: rgba(251,191,36,.1); color: var(--amber); }
    .sse-dot { width: 7px; height: 7px; border-radius: 50%; background: currentColor; animation: livePulse 2.2s ease-in-out infinite; }
    @keyframes livePulse { 0%, 100% { opacity: 1; transform: scale(1); } 50% { opacity: .4; transform: scale(.82); } }

    main { max-width: 1380px; margin: 0 auto; padding: 1.05rem 1.25rem 2.5rem; }
    body.modal-locked main, body.modal-locked header { filter: blur(6px); pointer-events: none; user-select: none; }

    /* Compact KPI Strip */
    .kpis {
      display: grid; grid-template-columns: repeat(auto-fit, minmax(175px, 1fr));
      gap: 0.7rem; margin-bottom: 0.9rem;
    }
    .kpi {
      background: linear-gradient(180deg, rgba(16,29,49,.95), rgba(11,22,38,.95));
      border: 1px solid var(--border); border-radius: 12px; padding: 0.72rem 0.95rem;
      cursor: default; transition: border-color .15s;
    }
    .kpi.clickable { cursor: pointer; }
    .kpi.clickable:hover { border-color: var(--cyan); }
    .kpi .label { font-size: 0.69rem; text-transform: uppercase; letter-spacing: .06em; color: var(--muted); font-weight: 600; }
    .kpi .val { font-size: 1.42rem; font-weight: 700; color: var(--gold-soft); margin-top: 0.14rem; line-height: 1.15; }
    .kpi .sub { font-size: 0.72rem; color: var(--muted); margin-top: 0.14rem; }

    /* Collapsible Hosting & Intranet Drawer (content-first: closed by default!) */
    details.hosting-disclosure {
      margin-bottom: 0.85rem;
      border-radius: 12px;
      border: 1px solid var(--border);
      background: rgba(14, 25, 43, 0.85);
    }
    details.hosting-disclosure.intranet-on { border-color: rgba(56,189,248,.55); }
    details.hosting-disclosure > summary {
      list-style: none; display: flex; align-items: center; gap: 0.55rem; flex-wrap: wrap;
      padding: 0.48rem 0.9rem; cursor: pointer; font-size: 0.8rem; color: var(--muted);
    }
    details.hosting-disclosure > summary::-webkit-details-marker { display: none; }
    details.hosting-disclosure > summary::before {
      content: "▾"; display: inline-block; color: var(--cyan); font-size: 0.85rem;
      rotate: -90deg; flex-shrink: 0;
    }
    details.hosting-disclosure[open] > summary::before { rotate: 0deg; }
    .hosting-body { padding: 0.25rem 0.95rem 0.9rem; border-top: 1px solid rgba(56,189,248,.12); }
    .hosting-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 0.65rem; margin-top: 0.6rem; }
    .hosting-box {
      background: rgba(6, 13, 24, 0.78); border: 1px solid var(--border);
      border-radius: 10px; padding: 0.65rem 0.8rem; font-size: 0.79rem;
    }
    .hosting-box strong { display: block; color: var(--cyan); font-size: 0.7rem; text-transform: uppercase; letter-spacing: .05em; margin-bottom: 0.28rem; }
    .hosting-urls { display: flex; flex-direction: column; gap: 0.2rem; font-family: var(--mono); font-size: 0.76rem; }

    /* Panels & Controls */
    .panel {
      background: var(--panel); border: 1px solid var(--border);
      border-radius: 14px; padding: 1.05rem 1.15rem; margin-bottom: 1rem;
    }
    .panel-head {
      display: flex; align-items: center; justify-content: space-between;
      gap: 0.75rem; flex-wrap: wrap; margin-bottom: 0.85rem;
    }
    .panel-head h2 { margin: 0; font-size: 1.08rem; color: var(--gold-soft); display: flex; align-items: center; gap: 0.5rem; }
    .btn {
      background: linear-gradient(135deg, #0e7490, #0284c7);
      border: 1px solid var(--cyan); color: #fff;
      padding: 0.44rem 0.88rem; border-radius: 8px;
      cursor: pointer; font-weight: 600; font-size: 0.82rem;
      display: inline-flex; align-items: center; gap: 0.35rem; text-decoration: none;
      white-space: nowrap; transition: filter .14s, border-color .14s, background .14s;
    }
    .btn:hover:not(:disabled) { filter: brightness(1.08); }
    .btn:disabled { opacity: 0.52; cursor: not-allowed; }
    .btn-gold { background: linear-gradient(135deg, #9a6d1c, #d4a853); border-color: var(--gold-soft); color: #08101c; }
    .btn-ghost { background: rgba(56,189,248,.07); border: 1px solid var(--border); color: var(--text); }
    .btn-ghost:hover:not(:disabled) { border-color: var(--cyan); background: rgba(56,189,248,.14); }
    .btn-sm { padding: 0.26rem 0.58rem; font-size: 0.74rem; border-radius: 6px; }
    .btn-xs { padding: 0.18rem 0.46rem; font-size: 0.7rem; border-radius: 5px; }
    .btn-danger { color: var(--red); border-color: rgba(248,113,113,.45); background: rgba(248,113,113,.08); }
    .btn-gold-ghost { color: var(--gold-soft); border-color: rgba(212,168,83,.45); background: rgba(212,168,83,.1); }
    .btn-gold-ghost:hover:not(:disabled) { border-color: var(--gold-soft); background: rgba(212,168,83,.19); }

    .badge {
      display: inline-flex; align-items: center; gap: 0.26rem;
      padding: 0.16rem 0.52rem; border-radius: 999px;
      font-size: 0.7rem; font-weight: 700; border: 1px solid var(--border);
      white-space: nowrap; line-height: 1.3;
    }
    .badge.ok { color: var(--green); border-color: rgba(52,211,153,.42); background: rgba(52,211,153,.1); }
    .badge.err { color: var(--red); border-color: rgba(248,113,113,.48); background: rgba(248,113,113,.12); }
    .badge.partial { color: var(--orange); border-color: rgba(251,146,60,.55); background: rgba(251,146,60,.15); }
    .badge.warn { color: var(--amber); border-color: rgba(251,191,36,.48); background: rgba(251,191,36,.12); }
    .badge.info { color: var(--cyan); border-color: rgba(56,189,248,.42); background: rgba(56,189,248,.11); }
    .badge.gold { color: var(--gold-soft); border-color: rgba(212,168,83,.5); background: rgba(212,168,83,.12); }
    .badge.form-code {
      font-family: var(--mono); font-size: 0.67rem; color: #dbeafe;
      border-color: rgba(96,165,250,.45); background: rgba(59,130,246,.16);
      padding: 0.1rem 0.42rem;
    }

    input.search, input.field, select.field, textarea.field {
      width: 100%; padding: 0.54rem 0.8rem; border-radius: 9px;
      border: 1px solid var(--border); background: #07101e; color: var(--text);
      font-size: 0.88rem; font-family: inherit;
    }
    input.search:focus, input.field:focus, select.field:focus, textarea.field:focus {
      outline: 2px solid rgba(56,189,248,.5); outline-offset: 1px; border-color: var(--cyan);
    }

    /* Docket Toolbar */
    .docket-toolbar {
      display: flex; gap: 0.55rem; flex-wrap: wrap; align-items: center; margin-bottom: 0.65rem;
    }
    .search-wrap { position: relative; flex: 1 1 320px; min-width: 220px; }
    .search-wrap input { padding-left: 2.1rem; }
    .search-wrap .search-ico {
      position: absolute; left: 0.72rem; top: 50%; transform: translateY(-50%);
      color: var(--muted-dim); font-size: 0.9rem; pointer-events: none;
    }
    .segmented {
      display: inline-flex; border: 1px solid var(--border); border-radius: 8px; overflow: hidden;
      background: #07101e;
    }
    .segmented button {
      border: none; background: transparent; color: var(--muted);
      padding: 0.42rem 0.72rem; font-size: 0.78rem; font-weight: 600; cursor: pointer;
    }
    .segmented button[aria-pressed="true"] { background: rgba(56,189,248,.2); color: var(--text); }

    .filter-row {
      display: flex; gap: 0.36rem; flex-wrap: wrap; align-items: center;
      margin-bottom: 0.55rem;
    }
    .filter-lbl { font-size: 0.7rem; text-transform: uppercase; letter-spacing: .06em; color: var(--muted-dim); margin-right: 0.25rem; font-weight: 700; }
    .pill-btn {
      background: rgba(7, 16, 30, 0.92); border: 1px solid var(--border); color: var(--muted);
      padding: 0.26rem 0.66rem; border-radius: 999px; cursor: pointer;
      font-size: 0.75rem; font-weight: 600; transition: all .13s;
    }
    .pill-btn:hover { color: var(--text); border-color: var(--cyan); }
    .pill-btn.active { color: var(--text); border-color: var(--cyan); background: rgba(56,189,248,.18); }
    .pill-btn.active.amber { border-color: var(--amber); background: rgba(251,191,36,.16); color: #fde68a; }
    .pill-btn.active.red { border-color: var(--red); background: rgba(248,113,113,.16); color: #fecaca; }
    .pill-btn.active.orange { border-color: var(--orange); background: rgba(251,146,60,.18); color: #fed7aa; }
    .pill-btn .cnt { opacity: 0.72; font-weight: 500; margin-left: 0.2rem; }
    .result-bar {
      display: flex; justify-content: space-between; align-items: center; gap: 0.6rem; flex-wrap: wrap;
      font-size: 0.78rem; color: var(--muted); padding: 0.2rem 0 0.65rem;
      border-bottom: 1px solid rgba(255,255,255,.06); margin-bottom: 0.8rem;
    }

    /* Month Divider + Chronological Filing Accordion Cards */
    .month-group-label {
      font-size: 0.72rem; font-weight: 700; text-transform: uppercase; letter-spacing: .09em;
      color: var(--gold); margin: 1.05rem 0 0.45rem; padding-left: 0.2rem;
      display: flex; align-items: center; gap: 0.55rem;
    }
    .month-group-label::after { content: ""; flex: 1; height: 1px; background: linear-gradient(90deg, rgba(212,168,83,.35), transparent); }
    .month-group-label:first-child { margin-top: 0; }

    .timeline-list { display: grid; gap: 0.62rem; }
    details.filing-card {
      background: linear-gradient(180deg, #101e33 0%, #0b1627 100%);
      border: 1px solid var(--border);
      border-left: 4px solid var(--green);
      border-radius: 12px;
      transition: border-color .15s, box-shadow .15s;
    }
    details.filing-card.st-rejected { border-left-color: var(--red); }
    details.filing-card.st-partial { border-left-color: var(--orange); }
    details.filing-card.st-warn { border-left-color: var(--amber); }
    details.filing-card.st-info { border-left-color: var(--cyan); }
    details.filing-card[open] {
      border-color: var(--border-strong);
      box-shadow: 0 10px 30px rgba(0, 0, 0, 0.34);
    }
    details.filing-card > summary {
      list-style: none; cursor: pointer; padding: 0.78rem 0.98rem;
      display: grid; grid-template-columns: 18px 1fr auto; gap: 0.6rem; align-items: start;
    }
    details.filing-card > summary::-webkit-details-marker { display: none; }
    details.filing-card > summary:hover { background: rgba(56,189,248,.04); border-radius: 10px; }
    details.filing-card > summary::before {
      content: "▾"; color: var(--cyan); font-size: 0.95rem; line-height: 1.35;
      display: inline-block; rotate: -90deg; text-align: center;
    }
    details.filing-card[open] > summary::before { rotate: 0deg; }
    @media (prefers-reduced-motion: no-preference) {
      details > summary::before { transition: rotate 0.18s ease; }
      details.filing-card::details-content {
        interpolate-size: allow-keywords;
        overflow: clip;
        contain: layout;
        transition: block-size 0.24s ease, content-visibility 0.24s ease;
        transition-behavior: allow-discrete;
      }
      details.filing-card:not([open])::details-content { block-size: 0; }
    }

    .fc-main { min-width: 0; display: grid; gap: 0.28rem; }
    .fc-headline-row { display: flex; align-items: center; gap: 0.45rem; flex-wrap: wrap; }
    .fc-headline { font-size: 0.95rem; font-weight: 700; color: var(--text); letter-spacing: -.005em; }
    .fc-meta-row {
      display: flex; align-items: center; gap: 0.5rem; flex-wrap: wrap;
      font-size: 0.76rem; color: var(--muted);
    }
    .fc-meta-row .sep { opacity: 0.35; }
    .fc-dates {
      text-align: right; font-size: 0.76rem; color: var(--muted); white-space: nowrap;
      display: grid; gap: 0.16rem;
    }
    .fc-dates .dval { color: var(--text); font-weight: 600; }
    .fc-dates .dlbl { color: var(--muted-dim); font-size: 0.68rem; text-transform: uppercase; letter-spacing: .04em; margin-right: 4px; }
    .fc-note-preview {
      margin-top: 0.14rem; padding: 0.32rem 0.6rem; border-radius: 7px;
      font-size: 0.77rem; line-height: 1.38;
      background: rgba(251,191,36,.08); border: 1px solid rgba(251,191,36,.32); color: #fde68a;
      overflow: hidden; text-overflow: ellipsis; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical;
    }
    .fc-note-preview.reject {
      background: rgba(248,113,113,.09); border-color: rgba(248,113,113,.38); color: #fecaca;
    }
    .fc-sub-preview {
      font-size: 0.75rem; color: #bae6fd; opacity: 0.88;
      overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 100%;
    }

    .fc-body {
      padding: 0.75rem 1.05rem 1rem 2.15rem;
      border-top: 1px solid rgba(56,189,248,.13);
      display: grid; gap: 0.85rem;
      background: rgba(6, 12, 22, 0.38);
      border-radius: 0 0 12px 12px;
    }
    .efm-callout {
      border-radius: 10px; padding: 0.72rem 0.9rem;
      border: 1px solid rgba(251,191,36,.4);
      background: rgba(251,191,36,.07);
      display: grid; gap: 0.42rem; font-size: 0.81rem;
    }
    .efm-callout.reject {
      border-color: rgba(248,113,113,.48); background: rgba(248,113,113,.08);
    }
    .efm-callout-head {
      display: flex; align-items: center; justify-content: space-between; gap: 0.5rem; flex-wrap: wrap;
      font-size: 0.73rem; font-weight: 700; text-transform: uppercase; letter-spacing: .05em;
      color: var(--amber);
    }
    .efm-callout.reject .efm-callout-head { color: #fca5a5; }
    .efm-reason-list { margin: 0; padding-left: 1.15rem; display: grid; gap: 0.25rem; color: var(--text); }
    .efm-sub-box {
      border-radius: 8px; padding: 0.5rem 0.75rem;
      background: rgba(56,189,248,.07); border: 1px solid rgba(56,189,248,.24);
      font-size: 0.79rem; color: #dbeafe;
    }

    .doc-columns { display: grid; grid-template-columns: 1fr 1fr; gap: 0.85rem; }
    @media (max-width: 920px) {
      .doc-columns { grid-template-columns: 1fr; }
      details.filing-card > summary { grid-template-columns: 16px 1fr; }
      .fc-dates { text-align: left; grid-column: 2; display: flex; gap: 0.8rem; flex-wrap: wrap; }
      .fc-body { padding-left: 0.95rem; }
    }
    .doc-col-title {
      font-size: 0.71rem; font-weight: 700; text-transform: uppercase; letter-spacing: .06em;
      color: var(--cyan); margin: 0 0 0.45rem; display: flex; align-items: center; justify-content: space-between;
    }
    .doc-col-title.returned { color: var(--gold-soft); }
    .doc-cards { display: grid; gap: 0.5rem; }
    .doc-card {
      background: rgba(12, 22, 38, 0.92); border: 1px solid rgba(56,189,248,.16);
      border-radius: 10px; padding: 0.62rem 0.78rem; display: grid; gap: 0.34rem;
      transition: border-color .14s;
    }
    .doc-card:hover { border-color: rgba(56,189,248,.42); }
    .doc-card.is-rejected { border-color: rgba(248,113,113,.38); background: rgba(45,16,24,.35); }
    .doc-card.is-efm { border-color: rgba(212,168,83,.34); background: rgba(34,26,12,.28); }
    .doc-card-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 0.45rem; }
    .doc-card-title { font-size: 0.84rem; font-weight: 650; color: var(--text); line-height: 1.3; }
    .doc-card-badges { display: flex; gap: 0.28rem; flex-wrap: wrap; align-items: center; flex-shrink: 0; }
    .doc-card-summary {
      font-size: 0.76rem; color: var(--muted); line-height: 1.4;
      display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden;
    }
    .doc-card-summary .sum-tag {
      font-size: 0.64rem; font-weight: 700; text-transform: uppercase; letter-spacing: .04em;
      padding: 0 4px; border-radius: 4px; margin-right: 4px;
      background: rgba(56,189,248,.14); color: var(--cyan);
    }
    .doc-card-summary .sum-tag.ai { background: rgba(212,168,83,.2); color: var(--gold-soft); }
    .doc-card-reject {
      font-size: 0.74rem; color: #fecaca;
      background: rgba(248,113,113,.1); border-left: 3px solid var(--red);
      padding: 0.25rem 0.5rem; border-radius: 4px;
    }
    .doc-card-stamp {
      font-size: 0.71rem; color: var(--gold-soft); opacity: 0.9; font-family: var(--mono);
      overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
    }
    .doc-card-actions { display: flex; gap: 0.3rem; flex-wrap: wrap; align-items: center; margin-top: 0.1rem; }

    .fc-footer {
      display: flex; gap: 0.6rem; flex-wrap: wrap; align-items: center; justify-content: space-between;
      font-size: 0.73rem; color: var(--muted-dim); padding-top: 0.35rem;
      border-top: 1px solid rgba(255,255,255,.06);
    }

    /* Compact Table View */
    .table-wrap { overflow-x: auto; }
    table { width: 100%; border-collapse: collapse; font-size: 0.83rem; }
    th, td { text-align: left; padding: 0.6rem 0.68rem; border-bottom: 1px solid rgba(255,255,255,.07); vertical-align: top; }
    th { color: var(--cyan); font-size: 0.72rem; text-transform: uppercase; letter-spacing: .05em; white-space: nowrap; }
    tr:hover td { background: rgba(56,189,248,.03); }
    .doc-list { list-style: none; margin: 0; padding: 0; display: grid; gap: 0.28rem; }
    .doc-item { font-size: 0.77rem; display: flex; align-items: baseline; gap: 0.3rem; flex-wrap: wrap; }

    /* Native <dialog> Document Inspector (Modern Web Guidance compliant!) */
    dialog.doc-dialog {
      border: 1px solid rgba(212, 168, 83, 0.45);
      border-radius: 16px;
      padding: 0;
      width: min(1320px, 96vw);
      height: min(90vh, 920px);
      max-width: 96vw;
      max-height: 92vh;
      background: linear-gradient(180deg, #0f1d32 0%, #08101c 100%);
      color: var(--text);
      box-shadow: 0 32px 100px rgba(0,0,0,.8);
    }
    dialog.doc-dialog[open] {
      display: flex; flex-direction: column; overflow: hidden;
    }
    dialog.doc-dialog:modal { overscroll-behavior: contain; }
    dialog.doc-dialog::backdrop {
      overflow: hidden;
      overscroll-behavior: contain;
      background: rgba(4, 9, 18, 0.8);
      backdrop-filter: blur(6px);
    }
    .dv-header {
      padding: 0.75rem 1.05rem; border-bottom: 1px solid var(--border);
      display: flex; align-items: flex-start; justify-content: space-between; gap: 0.8rem; flex-wrap: wrap;
      background: rgba(8, 16, 28, 0.88);
    }
    .dv-header h1 { margin: 0; font-size: 1.02rem; color: var(--gold-soft); line-height: 1.25; }
    .dv-sub { font-size: 0.75rem; color: var(--muted); margin-top: 0.2rem; display: flex; gap: 0.45rem; flex-wrap: wrap; align-items: center; }
    .dv-summary-bar {
      padding: 0.48rem 1.05rem; background: rgba(56,189,248,.06);
      border-bottom: 1px solid rgba(56,189,248,.14);
      font-size: 0.79rem; color: #dbeafe;
      display: flex; align-items: center; justify-content: space-between; gap: 0.7rem; flex-wrap: wrap;
    }
    .dv-tabs-bar {
      padding: 0.35rem 1.05rem; border-bottom: 1px solid var(--border);
      display: flex; align-items: center; justify-content: space-between; gap: 0.65rem; flex-wrap: wrap;
      background: rgba(11, 22, 38, 0.92);
    }
    .dv-tablist { display: flex; gap: 0.2rem; overflow-x: auto; flex-wrap: nowrap; scrollbar-width: none; }
    .dv-tablist::-webkit-scrollbar { display: none; }
    .dv-tab {
      position: relative; flex: none; border: none; background: transparent;
      color: var(--muted); padding: 0.38rem 0.72rem; cursor: pointer;
      font-size: 0.79rem; font-weight: 600; border-radius: 6px; white-space: nowrap;
    }
    .dv-tab:hover { color: var(--text); background: rgba(56,189,248,.09); }
    .dv-tab[aria-selected="true"] { color: var(--text); background: rgba(56,189,248,.14); }
    .dv-tab[aria-selected="true"]::after {
      content: ""; position: absolute; inset: auto 0.3rem -3px;
      border-block-end: 3px solid var(--gold); border-radius: 2px;
    }
    .dv-tools { display: flex; align-items: center; gap: 0.4rem; flex-wrap: wrap; }
    .dv-body { flex: 1; min-height: 0; overflow: hidden; display: grid; }
    .dv-pane { overflow: auto; min-height: 0; height: 100%; }
    .dv-pane-inner { padding: 1rem 1.25rem; }
    .dv-split { display: grid; grid-template-columns: 1fr 1fr; height: 100%; min-height: 0; }
    .dv-split > * { min-height: 0; overflow: auto; }
    .dv-split-left { border-right: 1px solid var(--border); }
    @media (max-width: 860px) { .dv-split { grid-template-columns: 1fr; grid-template-rows: 1fr 1fr; } }

    /* Formatted Court Markdown styling */
    .md-page-block {
      background: #07101e; border: 1px solid rgba(56,189,248,.18);
      border-radius: 10px; margin-bottom: 1rem; overflow: hidden;
    }
    .md-page-block.target-page { border-color: var(--gold); box-shadow: 0 0 0 1px rgba(212,168,83,.4); }
    .md-page-head {
      padding: 0.42rem 0.85rem; background: rgba(15, 29, 49, 0.95);
      border-bottom: 1px solid rgba(56,189,248,.14);
      display: flex; align-items: center; justify-content: space-between; gap: 0.5rem; flex-wrap: wrap;
      font-size: 0.75rem; color: var(--gold-soft); font-weight: 700;
    }
    .md-stamp-banner {
      padding: 0.36rem 0.85rem; background: rgba(212,168,83,.11);
      border-bottom: 1px solid rgba(212,168,83,.28);
      font-family: var(--mono); font-size: 0.72rem; color: var(--gold-soft);
    }
    .md-page-pre {
      margin: 0; padding: 0.78rem 1rem; font-family: var(--mono); font-size: 0.79rem;
      line-height: 1.5; white-space: pre-wrap; word-break: break-word; color: #dbeafe;
      background: transparent; border: none; border-radius: 0;
    }
    .cb-on {
      display: inline-block; padding: 0 3px; border-radius: 3px; font-weight: 800;
      background: rgba(52,211,153,.22); color: #6ee7b7; border: 1px solid rgba(52,211,153,.5);
    }
    .cb-off { color: #64748b; }
    .ln-num { color: #64748b; user-select: none; margin-right: 0.35rem; }
    mark.hl { background: rgba(251,191,36,.35); color: #fef3c7; border-radius: 3px; padding: 0 2px; }
    .png-gallery { display: grid; gap: 1rem; padding: 1rem; }
    .png-card { background: #060c16; border: 1px solid var(--border); border-radius: 10px; overflow: hidden; }
    .png-card img { width: 100%; max-width: 920px; display: block; margin: 0 auto; background: #fff; }

    /* AI Fuzzy & Decisions Search */
    .pipeline-strip {
      display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
      gap: 0.55rem; margin-bottom: 0.85rem;
    }
    .pipe-step {
      background: rgba(7, 16, 30, 0.88); border: 1px solid var(--border);
      border-radius: 10px; padding: 0.55rem 0.78rem; font-size: 0.77rem;
      display: grid; gap: 0.16rem;
    }
    .pipe-step.active { border-color: var(--cyan); background: rgba(56,189,248,.11); }
    .pipe-step.done { border-color: rgba(52,211,153,.5); background: rgba(52,211,153,.07); }
    .pipe-step .ps-title { font-size: 0.69rem; font-weight: 700; text-transform: uppercase; letter-spacing: .05em; color: var(--gold-soft); }
    .prompt-chips { display: flex; gap: 0.38rem; flex-wrap: wrap; margin-bottom: 0.7rem; }
    .prompt-chip {
      background: rgba(212,168,83,.09); border: 1px solid rgba(212,168,83,.32);
      color: #f3e0b0; padding: 0.25rem 0.62rem; border-radius: 999px;
      font-size: 0.74rem; cursor: pointer; transition: background .13s, border-color .13s;
    }
    .prompt-chip:hover { background: rgba(212,168,83,.2); border-color: var(--gold-soft); }
    .exp-chips { display: flex; gap: 0.3rem; flex-wrap: wrap; align-items: center; margin: 0.4rem 0 0.7rem; font-size: 0.72rem; }
    .exp-chip { padding: 0.12rem 0.48rem; border-radius: 999px; font-family: var(--mono); font-size: 0.7rem; }
    .exp-chip.base { background: rgba(212,168,83,.18); color: var(--gold-soft); border: 1px solid rgba(212,168,83,.45); }
    .exp-chip.syn { background: rgba(56,189,248,.13); color: #bae6fd; border: 1px solid rgba(56,189,248,.32); }
    .prog-track { width: 100%; height: 6px; border-radius: 999px; background: rgba(255,255,255,.08); overflow: hidden; margin-top: 0.35rem; }
    .prog-fill { height: 100%; width: 0%; background: linear-gradient(90deg, var(--cyan), var(--gold)); transition: width .2s ease; }

    .synthesis-card {
      background: linear-gradient(135deg, rgba(16,32,56,.96), rgba(20,28,44,.96));
      border: 1px solid rgba(212,168,83,.55); border-radius: 12px;
      padding: 0.9rem 1.05rem; margin-bottom: 0.9rem; display: grid; gap: 0.55rem;
    }
    .hit-card {
      border: 1px solid var(--border); border-radius: 11px;
      padding: 0.78rem 0.95rem; background: rgba(11, 22, 38, 0.88);
      display: grid; gap: 0.36rem; animation: hitIn .18s ease-out;
    }
    .hit-card.strong { border-left: 4px solid var(--green); }
    .hit-card.uncertain { border-left: 4px solid var(--amber); }
    .hit-card.fts { border-left: 4px solid var(--cyan); }
    @keyframes hitIn { from { opacity: 0; transform: translateY(4px); } to { opacity: 1; transform: none; } }
    .conf-bar { width: 82px; height: 6px; border-radius: 999px; background: rgba(255,255,255,.1); overflow: hidden; display: inline-block; vertical-align: middle; }
    .conf-bar > span { display: block; height: 100%; background: var(--green); }
    .conf-bar.warn > span { background: var(--amber); }
    .hit-quote {
      margin: 0.15rem 0; padding: 0.38rem 0.68rem; border-left: 3px solid var(--gold);
      background: rgba(212,168,83,.08); border-radius: 0 6px 6px 0; font-size: 0.82rem; color: #fef3c7;
    }
    .hit-snippet {
      font-family: var(--mono); font-size: 0.75rem; color: var(--muted);
      background: rgba(6,12,22,.65); padding: 0.42rem 0.62rem; border-radius: 7px;
      line-height: 1.45; white-space: pre-wrap; word-break: break-word;
    }
    .model-guide-card {
      border: 1px dashed rgba(212,168,83,.45); border-radius: 12px;
      padding: 0.85rem 1rem; background: rgba(212,168,83,.05);
      font-size: 0.8rem; margin-bottom: 0.85rem; display: grid; gap: 0.45rem;
    }

    /* Status & Mokugyo Loader */
    .status-box {
      padding: 0.62rem 0.88rem; border-radius: 9px; font-size: 0.83rem;
      background: rgba(56,189,248,.1); border: 1px solid var(--border); color: var(--text);
      margin-bottom: 0.75rem;
    }
    .status-box.err { background: rgba(248,113,113,.12); border-color: rgba(248,113,113,.45); color: #fecaca; }
    .status-box.ok { background: rgba(52,211,153,.12); border-color: rgba(52,211,153,.45); color: #a7f3d0; }
    pre {
      background: #060c16; border: 1px solid var(--border); border-radius: 10px;
      padding: 0.8rem 0.95rem; overflow-x: auto; font-size: 0.79rem; color: #c7ebff;
    }
    .mokugyo-loader {
      display: flex; align-items: center; gap: 0.75rem; padding: 0.55rem 0.9rem;
      border-radius: 12px; background: rgba(8, 16, 28, 0.92);
      border: 1px solid rgba(212, 168, 83, 0.4); margin-bottom: 0.75rem;
    }
    .mokugyo-stage { position: relative; width: 44px; height: 36px; flex-shrink: 0; }
    .mokugyo-drum { position: absolute; bottom: 0; left: 4px; width: 34px; height: 26px; object-fit: contain; animation: mkResonate 1.15s ease-in-out infinite; }
    .mokugyo-mallet { position: absolute; top: -4px; right: -2px; width: 30px; height: 24px; object-fit: contain; transform-origin: 85% 65%; animation: mkStrike 1.15s ease-in-out infinite; }
    .mokugyo-ripple { position: absolute; top: 6px; left: 9px; width: 22px; height: 22px; border-radius: 50%; border: 1.5px solid var(--gold); opacity: 0; animation: mkRipple 1.15s ease-out infinite; }
    .mokugyo-ripple.r2 { border-color: var(--cyan); animation-delay: 0.14s; }
    @keyframes mkStrike { 0%, 100% { transform: rotate(22deg); } 38% { transform: rotate(-16deg); } 52% { transform: rotate(10deg); } }
    @keyframes mkResonate { 0%, 35%, 100% { transform: scale(1); } 42% { transform: scale(1.06, 0.95); } 60% { transform: scale(0.99, 1.02); } }
    @keyframes mkRipple { 0%, 36% { transform: scale(0.4); opacity: 0; } 42% { opacity: 0.85; } 100% { transform: scale(1.85); opacity: 0; } }

    /* Non-blocking Real-Time Toast */
    #toastRegion {
      position: fixed; right: 1rem; bottom: 1rem; z-index: 90;
      display: grid; gap: 0.4rem; max-width: 360px; pointer-events: none;
    }
    .toast {
      pointer-events: auto; padding: 0.58rem 0.85rem; border-radius: 10px;
      background: rgba(11, 22, 38, 0.96); border: 1px solid rgba(56,189,248,.45);
      box-shadow: 0 12px 32px rgba(0,0,0,.55); font-size: 0.79rem; color: var(--text);
      animation: hitIn .2s ease-out;
    }
    .toast.gold { border-color: rgba(212,168,83,.6); }
    .toast.ok { border-color: rgba(52,211,153,.55); }

    /* Blocking Account Access Setup Modal (preserves exact test/setup contract) */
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
  </style>
</head>
<body>
  <!-- Blocking Account Access Setup Modal -->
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
            <input class="field" id="mEmail" type="email" placeholder="clerk@yourfirm.com" required />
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
      <div id="modalLoader" class="mokugyo-loader hidden" style="margin-top:.8rem;">
        <div class="mokugyo-stage">
          <div class="mokugyo-ripple"></div><div class="mokugyo-ripple r2"></div>
          <img class="mokugyo-drum" src="/assets/mokugyo.png" alt="Loading" />
          <img class="mokugyo-mallet" src="/assets/mokugyo-mallet.png" alt="" />
        </div>
        <span id="modalLoaderText" class="muted" style="font-size:.84rem;">Verifying with idp.onelegal.com...</span>
      </div>
      <div id="modalStatus" class="status-box hidden" style="margin-top:.75rem;"></div>
    </div>
  </div>

  <!-- Compact Sticky Header -->
  <header class="top-bar">
    <div class="brand">
      __LOGO_IMG__
      <div>
        <div class="brand-title">Roshi's One Legal</div>
        <span class="brand-sub">Court Clerk Sanctuary · v__VERSION__</span>
      </div>
    </div>

    <nav class="main-nav" aria-label="Sanctuary sections">
      <button type="button" class="nav-tab active" aria-selected="true" onclick="showTab('docket', this)">Filings &amp; Docket</button>
      <button type="button" class="nav-tab" aria-selected="false" onclick="showTab('decisions', this)">AI &amp; Decisions Search</button>
      <button type="button" class="nav-tab" aria-selected="false" onclick="showTab('clerknotes', this)">Clerk Notes <span id="navClerkCnt" class="badge warn" style="font-size:.63rem;padding:0 5px;margin-left:3px;"></span></button>
      <button type="button" class="nav-tab" aria-selected="false" onclick="showTab('matters', this)">Matters</button>
      <button type="button" class="nav-tab" aria-selected="false" onclick="showTab('events', this)">Watch Feed</button>
      <button type="button" class="nav-tab" aria-selected="false" onclick="showTab('accounts', this)">Accounts</button>
      <button type="button" class="nav-tab" aria-selected="false" onclick="showTab('connect', this)">Connect</button>
    </nav>

    <div class="header-status">
      <span id="sseBadge" class="sse-pill" title="Real-time Server-Sent Events stream"><span class="sse-dot"></span><span id="sseLabel">Live</span></span>
      <button type="button" id="headerHostingBadge" class="badge ok" style="cursor:pointer;" title="Toggle Hosting &amp; LAN controls" onclick="const d=document.getElementById('hostingCard');d.open=!d.open;">LOCAL ONLY</button>
      <button type="button" id="headerHeartbeatBadge" class="badge info" style="cursor:pointer;" title="Click to send session keep-alive pulse now" onclick="pulseHeartbeat()">Heartbeat: Active</button>
    </div>
  </header>

  <main>
    <div class="kpis" id="kpis"></div>

    <!-- Collapsible Hosting & Intranet Card (content-first: collapsed until needed) -->
    <details class="hosting-disclosure" id="hostingCard">
      <summary>
        <strong style="color:var(--gold-soft);">Hosting &amp; Intranet (LAN) Access</strong>
        <span id="hostingModeBadge" class="badge ok">LOCAL ONLY</span>
        <span id="hostingAuthBadge" class="badge">Local Loopback Only</span>
        <span id="hostingSmBadge" class="badge">Server Manager: Standalone</span>
        <span class="muted" style="margin-left:auto;font-size:.73rem;">Click to configure LAN access &amp; tokens</span>
      </summary>
      <div class="hosting-body">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:.6rem;flex-wrap:wrap;margin-top:.35rem;">
          <div id="hostingSummary" class="muted" style="font-size:.8rem;">Loading hosting status...</div>
          <div style="display:flex;gap:.4rem;flex-wrap:wrap;">
            <button type="button" id="hostingToggleBtn" class="btn btn-gold btn-sm" onclick="toggleHostingMode()">Enable Intranet (LAN)</button>
            <button type="button" class="btn btn-ghost btn-sm" onclick="rotateHostingToken()">Rotate Token</button>
            <button type="button" class="btn btn-ghost btn-sm" onclick="revealHostingToken()">Reveal Token</button>
          </div>
        </div>
        <div class="hosting-grid">
          <div class="hosting-box">
            <strong>Canonical &amp; LAN URLs</strong>
            <div class="hosting-urls" id="hostingUrls"><a href="__CANONICAL_URL__/">__CANONICAL_URL__/</a></div>
          </div>
          <div class="hosting-box">
            <strong>Authentication &amp; Token</strong>
            <div id="hostingTokenInfo" class="muted">Not configured yet</div>
            <div id="hostingTokenRevealed" class="hidden" style="margin-top:.35rem;"></div>
          </div>
          <div class="hosting-box">
            <strong>Multi-Device Connect</strong>
            <pre id="hostingConnectCmd" style="margin:0;padding:.45rem .6rem;font-size:.73rem;"></pre>
          </div>
        </div>
      </div>
    </details>

    <!-- TAB 1: Filings & Docket (Timeline Cards + Compact Table) -->
    <section id="tab-docket" class="panel">
      <div class="panel-head">
        <h2>
          <span>Court Filings &amp; Docket</span>
          <span id="docketLiveTag" class="badge info" style="font-weight:600;">Loading…</span>
        </h2>
        <div style="display:flex;gap:.42rem;flex-wrap:wrap;">
          <button type="button" class="btn btn-gold btn-sm" id="syncBtn" onclick="syncNow()">↻ Sync Live Docket</button>
          <button type="button" class="btn btn-ghost btn-sm" id="convBtn" onclick="startBulkConvert()" title="Download missing PDFs &amp; convert to auditable Markdown + FTS5 index (balanced 50/20 cap)">Download &amp; Convert → MD</button>
          <button type="button" class="btn btn-ghost btn-sm" id="enrichBtn" onclick="runEnrichNow()" title="Re-parse all EFM clerk notes, form codes &amp; extractive document summaries">Refresh Notes &amp; Summaries</button>
        </div>
      </div>

      <div id="convLoader" class="mokugyo-loader hidden">
        <div class="mokugyo-stage">
          <div class="mokugyo-ripple"></div><div class="mokugyo-ripple r2"></div>
          <img class="mokugyo-drum" src="/assets/mokugyo.png" alt="Converting" />
          <img class="mokugyo-mallet" src="/assets/mokugyo-mallet.png" alt="" />
        </div>
        <div style="flex:1;min-width:0;">
          <div id="convLoaderText" style="font-size:.82rem;">Downloading PDFs &amp; converting court filings to local Markdown…</div>
          <div class="prog-track"><div id="convProgFill" class="prog-fill"></div></div>
        </div>
        <button type="button" class="btn btn-ghost btn-sm btn-danger" onclick="stopBulkConvert()">Pause / Stop</button>
      </div>
      <div id="convStatus" class="status-box hidden"></div>

      <div id="syncLoader" class="mokugyo-loader hidden">
        <div class="mokugyo-stage">
          <div class="mokugyo-ripple"></div><div class="mokugyo-ripple r2"></div>
          <img class="mokugyo-drum" src="/assets/mokugyo.png" alt="Syncing" />
          <img class="mokugyo-mallet" src="/assets/mokugyo-mallet.png" alt="" />
        </div>
        <span class="muted" style="font-size:.84rem;">Syncing orders, court clerk messages &amp; conformed copies from One Legal…</span>
      </div>
      <div id="syncStatus" class="status-box hidden"></div>

      <div class="docket-toolbar">
        <div class="search-wrap">
          <span class="search-ico" aria-hidden="true">⌕</span>
          <input class="search" id="orderFilter" style="margin:0;max-width:none;" placeholder="Instant filter: filing title, FL-300, order #, clerk note, submitter note, stamp, txn #…" oninput="renderOrders()" />
        </div>
        <select class="field" id="orderSort" style="width:auto;min-width:165px;font-size:.8rem;padding:.46rem .65rem;" onchange="renderOrders()" aria-label="Sort filings">
          <option value="filed_desc">Sort: Newest Filed</option>
          <option value="filed_asc">Sort: Oldest Filed</option>
          <option value="outcome_desc">Sort: Latest Outcome</option>
          <option value="docs_desc">Sort: Most Documents</option>
          <option value="notes_first">Sort: Clerk Notes First</option>
        </select>
        <div class="segmented" role="group" aria-label="Docket layout view">
          <button type="button" id="viewBtnCards" aria-pressed="true" onclick="setViewMode('cards')">Timeline Cards</button>
          <button type="button" id="viewBtnTable" aria-pressed="false" onclick="setViewMode('table')">Compact Table</button>
        </div>
        <button type="button" id="toggleAllBtn" class="btn btn-ghost btn-sm" aria-expanded="false" onclick="toggleAllCards()">Expand all</button>
      </div>

      <div class="filter-row" id="casePills"></div>
      <div class="filter-row" id="statusPills">
        <span class="filter-lbl">Status</span>
        <button type="button" class="pill-btn active" data-st="" onclick="setStatusFilter('', this)">All</button>
        <button type="button" class="pill-btn" data-st="complete" onclick="setStatusFilter('complete', this)">Accepted / Complete</button>
        <button type="button" class="pill-btn orange" data-st="partial" onclick="setStatusFilter('partial', this)">Partially Rejected</button>
        <button type="button" class="pill-btn red" data-st="rejected" onclick="setStatusFilter('rejected', this)">Rejected by Court</button>
        <button type="button" class="pill-btn amber" data-st="has_clerk_note" onclick="setStatusFilter('has_clerk_note', this)">★ Has Clerk / EFM Note</button>
        <button type="button" class="pill-btn" data-st="has_submitter" onclick="setStatusFilter('has_submitter', this)">Has Submitter Note</button>
        <button type="button" class="pill-btn" data-st="action" onclick="setStatusFilter('action', this)">Action / In Progress</button>
      </div>

      <div class="result-bar">
        <span id="orderCountSummary">Showing 0 filings</span>
        <span class="muted" style="font-size:.73rem;">Tip: Collapsed cards stay searchable with <code>Ctrl+F</code> · Click any doc's <strong>MD</strong>, <strong>PDF</strong>, or <strong>Split</strong> button to inspect.</span>
      </div>

      <div id="timelineWrap" class="timeline-list" aria-label="Court filings timeline"></div>

      <div id="tableWrap" class="table-wrap hidden">
        <table>
          <thead>
            <tr>
              <th>Order # &amp; Filing</th>
              <th>Status</th>
              <th>Filed &amp; Outcome</th>
              <th>Case #</th>
              <th>Filed (Your Files)</th>
              <th>Returned by Court</th>
              <th>Extracted EFM / Clerk Note</th>
            </tr>
          </thead>
          <tbody id="ordersBody"></tbody>
        </table>
      </div>
    </section>

    <!-- TAB 2: Real-Time Fuzzy AI & Decisions Search -->
    <section id="tab-decisions" class="panel hidden">
      <div class="panel-head">
        <h2>
          <span>Fuzzy AI &amp; Calibrated Decisions Search</span>
          <span id="decModelBadge" class="badge info">Checking local models…</span>
        </h2>
        <button type="button" class="btn btn-ghost btn-sm" onclick="loadHeartbeatAndModels()">↻ Re-scan Local Models</button>
      </div>

      <div class="pipeline-strip" id="pipelineStrip">
        <div class="pipe-step" id="pipeStage1">
          <div class="ps-title">Stage 1 · Fuzzy Recall</div>
          <div class="muted" id="pipeStage1Desc">Legal/colloquial concept expansion + FTS5 BM25 across all pages</div>
        </div>
        <div class="pipe-step" id="pipeStage2">
          <div class="ps-title">Stage 2 · Decision Model</div>
          <div class="muted" id="pipeStage2Desc">Calibrated probability scoring (THX-01 / Karpo / Mammoth / Clef)</div>
        </div>
        <div class="pipe-step" id="pipeStage3">
          <div class="ps-title">Stage 3 · Deep LLM Analyst</div>
          <div class="muted" id="pipeStage3Desc">Verbatim quotes, pleading lines &amp; cross-filing contradictions</div>
        </div>
      </div>

      <div id="noModelBanner" class="model-guide-card hidden"></div>

      <div class="prompt-chips" aria-label="Example fuzzy searches">
        <button type="button" class="prompt-chip" onclick="useSampleQuery(this.dataset.q)" data-q="Where did she say I was broke or admit she knew I had no money or couldn't afford it?">“where she said I was broke &amp; knew it”</button>
        <button type="button" class="prompt-chip" onclick="useSampleQuery(this.dataset.q)" data-q="Where are contradictory, inconsistent, or clearly false statements (lying)?">“where it was clear she was lying”</button>
        <button type="button" class="prompt-chip" onclick="useSampleQuery(this.dataset.q)" data-q="Does this filing restrict international travel, Japan, or passport possession for the minor child?">“international travel / Japan / passport”</button>
        <button type="button" class="prompt-chip" onclick="useSampleQuery(this.dataset.q)" data-q="Where did the court clerk comment about a fee waiver, unsigned declaration, or rejection reason?">“clerk notes &amp; fee waiver rejections”</button>
        <button type="button" class="prompt-chip" onclick="useSampleQuery(this.dataset.q)" data-q="Statements about withholding visitation, supervised exchanges, or denying custody access">“withholding visitation / exchanges”</button>
      </div>

      <form onsubmit="runDecisionSearch(event)" style="display:grid;gap:.6rem;margin-bottom:.85rem;">
        <textarea class="field" id="decQuestion" rows="2" placeholder="Ask naturally — e.g. 'where she said I was broke and she knew it' or 'where her testimony contradicted her earlier declaration'…" required></textarea>
        <div style="display:flex;gap:.45rem;flex-wrap:wrap;align-items:center;">
          <input class="field" id="decQuery" placeholder="Optional exact keyword override (leave blank for fuzzy expansion)" style="flex:2;min-width:210px;" />
          <select class="field" id="decCase" style="flex:1;min-width:135px;" aria-label="Filter by case number">
            <option value="">All cases</option>
          </select>
          <select class="field" id="decCategory" style="flex:0 1 155px;" aria-label="Filter by document category">
            <option value="">Filed &amp; Returned</option>
            <option value="returned">Returned by Court</option>
            <option value="filed">Filed (Your Files)</option>
          </select>
          <select class="field" id="decLimit" style="flex:0 1 115px;" aria-label="Max candidate pages">
            <option value="20">Top 20 pp</option>
            <option value="35" selected>Top 35 pp</option>
            <option value="60">Top 60 pp</option>
            <option value="100">Top 100 pp</option>
          </select>
        </div>
        <div style="display:flex;gap:.5rem;flex-wrap:wrap;align-items:center;">
          <select class="field" id="decModel" style="flex:1;min-width:185px;" aria-label="Decision model">
            <option value="">Stage 2: Auto (best local decision / LLM)</option>
          </select>
          <select class="field" id="decLlmModel" style="flex:1;min-width:185px;" aria-label="Deep LLM analyst">
            <option value="">Stage 3 LLM: Auto (if running)</option>
          </select>
          <label style="display:inline-flex;align-items:center;gap:.35rem;font-size:.79rem;color:var(--muted);cursor:pointer;">
            <input type="checkbox" id="decFuzzy" checked /> Fuzzy concept expansion
          </label>
          <label style="display:inline-flex;align-items:center;gap:.35rem;font-size:.79rem;color:var(--muted);cursor:pointer;">
            <input type="checkbox" id="decSynth" checked /> Deep synthesis
          </label>
          <button class="btn btn-gold" id="decBtn" type="submit" style="margin-left:auto;">⚡ Run Live Search</button>
          <button class="btn btn-ghost btn-danger hidden" id="decStopBtn" type="button" onclick="stopDecisionSearch()">Stop</button>
        </div>
      </form>

      <div id="decLoader" class="mokugyo-loader hidden">
        <div class="mokugyo-stage">
          <div class="mokugyo-ripple"></div><div class="mokugyo-ripple r2"></div>
          <img class="mokugyo-drum" src="/assets/mokugyo.png" alt="Evaluating" />
          <img class="mokugyo-mallet" src="/assets/mokugyo-mallet.png" alt="" />
        </div>
        <div style="flex:1;min-width:0;">
          <div id="decLoaderText" style="font-size:.82rem;">Streaming search across indexed court pages…</div>
          <div class="prog-track"><div id="decProgFill" class="prog-fill"></div></div>
        </div>
      </div>

      <div id="decExpansion" class="exp-chips hidden"></div>
      <div id="decMeta" class="muted" style="font-size:.8rem;margin-bottom:.6rem;"></div>
      <div id="decHitFilters" class="filter-row hidden">
        <span class="filter-lbl">Filter hits</span>
        <button type="button" class="pill-btn active" onclick="setHitFilter('all', this)">All</button>
        <button type="button" class="pill-btn" onclick="setHitFilter('yes', this)">Strong Match</button>
        <button type="button" class="pill-btn amber" onclick="setHitFilter('uncertain', this)">Needs Review</button>
      </div>
      <div id="decSynthesis" class="hidden"></div>
      <div id="decResults" style="display:grid;gap:.6rem;"></div>
    </section>

    <!-- TAB 3: Dedicated Clerk Notes & EFM Rejections Index -->
    <section id="tab-clerknotes" class="panel hidden">
      <div class="panel-head">
        <h2><span>All Extracted Court Clerk Notes &amp; EFM Rejections</span></h2>
        <span class="muted" style="font-size:.78rem;">Parsed directly from returned California EFM Confirmation &amp; Rejection PDFs (including hidden comments on Complete orders!)</span>
      </div>
      <div id="clerkNotesList" style="display:grid;gap:.65rem;"></div>
    </section>

    <!-- TAB 4: Matters -->
    <section id="tab-matters" class="panel hidden">
      <div class="panel-head"><h2><span>Synced Matters</span></h2></div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Matter #</th><th>Case #</th><th>Case Name</th><th>Court</th><th>Status</th></tr></thead>
          <tbody id="mattersBody"></tbody>
        </table>
      </div>
    </section>

    <!-- TAB 5: Watch Feed -->
    <section id="tab-events" class="panel hidden">
      <div class="panel-head"><h2><span>Watch &amp; Clerk Alert Feed</span></h2></div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Time</th><th>Severity</th><th>Order #</th><th>Case #</th><th>Summary</th></tr></thead>
          <tbody id="eventsBody"></tbody>
        </table>
      </div>
    </section>

    <!-- TAB 6: Accounts -->
    <section id="tab-accounts" class="panel hidden">
      <div class="panel-head"><h2><span>Add / Manage One Legal Accounts (Local Encrypted Vault)</span></h2></div>
      <p class="muted" style="font-size:.84rem;margin-top:0;">Credentials stay 100% on this machine encrypted via __CRYPTO_DESC__ — never sent to any AI model, and shared across Antigravity, Codex, Hermes, VS Code, and CLI.</p>
      <form id="addAccountForm" onsubmit="addAccount(event)" style="display:flex;gap:.55rem;flex-wrap:wrap;align-items:center;margin-bottom:1.1rem;">
        <input class="field" style="max-width:160px;" id="accAlias" placeholder="Alias (default)" value="default" required />
        <input class="field" style="max-width:240px;" id="accEmail" type="email" placeholder="One Legal Email" required />
        <input class="field" style="max-width:200px;" id="accPassword" type="password" placeholder="One Legal Password" required />
        <button class="btn btn-gold" type="submit">Encrypt &amp; Save Account</button>
        <span id="accMsg" class="muted" style="font-size:.82rem;"></span>
      </form>
      <h3 style="color:var(--gold-soft);font-size:.95rem;margin:.5rem 0;">Connected Accounts &amp; Filing Safety Policy</h3>
      <pre id="accountsJson">Loading…</pre>
    </section>

    <!-- TAB 7: Connect AI Hosts -->
    <section id="tab-connect" class="panel hidden">
      <div class="panel-head"><h2><span>Connect Any AI Agent or Local Stack</span></h2></div>
      <p class="muted" style="font-size:.84rem;margin-top:0;">First-class support for Hermes, OpenClaw, goose, Cline, Continue, VS Code, Antigravity, Claude Code, OpenAI Codex, and standalone CLI/REST/SSE scripts.</p>
      <h3 style="color:var(--cyan);font-size:.9rem;">Hermes / OpenClaw / goose / MCP Stdio</h3>
      <pre>{"mcpServers": {"roshi-one-legal-mcp": {"command": "roshi-one-legal-mcp"}}}</pre>
      <h3 style="color:var(--cyan);font-size:.9rem;">Standalone CLI &amp; Local REST / SSE API</h3>
      <pre>roshi-one-legal-cli doctor
roshi-one-legal-cli orders --status "Partially Rejected"
roshi-one-legal-cli decide "where she said I was broke" --max-candidates 40
curl __CANONICAL_URL__/api/v1/summary</pre>
    </section>
  </main>

  <!-- Native Modal <dialog> Document Inspector (PDF | Formatted MD | Raw MD | Split | PNG Pages | Checkboxes) -->
  <dialog id="docViewerDialog" class="doc-dialog" closedby="any" aria-labelledby="dvTitle">
    <div class="dv-header">
      <div style="min-width:0;flex:1;">
        <h1 id="dvTitle">Document Inspector</h1>
        <div class="dv-sub" id="dvSub"></div>
      </div>
      <div style="display:flex;gap:.38rem;flex-wrap:wrap;align-items:center;">
        <button type="button" class="btn btn-gold-ghost btn-sm" id="dvAiSumBtn" onclick="summarizeActiveDoc()" title="Upgrade summary using a running local LLM">✦ AI Summary</button>
        <button type="button" class="btn btn-ghost btn-sm" onclick="copyActiveMd()">Copy MD</button>
        <a id="dvMdDlLink" class="btn btn-ghost btn-sm" href="#" download>↓ MD</a>
        <a id="dvPdfExtLink" class="btn btn-ghost btn-sm" href="#" target="_blank" rel="noopener">Open PDF ↗</a>
        <form method="dialog" style="margin:0;">
          <button type="submit" class="btn btn-ghost btn-sm" aria-label="Close document viewer" autofocus>✕ Close</button>
        </form>
      </div>
    </div>

    <div id="dvSummaryBar" class="dv-summary-bar hidden"></div>

    <div class="dv-tabs-bar">
      <div class="dv-tablist" role="tablist" aria-label="Document view mode">
        <button type="button" class="dv-tab" role="tab" id="dvt-md" aria-selected="true" onclick="switchDocTab('md')">Formatted Markdown</button>
        <button type="button" class="dv-tab" role="tab" id="dvt-split" aria-selected="false" onclick="switchDocTab('split')">Split: PDF | MD</button>
        <button type="button" class="dv-tab" role="tab" id="dvt-pdf" aria-selected="false" onclick="switchDocTab('pdf')">Original PDF</button>
        <button type="button" class="dv-tab" role="tab" id="dvt-png" aria-selected="false" onclick="switchDocTab('png')">Rendered Pages (PNG)</button>
        <button type="button" class="dv-tab" role="tab" id="dvt-raw" aria-selected="false" onclick="switchDocTab('raw')">Raw MD</button>
        <button type="button" class="dv-tab" role="tab" id="dvt-meta" aria-selected="false" onclick="switchDocTab('meta')">Checkboxes &amp; Stamps</button>
      </div>
      <div class="dv-tools">
        <select id="dvPageJump" class="field" style="width:auto;padding:.24rem .5rem;font-size:.75rem;" onchange="jumpDocPage(this.value)" aria-label="Jump to page"></select>
        <input id="dvFind" class="field" type="search" style="width:170px;padding:.24rem .55rem;font-size:.75rem;" placeholder="Find in document…" oninput="renderDocMdPanes()" aria-label="Find text inside document" />
        <span id="dvFindCnt" class="muted" style="font-size:.72rem;"></span>
      </div>
    </div>

    <div class="dv-body">
      <div id="dvPaneMd" class="dv-pane" role="tabpanel" aria-labelledby="dvt-md">
        <div class="dv-pane-inner" id="dvMdFormatted"></div>
      </div>
      <div id="dvPaneSplit" class="dv-pane hidden" role="tabpanel" aria-labelledby="dvt-split">
        <div class="dv-split">
          <div class="dv-split-left"><iframe id="dvSplitPdfFrame" title="Original PDF" style="width:100%;height:100%;border:0;background:#1e293b;"></iframe></div>
          <div class="dv-pane-inner" id="dvSplitMd"></div>
        </div>
      </div>
      <div id="dvPanePdf" class="dv-pane hidden" role="tabpanel" aria-labelledby="dvt-pdf">
        <iframe id="dvPdfFrame" title="Original PDF full viewer" style="width:100%;height:100%;border:0;background:#1e293b;"></iframe>
      </div>
      <div id="dvPanePng" class="dv-pane hidden" role="tabpanel" aria-labelledby="dvt-png">
        <div class="png-gallery" id="dvPngGallery"></div>
      </div>
      <div id="dvPaneRaw" class="dv-pane hidden" role="tabpanel" aria-labelledby="dvt-raw">
        <div class="dv-pane-inner"><pre id="dvRawPre" style="margin:0;white-space:pre-wrap;line-height:1.48;"></pre></div>
      </div>
      <div id="dvPaneMeta" class="dv-pane hidden" role="tabpanel" aria-labelledby="dvt-meta">
        <div class="dv-pane-inner" id="dvMetaBody"></div>
      </div>
    </div>
  </dialog>

  <div id="toastRegion" aria-live="polite" aria-atomic="false"></div>

  <script>
    const STATE = {
      orders: [],
      matters: [],
      events: [],
      summary: {},
      hosting: null,
      models: null,
      statusFilter: '',
      caseFilter: '',
      viewMode: localStorage.getItem('roshi_ol_view') || 'cards',
      docIndex: {},
      activeDoc: null,
      activeDocTab: 'md',
      activeDocPages: [],
      activeDocRawMd: '',
      activeDocTargetPage: 1,
      searchHits: [],
      searchHitFilter: 'all',
      searchAbort: null,
      sse: null,
    };

    function esc(s) {
      return String(s ?? '').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
    }
    function escRe(s) {
      return String(s || '').replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    }
    function toast(msg, kind = '') {
      const reg = document.getElementById('toastRegion');
      if (!reg) return;
      const el = document.createElement('div');
      el.className = 'toast' + (kind ? ' ' + kind : '');
      el.textContent = msg;
      reg.appendChild(el);
      setTimeout(() => { el.style.opacity = '0'; el.style.transition = 'opacity .3s'; setTimeout(() => el.remove(), 320); }, 4200);
    }

    // Safari fallback for <dialog closedby="any">
    (function initDialogFallback() {
      if (!('closedBy' in HTMLDialogElement.prototype)) {
        const outside = (e, dlg) => {
          const r = dlg.getBoundingClientRect();
          return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
        };
        for (const dlg of document.querySelectorAll('dialog[closedby="any"]')) {
          let pressedOut = false;
          dlg.addEventListener('pointerdown', e => { pressedOut = outside(e, dlg); });
          dlg.addEventListener('pointerup', e => { if (pressedOut && outside(e, dlg)) dlg.close(); });
        }
      }
      const dv = document.getElementById('docViewerDialog');
      if (dv) dv.addEventListener('close', () => { dv.returnValue = ''; });
    })();

    function badgeClass(st, isPartial) {
      const l = String(st || '').toLowerCase();
      if (isPartial || l.includes('partial')) return 'partial';
      if (l.includes('complete') || l.includes('accept')) return 'ok';
      if (l.includes('reject') || l.includes('fail') || l.includes('cancel')) return 'err';
      if (l.includes('action') || l.includes('quote')) return 'warn';
      return 'info';
    }
    function cardStatusClass(st, isPartial) {
      const bc = badgeClass(st, isPartial);
      if (bc === 'err') return 'st-rejected';
      if (bc === 'partial') return 'st-partial';
      if (bc === 'warn') return 'st-warn';
      if (bc === 'info') return 'st-info';
      return 'st-ok';
    }
    function parseDateMs(s) {
      if (!s) return 0;
      const t = Date.parse(String(s).replace(/(\d{4}-\d{2}-\d{2})\s+(\d)/, '$1T$2'));
      if (!Number.isNaN(t)) return t;
      const d = new Date(s);
      return Number.isNaN(d.getTime()) ? 0 : d.getTime();
    }
    function formatShortDate(s) {
      if (!s) return '—';
      return String(s).replace(/T/, ' ').replace(/\.\d+Z?$/, '').replace(/Z$/, '').slice(0, 19);
    }
    function monthHeading(o) {
      const raw = o.filed_at || o.created_at || '';
      const ms = parseDateMs(raw);
      if (!ms) return 'Undated Filings';
      const d = new Date(ms);
      return d.toLocaleDateString(undefined, { month: 'long', year: 'numeric' });
    }
    function turnaroundBadge(o) {
      const a = parseDateMs(o.filed_at || o.created_at);
      const b = parseDateMs(o.outcome_date);
      if (!a || !b || b < a) return '';
      const hrs = (b - a) / 3600000;
      if (hrs < 1) return `${Math.max(1, Math.round(hrs * 60))}m turnaround`;
      if (hrs < 24) return `${Math.round(hrs)}h turnaround`;
      const days = Math.round(hrs / 24);
      return `${days}d review`;
    }
    function isEfmDoc(d) {
      const tl = String(d.title || '').toLowerCase();
      return tl.startsWith('efm reject') || tl.includes('notice of e-filing');
    }
    function isBoilerplateClerk(s) {
      const v = String(s || '').trim().toLowerCase();
      return !v || v === 'accepted' || v === 'rejected' || v === 'partially_accepted' || v === 'partially accepted';
    }
    function cleanOneLegalNote(s) {
      return String(s || '').replace(/<[^>]+>/g, ' ').replace(/&raquo;/g, '»').replace(/\s+/g, ' ').trim();
    }

    function showTab(name, btn) {
      document.querySelectorAll('main > section').forEach(s => s.classList.add('hidden'));
      const target = document.getElementById('tab-' + name);
      if (target) target.classList.remove('hidden');
      document.querySelectorAll('.nav-tab').forEach(b => {
        b.classList.remove('active');
        b.setAttribute('aria-selected', 'false');
      });
      if (btn) {
        btn.classList.add('active');
        btn.setAttribute('aria-selected', 'true');
        btn.scrollIntoView({ block: 'nearest', inline: 'nearest' });
      }
      if (name === 'clerknotes') renderClerkNotesTab();
    }

    function setViewMode(mode) {
      STATE.viewMode = mode === 'table' ? 'table' : 'cards';
      localStorage.setItem('roshi_ol_view', STATE.viewMode);
      document.getElementById('viewBtnCards').setAttribute('aria-pressed', String(STATE.viewMode === 'cards'));
      document.getElementById('viewBtnTable').setAttribute('aria-pressed', String(STATE.viewMode === 'table'));
      document.getElementById('toggleAllBtn').classList.toggle('hidden', STATE.viewMode !== 'cards');
      renderOrders();
    }
    function setStatusFilter(val, btn) {
      STATE.statusFilter = val;
      document.querySelectorAll('#statusPills .pill-btn').forEach(b => b.classList.remove('active'));
      if (btn) btn.classList.add('active');
      renderOrders();
    }
    function setCaseFilter(val, btn) {
      STATE.caseFilter = val;
      document.querySelectorAll('#casePills .pill-btn').forEach(b => b.classList.remove('active'));
      if (btn) btn.classList.add('active');
      renderOrders();
    }
    function toggleAllCards() {
      const btn = document.getElementById('toggleAllBtn');
      const items = document.querySelectorAll('#timelineWrap details.filing-card');
      const expand = btn.getAttribute('aria-expanded') !== 'true';
      items.forEach(d => { d.open = expand; });
      syncToggleAllState();
    }
    function syncToggleAllState() {
      const btn = document.getElementById('toggleAllBtn');
      const items = Array.from(document.querySelectorAll('#timelineWrap details.filing-card'));
      const allOpen = items.length > 0 && items.every(d => d.open);
      btn.setAttribute('aria-expanded', String(allOpen));
      btn.textContent = allOpen ? 'Collapse all' : 'Expand all';
    }
    document.addEventListener('toggle', e => {
      if (e.target && e.target.matches && e.target.matches('#timelineWrap details.filing-card')) syncToggleAllState();
    }, true);

    function renderCasePills() {
      const counts = {};
      for (const o of STATE.orders) {
        const c = (o.case_number || '').trim() || 'Unassigned';
        counts[c] = (counts[c] || 0) + 1;
      }
      const entries = Object.entries(counts).sort((a, b) => b[1] - a[1]);
      const wrap = document.getElementById('casePills');
      wrap.innerHTML = `<span class="filter-lbl">Case</span>`
        + `<button type="button" class="pill-btn ${STATE.caseFilter === '' ? 'active' : ''}" onclick="setCaseFilter('', this)">All Cases<span class="cnt">(${STATE.orders.length})</span></button>`
        + entries.map(([c, n]) => `<button type="button" class="pill-btn ${STATE.caseFilter === c ? 'active' : ''}" onclick="setCaseFilter('${esc(c)}', this)">${esc(c)}<span class="cnt">(${n})</span></button>`).join('');

      const sel = document.getElementById('decCase');
      if (sel) {
        const cur = sel.value;
        sel.innerHTML = '<option value="">All cases</option>' + entries.filter(([c]) => c !== 'Unassigned').map(([c, n]) => `<option value="${esc(c)}">${esc(c)} (${n} orders)</option>`).join('');
        sel.value = cur;
      }

      // Live counts on status pills
      const stCnts = { '': STATE.orders.length, complete: 0, partial: 0, rejected: 0, has_clerk_note: 0, has_submitter: 0, action: 0 };
      for (const o of STATE.orders) {
        const l = String(o.status || '').toLowerCase();
        if (o.is_partial_rejection || l.includes('partial')) stCnts.partial++;
        else if (l.includes('reject')) stCnts.rejected++;
        else if (l.includes('complete') || l.includes('accept')) stCnts.complete++;
        else stCnts.action++;
        if (o.has_efm_note || !isBoilerplateClerk(o.message_from_court_clerk)) stCnts.has_clerk_note++;
        if ((o.efm_submitter_comments || '').trim()) stCnts.has_submitter++;
      }
      document.querySelectorAll('#statusPills .pill-btn').forEach(b => {
        const key = b.dataset.st ?? '';
        const base = b.textContent.replace(/\(\d+\)$/, '').trim();
        if (key in stCnts) b.innerHTML = `${esc(base)}<span class="cnt">(${stCnts[key]})</span>`;
      });
      const nc = document.getElementById('navClerkCnt');
      if (nc) nc.textContent = stCnts.has_clerk_note ? String(stCnts.has_clerk_note) : '';
    }

    function getFilteredOrders() {
      const q = (document.getElementById('orderFilter').value || '').trim().toLowerCase();
      const sortBy = (document.getElementById('orderSort').value || 'filed_desc');
      const rows = STATE.orders.filter(o => {
        const c = (o.case_number || '').trim() || 'Unassigned';
        if (STATE.caseFilter && c !== STATE.caseFilter) return false;
        const st = String(o.status || '').toLowerCase();
        const isPartial = Boolean(o.is_partial_rejection || st.includes('partial'));
        const hasNote = Boolean(o.has_efm_note || !isBoilerplateClerk(o.message_from_court_clerk));
        if (STATE.statusFilter === 'complete' && !(st.includes('complete') || st.includes('accept') && !isPartial)) return false;
        if (STATE.statusFilter === 'partial' && !isPartial) return false;
        if (STATE.statusFilter === 'rejected' && !(st.includes('reject') && !isPartial)) return false;
        if (STATE.statusFilter === 'has_clerk_note' && !hasNote) return false;
        if (STATE.statusFilter === 'has_submitter' && !(o.efm_submitter_comments || '').trim()) return false;
        if (STATE.statusFilter === 'action' && (st.includes('complete') || st.includes('reject') || isPartial)) return false;

        if (!q) return true;
        const docs = [...(o.filed_documents || []), ...(o.returned_documents || [])];
        const hay = [
          o.order_id, o.product_id, o.case_number, o.case_title, o.court, o.product_type, o.status,
          o.filing_headline, o.court_transaction_number, o.filed_at, o.outcome_date,
          o.message_from_court_clerk, o.efm_clerk_comments, o.efm_submitter_comments,
          ...(o.efm_reject_reasons || []),
          ...docs.map(d => `${d.title} ${d.filename} ${d.form_codes} ${d.summary_text} ${d.stamp_summary} ${d.clerk_reject_reason}`),
        ].join(' ').toLowerCase();
        return q.split(/\s+/).every(tok => hay.includes(tok));
      });

      rows.sort((a, b) => {
        if (sortBy === 'filed_asc') return parseDateMs(a.filed_at || a.created_at) - parseDateMs(b.filed_at || b.created_at);
        if (sortBy === 'outcome_desc') return parseDateMs(b.outcome_date || b.last_updated_at) - parseDateMs(a.outcome_date || a.last_updated_at);
        if (sortBy === 'docs_desc') {
          const da = (a.filed_documents || []).length + (a.returned_documents || []).length;
          const db = (b.filed_documents || []).length + (b.returned_documents || []).length;
          return db - da;
        }
        if (sortBy === 'notes_first') {
          const na = a.has_efm_note ? 1 : 0;
          const nb = b.has_efm_note ? 1 : 0;
          if (nb !== na) return nb - na;
        }
        const diff = parseDateMs(b.filed_at || b.created_at) - parseDateMs(a.filed_at || a.created_at);
        return diff || (Number(b.order_id || 0) - Number(a.order_id || 0));
      });
      return rows;
    }

    function renderDocCard(d, o) {
      const label = d.title || d.filename || ('Doc #' + d.doc_id);
      const st = String(d.doc_status || '').toLowerCase();
      const isRej = st.includes('reject');
      const isAcc = st.includes('accept');
      const efm = isEfmDoc(d);
      const codes = (d.form_codes_list && d.form_codes_list.length) ? d.form_codes_list : [];
      const sumText = (d.summary_text || '').trim();
      const sumIsAi = String(d.summary_source || '').startsWith('ai:');
      const sumTag = sumIsAi
        ? `<span class="sum-tag ai">AI · ${esc(String(d.summary_source).slice(3, 24))}</span>`
        : `<span class="sum-tag">Summary</span>`;
      const cbTxt = (d.checkbox_count > 0)
        ? `<span class="badge info" style="font-size:.64rem;padding:0 5px;" title="${d.checked_count} checked out of ${d.checkbox_count} form checkboxes">☑ ${d.checked_count}/${d.checkbox_count}</span>`
        : '';
      const pgTxt = d.page_count ? `<span class="badge" style="font-size:.64rem;padding:0 5px;color:var(--muted);">${d.page_count}p</span>` : '';
      const stBadge = isRej
        ? '<span class="badge err" style="font-size:.64rem;padding:0 5px;">Rejected</span>'
        : (isAcc ? '<span class="badge ok" style="font-size:.64rem;padding:0 5px;">Accepted</span>' : '');
      const efmBadge = efm ? '<span class="badge gold" style="font-size:.64rem;padding:0 5px;">EFM Notice</span>' : '';
      const codeBadges = codes.slice(0, 2).map(c => `<span class="badge form-code">${esc(c)}</span>`).join('');
      const olHref = d.doc_id ? `https://platform.onelegal.com/Document/Index/${encodeURIComponent(d.doc_id)}` : '';

      return `<div class="doc-card ${isRej ? 'is-rejected' : ''} ${efm ? 'is-efm' : ''}">
        <div class="doc-card-head">
          <div class="doc-card-title">${esc(label)}</div>
          <div class="doc-card-badges">${codeBadges}${efmBadge}${stBadge}${pgTxt}${cbTxt}</div>
        </div>
        ${d.clerk_reject_reason ? `<div class="doc-card-reject"><strong>Clerk reject reason:</strong> ${esc(d.clerk_reject_reason)}</div>` : ''}
        ${d.stamp_summary ? `<div class="doc-card-stamp" title="${esc(d.stamp_summary)}">🔏 ${esc(d.stamp_summary)}</div>` : ''}
        ${sumText ? `<div class="doc-card-summary" id="docsum-${esc(d.doc_id)}">${sumTag}${esc(sumText)}</div>` : ''}
        <div class="doc-card-actions">
          ${d.markdown_path ? `<button type="button" class="btn btn-ghost btn-xs" onclick="openDocViewer('${esc(d.doc_id)}', 'md', 1)">MD</button>` : ''}
          ${d.local_path ? `<button type="button" class="btn btn-ghost btn-xs" onclick="openDocViewer('${esc(d.doc_id)}', 'pdf', 1)">PDF</button>` : ''}
          ${(d.local_path && d.markdown_path) ? `<button type="button" class="btn btn-gold-ghost btn-xs" onclick="openDocViewer('${esc(d.doc_id)}', 'split', 1)">Split PDF | MD</button>` : ''}
          ${d.markdown_path ? `<button type="button" class="btn btn-ghost btn-xs" onclick="openDocViewer('${esc(d.doc_id)}', 'png', 1)">Pages</button>` : ''}
          ${d.checkbox_count > 0 ? `<button type="button" class="btn btn-ghost btn-xs" onclick="openDocViewer('${esc(d.doc_id)}', 'meta', 1)">Boxes</button>` : ''}
          ${olHref ? `<a class="btn btn-ghost btn-xs" href="${olHref}" target="_blank" rel="noopener" style="margin-left:auto;opacity:.78;">One Legal ↗</a>` : ''}
        </div>
      </div>`;
    }

    function renderEfmBlock(o) {
      const reasons = o.efm_reject_reasons || [];
      const clerkComment = (o.efm_clerk_comments || '').trim();
      const rawClerk = !isBoilerplateClerk(o.message_from_court_clerk) ? String(o.message_from_court_clerk).trim() : '';
      const subComment = (o.efm_submitter_comments || '').trim();
      const parts = [];

      if (reasons.length || clerkComment || rawClerk) {
        const isRej = reasons.length > 0 || String(o.status || '').toLowerCase().includes('reject');
        const srcId = o.efm_source_doc_id || '';
        const srcBtns = srcId ? `
          <span style="display:flex;gap:.3rem;">
            <button type="button" class="btn btn-ghost btn-xs" onclick="openDocViewer('${esc(srcId)}', 'md', 1)">View EFM MD</button>
            <button type="button" class="btn btn-ghost btn-xs" onclick="openDocViewer('${esc(srcId)}', 'pdf', 1)">View EFM PDF</button>
          </span>` : '';
        parts.push(`<div class="efm-callout ${isRej ? 'reject' : ''}">
          <div class="efm-callout-head">
            <span>${isRej ? '⚠ Court Clerk Rejection / EFM Notes' : '✎ Court Clerk Comment (from EFM Return)'}${o.efm_notice_generated_at ? ' · Notice ' + esc(o.efm_notice_generated_at) : ''}</span>
            ${srcBtns}
          </div>
          ${clerkComment ? `<div><strong>Clerk’s Comment:</strong> ${esc(clerkComment)}</div>` : ''}
          ${reasons.length ? `<ul class="efm-reason-list">${reasons.map(r => `<li>${esc(r)}</li>`).join('')}</ul>` : ''}
          ${(rawClerk && rawClerk !== clerkComment) ? `<div class="muted" style="font-size:.76rem;">One Legal clerk field: ${esc(rawClerk)}</div>` : ''}
        </div>`);
      }
      if (subComment) {
        parts.push(`<div class="efm-sub-box"><strong>Submitter’s Filing Note:</strong> ${esc(subComment)}</div>`);
      }
      return parts.join('');
    }

    function renderOrders() {
      const rows = getFilteredOrders();
      const totalDocsShown = rows.reduce((acc, o) => acc + (o.filed_documents || []).length + (o.returned_documents || []).length, 0);
      document.getElementById('orderCountSummary').textContent = `Showing ${rows.length} of ${STATE.orders.length} filings · ${totalDocsShown} documents`;
      document.getElementById('docketLiveTag').textContent = `${STATE.orders.length} orders`;

      const tWrap = document.getElementById('timelineWrap');
      const tblWrap = document.getElementById('tableWrap');
      if (STATE.viewMode === 'table') {
        tWrap.classList.add('hidden');
        tblWrap.classList.remove('hidden');
        document.getElementById('ordersBody').innerHTML = rows.length ? rows.map(o => {
          const isPartial = Boolean(o.is_partial_rejection || String(o.status || '').toLowerCase().includes('partial'));
          const olUrl = o.product_id ? `https://platform.onelegal.com/Order/Details/${encodeURIComponent(o.product_id)}` : 'https://platform.onelegal.com/Order/Index';
          const noteTxt = [o.efm_clerk_comments, ...(o.efm_reject_reasons || [])].filter(Boolean).join(' · ') || cleanOneLegalNote(o.message_from_one_legal) || '—';
          const miniDocs = list => (!list || !list.length) ? '<span class="muted">—</span>' : '<ul class="doc-list">' + list.map(d =>
            `<li class="doc-item"><span>${esc(d.title || d.filename || d.doc_id)}</span>${d.markdown_path ? `<button type="button" class="btn btn-ghost btn-xs" onclick="openDocViewer('${esc(d.doc_id)}','md',1)">MD</button>` : ''}${d.local_path ? `<button type="button" class="btn btn-ghost btn-xs" onclick="openDocViewer('${esc(d.doc_id)}','pdf',1)">PDF</button>` : ''}</li>`
          ).join('') + '</ul>';
          return `<tr>
            <td><strong><a href="${olUrl}" target="_blank" rel="noopener">#${esc(o.order_id)}</a></strong><div style="font-size:.77rem;font-weight:600;margin-top:2px;">${esc(o.filing_headline || '')}</div><div class="muted" style="font-size:.71rem;">${esc(String(o.product_type || '').replace('Bundle Type:','').trim())}</div></td>
            <td><span class="badge ${badgeClass(o.status, isPartial)}">${esc(o.status || 'Unknown')}</span></td>
            <td style="white-space:nowrap;font-size:.76rem;"><div><span class="muted">Filed:</span> ${esc(formatShortDate(o.filed_at || o.created_at))}</div><div><span class="muted">Out:</span> ${esc(formatShortDate(o.outcome_date))}</div></td>
            <td style="font-size:.78rem;">${esc(o.case_number || '—')}</td>
            <td>${miniDocs(o.filed_documents)}</td>
            <td>${miniDocs(o.returned_documents)}</td>
            <td style="font-size:.76rem;max-width:290px;">${o.has_efm_note ? `<span style="color:#fde68a;">${esc(noteTxt)}</span>` : `<span class="muted">${esc(noteTxt.slice(0, 180))}</span>`}${o.efm_source_doc_id ? ` <button type="button" class="btn btn-ghost btn-xs" onclick="openDocViewer('${esc(o.efm_source_doc_id)}','md',1)">EFM</button>` : ''}</td>
          </tr>`;
        }).join('') : '<tr><td colspan="7" class="muted">No filings match the current filter.</td></tr>';
        return;
      }

      tblWrap.classList.add('hidden');
      tWrap.classList.remove('hidden');
      if (!rows.length) {
        tWrap.innerHTML = '<div class="muted" style="padding:1.2rem;text-align:center;">No court filings match your filter. Try clearing a status or case pill.</div>';
        syncToggleAllState();
        return;
      }

      const sortBy = document.getElementById('orderSort').value;
      const groupByMonth = sortBy === 'filed_desc' || sortBy === 'filed_asc';
      let lastMonth = '';
      const htmlParts = [];

      rows.forEach((o, i) => {
        if (groupByMonth) {
          const m = monthHeading(o);
          if (m !== lastMonth) {
            lastMonth = m;
            htmlParts.push(`<div class="month-group-label">${esc(m)}</div>`);
          }
        }
        const filed = o.filed_documents || [];
        const ret = o.returned_documents || [];
        const totalPages = [...filed, ...ret].reduce((a, d) => a + Number(d.page_count || 0), 0);
        const isPartial = Boolean(o.is_partial_rejection || String(o.status || '').toLowerCase().includes('partial'));
        const stCls = badgeClass(o.status, isPartial);
        const headline = o.filing_headline || (`Order #${o.order_id}`);
        const ptype = String(o.product_type || '').replace('Bundle Type:', '').trim();
        const olUrl = o.product_id ? `https://platform.onelegal.com/Order/Details/${encodeURIComponent(o.product_id)}` : 'https://platform.onelegal.com/Order/Index';
        const ta = turnaroundBadge(o);
        const hasClerkHidden = Boolean((o.efm_clerk_comments || '').trim());
        const reasons = o.efm_reject_reasons || [];
        const previewNote = hasClerkHidden
          ? `Clerk note: ${o.efm_clerk_comments}` + (reasons.length ? ` · Reject: ${reasons[0]}` : '')
          : (reasons.length ? `Reject reason: ${reasons[0]}` : '');
        const previewCls = reasons.length ? 'fc-note-preview reject' : 'fc-note-preview';
        const openAttr = (i < 2 && rows.length <= 150 && !document.getElementById('orderFilter').value) ? ' open' : '';

        // Top unique form codes across this filing
        const fcodes = [];
        for (const d of [...filed, ...ret]) {
          for (const c of (d.form_codes_list || [])) {
            if (!fcodes.includes(c)) fcodes.push(c);
            if (fcodes.length >= 4) break;
          }
          if (fcodes.length >= 4) break;
        }

        htmlParts.push(`<details class="filing-card ${cardStatusClass(o.status, isPartial)}" id="order-card-${esc(o.order_id)}"${openAttr}>
          <summary>
            <div class="fc-main">
              <div class="fc-headline-row">
                <span class="fc-headline">${esc(headline)}</span>
                <span class="badge ${stCls}">${esc(o.status || 'Unknown')}</span>
                ${hasClerkHidden ? '<span class="badge warn" title="This filing has a real comment from the court clerk inside its EFM return notice">✎ Clerk Comment</span>' : ''}
                ${fcodes.map(c => `<span class="badge form-code">${esc(c)}</span>`).join('')}
              </div>
              <div class="fc-meta-row">
                <span><strong>#${esc(o.order_id)}</strong></span>
                <span class="sep">·</span>
                <span>Case <strong>${esc(o.case_number || 'Unassigned')}</strong></span>
                ${ptype ? `<span class="sep">·</span><span>${esc(ptype)}</span>` : ''}
                ${o.court_transaction_number ? `<span class="sep">·</span><span>Txn <code>${esc(o.court_transaction_number)}</code></span>` : ''}
                <span class="sep">·</span>
                <span>${filed.length} filed · ${ret.length} returned${totalPages ? ` · ${totalPages} pp` : ''}</span>
                ${ta ? `<span class="sep">·</span><span style="color:var(--cyan);">${esc(ta)}</span>` : ''}
              </div>
              ${previewNote ? `<div class="${previewCls}">${esc(previewNote)}</div>` : ''}
              ${(!previewNote && o.efm_submitter_comments) ? `<div class="fc-sub-preview">Note: ${esc(o.efm_submitter_comments)}</div>` : ''}
            </div>
            <div class="fc-dates">
              <div><span class="dlbl">Filed</span><span class="dval">${esc(formatShortDate(o.filed_at || o.created_at))}</span></div>
              ${o.outcome_date ? `<div><span class="dlbl">Outcome</span><span>${esc(formatShortDate(o.outcome_date))}</span></div>` : ''}
            </div>
          </summary>
          <div class="fc-body">
            ${renderEfmBlock(o)}
            <div class="doc-columns">
              <div>
                <div class="doc-col-title returned">
                  <span>Returned by Court / Conformed (${ret.length})</span>
                </div>
                <div class="doc-cards">
                  ${ret.length ? ret.map(d => renderDocCard(d, o)).join('') : '<div class="muted" style="font-size:.78rem;padding:.4rem 0;">No court-returned documents on this order.</div>'}
                </div>
              </div>
              <div>
                <div class="doc-col-title">
                  <span>Filed by You · Your Files (${filed.length})</span>
                </div>
                <div class="doc-cards">
                  ${filed.length ? filed.map(d => renderDocCard(d, o)).join('') : '<div class="muted" style="font-size:.78rem;padding:.4rem 0;">No uploaded filing copies recorded.</div>'}
                </div>
              </div>
            </div>
            <div class="fc-footer">
              <span>${esc(o.court || '')}${o.case_title ? ' · ' + esc(o.case_title) : ''}${o.efm_court_received_at ? ' · Court received: ' + esc(o.efm_court_received_at) : ''}</span>
              <span style="display:flex;gap:.45rem;align-items:center;">
                <a href="${olUrl}" target="_blank" rel="noopener" style="font-size:.75rem;">Open Order #${esc(o.order_id)} on One Legal ↗</a>
              </span>
            </div>
          </div>
        </details>`);
      });

      tWrap.innerHTML = htmlParts.join('');
      syncToggleAllState();
    }

    function renderClerkNotesTab() {
      const noted = STATE.orders.filter(o => o.has_efm_note || !isBoilerplateClerk(o.message_from_court_clerk));
      const box = document.getElementById('clerkNotesList');
      if (!noted.length) {
        box.innerHTML = '<div class="muted">No extracted EFM clerk comments or rejection reasons yet. Click "Refresh Notes &amp; Summaries" on the Docket tab.</div>';
        return;
      }
      box.innerHTML = noted.map(o => {
        const isPartial = Boolean(o.is_partial_rejection || String(o.status || '').toLowerCase().includes('partial'));
        return `<div class="doc-card ${o.efm_reject_reasons && o.efm_reject_reasons.length ? 'is-rejected' : 'is-efm'}" style="padding:.85rem 1rem;">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:.6rem;flex-wrap:wrap;margin-bottom:.35rem;">
            <div>
              <strong style="font-size:.92rem;">${esc(o.filing_headline || ('Order #' + o.order_id))}</strong>
              <span class="badge ${badgeClass(o.status, isPartial)}" style="margin-left:.35rem;">${esc(o.status)}</span>
              <span class="muted" style="font-size:.76rem;margin-left:.4rem;">#${esc(o.order_id)} · Case ${esc(o.case_number || '—')} · Filed ${esc(formatShortDate(o.filed_at || o.created_at))}</span>
            </div>
            <div style="display:flex;gap:.35rem;">
              <button type="button" class="btn btn-ghost btn-xs" onclick="jumpToOrder('${esc(o.order_id)}')">Jump to Filing</button>
              ${o.efm_source_doc_id ? `<button type="button" class="btn btn-gold-ghost btn-xs" onclick="openDocViewer('${esc(o.efm_source_doc_id)}','split',1)">Split EFM PDF | MD</button>` : ''}
            </div>
          </div>
          ${renderEfmBlock(o)}
        </div>`;
      }).join('');
    }

    function jumpToOrder(orderId) {
      const docketTab = document.querySelector('.nav-tab');
      showTab('docket', docketTab);
      STATE.statusFilter = ''; STATE.caseFilter = '';
      document.getElementById('orderFilter').value = '';
      setViewMode('cards');
      renderCasePills();
      const card = document.getElementById('order-card-' + orderId);
      if (card) {
        card.open = true;
        card.scrollIntoView({ behavior: 'smooth', block: 'center' });
        card.style.boxShadow = '0 0 0 2px var(--gold)';
        setTimeout(() => { card.style.boxShadow = ''; }, 2400);
      }
    }

    // ─── Native <dialog> Tabbed Document Viewer ───
    async function openDocViewer(docId, initialTab = 'md', targetPage = 1, highlightTerm = '') {
      const entry = STATE.docIndex[String(docId)] || { doc: { doc_id: docId, title: 'Doc #' + docId }, order: {} };
      const d = entry.doc;
      const o = entry.order;
      STATE.activeDoc = d;
      STATE.activeDocTargetPage = Math.max(1, Number(targetPage) || 1);
      STATE.activeDocPages = [];
      STATE.activeDocRawMd = '';

      const dlg = document.getElementById('docViewerDialog');
      document.getElementById('dvTitle').textContent = d.title || d.filename || ('Doc #' + docId);
      const catLabel = d.category === 'your_files' ? 'Filed (Your Files)' : 'Returned by Court';
      document.getElementById('dvSub').innerHTML = `
        <span>Order <strong>#${esc(o.order_id || d.order_id || '')}</strong></span>
        <span>· Case <strong>${esc(o.case_number || '')}</strong></span>
        <span>· ${esc(catLabel)}</span>
        ${d.doc_status ? `<span class="badge ${badgeClass(d.doc_status, false)}" style="font-size:.65rem;padding:0 5px;">${esc(d.doc_status)}</span>` : ''}
        ${d.page_count ? `<span>· ${d.page_count} page(s)</span>` : ''}
        ${d.checkbox_count > 0 ? `<span class="badge info" style="font-size:.65rem;padding:0 5px;">☑ ${d.checked_count}/${d.checkbox_count} checked</span>` : ''}
        ${o.filed_at ? `<span>· Filed ${esc(formatShortDate(o.filed_at))}</span>` : ''}
      `;
      const pdfUrl = `/api/v1/documents/${encodeURIComponent(docId)}/pdf`;
      const mdUrl = `/api/v1/documents/${encodeURIComponent(docId)}/markdown`;
      document.getElementById('dvPdfExtLink').href = `${pdfUrl}#page=${STATE.activeDocTargetPage}`;
      document.getElementById('dvMdDlLink').href = mdUrl;
      document.getElementById('dvMdDlLink').download = `${(d.title || 'doc_' + docId).replace(/[^a-zA-Z0-9._-]+/g, '_').slice(0, 60)}.md`;
      document.getElementById('dvFind').value = highlightTerm || '';
      updateViewerSummaryBar(d);

      document.getElementById('dvMdFormatted').innerHTML = '<div class="muted">Loading structured court pages…</div>';
      document.getElementById('dvSplitMd').innerHTML = '<div class="muted">Loading…</div>';
      document.getElementById('dvRawPre').textContent = 'Loading raw Markdown…';
      document.getElementById('dvPngGallery').innerHTML = '';
      document.getElementById('dvMetaBody').innerHTML = '';
      document.getElementById('dvPdfFrame').src = 'about:blank';
      document.getElementById('dvSplitPdfFrame').src = 'about:blank';

      if (!dlg.open) dlg.showModal();
      switchDocTab(initialTab);

      try {
        const [pgRes, mdRes] = await Promise.all([
          fetch(`/api/v1/documents/${encodeURIComponent(docId)}/pages`).then(r => r.ok ? r.json() : { pages: [] }).catch(() => ({ pages: [] })),
          d.markdown_path ? fetch(mdUrl).then(r => r.ok ? r.text() : '') : Promise.resolve(''),
        ]);
        STATE.activeDocPages = pgRes.pages || [];
        STATE.activeDocRawMd = mdRes || '';
        const jump = document.getElementById('dvPageJump');
        const nPgs = Math.max(STATE.activeDocPages.length, Number(d.page_count || 0), 1);
        jump.innerHTML = Array.from({ length: nPgs }, (_, i) => `<option value="${i + 1}">Page ${i + 1} / ${nPgs}</option>`).join('');
        jump.value = String(Math.min(STATE.activeDocTargetPage, nPgs));
        document.getElementById('dvRawPre').textContent = STATE.activeDocRawMd || '(No converted Markdown file available for this document.)';
        renderDocMdPanes();
        renderDocMetaPane();
        if (STATE.activeDocTab === 'png') renderDocPngPane();
        if (STATE.activeDocTargetPage > 1) jumpDocPage(STATE.activeDocTargetPage, false);
      } catch (e) {
        document.getElementById('dvMdFormatted').innerHTML = `<div class="status-box err">Failed to load document: ${esc(e)}</div>`;
      }
    }

    function updateViewerSummaryBar(d) {
      const bar = document.getElementById('dvSummaryBar');
      const txt = (d.summary_text || '').trim();
      const rej = (d.clerk_reject_reason || '').trim();
      if (!txt && !rej) { bar.classList.add('hidden'); return; }
      const isAi = String(d.summary_source || '').startsWith('ai:');
      bar.innerHTML = `<div>
        ${rej ? `<div style="color:#fecaca;margin-bottom:2px;"><strong>⚠ Clerk Reject Reason:</strong> ${esc(rej)}</div>` : ''}
        ${txt ? `<span class="badge ${isAi ? 'gold' : 'info'}" style="font-size:.63rem;padding:0 5px;margin-right:6px;">${isAi ? 'AI Summary · ' + esc(String(d.summary_source).slice(3, 28)) : 'Extractive Summary'}</span>${esc(txt)}` : ''}
      </div>`;
      bar.classList.remove('hidden');
    }

    function formatCourtTextHtml(rawText, findTerm) {
      let safe = esc(rawText || '');
      // Highlight California pleading margin line numbers at start of line
      safe = safe.replace(/^(\s{0,2}\d{1,2})(\s{2,})/gm, '<span class="ln-num">$1</span>$2');
      // Highlight inline checkboxes
      safe = safe.replace(/\[X\]/g, '<span class="cb-on">[X]</span>');
      safe = safe.replace(/\[ \]/g, '<span class="cb-off">[ ]</span>');
      if (findTerm && findTerm.length >= 2) {
        const re = new RegExp(`(${escRe(esc(findTerm))})`, 'gi');
        safe = safe.replace(re, '<mark class="hl">$1</mark>');
      }
      return safe;
    }

    function renderDocMdPanes() {
      const findTerm = (document.getElementById('dvFind').value || '').trim();
      const pgs = STATE.activeDocPages || [];
      let totalMatches = 0;
      let htmlOut = '';
      if (pgs.length) {
        const re = findTerm.length >= 2 ? new RegExp(escRe(findTerm), 'gi') : null;
        htmlOut = pgs.map(p => {
          const txt = p.text || '';
          if (re) { const m = txt.match(re); if (m) totalMatches += m.length; }
          const isTarget = Number(p.page_number) === Number(STATE.activeDocTargetPage);
          const badges = [];
          if (p.is_pleading_layout) badges.push('<span class="badge info" style="font-size:.62rem;padding:0 4px;">28-line pleading</span>');
          if (p.is_scanned) badges.push('<span class="badge warn" style="font-size:.62rem;padding:0 4px;">OCR scan</span>');
          if (p.checkbox_count > 0) badges.push(`<span class="badge ok" style="font-size:.62rem;padding:0 4px;">☑ ${p.checked_count}/${p.checkbox_count}</span>`);
          return `<div class="md-page-block ${isTarget ? 'target-page' : ''}" data-pg="${p.page_number}">
            <div class="md-page-head">
              <span>Page ${p.page_number}</span>
              <span style="display:flex;gap:.3rem;align-items:center;">${badges.join('')}${p.has_rendered_png ? `<button type="button" class="btn btn-ghost btn-xs" onclick="STATE.activeDocTargetPage=${p.page_number};switchDocTab('png');jumpDocPage(${p.page_number},false)">PNG</button>` : ''}</span>
            </div>
            ${p.stamp_text ? `<div class="md-stamp-banner">🔏 ${esc(p.stamp_text)}</div>` : ''}
            <pre class="md-page-pre">${formatCourtTextHtml(txt, findTerm)}</pre>
          </div>`;
        }).join('');
      } else if (STATE.activeDocRawMd) {
        htmlOut = `<pre class="md-page-pre">${formatCourtTextHtml(STATE.activeDocRawMd, findTerm)}</pre>`;
      } else {
        htmlOut = '<div class="muted">No converted Markdown pages available yet for this document.</div>';
      }
      document.getElementById('dvMdFormatted').innerHTML = htmlOut;
      document.getElementById('dvSplitMd').innerHTML = htmlOut;
      document.getElementById('dvFindCnt').textContent = findTerm.length >= 2 ? `${totalMatches} match${totalMatches === 1 ? '' : 'es'}` : '';
      if (findTerm.length >= 2) {
        const firstMark = document.querySelector('#dvPaneMd:not(.hidden) mark.hl, #dvPaneSplit:not(.hidden) mark.hl');
        if (firstMark) firstMark.scrollIntoView({ block: 'center' });
      }
    }

    function renderDocPngPane() {
      const gal = document.getElementById('dvPngGallery');
      const d = STATE.activeDoc;
      if (!d) return;
      const pgs = (STATE.activeDocPages || []).filter(p => p.has_rendered_png);
      if (!pgs.length) {
        gal.innerHTML = '<div class="muted" style="padding:1rem;">No rendered page PNG images found on disk for this document. Use the PDF tab instead.</div>';
        return;
      }
      gal.innerHTML = pgs.map(p => `<div class="png-card" data-png-pg="${p.page_number}">
        <div class="md-page-head">
          <span>Page ${p.page_number} · Rendered Audit Image</span>
          <span class="muted" style="font-weight:400;">${esc(p.text_source || '')}</span>
        </div>
        <img loading="lazy" src="/api/v1/documents/${encodeURIComponent(d.doc_id)}/pages/${p.page_number}/image" alt="Page ${p.page_number} rendered image" />
      </div>`).join('');
    }

    function renderDocMetaPane() {
      const d = STATE.activeDoc || {};
      const pgs = STATE.activeDocPages || [];
      const checkedBlocks = pgs.filter(p => (p.checkboxes || []).some(c => c.checked)).map(p => {
        const items = (p.checkboxes || []).filter(c => c.checked).map(c =>
          `<li><span class="cb-on">[X]</span> ${esc(c.label || '(marked checkbox)')} <span class="muted" style="font-size:.7rem;">(${esc(c.source || '')})</span></li>`
        ).join('');
        return `<div style="margin-bottom:.7rem;"><strong style="color:var(--gold-soft);font-size:.82rem;">Page ${p.page_number} (${p.checked_count}/${p.checkbox_count} checked)</strong><ul style="margin:.3rem 0 0;padding-left:1.2rem;font-size:.8rem;display:grid;gap:.2rem;">${items}</ul></div>`;
      }).join('');
      const stamps = pgs.filter(p => p.stamp_text).map(p => `<li><strong>p.${p.page_number}:</strong> <code>${esc(p.stamp_text)}</code></li>`).join('');
      const warns = pgs.flatMap(p => (p.warnings || []).map(w => `<li><strong>p.${p.page_number}:</strong> ${esc(w)}</li>`)).join('');
      document.getElementById('dvMetaBody').innerHTML = `
        <div style="display:grid;gap:.9rem;">
          <div class="hosting-box">
            <strong>Document Chain-of-Custody Metadata</strong>
            <div style="font-size:.8rem;display:grid;gap:.22rem;">
              <div><strong>Doc ID:</strong> <code>${esc(d.doc_id)}</code> · <strong>Pages:</strong> ${esc(d.page_count || pgs.length)} · <strong>Engine:</strong> <code>${esc(d.converter_engine || '—')}</code></div>
              <div><strong>PDF SHA-256:</strong> <code>${esc(d.sha256 || '—')}</code></div>
              <div><strong>Markdown SHA-256:</strong> <code>${esc(d.markdown_sha256 || '—')}</code></div>
              <div><strong>Form Codes:</strong> ${esc(d.form_codes || 'None detected')}</div>
            </div>
          </div>
          ${stamps ? `<div class="hosting-box"><strong>Extracted Court Filing Stamps</strong><ul style="margin:.25rem 0 0;padding-left:1.2rem;font-size:.79rem;">${stamps}</ul></div>` : ''}
          <div class="hosting-box">
            <strong>Checked Form Boxes (${d.checked_count || 0} / ${d.checkbox_count || 0})</strong>
            ${checkedBlocks || '<div class="muted" style="font-size:.8rem;">No checked boxes detected on this document.</div>'}
          </div>
          ${warns ? `<div class="hosting-box" style="border-color:rgba(251,191,36,.4);"><strong>Quality / OCR Review Warnings</strong><ul style="margin:.25rem 0 0;padding-left:1.2rem;font-size:.79rem;color:#fde68a;">${warns}</ul></div>` : ''}
        </div>`;
    }

    function switchDocTab(tab) {
      STATE.activeDocTab = tab;
      const map = { md: 'dvPaneMd', split: 'dvPaneSplit', pdf: 'dvPanePdf', png: 'dvPanePng', raw: 'dvPaneRaw', meta: 'dvPaneMeta' };
      Object.entries(map).forEach(([k, id]) => {
        document.getElementById(id).classList.toggle('hidden', k !== tab);
        const btn = document.getElementById('dvt-' + k);
        if (btn) btn.setAttribute('aria-selected', String(k === tab));
      });
      const d = STATE.activeDoc;
      if (!d) return;
      const pdfSrc = `/api/v1/documents/${encodeURIComponent(d.doc_id)}/pdf#page=${STATE.activeDocTargetPage}`;
      if (tab === 'pdf' && d.local_path) {
        const f = document.getElementById('dvPdfFrame');
        if (!f.src.includes(`/documents/${encodeURIComponent(d.doc_id)}/pdf`)) f.src = pdfSrc;
      } else if (tab === 'split' && d.local_path) {
        const f = document.getElementById('dvSplitPdfFrame');
        if (!f.src.includes(`/documents/${encodeURIComponent(d.doc_id)}/pdf`)) f.src = pdfSrc;
      } else if (tab === 'png') {
        if (!document.getElementById('dvPngGallery').children.length) renderDocPngPane();
      }
    }

    function jumpDocPage(pgNum, reloadPdf = true) {
      const p = Math.max(1, Number(pgNum) || 1);
      STATE.activeDocTargetPage = p;
      const d = STATE.activeDoc;
      if (d) document.getElementById('dvPdfExtLink').href = `/api/v1/documents/${encodeURIComponent(d.doc_id)}/pdf#page=${p}`;
      const selMd = document.querySelector(`#dvPaneMd:not(.hidden) [data-pg="${p}"], #dvPaneSplit:not(.hidden) [data-pg="${p}"]`);
      if (selMd) selMd.scrollIntoView({ behavior: 'smooth', block: 'start' });
      const selPng = document.querySelector(`#dvPanePng:not(.hidden) [data-png-pg="${p}"]`);
      if (selPng) selPng.scrollIntoView({ behavior: 'smooth', block: 'start' });
      if (reloadPdf && d && d.local_path && (STATE.activeDocTab === 'pdf' || STATE.activeDocTab === 'split')) {
        const f = document.getElementById(STATE.activeDocTab === 'pdf' ? 'dvPdfFrame' : 'dvSplitPdfFrame');
        f.src = `/api/v1/documents/${encodeURIComponent(d.doc_id)}/pdf#page=${p}`;
      }
    }

    async function copyActiveMd() {
      if (!STATE.activeDocRawMd) { toast('No Markdown loaded to copy.'); return; }
      try {
        await navigator.clipboard.writeText(STATE.activeDocRawMd);
        toast('Copied Markdown to clipboard.', 'ok');
      } catch (e) { toast('Clipboard copy blocked: ' + e); }
    }

    async function summarizeActiveDoc() {
      const d = STATE.activeDoc;
      if (!d) return;
      const btn = document.getElementById('dvAiSumBtn');
      btn.disabled = true; btn.textContent = 'Summarizing…';
      try {
        const model = (document.getElementById('decLlmModel') && document.getElementById('decLlmModel').value) || '';
        const res = await fetch(`/api/v1/documents/${encodeURIComponent(d.doc_id)}/summarize`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ model }),
        }).then(r => r.json());
        if (res.status === 'ok') {
          d.summary_text = res.summary_text;
          d.summary_source = res.summary_source;
          updateViewerSummaryBar(d);
          renderOrders();
          toast('Saved AI summary (' + res.summary_source + ')', 'ok');
        } else {
          toast(res.message || res.error || 'No local LLM running — showing instant extractive summary.', 'gold');
        }
      } catch (e) { toast('Summarize failed: ' + e); }
      finally { btn.disabled = false; btn.textContent = '✦ AI Summary'; }
    }

    // Back-compat alias
    function openMdModal(docId) { openDocViewer(docId, 'md', 1); }

    // ─── Real-Time Streaming Fuzzy AI & Decisions Search ───
    function useSampleQuery(q) {
      document.getElementById('decQuestion').value = q;
      document.getElementById('decQuery').value = '';
      document.getElementById('decQuestion').focus();
    }
    function setPipeState(activeIdx) {
      for (let i = 1; i <= 3; i++) {
        const el = document.getElementById('pipeStage' + i);
        el.classList.remove('active', 'done');
        if (activeIdx > i) el.classList.add('done');
        else if (activeIdx === i) el.classList.add('active');
      }
    }
    function setHitFilter(val, btn) {
      STATE.searchHitFilter = val;
      document.querySelectorAll('#decHitFilters .pill-btn').forEach(b => b.classList.remove('active'));
      if (btn) btn.classList.add('active');
      renderSearchHits();
    }
    function stopDecisionSearch() {
      if (STATE.searchAbort) { STATE.searchAbort.abort(); STATE.searchAbort = null; }
      toast('Search stopped — keeping hits streamed so far.');
    }

    function renderSearchHitCard(h) {
      const dec = h.decision || 'candidate_unscored';
      const isStrong = dec === 'yes';
      const isUnc = dec === 'uncertain';
      const cls = isStrong ? 'strong' : (isUnc ? 'uncertain' : 'fts');
      const bCls = isStrong ? 'ok' : (isUnc ? 'warn' : (dec === 'no' ? 'err' : 'info'));
      const pct = (h.score !== null && h.score !== undefined) ? Math.round(h.score * 100) : null;
      const labelTxt = isStrong ? `Strong Match · ${pct}%`
        : (isUnc ? `Needs Review · ${pct}%`
          : (pct !== null ? `${dec} · ${pct}%` : 'Fuzzy FTS5 Candidate'));
      const firstTerm = (h.matched_terms && h.matched_terms[0]) || '';
      const snipSafe = esc(h.snippet || '').replace(/«(.*?)»/g, '<mark class="hl">$1</mark>');
      const termsHtml = (h.matched_terms || []).map(t => `<span class="exp-chip syn">${esc(t)}</span>`).join('');
      const barHtml = pct !== null ? `<span class="conf-bar ${isUnc ? 'warn' : ''}"><span style="width:${Math.max(4, pct)}%;"></span></span>` : '';

      return `<div class="hit-card ${cls}">
        <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:.6rem;flex-wrap:wrap;">
          <div style="min-width:0;">
            <strong style="font-size:.9rem;">${esc(h.doc_title)}</strong>
            <div class="muted" style="font-size:.75rem;margin-top:2px;">
              Case <strong>${esc(h.case_number || '—')}</strong> · Order <strong>#${esc(h.order_id)}</strong>
              (${esc(h.category === 'your_files' ? 'Filed' : 'Returned')}) · <strong>Page ${esc(h.page_number)}</strong>
              ${h.filed_at ? ` · Filed ${esc(formatShortDate(h.filed_at))}` : ''}
            </div>
          </div>
          <div style="display:flex;gap:.32rem;align-items:center;flex-wrap:wrap;">
            ${barHtml}
            <span class="badge ${bCls}">${esc(labelTxt)}</span>
          </div>
        </div>
        ${h.stamp_text ? `<div class="doc-card-stamp">🔏 ${esc(h.stamp_text)}</div>` : ''}
        ${h.quote ? `<blockquote class="hit-quote">“${esc(h.quote)}”${h.line_hint ? ` <span class="muted">(${esc(h.line_hint)})</span>` : ''}</blockquote>` : ''}
        ${h.rationale ? `<div style="font-size:.79rem;color:#dbeafe;">${esc(h.rationale)}</div>` : ''}
        <div class="hit-snippet">${snipSafe}</div>
        ${termsHtml ? `<div style="display:flex;gap:.25rem;flex-wrap:wrap;align-items:center;"><span class="muted" style="font-size:.69rem;">Matched:</span>${termsHtml}</div>` : ''}
        <div class="doc-card-actions">
          ${h.markdown_path ? `<button type="button" class="btn btn-ghost btn-xs" onclick="openDocViewer('${esc(h.doc_id)}','md',${Number(h.page_number)||1},'${esc(firstTerm.replace(/'/g,''))}')">Open MD p.${esc(h.page_number)}</button>` : ''}
          ${(h.pdf_path && h.markdown_path) ? `<button type="button" class="btn btn-gold-ghost btn-xs" onclick="openDocViewer('${esc(h.doc_id)}','split',${Number(h.page_number)||1},'${esc(firstTerm.replace(/'/g,''))}')">Split PDF | MD p.${esc(h.page_number)}</button>` : ''}
          ${h.pdf_path ? `<button type="button" class="btn btn-ghost btn-xs" onclick="openDocViewer('${esc(h.doc_id)}','pdf',${Number(h.page_number)||1})">PDF p.${esc(h.page_number)}</button>` : ''}
          ${h.rendered_png_path ? `<button type="button" class="btn btn-ghost btn-xs" onclick="openDocViewer('${esc(h.doc_id)}','png',${Number(h.page_number)||1})">Page PNG</button>` : ''}
          <button type="button" class="btn btn-ghost btn-xs" style="margin-left:auto;" onclick="jumpToOrder('${esc(h.order_id)}')">Jump to Order #${esc(h.order_id)}</button>
        </div>
      </div>`;
    }

    function renderSearchHits() {
      const out = document.getElementById('decResults');
      const filtered = STATE.searchHits.filter(h => {
        if (STATE.searchHitFilter === 'all') return true;
        return h.decision === STATE.searchHitFilter;
      });
      if (!filtered.length) {
        out.innerHTML = '<div class="muted" style="padding:.8rem 0;">No hits match this filter.</div>';
        return;
      }
      out.innerHTML = filtered.map(renderSearchHitCard).join('');
    }

    function renderSynthesisCard(syn) {
      const box = document.getElementById('decSynthesis');
      if (!syn) { box.classList.add('hidden'); return; }
      const findings = (syn.key_findings || []).map(f =>
        `<li><strong>Order #${esc(f.order_id)} p.${esc(f.page)}:</strong> ${esc(f.claim)}${f.quote ? ` — <em style="color:#fef3c7;">“${esc(f.quote)}”</em>` : ''} ${f.doc_id ? `<button type="button" class="btn btn-ghost btn-xs" onclick="openDocViewer('${esc(f.doc_id)}','split',${Number(f.page)||1})">Inspect</button>` : ''}</li>`
      ).join('');
      const contras = (syn.contradictions || []).map(c => `<li>${esc(c)}</li>`).join('');
      box.className = 'synthesis-card';
      box.innerHTML = `
        <div style="display:flex;justify-content:space-between;align-items:center;gap:.5rem;flex-wrap:wrap;">
          <strong style="color:var(--gold-soft);font-size:.92rem;">✦ Deep Local LLM Synthesis</strong>
          <span class="badge gold">${esc(syn.model || 'local LLM')}</span>
        </div>
        <div style="font-size:.86rem;line-height:1.5;">${esc(syn.summary || '')}</div>
        ${findings ? `<div><strong style="font-size:.75rem;text-transform:uppercase;color:var(--cyan);">Key Cited Passages</strong><ul style="margin:.3rem 0 0;padding-left:1.2rem;font-size:.81rem;display:grid;gap:.3rem;">${findings}</ul></div>` : ''}
        ${contras ? `<div style="border-left:3px solid var(--red);padding-left:.7rem;"><strong style="font-size:.75rem;text-transform:uppercase;color:#fca5a5;">Potential Contradictions Flagged</strong><ul style="margin:.25rem 0 0;padding-left:1.1rem;font-size:.8rem;color:#fecaca;display:grid;gap:.2rem;">${contras}</ul></div>` : ''}
        ${syn.caveats ? `<div class="muted" style="font-size:.75rem;">${esc(syn.caveats)}</div>` : ''}
      `;
    }

    async function runDecisionSearch(ev) {
      ev.preventDefault();
      if (STATE.searchAbort) STATE.searchAbort.abort();
      const ctrl = new AbortController();
      STATE.searchAbort = ctrl;
      STATE.searchHits = [];
      STATE.searchHitFilter = 'all';

      const btn = document.getElementById('decBtn');
      const stopBtn = document.getElementById('decStopBtn');
      const loader = document.getElementById('decLoader');
      const loaderTxt = document.getElementById('decLoaderText');
      const fill = document.getElementById('decProgFill');
      const expEl = document.getElementById('decExpansion');
      const meta = document.getElementById('decMeta');
      const synEl = document.getElementById('decSynthesis');
      const hfEl = document.getElementById('decHitFilters');
      const out = document.getElementById('decResults');

      btn.disabled = true; stopBtn.classList.remove('hidden');
      loader.classList.remove('hidden'); fill.style.width = '5%';
      expEl.classList.add('hidden'); synEl.classList.add('hidden'); hfEl.classList.add('hidden');
      out.innerHTML = ''; meta.textContent = '';
      setPipeState(1);

      try {
        const resp = await fetch('/api/v1/decisions/search/stream', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          signal: ctrl.signal,
          body: JSON.stringify({
            question: document.getElementById('decQuestion').value,
            keyword_query: document.getElementById('decQuery').value,
            case_number: document.getElementById('decCase').value,
            category: document.getElementById('decCategory').value,
            model: document.getElementById('decModel').value,
            llm_model: document.getElementById('decLlmModel').value,
            fuzzy_expand: document.getElementById('decFuzzy').checked,
            synthesize: document.getElementById('decSynth').checked,
            max_candidates: Number(document.getElementById('decLimit').value || 35),
          }),
        });
        if (!resp.ok || !resp.body) throw new Error('HTTP ' + resp.status);
        const reader = resp.body.getReader();
        const decoder = new TextDecoder();
        let buf = '';
        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          buf += decoder.decode(value, { stream: true });
          let nl;
          while ((nl = buf.indexOf('\n')) >= 0) {
            const line = buf.slice(0, nl).trim();
            buf = buf.slice(nl + 1);
            if (!line) continue;
            const msg = JSON.parse(line);
            if (msg.type === 'stage') {
              loaderTxt.textContent = msg.message || '';
              if (msg.stage === 'synthesize') { setPipeState(3); fill.style.width = '92%'; }
            } else if (msg.type === 'expansion' && msg.expansion) {
              const ex = msg.expansion;
              const base = (ex.base_terms || []).map(t => `<span class="exp-chip base">${esc(t)}</span>`).join('');
              const syn = (ex.expanded_terms || []).map(t => `<span class="exp-chip syn">+ ${esc(t)}</span>`).join('');
              if (base || syn) {
                expEl.innerHTML = `<span class="muted">Expanded via <strong>${esc(ex.source || 'fuzzy')}</strong>:</span>${base}${syn}`;
                expEl.classList.remove('hidden');
              }
            } else if (msg.type === 'candidates') {
              setPipeState(2);
              fill.style.width = '18%';
              loaderTxt.textContent = `Evaluating ${msg.total_candidates} candidate pages (${msg.backend_used}${msg.model_used ? ' · ' + msg.model_used : ''})…`;
              meta.textContent = `Mode: ${msg.retrieval_mode} · Backend: ${msg.backend_used}${msg.model_used ? ' (' + msg.model_used + ')' : ''} · ${msg.total_candidates} candidates out of ${msg.indexed_pages_total} indexed pages…`;
              if (msg.backend_used !== 'fts_only') hfEl.classList.remove('hidden');
            } else if (msg.type === 'hit' && msg.hit) {
              STATE.searchHits.push(msg.hit);
              if (STATE.searchHitFilter === 'all' || msg.hit.decision === STATE.searchHitFilter) {
                out.insertAdjacentHTML('beforeend', renderSearchHitCard(msg.hit));
              }
            } else if (msg.type === 'progress') {
              const pct = msg.total ? Math.min(88, Math.round(18 + (msg.evaluated / msg.total) * 70)) : 80;
              fill.style.width = pct + '%';
              loaderTxt.textContent = `Scored ${msg.evaluated} / ${msg.total} pages · ${msg.matches} shown${msg.strong ? ` (${msg.strong} strong, ${msg.uncertain} review)` : ''} · ${msg.current_doc || ''}`;
            } else if (msg.type === 'synthesis' && msg.synthesis) {
              renderSynthesisCard(msg.synthesis);
            } else if (msg.type === 'done' && msg.result) {
              const d = msg.result;
              setPipeState(4);
              fill.style.width = '100%';
              STATE.searchHits = d.hits || STATE.searchHits;
              renderSearchHits();
              if (d.synthesis) renderSynthesisCard(d.synthesis);
              meta.textContent = `Done in ${d.elapsed_seconds}s · Backend: ${d.backend_used}${d.model_used ? ' (' + d.model_used + ')' : ''}${d.llm_analyst_model ? ' + LLM ' + d.llm_analyst_model : ''} · ${d.candidates_evaluated} candidates / ${d.indexed_pages_total} indexed pages · ${d.matches_returned} shown`;
            } else if (msg.type === 'error') {
              meta.textContent = 'Search error: ' + msg.error;
            }
          }
        }
      } catch (e) {
        if (e.name !== 'AbortError') meta.textContent = 'Search error: ' + e;
      } finally {
        STATE.searchAbort = null;
        loader.classList.add('hidden');
        stopBtn.classList.add('hidden');
        btn.disabled = false;
      }
    }

    // ─── Hosting, Heartbeat & Local Models ───
    function renderHosting() {
      const h = STATE.hosting;
      if (!h) return;
      const isLan = Boolean(h.intranet_enabled);
      const card = document.getElementById('hostingCard');
      const hb = document.getElementById('headerHostingBadge');
      const mb = document.getElementById('hostingModeBadge');
      const ab = document.getElementById('hostingAuthBadge');
      const sb = document.getElementById('hostingSmBadge');
      card.classList.toggle('intranet-on', isLan);
      const cls = 'badge ' + (isLan ? 'info' : 'ok');
      const label = isLan ? 'INTRANET (LAN)' : 'LOCAL ONLY';
      hb.className = cls; hb.textContent = label;
      mb.className = cls; mb.textContent = label;
      ab.className = h.auth_required ? 'badge warn' : 'badge';
      ab.textContent = h.auth_required
        ? `Bearer Auth Required${h.token_preview ? ' · ' + h.token_preview : ''}`
        : (h.token_configured ? `Token Ready (${h.token_preview})` : 'Local Loopback Only');
      sb.className = h.server_manager_synced ? 'badge ok' : 'badge';
      sb.textContent = h.server_manager_synced ? 'Server Manager: Synced' : 'Server Manager: Standalone';
      document.getElementById('hostingToggleBtn').textContent = isLan ? 'Switch to Local Only' : 'Enable Intranet (LAN)';
      const ci = h.connect_instructions || {};
      document.getElementById('hostingSummary').textContent = ci.summary || '';
      const urls = isLan && (h.intranet_urls || []).length ? h.intranet_urls : [h.canonical_url || '__CANONICAL_URL__/'];
      document.getElementById('hostingUrls').innerHTML = urls.map(u => `<a href="${esc(u)}" target="_blank" rel="noopener">${esc(u)}</a>`).join('');
      document.getElementById('hostingTokenInfo').innerHTML = h.token_configured
        ? `Token preview: <code>${esc(h.token_preview)}</code><br><span class="muted">Header: <code>${esc(ci.auth_header || 'Authorization: Bearer <TOKEN>')}</code></span>`
        : 'No LAN token generated yet. Enabling Intranet (LAN) auto-generates a secure Bearer token.';
      document.getElementById('hostingConnectCmd').textContent = ci.curl_example || 'curl __CANONICAL_URL__/api/v1/summary';
    }
    async function toggleHostingMode() {
      const action = (STATE.hosting && STATE.hosting.intranet_enabled) ? 'disable_intranet' : 'enable_intranet';
      const resp = await fetch('/api/v1/hosting', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action, require_auth: true }) });
      if (resp.ok) { STATE.hosting = await resp.json(); document.getElementById('hostingTokenRevealed').classList.add('hidden'); renderHosting(); }
    }
    async function rotateHostingToken() {
      const resp = await fetch('/api/v1/hosting', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action: 'rotate_token' }) });
      if (resp.ok) { STATE.hosting = await resp.json(); document.getElementById('hostingTokenRevealed').classList.add('hidden'); renderHosting(); toast('Rotated LAN Bearer token.', 'ok'); }
    }
    async function revealHostingToken() {
      const resp = await fetch('/api/v1/hosting', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action: 'reveal_token' }) });
      const data = await resp.json();
      const el = document.getElementById('hostingTokenRevealed');
      el.innerHTML = resp.ok
        ? (data.bearer_token ? `<code style="color:var(--gold-soft);word-break:break-all;">Bearer ${esc(data.bearer_token)}</code>` : '<span class="muted">No token generated yet.</span>')
        : `<span style="color:var(--red)">${esc(data.error || 'Blocked')}</span>`;
      el.classList.remove('hidden');
    }

    function applyHeartbeatBadge(hb) {
      const b = document.getElementById('headerHeartbeatBadge');
      if (!b || !hb) return;
      const mins = Math.round((hb.interval_seconds || 720) / 60);
      const idleMins = Math.round((hb.idle_timeout_seconds || 1800) / 60);
      if (!hb.enabled || hb.state === 'disabled') {
        b.textContent = 'Heartbeat: Off';
        b.className = 'badge';
        b.title = 'Session heartbeat disabled. Click to send a manual keep-alive pulse.';
      } else if (hb.state === 'idle_paused') {
        b.textContent = 'Heartbeat: Idle (Paused)';
        b.className = 'badge info';
        b.title = `Auto-paused after ${idleMins}m inactivity (zero outbound pings). Resumes automatically on activity; click to pulse now.`;
      } else {
        b.textContent = hb.only_when_active ? `Heartbeat: Active (${mins}m)` : `Heartbeat: ${mins}m`;
        b.className = 'badge ok';
        b.title = hb.only_when_active
          ? `Keeping One Legal warm every ${mins}m while active (pauses after ${idleMins}m idle). Click to pulse now.`
          : `Keeping One Legal warm every ${mins}m. Click to pulse now.`;
      }
    }

    async function loadHeartbeatAndModels() {
      try {
        const hb = await fetch('/api/v1/heartbeat').then(r => r.json());
        applyHeartbeatBadge(hb);
      } catch (e) {}
      try {
        const dm = await fetch('/api/v1/decisions/models').then(r => r.json());
        STATE.models = dm;
        const mb = document.getElementById('decModelBadge');
        const sel = document.getElementById('decModel');
        const llmSel = document.getElementById('decLlmModel');
        const banner = document.getElementById('noModelBanner');
        const decRunning = (dm.decision_models || []).filter(m => m.running && m.base_url);
        const genRunning = (dm.general_models || []).filter(m => m.running && m.base_url);
        const rec = dm.recommended && dm.recommended.running ? dm.recommended : null;

        if (mb) {
          mb.textContent = rec
            ? `Live: ${rec.name}${genRunning[0] && genRunning[0].name !== rec.name ? ' + ' + genRunning[0].name : ''}`
            : 'Fuzzy FTS5 Mode (no local AI model loaded yet)';
          mb.className = 'badge ' + (rec ? 'ok' : 'warn');
        }
        document.getElementById('pipeStage2Desc').textContent = decRunning[0]
          ? `Ready: ${decRunning[0].name} (${decRunning[0].backend})`
          : (genRunning[0] ? `Via LLM JSON: ${genRunning[0].name}` : 'Waiting for local Decision Model (THX-01 / Karpo / Mammoth / Clef)');
        document.getElementById('pipeStage3Desc').textContent = genRunning[0]
          ? `Ready: ${genRunning[0].name} (${genRunning[0].source})`
          : 'Waiting for local LLM (Qwen3.8-27B / Gemma 4) for deep synthesis';

        if (sel) {
          const prev = sel.value;
          sel.innerHTML = '<option value="">Stage 2: Auto (best local decision / LLM)</option>';
          [...decRunning, ...genRunning].forEach(m => {
            const opt = document.createElement('option');
            opt.value = m.name; opt.textContent = `${m.name} (${m.backend} · ${m.source})`;
            sel.appendChild(opt);
          });
          sel.value = prev;
        }
        if (llmSel) {
          const prevL = llmSel.value;
          llmSel.innerHTML = '<option value="">Stage 3 LLM: Auto (if running)</option>';
          genRunning.forEach(m => {
            const opt = document.createElement('option');
            opt.value = m.name; opt.textContent = `${m.name} (${m.source})`;
            llmSel.appendChild(opt);
          });
          llmSel.value = prevL;
        }
        if (banner) {
          if (!rec) {
            banner.innerHTML = `
              <div style="display:flex;justify-content:space-between;align-items:center;gap:.6rem;flex-wrap:wrap;">
                <strong style="color:var(--gold-soft);">⚡ Fuzzy concept search works right now — pair a local Decision Model + LLM for true forensic reasoning!</strong>
                <span style="display:flex;gap:.4rem;">
                  <a class="btn btn-ghost btn-xs" href="https://roshi.models.local/" target="_blank" rel="noopener">Model Manager ↗</a>
                  <a class="btn btn-ghost btn-xs" href="https://roshi.env.local/" target="_blank" rel="noopener">Environment MCP ↗</a>
                </span>
              </div>
              <div class="muted" style="font-size:.77rem;">
                Zero cloud cost · <code>/v1/systemone</code> runs locally inside <strong>llama.cpp</strong>, <strong>vLLM Semantic Router</strong>, or <strong>Ollama ≥ 0.35</strong>.
                Recommended simultaneous pair for 24 GB VRAM: <strong>THX-01</strong> (322M, ~10 ms/page) + <strong>Qwen3.8-27B Q4_K_M</strong> (or <strong>Gemma 4 26B-A4B MoE</strong>) — or swap with <strong>Karpo Decision 31B</strong> / <strong>Mammoth-1 27B</strong> / multimodal <strong>Clef 27B</strong>.
              </div>`;
            banner.classList.remove('hidden');
          } else {
            banner.classList.add('hidden');
          }
        }
      } catch (e) {}
    }

    async function pulseHeartbeat() {
      const b = document.getElementById('headerHeartbeatBadge');
      if (b) b.textContent = 'Heartbeat: Pulsing…';
      try {
        const res = await fetch('/api/v1/heartbeat', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action: 'pulse' }) }).then(r => r.json());
        if (b) {
          b.textContent = res.all_ok ? 'Heartbeat: Alive ✓' : 'Heartbeat: Check Auth';
          b.className = 'badge ' + (res.all_ok ? 'ok' : 'err');
        }
      } catch (e) { if (b) { b.textContent = 'Heartbeat: Error'; b.className = 'badge err'; } }
    }

    // ─── Load All Data & Index Docs ───
    function setSetupModalOpen(open) {
      document.getElementById('setupModal').classList.toggle('hidden', !open);
      document.body.classList.toggle('modal-locked', open);
    }
    function setModalStatus(text, kind) {
      const box = document.getElementById('modalStatus');
      box.textContent = text;
      box.className = 'status-box' + (kind ? ' ' + kind : '');
      box.classList.remove('hidden');
    }

    async function loadAll() {
      const [sum, ord, mat, ev, hosting] = await Promise.all([
        fetch('/api/v1/summary').then(r => r.json()),
        fetch('/api/v1/orders?limit=1000').then(r => r.json()),
        fetch('/api/v1/matters?limit=100').then(r => r.json()),
        fetch('/api/v1/events?limit=100').then(r => r.json()),
        fetch('/api/v1/hosting').then(r => r.json()).catch(() => null),
      ]);
      STATE.summary = sum;
      STATE.orders = ord.orders || [];
      STATE.matters = mat.matters || [];
      STATE.events = ev.events || [];
      STATE.hosting = hosting;
      STATE.docIndex = {};
      for (const o of STATE.orders) {
        for (const d of [...(o.returned_documents || []), ...(o.filed_documents || [])]) {
          STATE.docIndex[String(d.doc_id)] = { doc: d, order: o };
        }
      }
      renderHosting();

      const accounts = sum.accounts || [];
      const params = new URLSearchParams(window.location.search);
      const urlSetup = params.get('setup') || '';
      const urlAcc = params.get('account') || '';
      const invalidAcc = accounts.find(a => a.auth_state === 'credentials_invalid');
      const needsModal = accounts.length === 0 || Boolean(invalidAcc) || urlSetup === 'account' || urlSetup === 'reauth';
      const reauthAlert = document.getElementById('reauthAlert');
      const badge = document.getElementById('setupBadge');
      const title = document.getElementById('setupTitle');
      if (invalidAcc || urlSetup === 'reauth') {
        const target = invalidAcc || accounts.find(a => a.alias === urlAcc) || accounts[0] || {};
        badge.textContent = 'CREDENTIALS FAILED · ONE LEGAL IS ONLINE';
        badge.className = 'badge err';
        title.textContent = 'Update Your One Legal Credentials';
        reauthAlert.textContent = target.last_auth_error || 'Your stored One Legal credentials did not work while One Legal (idp.onelegal.com) is online. Please update your password below.';
        reauthAlert.classList.remove('hidden');
        if (target.alias) document.getElementById('mAlias').value = target.alias;
        if (target.email) document.getElementById('mEmail').value = target.email;
      } else {
        badge.textContent = 'ACCOUNT ACCESS SETUP REQUIRED';
        badge.className = 'badge warn';
        title.textContent = 'Connect Your One Legal Account';
        reauthAlert.classList.add('hidden');
        if (urlAcc) document.getElementById('mAlias').value = urlAcc;
      }
      setSetupModalOpen(needsModal);

      const st = sum.vault_stats || {};
      const bySt = st.orders_by_status || {};
      const partialRej = Object.entries(bySt).reduce((acc, [k, v]) => acc + (k.toLowerCase().includes('partial') ? v : 0), 0);
      const rejected = bySt['Rejected by Court'] || 0;
      const clerkNoted = STATE.orders.filter(o => o.has_efm_note).length;
      const completeClerk = STATE.orders.filter(o => (o.efm_clerk_comments || '').trim() && String(o.status || '').toLowerCase().includes('complete')).length;

      document.getElementById('kpis').innerHTML = `
        <div class="kpi clickable" onclick="showTab('docket', document.querySelectorAll('.nav-tab')[0]);setStatusFilter('', document.querySelector('#statusPills [data-st=&quot;&quot;]'));">
          <div class="label">Court Filings</div>
          <div class="val">${st.total_orders || 0}</div>
          <div class="sub">${bySt['Complete'] || 0} complete · ${STATE.matters.length} matters</div>
        </div>
        <div class="kpi">
          <div class="label">Local PDF &amp; MD Vault</div>
          <div class="val" style="color:var(--cyan);">${st.converted_documents || 0} <span style="font-size:.9rem;color:var(--muted);">/ ${st.total_documents_indexed || 0}</span></div>
          <div class="sub">${(st.total_pages_indexed || 0).toLocaleString()} searchable pages</div>
        </div>
        <div class="kpi clickable" onclick="showTab('clerknotes', document.querySelectorAll('.nav-tab')[2]);">
          <div class="label">Extracted Clerk Notes</div>
          <div class="val" style="color:var(--amber);">${clerkNoted}</div>
          <div class="sub">${completeClerk ? completeClerk + ' hidden on Complete orders!' : 'From EFM confirmation/rejection PDFs'}</div>
        </div>
        <div class="kpi clickable" onclick="showTab('docket', document.querySelectorAll('.nav-tab')[0]);setStatusFilter('rejected', document.querySelector('#statusPills [data-st=&quot;rejected&quot;]'));">
          <div class="label">Partial / Full Rejects</div>
          <div class="val" style="color:${(partialRej + rejected) ? 'var(--orange)' : 'var(--green)'};">${partialRej} / ${rejected}</div>
          <div class="sub">Click to view rejections</div>
        </div>
        <div class="kpi">
          <div class="label">Filing Safety</div>
          <div class="val" style="font-size:1.08rem;color:var(--green);margin-top:.32rem;">${sum.policy && sum.policy.draft_only_mode ? 'DRAFT ONLY ($0)' : 'GUARDED'}</div>
          <div class="sub">Local SHA-256 chain of custody</div>
        </div>
      `;

      renderCasePills();
      document.getElementById('viewBtnCards').setAttribute('aria-pressed', String(STATE.viewMode === 'cards'));
      document.getElementById('viewBtnTable').setAttribute('aria-pressed', String(STATE.viewMode === 'table'));
      document.getElementById('toggleAllBtn').classList.toggle('hidden', STATE.viewMode !== 'cards');
      renderOrders();
      loadHeartbeatAndModels();

      document.getElementById('mattersBody').innerHTML = STATE.matters.length
        ? STATE.matters.map(m => `<tr><td>${esc(m.matter_number)}</td><td><strong>${esc(m.case_number)}</strong></td><td>${esc(m.case_name)}</td><td>${esc(m.court_name)}</td><td><span class="badge info">${esc(m.status)}</span></td></tr>`).join('')
        : '<tr><td colspan="5" class="muted">No synced matters yet.</td></tr>';
      document.getElementById('eventsBody').innerHTML = STATE.events.length
        ? STATE.events.map(e => `<tr><td style="white-space:nowrap;">${esc(formatShortDate(e.created_at))}</td><td><span class="badge ${e.severity === 'urgent' ? 'err' : 'info'}">${esc(e.severity)}</span></td><td>#${esc(e.order_id)}</td><td>${esc(e.case_number)}</td><td>${esc(e.summary)}</td></tr>`).join('')
        : '<tr><td colspan="5" class="muted">No watch events recorded yet.</td></tr>';
      document.getElementById('accountsJson').textContent = JSON.stringify({ accounts, policy: sum.policy, ecosystem: sum.ecosystem }, null, 2);
    }

    // ─── Actions: Sync, Convert, Enrich, Accounts ───
    async function syncNow() {
      const btn = document.getElementById('syncBtn'), box = document.getElementById('syncStatus'), loader = document.getElementById('syncLoader');
      btn.disabled = true; box.classList.add('hidden'); loader.classList.remove('hidden');
      try {
        const resp = await fetch('/api/v1/sync', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
        const data = await resp.json();
        box.textContent = resp.ok
          ? `Synced ${data.synced_orders || 0} orders, ${data.matters_synced || 0} matters, ${(data.downloaded_files || []).length} downloaded files.`
          : ('Sync error: ' + (data.error || resp.status));
        box.className = 'status-box ' + (resp.ok ? 'ok' : 'err');
        box.classList.remove('hidden');
        await loadAll();
      } catch (e) { box.textContent = 'Sync failed: ' + e; box.className = 'status-box err'; box.classList.remove('hidden'); }
      finally { loader.classList.add('hidden'); btn.disabled = false; }
    }

    async function runEnrichNow() {
      const btn = document.getElementById('enrichBtn');
      btn.disabled = true; btn.textContent = 'Extracting…';
      try {
        const res = await fetch('/api/v1/enrich', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }).then(r => r.json());
        toast(`Updated ${res.orders_updated} orders & ${res.documents_updated} docs (${res.orders_with_clerk_comments} clerk comments, ${res.orders_with_reject_reasons} reject notices).`, 'ok');
        await loadAll();
      } catch (e) { toast('Enrichment error: ' + e); }
      finally { btn.disabled = false; btn.textContent = 'Refresh Notes & Summaries'; }
    }

    function applyConvertProgress(data) {
      const loader = document.getElementById('convLoader'), txt = document.getElementById('convLoaderText'), fill = document.getElementById('convProgFill');
      const box = document.getElementById('convStatus'), btn = document.getElementById('convBtn');
      if (data.status === 'running') {
        loader.classList.remove('hidden'); btn.disabled = true;
        const tot = Number(data.total_target_docs || 0), proc = Number(data.processed || 0);
        if (fill) fill.style.width = tot ? Math.round((proc / tot) * 100) + '%' : '15%';
        const mem = (data.resources && data.resources.memory) || {};
        const sysInfo = mem.available_gb != null ? ` · ${mem.available_gb} GB RAM free` : '';
        txt.textContent = `[${data.resource_profile || 'balanced'}] ${proc}/${tot || '?'} docs · ${data.converted_now || 0} converted${sysInfo} · ${data.current_doc || ''}`;
        return;
      }
      loader.classList.add('hidden'); btn.disabled = false;
      if (data.status === 'completed' || data.status === 'cancelled' || data.status === 'error') {
        box.textContent = data.status === 'error'
          ? ('Convert error: ' + (data.error || 'unknown'))
          : `${data.status === 'cancelled' ? 'Paused cleanly' : 'Done'} in ${data.elapsed_seconds || 0}s: ${data.downloaded_now || 0} downloaded, ${data.converted_now || 0} converted (${data.already_converted || 0} cached), ${data.total_pages_indexed || 0} pp indexed.`;
        box.className = 'status-box ' + (data.status === 'error' ? 'err' : 'ok');
        box.classList.remove('hidden');
      }
    }
    async function startBulkConvert() {
      document.getElementById('convBtn').disabled = true;
      document.getElementById('convStatus').classList.add('hidden');
      document.getElementById('convLoader').classList.remove('hidden');
      await fetch('/api/v1/convert/start', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ include_filed: true, include_returned: true, engine: 'hybrid' }) });
    }
    async function stopBulkConvert() {
      await fetch('/api/v1/convert/stop', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
      document.getElementById('convLoaderText').textContent = 'Pausing cleanly after current document…';
    }

    async function submitModalAccount(ev) {
      ev.preventDefault();
      const btn = document.getElementById('mSubmitBtn'), loader = document.getElementById('modalLoader');
      const verify = document.getElementById('mVerify').checked;
      btn.disabled = true;
      document.getElementById('modalLoaderText').textContent = verify ? 'Encrypting credentials locally and verifying with idp.onelegal.com…' : 'Encrypting credentials locally…';
      loader.classList.remove('hidden');
      document.getElementById('modalStatus').classList.add('hidden');
      try {
        const resp = await fetch('/api/v1/accounts', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            account: document.getElementById('mAlias').value,
            email: document.getElementById('mEmail').value,
            password: document.getElementById('mPassword').value,
            verify_login: verify,
            draft_only_mode: document.getElementById('mDraftOnly').checked,
          }),
        });
        const data = await resp.json();
        document.getElementById('mPassword').value = '';
        if (resp.ok) {
          if (!data.verification_error && window.location.search) window.history.replaceState({}, '', '/');
          setModalStatus('Account encrypted (' + (data.crypto_scheme || 'local vault') + ').' + (data.verification_error ? ' Live login failed: ' + data.verification_error : ' Ready!'), data.verification_error ? 'err' : 'ok');
          await loadAll();
        } else setModalStatus('Error: ' + (data.error || resp.status), 'err');
      } catch (e) { setModalStatus('Request failed: ' + e, 'err'); }
      finally { loader.classList.add('hidden'); btn.disabled = false; }
    }
    async function addAccount(ev) {
      ev.preventDefault();
      const msg = document.getElementById('accMsg'); msg.textContent = 'Encrypting…';
      const resp = await fetch('/api/v1/accounts', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ account: document.getElementById('accAlias').value, email: document.getElementById('accEmail').value, password: document.getElementById('accPassword').value, verify_login: false }),
      });
      const data = await resp.json(); document.getElementById('accPassword').value = '';
      msg.textContent = resp.ok ? 'Saved encrypted.' : ('Error: ' + (data.error || resp.status));
      if (resp.ok) loadAll();
    }

    // ─── Persistent Real-Time SSE Bus (/api/v1/stream) ───
    function connectSse() {
      const pill = document.getElementById('sseBadge');
      const lbl = document.getElementById('sseLabel');
      try {
        if (STATE.sse) STATE.sse.close();
        const es = new EventSource('/api/v1/stream');
        STATE.sse = es;
        es.onopen = () => { pill.classList.remove('reconnecting'); lbl.textContent = 'Live'; };
        es.onerror = () => { pill.classList.add('reconnecting'); lbl.textContent = 'Syncing…'; };
        es.onmessage = ev => {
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
                renderOrders();
                if (STATE.activeDoc && String(STATE.activeDoc.doc_id) === String(msg.doc_id)) updateViewerSummaryBar(entry.doc);
              }
            }
          } catch (_) {}
        };
      } catch (_) {}
    }

    loadAll();
    connectSse();
  </script>
  __INSTALL_WIDGET__
</body>
</html>
"""
    return (
        template
        .replace("__LOGO_IMG__", logo_img)
        .replace("__MODAL_LOGO_IMG__", modal_logo_img)
        .replace("__CRYPTO_DESC__", c_desc)
        .replace("__CANONICAL_URL__", c_url)
        .replace("__VERSION__", ver)
        .replace("__INSTALL_WIDGET__", install_widget)
    )
