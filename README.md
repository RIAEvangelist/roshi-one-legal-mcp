<!-- mcp-name: io.github.RIAEvangelist/roshi-one-legal-mcp -->

<p align="center">
  <a href="https://riaevangelist.github.io/roshi-one-legal-mcp/"><img src="assets/roshi-one-legal-mcp-header.png" alt="Roshi's One Legal MCP — Court Filing, eService, Service of Process, Courtesy Copies &amp; Conformed Vault" width="100%" /></a>
</p>

<h1 align="center">Roshi's One Legal MCP</h1>

<p align="center">
  <strong>Court Filing (eFiling &amp; Physical) · eService · Service of Process · Courtesy Copy Delivery · Sheriff Delivery · Clerk Rejection Monitoring · SHA-256 Conformed-Copy Vault</strong><br/>
  First-class local MCP server, standalone CLI, and localhost Court-Clerk Dashboard for <strong>Hermes</strong>, <strong>OpenClaw</strong>, <strong>goose</strong>, <strong>Cline</strong>, <strong>VS Code</strong>, <strong>Antigravity</strong>, <strong>Claude Code</strong>, <strong>OpenAI Codex</strong>, and open-source AI stacks.
</p>

<p align="center">
  <a href="https://riaevangelist.github.io/roshi-one-legal-mcp/"><strong>Documentation Site</strong></a>
  &nbsp;&middot;&nbsp;
  <a href="https://riaevangelist.github.io/roshi-one-legal-mcp/filing.html">Filing &amp; Serving</a>
  &nbsp;&middot;&nbsp;
  <a href="https://riaevangelist.github.io/roshi-one-legal-mcp/monitoring.html">Clerk Monitoring</a>
  &nbsp;&middot;&nbsp;
  <a href="https://riaevangelist.github.io/roshi-one-legal-mcp/tools.html">MCP Tools</a>
  &nbsp;&middot;&nbsp;
  <a href="https://riaevangelist.github.io/roshi-one-legal-mcp/cli.html">CLI &amp; Hosts</a>
  &nbsp;&middot;&nbsp;
  <a href="https://riaevangelist.github.io/roshi-one-legal-mcp/security.html">Credential Vault &amp; Safety</a>
  &nbsp;&middot;&nbsp;
  <a href="https://github.com/RIAEvangelist/roshi-one-legal-mcp"><strong>GitHub Repository</strong></a>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-v0.1.3-d4a853?style=flat-square" alt="Version v0.1.3" />
  <img src="https://img.shields.io/badge/python-%3E%3D3.10-38bdf8?style=flat-square" alt="Python >=3.10" />
  <img src="https://img.shields.io/badge/MCP-2.x%20stdio%20%2B%20HTTP-0ea5e9?style=flat-square" alt="MCP 2.x stdio + HTTP" />
  <img src="https://img.shields.io/badge/hosts-Hermes%20%7C%20Antigravity%20%7C%20Claude%20%7C%20Codex%20%7C%20VS%20Code-1e293b?style=flat-square" alt="Hermes | Antigravity | Claude | Codex | VS Code" />
  <img src="https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-34d399?style=flat-square" alt="Windows | macOS | Linux" />
  <img src="https://img.shields.io/badge/license-MIT-d4a853?style=flat-square" alt="MIT License" />
</p>

<p align="center">
  <strong>Directories &amp; Registries:</strong>
  <a href="https://pypi.org/project/roshi-one-legal-mcp/">PyPI</a> &nbsp;&middot;&nbsp;
  <a href="https://registry.modelcontextprotocol.io/v0.1/servers?search=io.github.RIAEvangelist/roshi-one-legal-mcp">Official MCP Registry</a> &nbsp;&middot;&nbsp;
  <a href="https://glama.ai/mcp/servers/@RIAEvangelist/roshi-one-legal-mcp"><strong>Glama Directory</strong></a> &nbsp;&middot;&nbsp;
  <a href="https://github.com/RIAEvangelist/roshi-one-legal-mcp">GitHub Repository</a>
  &nbsp;&middot;&nbsp;
  <a href="https://riaevangelist.github.io/roshi-one-legal-mcp/">Documentation Site</a>
</p>

<p align="center">
  <a href="https://glama.ai/mcp/servers/@RIAEvangelist/roshi-one-legal-mcp">
    <img width="380" height="200" src="https://glama.ai/mcp/servers/@RIAEvangelist/roshi-one-legal-mcp/badge" alt="Roshi's One Legal MCP on Glama" />
  </a>
</p>

> **100% Local-First Software:** Installed and run locally on **your own machine, device, or private server** — never a cloud SaaS. All data, vaults, and credentials remain on hardware you control (defaults to `local_only`; optional Bearer-authenticated Intranet/LAN hosting is opt-in).

---

## Why Roshi's One Legal MCP?

