---
name: roshi-one-legal-mcp
description: >-
  Manage One Legal (platform.onelegal.com) court eFiling, Physical Court Filing, eService,
  Courtesy Copy Delivery, Service of Process, Sheriff Delivery, Re-Filing rejected orders,
  real-time court clerk status monitoring, encrypted credential storage, and a SHA-256
  conformed-copy SQLite FTS5 vault. Use when the user asks to connect One Legal, monitor
  court filings or rejections, download conformed copies or proofs of service, search their
  litigation docket, or prepare/draft/submit court filings, eService, courtesy copies, or
  service of process orders.
---

# Roshi's One Legal MCP

## Core Workflow

1. **Authenticate safely**:
   - Check status with `one_legal_doctor` or `list_accounts`.
   - For interactive sign-in (recommended for SSO/MFA): call `connect_account(mode="browser")`.
   - For unattended auto-login / silent session refresh: store encrypted credentials locally via `store_credentials(email=..., password=..., verify_login=True)` (uses Windows DPAPI on Windows, 0600 encrypted vault on POSIX).
2. **Monitor dockets & download conformed copies**:
   - Call `sync_docket(download_conformed_docs=True)` to sync orders, matters, Court Clerk messages, eServe recipient open/view events, and automatically archive returned conformed copies with SHA-256 verification under `~/RoshiOneLegal/cases/<case_number>/orders/<order_id>/returned/`.
   - Use `list_orders(status="Rejected by Court")` or `get_order_details(order_id)` to read the exact **Message from the Court Clerk** and check `can_refile`.
   - Configure `manage_watch_rules(action="add", ...)` to publish urgent clerk rejections and conformed-copy arrivals to **Roshi's Agent Board** (`https://roshi.board.local`) and **Roshi's Speech MCP** (`https://roshi.speech.local`).
3. **Prepare & stage court orders safely**:
   - Query live court names, locations, case categories, document types, and courtesy copy service levels with `lookup_court_filing_rules(...)`.
   - Always start with `mode="dry_run"` (validates local PDFs, SHA-256, 255-char clerk note limit, and policy caps) or `mode="save_draft", dry_run=False` (stages the complete order inside One Legal's serialized wizard and clicks **SAVE DRAFT** — zero fees charged, zero court submission).
   - Only pass `mode="submit", dry_run=False, confirm_submit=True` after explicit user confirmation of the exact court, case, documents, recipients, and fees.
4. **Local Court-Clerk Dashboard & Opt-In Intranet (LAN) Hosting**:
   - Launch `manage_dashboard(action="start")` to open `https://roshi.onelegal.local/`.
   - Defaults strictly to `local_only`. Use `manage_hosting(action="status"|"enable_intranet"|"disable_intranet"|"rotate_token")` (or the dashboard Hosting card / `roshi-one-legal-cli hosting ...`) to toggle opt-in LAN access with mandatory Bearer token auth and `https://roshi.servers.local/` sync. Raw tokens are never returned in status calls.