One Legal (`platform.onelegal.com`) powers California, Nevada, and Federal court eFiling, eService, Courtesy Copy Delivery, Service of Process, and Sheriff Delivery—but exposes **no public developer API or webhooks**. **Roshi's One Legal MCP** bridges that gap cleanly, locally, and safely:

- **Encrypted Multi-Account Vault & Silent Auto-Login**: Add one or more One Legal accounts via the localhost dashboard UI, CLI (`roshi-one-legal-cli add-account`), MCP (`add_account`), or interactive Chrome/Edge SSO/MFA login. Credentials and session cookies are encrypted locally with **Windows DPAPI** (on Windows) or **PBKDF2-HMAC-SHA256 + owner-only `0600` keyfile** (on macOS/Linux) under `~/.roshi-one-legal-mcp/`—never stored in plaintext and never exposed to LLMs or logs.
- **Direct Fast JSON API + Serialized Order Wizard**: Combines One Legal's live MVC JSON endpoints (`MattersOrderStatus/GetSearchResults`, `Drafts/GetDraftListItems`, `CourtInfo/*`, `BillingCenter/*`) and Matters/Downloads BFF (`prod-s2-ol-platform-bff.onelegal.com/api/v1`) with a **per-account serialized Playwright wizard engine** that safely handles One Legal's server-side ASP.NET Session state.
- **Draft-First Legal & Financial Guardrails**: Every order tool defaults strictly to `mode="dry_run"` (validates local PDFs, SHA-256 hashes, 255-char clerk note limits, and policy caps). Use `mode="save_draft"` to stage complete orders inside One Legal's Drafts with **zero fees charged**; live submission requires `mode="submit"`, `dry_run=False`, AND `confirm_submit=True`—and can be disabled completely via a **CLI-locked `draft_only_mode`** policy!
- **Court Clerk Rejection Monitoring & SHA-256 Conformed-Copy Vault**: Incremental polling detects every `Complete` (conformed copy ready), `Rejected by Court` (capturing exact **Message from the Court Clerk** & **Message from One Legal** + `RE-FILE` status), `Action Needed`, `Serve Failed`, and **eServe recipient open/view** event—auto-downloading conformed copies, confirmation receipts, and invoices into `~/RoshiOneLegal/` indexed with **SQLite FTS5**.
- **Zero Vendor Lock-In & Roshi/TWiN Ecosystem Native**: Works across **Hermes**, **OpenClaw**, **goose**, **Cline**, **Continue**, **VS Code**, **Antigravity**, **Claude Code**, **OpenAI Codex**, and custom scripts. Auto-registers with **`roshi-server-manager-mcp`** (`https://roshi.servers.local`) under `https://roshi.onelegal.local`, publishes docket alerts to **`roshi-agent-board-mcp`** (`https://roshi.board.local`), and announces urgent clerk notices via **`roshi-speech-mcp`** (`https://roshi.speech.local`).

---

## Quick Start (All AI Hosts & Local Stacks)

### 1. Zero-Touch MCP Config (Hermes, OpenClaw, goose, Cline, Antigravity, Claude Code, Codex)

```json
{
  "mcpServers": {
    "roshi-one-legal-mcp": {
      "command": "python",
      "args": ["C:/path/to/roshi-one-legal-mcp/bootstrap_mcp.py"]
    }
  }
}
```

### 2. Local Editable Install & Standalone CLI

```powershell
# Windows PowerShell
.\setup.ps1
.\onelegal-tool.ps1 doctor
.\onelegal-tool.ps1 add-account --account default --email you@firm.com --verify
.\onelegal-tool.ps1 sync --download-docs
.\onelegal-tool.ps1 dashboard
```

```bash
# macOS / Linux
./setup.sh
roshi-one-legal-cli doctor
roshi-one-legal-cli add-account --account default --email you@firm.com --verify
roshi-one-legal-cli sync --download-docs
roshi-one-legal-cli dashboard
```

---

## Adding Your One Legal Account (4 Flexible Ways)

| Method | Best For | Where Credentials Live |
|---|---|---|
| **Local Dashboard UI** (`https://roshi.onelegal.local` → *Accounts & Policy*) | Highest privacy — password never enters AI chat context | Encrypted at `~/.roshi-one-legal-mcp/accounts/<slug>/credentials.enc` |
| **CLI Prompt** (`roshi-one-legal-cli add-account --email you@firm.com`) | Terminal/Hermes/automation users (`getpass` hidden input) | Encrypted via Windows DPAPI / `0600` local vault |
| **MCP Tool** (`add_account` / `store_credentials`) | Direct agent-assisted onboarding | Encrypted immediately; never returned in tool output |
| **Interactive Browser** (`connect_account(mode="browser")`) | SSO / MFA accounts without storing a password | Isolated persistent browser profile + encrypted cookies |

---

## MCP Tool Catalog (26 Tools)

| Category | Tools |
|---|---|
| **Accounts & Diagnostics** | `one_legal_doctor`, `list_accounts`, `add_account`, `store_credentials`, `connect_account`, `remove_account`, `set_default_account` |
| **Docket Monitoring & Vault** | `sync_docket`, `list_orders`, `get_order_details`, `search_docket`, `download_order_documents`, `export_docket` |
| **Cases, Matters & Billing** | `list_cases_and_matters`, `list_drafts`, `lookup_court_filing_rules`, `get_billing_summary` |
| **Court Filing & Service** | `create_filing_order`, `create_eservice_order`, `create_courtesy_copy_order`, `create_service_of_process_order`, `refile_rejected_order` |
| **Automation, Safety, Hosting & UI** | `manage_watch_rules`, `manage_policy`, `manage_hosting`, `manage_dashboard` |

---

## Filing Safety & Privacy Policy (CLI-Lockable)

Lock down agent permissions directly from your terminal so no AI agent can weaken them:

```bash
# Allow AI agents to prepare & SAVE DRAFTS in One Legal, but block live paid submissions:
roshi-one-legal-cli policy draft-only-on
roshi-one-legal-cli policy set-cap --max-fee 250
roshi-one-legal-cli policy lock
```

All private state stays outside source repositories:
- `~/.roshi-one-legal-mcp/` — encrypted credentials, session cookies, isolated browser profiles, watch rules, lockable policy
- `~/RoshiOneLegal/` — SQLite FTS5 docket database (`vault.db`), SHA-256 conformed copies, receipts, invoices, audit screenshots
- `~/OneLegalExports/` — Markdown, CSV, and JSON docket reports

## Local-Only & Opt-In Intranet (LAN) Hosting

- Defaults strictly to **`local_only`** (`https://roshi.onelegal.local/`).
- Toggle **Intranet (LAN)** access from the dashboard's **Hosting & Intranet (LAN) Access** card (`https://roshi.onelegal.local/`), via `manage_hosting(action="status"|"enable_intranet"|"disable_intranet"|"rotate_token")`, `GET/POST /api/v1/hosting`, or the CLI:

```bash
roshi-one-legal-cli hosting status
roshi-one-legal-cli hosting enable-intranet
roshi-one-legal-cli hosting rotate-token
roshi-one-legal-cli hosting disable-intranet
```

- Enabling Intranet auto-generates an `rsh_...` Bearer token at `~/.roshi-one-legal-mcp/hosting.json` (`0600` on POSIX), requires Bearer auth on all non-loopback requests, syncs exposure policy with `https://roshi.servers.local/`, and keeps raw token reveal strictly loopback-only.

## Accessibility & Internationalization (WAI-ARIA 1.2 + 10 Locales)

The documentation site ([`site/app.js`](site/app.js)), local Litigation Sanctuary Studio ([`one_legal_mcp/sanctuary_ui.py`](one_legal_mcp/sanctuary_ui.py), [`one_legal_mcp/dashboard.py`](one_legal_mcp/dashboard.py)), and Intranet sign-in gate ([`one_legal_mcp/lan_share.py`](one_legal_mcp/lan_share.py)) support standards-based accessibility and localization:

- **WAI-ARIA 1.2 & Keyboard Ergonomics:** Semantic landmarks, skip-to-content navigation, accessible labels/live status announcements, and keyboard focus flows.
- **10 Languages with RTL Support (`Intl.Locale`):** Browser auto-detection and switcher support for `en`, `es`, `fr`, `de`, `pt`, `ar` (RTL `dir="rtl"`), `zh`, `ja`, `hi`, and `vi`.

## The Wizard Nexus & Roshi Ecosystem

**Roshi's One Legal MCP** is built by **RIAEvangelist (Roshi)** as part of **The Wizard Nexus (TWiN)** local-first AI & litigation transparency ecosystem:

- **The Wizard Nexus:** [https://thewizardnexus.com/](https://thewizardnexus.com/) · **Technology & Architecture:** [https://thewizardnexus.com/technology.html](https://thewizardnexus.com/technology.html)
- **Roshi MCP Environment & Storefront:** [https://roshi.thewizardnexus.com/](https://roshi.thewizardnexus.com/)
- **Companion TWiN Platforms:** **Redress** ([https://redress.thewizardnexus.com/](https://redress.thewizardnexus.com/)) · **Sentinel** ([https://sentinel.thewizardnexus.com/](https://sentinel.thewizardnexus.com/)) · **PreCrisis** ([https://precrisis.ai/](https://precrisis.ai/))
- **Documentation Site:** [https://riaevangelist.github.io/roshi-one-legal-mcp/](https://riaevangelist.github.io/roshi-one-legal-mcp/)

## License

MIT © 2026 RIAEvangelist (Roshi) — see [LICENSE](LICENSE). Commercial storefront & ecosystem information: [https://roshi.thewizardnexus.com/](https://roshi.thewizardnexus.com/).
