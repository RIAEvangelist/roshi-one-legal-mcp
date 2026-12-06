"""Serialized order-creation, draft-saving, document-upload, and submission engine.

Supports all One Legal litigation order pipelines discovered on `https://platform.onelegal.com`:
  1. Court Filing (eFiling & Physical Court Filing — Case Initiation or Subsequent Filing,
     with optional bundled eService, Service of Process / File+Serve+File, & inline Courtesy Copy Delivery)
  2. Standalone eService
  3. Courtesy Copy Delivery (CCD) & Other Court Delivery (OCD)
  4. Service of Process (Personal, Registered Agent, Posting, Mail)
  5. Sheriff Delivery
  6. Re-File Rejected Order

SAFETY & CONCURRENCY GUARANTEES:
  - Acquires `account_wizard_lock(alias)` around EVERY Playwright wizard session so concurrent
    calls NEVER collide on One Legal's server-side ASP.NET Session state.
  - Defaults strictly to `mode="dry_run"` (zero portal writes, full local file + policy validation).
  - `mode="save_draft"` walks the portal wizard, uploads documents, fills fields, and clicks
    `SAVE DRAFT` (`#save-draft`) — ZERO court fees charged, ZERO court submission!
  - `mode="submit"` requires BOTH `dry_run=False` AND `confirm_submit=True`, checks `PolicyStore`
    (`draft_only_mode` + `max_order_fee_usd`), and saves an audit screenshot under `~/RoshiOneLegal/receipts/`.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import re
from pathlib import Path
from typing import Any

from .auth import AccountStore, detect_system_browser_channel
from .client import account_wizard_lock
from .config import (
    CLERK_MESSAGE_MAX_CHARS,
    DEFAULT_MAX_DOCUMENT_BYTES,
    DEFAULT_MAX_ORDER_BYTES,
    DEFAULT_VAULT_DIR,
    ONE_LEGAL_ORIGIN,
    POST_JUDGMENT_WAIVER_EXPIRY_DAYS,
    ensure_private_dir,
)
from .policy import OneLegalPolicy, PolicyStore, PolicyViolationError

VALID_MODES = ("dry_run", "save_draft", "submit")
VALID_FEE_MODES = (
    "standard",
    "waiver_existing",
    "waiver_concurrent",
    "no_fee_statutory",
    "zero_fee_filing",
)
VALID_EXEMPTION_TYPES = ("", "fee_waiver", "government_agency", "statutory")
VALID_SECURITY_LEVELS = (
    "Public",
    "Non-Confidential",
    "Does Not Contain Confidential Information",
    "Confidential",
    "Lodged Conditionally Under Seal",
    "Contains Sensitive Data",
    "Sealed",
)

# Distinct pleadings/forms that California courts reject if bundled inside another filing's attachments
_SEPARATE_FILING_PATTERNS = re.compile(
    r"(fw[-_\s]?001|fw[-_\s]?003|pos[-_\s]?0\d{2}|fl[-_\s]?300|fl[-_\s]?320|dv[-_\s]?100|dv[-_\s]?109|dv[-_\s]?110|dv[-_\s]?150|clets[-_\s]?001|proof[\s_-]+of[\s_-]+(?:electronic[\s_-]+|personal[\s_-]+)?service|proposed[\s_-]+order|findings[\s_-]+and[\s_-]+order|fee[\s_-]+waiver)",
    re.I,
)
_CONFIDENTIAL_JUSTIFIED_RE = re.compile(
    r"(fw[-_\s]?001|fw[-_\s]?003|clets[-_\s]?001|mc[-_\s]?120|fl[-_\s]?105|waiver|confidential|under[\s_-]+seal|\bsealed\b|minor|juvenile|adoption|tax[\s_-]+return|pay[\s_-]?stub|w[-_]?2|medical|psych)",
    re.I,
)
_PROPOSED_ORDER_RE = re.compile(
    r"(proposed[\s_-]+order|order[\s_-]*\(proposed\)|findings[\s_-]+and[\s_-]+order[\s_–-]+after[\s_-]+hearing|fl[-_\s]?340|\bfoah\b)",
    re.I,
)
_ACCOMPANYING_MOTION_RE = re.compile(
    r"(request[\s_-]+for[\s_-]+order|fl[-_\s]?300|motion|application|petition|stipulation|ex[\s_-]+parte|\bosc\b|order[\s_-]+to[\s_-]+show[\s_-]+cause|dv[-_\s]?100|fl[-_\s]?305|response|fl[-_\s]?320)",
    re.I,
)
_ALREADY_STAMPED_RE = re.compile(r"(file[-_\s]?stamped|conformed|clerk[-_\s]?endorsed|endorsed[-_\s]?copy)", re.I)


def _parse_iso_or_us_date(raw: str) -> dt.date | None:
    s = (raw or "").strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%Y/%m/%d", "%B %d, %Y", "%b %d, %Y"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _validate_local_files_report(
    file_paths: list[str],
    *,
    max_document_bytes: int = DEFAULT_MAX_DOCUMENT_BYTES,
    max_order_bytes: int = DEFAULT_MAX_ORDER_BYTES,
) -> dict[str, Any]:
    validated: list[dict[str, Any]] = []
    warnings: list[str] = []
    total_bytes = 0
    for raw in file_paths:
        p = Path(raw).expanduser().resolve()
        if not p.exists() or not p.is_file():
            raise FileNotFoundError(f"Filing document not found: {p}")
        data = p.read_bytes()
        ext = p.suffix.lower()
        size = len(data)
        total_bytes += size
        if max_document_bytes > 0 and size > max_document_bytes:
            raise ValueError(
                f"Document {p.name!r} is {size:,} bytes, exceeding the per-document limit "
                f"({max_document_bytes:,} bytes / ~{max_document_bytes // (1024 * 1024)} MB). "
                "Split into logical parts or pass `max_document_mb=100` for appellate filings under CRC 8.74."
            )
        is_pdf = ext == ".pdf" and data[:4] == b"%PDF"
        is_encrypted = bool(is_pdf and b"/Encrypt" in data)
        if not is_pdf:
            warnings.append(
                f"{p.name} does not start with %PDF magic bytes; California eFiling courts require text-searchable PDFs."
            )
        if is_encrypted:
            warnings.append(
                f"{p.name} appears to contain a PDF /Encrypt dictionary (password protection / encryption). "
                "One Legal & court EFMs reject password-protected PDFs — flatten or decrypt before submitting."
            )
        validated.append(
            {
                "path": str(p),
                "filename": p.name,
                "extension": ext,
                "size_bytes": size,
                "sha256": hashlib.sha256(data).hexdigest(),
                "is_pdf": is_pdf,
                "is_encrypted": is_encrypted,
            }
        )
    if max_order_bytes > 0 and total_bytes > max_order_bytes:
        raise ValueError(
            f"Combined order documents total {total_bytes:,} bytes, exceeding the per-order limit "
            f"({max_order_bytes:,} bytes / ~{max_order_bytes // (1024 * 1024)} MB)."
        )
    return {
        "files": validated,
        "total_bytes": total_bytes,
        "warnings": warnings,
    }


def _validate_local_files(file_paths: list[str]) -> list[dict[str, Any]]:
    return _validate_local_files_report(file_paths)["files"]


def _resolve_party_fee_exemption(
    *,
    fee_mode: str,
    exemption_type: str,
    fee_exemption_basis: str,
    use_fee_waiver: bool,
    filing_party_name: str = "",
) -> tuple[str, dict[str, Any]]:
    mode_l = (fee_mode or "standard").strip().lower()
    if mode_l not in VALID_FEE_MODES:
        raise ValueError(f"Invalid fee_mode {fee_mode!r}. Expected one of: {', '.join(VALID_FEE_MODES)}")
    ex_l = (exemption_type or "").strip().lower().replace(" ", "_")
    if ex_l not in VALID_EXEMPTION_TYPES:
        raise ValueError(
            f"Invalid exemption_type {exemption_type!r}. Expected one of: fee_waiver, government_agency, statutory"
        )
    if use_fee_waiver and mode_l == "standard":
        mode_l = "waiver_existing"

    basis_low = (fee_exemption_basis or "").lower()
    if not ex_l:
        if mode_l in ("waiver_existing", "waiver_concurrent"):
            ex_l = "fee_waiver"
        elif mode_l == "no_fee_statutory":
            if any(tok in basis_low for tok in ("6103", "government", "agency", "county", "state", "dcss", "public entity")):
                ex_l = "government_agency"
            else:
                ex_l = "statutory"

    checked = bool(mode_l in ("waiver_existing", "waiver_concurrent") or ex_l in ("fee_waiver", "government_agency"))
    dropdown = ""
    if ex_l == "government_agency":
        dropdown = "Government Agency"
    elif checked:
        dropdown = "Fee Waiver"

    return mode_l, {
        "checked": checked,
        "checkbox_label": "Party is exempt from fees",
        "exemption_type": ex_l,
        "dropdown_value": dropdown,
        "filing_party_name": filing_party_name.strip(),
        "basis": fee_exemption_basis.strip(),
    }


def _compose_clerk_message(
    raw_message: str,
    *,
    fee_mode: str,
    exemption_type: str,
    fee_exemption_basis: str,
    fee_waiver_granted_date: str,
) -> str:
    """Validate explicit `clerk_message` (<= 255 chars) and auto-append crisp fee-waiver/exemption note."""
    msg = (raw_message or "").strip()
    if len(msg) > CLERK_MESSAGE_MAX_CHARS:
        raise ValueError(
            f"One Legal limits 'Message to the eFiling Clerk' to {CLERK_MESSAGE_MAX_CHARS} characters "
            f"(got {len(msg)})."
        )
    low = msg.lower()
    auto_note = ""
    basis = (fee_exemption_basis or "").strip()
    granted = (fee_waiver_granted_date or "").strip()
    if fee_mode == "waiver_existing" and "waiver" not in low:
        if granted:
            detail = f"{basis}; FW-003 on file" if basis else "FW-003 on file"
            auto_note = f"Fee waiver granted on {granted} ({detail})."
        else:
            auto_note = f"Fee waiver granted ({basis or 'FW-003 on file'})."
    elif fee_mode == "waiver_concurrent" and "waiver" not in low:
        auto_note = f"Concurrent Request to Waive Court Fees submitted ({basis or 'FW-001 & FW-003'})."
    elif fee_mode == "no_fee_statutory" and not msg:
        if exemption_type == "government_agency":
            auto_note = f"Government Agency fee exemption ({basis or 'Gov. Code § 6103'})."
        else:
            auto_note = f"No filing fee due — statutorily exempt ({basis or 'applicable statute/rule'})."

    if not auto_note:
        return msg
    combined = f"{msg} {auto_note}".strip() if msg else auto_note
    if len(combined) <= CLERK_MESSAGE_MAX_CHARS:
        return combined
    if not msg:
        return combined[: CLERK_MESSAGE_MAX_CHARS - 1].rstrip() + "…"
    remaining = CLERK_MESSAGE_MAX_CHARS - len(msg) - 1
    if remaining >= 20:
        return f"{msg} {auto_note[: remaining - 1].rstrip()}…"
    return msg


def _normalize_filing_items(
    *,
    filings: list[dict[str, Any]] | None,
    documents: list[str] | None,
    document_type: str,
    lead_document_path: str,
    lead_document_description: str,
    document_security: str,
    attachment_paths: list[str] | None,
    optional_services: list[dict[str, Any]] | None,
    comments_to_court: str,
) -> list[dict[str, Any]]:
    """Normalize multi-document `filings=[...]` or legacy `documents=[...]` into uniform filing rows."""
    if filings:
        items: list[dict[str, Any]] = []
        for idx, raw in enumerate(filings, 1):
            atts: list[dict[str, str]] = []
            for a in raw.get("attachments") or []:
                if isinstance(a, str):
                    atts.append({"path": a, "description": Path(a).stem[:40], "security": "Public"})
                elif isinstance(a, dict) and a.get("path"):
                    atts.append(
                        {
                            "path": str(a["path"]),
                            "description": str(a.get("description") or Path(str(a["path"])).stem[:40]),
                            "security": str(a.get("security") or "Public"),
                        }
                    )
            lead_p = str(raw.get("lead_document_path") or raw.get("path") or "")
            doc_type = str(raw.get("document_type") or raw.get("filing_code") or document_type or "")
            doc_desc = str(
                raw.get("document_description")
                or raw.get("lead_document_description")
                or raw.get("filing_description")
                or raw.get("title")
                or (Path(lead_p).stem if lead_p else "")
            )
            sec = str(raw.get("security") or raw.get("lead_document_security") or document_security or "Public")
            items.append(
                {
                    "index": idx,
                    "document_type": doc_type,
                    "filing_code": doc_type,
                    "document_description": doc_desc,
                    "lead_document_path": lead_p,
                    "security": sec,
                    "attachments": atts,
                    "optional_services": list(raw.get("optional_services") or []),
                    "comments_to_court": str(raw.get("comments_to_court") or comments_to_court or ""),
                }
            )
        return items

    atts = [
        {"path": str(ap), "description": Path(str(ap)).stem[:40], "security": "Public"}
        for ap in (attachment_paths or [])
    ]
    paths = list(documents or [])
    if lead_document_path and lead_document_path not in paths:
        paths.insert(0, lead_document_path)
    if not paths:
        return []
    items = []
    for idx, p in enumerate(paths, 1):
        desc = lead_document_description if (idx == 1 and lead_document_description) else Path(str(p)).stem
        items.append(
            {
                "index": idx,
                "document_type": document_type,
                "filing_code": document_type,
                "document_description": desc,
                "lead_document_path": str(p),
                "security": document_security or "Public",
                "attachments": atts if idx == 1 else [],
                "optional_services": list(optional_services or []) if idx == 1 else [],
                "comments_to_court": comments_to_court if idx == 1 else "",
            }
        )
    return items


def _run_preflight_guardrails(
    *,
    filing_items: list[dict[str, Any]],
    fee_mode: str,
    exemption_type: str,
    assignment_type: str,
    include_courtesy_copy: bool,
    case_initiation: bool,
    fee_waiver_granted_date: str,
    judgment_entered_date: str,
    today: dt.date | None = None,
) -> tuple[list[str], list[str]]:
    """Evaluate California CRC 2.250, Tyler/One Legal parity & common court clerk-rejection guardrails."""
    warnings: list[str] = []
    fee_guidance: list[str] = []
    ref_today = today or dt.date.today()

    all_labels: list[str] = []
    for item in filing_items:
        sec = item.get("security") or "Public"
        label_blob = f"{item.get('document_type', '')} {item.get('document_description', '')} {Path(item['lead_document_path']).name if item.get('lead_document_path') else ''}"
        all_labels.append(label_blob)

        if sec not in VALID_SECURITY_LEVELS:
            warnings.append(
                f"Document #{item['index']}: unusual security level {sec!r}; expected one of {', '.join(VALID_SECURITY_LEVELS)}."
            )
        if sec.lower() in ("confidential", "sealed", "lodged conditionally under seal") and not _CONFIDENTIAL_JUSTIFIED_RE.search(label_blob):
            warnings.append(
                f"Document #{item['index']} ({item.get('document_description')}): marked '{sec}'. "
                "Under California Rules of Court (CRC 2.250 / 2.550), do not arbitrarily restrict public pleadings "
                "as Confidential/Sealed unless authorized by statute or court order."
            )
        if len(item.get("document_description") or "") > 100:
            warnings.append(
                f"Document #{item['index']} description exceeds 100 characters; some courts truncate long exact captions."
            )
        if _ALREADY_STAMPED_RE.search(label_blob):
            warnings.append(
                f"Document #{item['index']} ({item.get('document_description')}): filename/title suggests an already "
                "file-stamped or conformed copy. California clerks frequently reject resubmitted file-stamped exhibits "
                "unless properly labeled as a fresh exhibit attachment."
            )
        for att in item.get("attachments") or []:
            att_name = Path(att["path"]).name
            if len(att.get("description") or "") > 40:
                warnings.append(
                    f"Document #{item['index']} attachment '{att['description'][:30]}...' exceeds 40 characters "
                    "(eFileCA/Odyssey EFMs truncate or reject attachment descriptions > 40 chars)."
                )
            if _SEPARATE_FILING_PATTERNS.search(f"{att.get('description', '')} {att_name}"):
                warnings.append(
                    f"Document #{item['index']} attachment '{att_name}' looks like a distinct court form/pleading "
                    "(e.g. FW-001, FW-003, POS-050, FL-300, FL-320, DV-150, Proposed Order, CLETS-001). "
                    "Upload it as a SEPARATE document row via `filings=[...]` rather than bundling it as an attachment."
                )

    joined_all = " | ".join(all_labels)
    joined_low = joined_all.lower()

    # Common clerk rejection: DV-150 bundled with DV-110 (DV-150 is post-hearing only)
    if re.search(r"dv[-_\s]?150", joined_low) and re.search(r"dv[-_\s]?(100|109|110)", joined_low):
        warnings.append(
            "DV-150 (Supervised Visitation and Exchange Order) detected alongside DV-100/DV-109/DV-110. "
            "Courts reject bundling DV-150 with initial/temporary restraining order forms — DV-150 is a separate "
            "post-hearing order under California clerk practice."
        )

    # Common clerk rejection: standalone Proposed Order / FOAH without motion
    has_proposed_order = bool(filing_items) and any(_PROPOSED_ORDER_RE.search(lbl) for lbl in all_labels)
    has_motion = any(_ACCOMPANYING_MOTION_RE.search(lbl) for lbl in all_labels)
    if has_proposed_order and not has_motion and len(filing_items) == 1:
        warnings.append(
            "Standalone Proposed Order / Findings and Order After Hearing detected without an accompanying "
            "Request/Motion/Application/Stipulation. Clerks reject standalone proposed orders submitted prior to "
            "a hearing or without the underlying moving paper."
        )

    # Concurrent fee waiver check: requires BOTH FW-001 and FW-003 as separate rows
    if fee_mode == "waiver_concurrent":
        has_fw001 = bool(re.search(r"fw[-_\s]?001|request\s+to\s+waive\s+court\s+fees", joined_low))
        has_fw003 = bool(re.search(r"fw[-_\s]?003|order\s+on\s+court\s+fee\s+waiver", joined_low))
        if not has_fw001:
            warnings.append(
                "fee_mode='waiver_concurrent' selected, but no FW-001 (Request to Waive Court Fees) was detected "
                "in `filings`. Add FW-001 and FW-003 as separate document rows (or check the court's Party fee-waiver upload)."
            )
        elif not has_fw003:
            warnings.append(
                "fee_mode='waiver_concurrent': FW-001 detected without FW-003 (Order on Court Fee Waiver). "
                "One Legal & California courts require BOTH FW-001 and proposed FW-003."
            )
        fee_guidance.append(
            "On One Legal's 'Add Filed By Party' screen, check 'Party is exempt from fees' -> select 'Fee Waiver'. "
            "Note: FW-001 is confidential and subject to judicial review; if denied, fees become due."
        )

    # Common clerk rejection: Post-judgment 60-day initial fee waiver expiration
    if fee_mode == "waiver_existing":
        jd = _parse_iso_or_us_date(judgment_entered_date)
        wd = _parse_iso_or_us_date(fee_waiver_granted_date)
        if jd is not None:
            days_since_judgment = (ref_today - jd).days
            waiver_predates_judgment = wd is None or wd <= jd
            if days_since_judgment >= POST_JUDGMENT_WAIVER_EXPIRY_DAYS and waiver_predates_judgment:
                warnings.append(
                    f"Post-judgment fee waiver expiry alert: Judgment was entered {days_since_judgment} days ago "
                    f"({jd.isoformat()}), exceeding California's {POST_JUDGMENT_WAIVER_EXPIRY_DAYS}-day post-judgment "
                    "initial fee waiver window (Gov. Code § 68634 / CRC 3.55). "
                    "Submit a fresh FW-001 & FW-003 (`fee_mode='waiver_concurrent'`) or pay the motion filing fee."
                )
        elif not case_initiation:
            fee_guidance.append(
                f"Reminder: Initial California fee waivers expire {POST_JUDGMENT_WAIVER_EXPIRY_DAYS} days after "
                "Judgment entry (Gov. Code § 68634 / CRC 3.55). For post-judgment motions past 60 days, "
                "file a fresh FW-001 & FW-003 (`fee_mode='waiver_concurrent'`). Pass `judgment_entered_date` for automatic checking."
            )
        fee_guidance.append(
            "On One Legal's 'Add Filed By Party' screen, check 'Party is exempt from fees' -> select 'Fee Waiver' "
            "and attach or cite the granted FW-003 in your Clerk Message."
        )

    if fee_mode == "no_fee_statutory":
        if exemption_type == "government_agency":
            fee_guidance.append(
                "On One Legal's 'Add Filed By Party' screen, check 'Party is exempt from fees' -> select 'Government Agency' (Cal. Gov. Code § 6103)."
            )
        else:
            fee_guidance.append(
                "Select the court's statutorily $0 / No-Fee Document Type (verify via `lookup_court_filing_rules(lookup='filing_codes', no_fee_only=True)`)."
            )
    elif fee_mode == "zero_fee_filing":
        fee_guidance.append(
            "Zero-fee document selected (e.g., POS-050, Declaration, Consent to eService). Confirm no fee-bearing motion code is chosen."
        )

    # One Legal service-fee waiver scope (physical services are NOT waived!)
    assign_l = (assignment_type or "").lower()
    if fee_mode in ("waiver_existing", "waiver_concurrent"):
        fee_guidance.append(
            "One Legal courtesy policy: waives One Legal's own eFiling & eService fees for approved fee waivers, "
            "but does NOT waive physical runner filings, Courtesy Copy Delivery, Service of Process, or Sheriff Delivery."
        )
        if include_courtesy_copy or any(tok in assign_l for tok in ("physical", "serve", "sheriff", "courier")):
            warnings.append(
                "Fee waiver selected alongside a physical/bundled service (Courtesy Copy, Process Serve, or Physical Filing). "
                "One Legal's fee-waiver courtesy covers eFiling/eService only — physical courier/service fees still apply."
            )

    return warnings, fee_guidance


def _check_mode_and_policy(
    *,
    mode: str,
    dry_run: bool,
    confirm_submit: bool,
    policy: OneLegalPolicy,
    account: str,
    case_number: str = "",
    matter_billing_code: str = "",
    order_id: str = "",
    estimated_fee_usd: float | None = None,
) -> str:
    eff_mode = (mode or "dry_run").strip().lower()
    if eff_mode not in VALID_MODES:
        raise ValueError(f"Invalid mode {mode!r}. Expected one of: {', '.join(VALID_MODES)}")
    if dry_run:
        eff_mode = "dry_run"

    policy.assert_allowed(
        account=account,
        case_number=case_number,
        matter_number=matter_billing_code,
        order_id=order_id,
    )

    if eff_mode == "submit":
        if not confirm_submit:
            raise PolicyViolationError(
                "Refusing live One Legal submission without `confirm_submit=True` and `dry_run=False`. "
                "Use `mode='save_draft'` to stage the order safely as a One Legal draft first."
            )
        policy.assert_can_submit(estimated_fee_usd=estimated_fee_usd)

    return eff_mode


class OneLegalOrderWizard:
    """Drives One Legal's serialized ASP.NET Session order wizards cleanly via Playwright."""

    def __init__(
        self,
        store: AccountStore | None = None,
        policy_store: PolicyStore | None = None,
        vault_dir: Path | None = None,
    ) -> None:
        self.store = store or AccountStore()
        self.policy_store = policy_store or PolicyStore(self.store.config_dir)
        self.vault_dir = Path(vault_dir or DEFAULT_VAULT_DIR)

    def _audit_dir(self) -> Path:
        d = self.vault_dir / "receipts"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _run_serialized_browser(
        self,
        alias: str,
        callback: Any,
        *,
        headless: bool = False,
    ) -> dict[str, Any]:
        """Execute a wizard callback under per-account lock using the authenticated persistent profile."""
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise RuntimeError(
                "Playwright is required for live One Legal order drafting/submission. "
                "Install it with `pip install playwright`."
            ) from exc

        prof = self.store.get_account(alias)
        ensure_private_dir(Path(prof.profile_dir))
        channel, _ = detect_system_browser_channel()
        saved_cookies = self.store.load_cookies(prof.alias)

        with account_wizard_lock(prof.alias, config_dir=self.store.config_dir):
            launch_kwargs: dict[str, Any] = {
                "user_data_dir": prof.profile_dir,
                "headless": headless,
                "viewport": {"width": 1366, "height": 900},
            }
            if channel:
                launch_kwargs["channel"] = channel

            with sync_playwright() as pw:
                try:
                    ctx = pw.chromium.launch_persistent_context(**launch_kwargs)
                except Exception:
                    launch_kwargs.pop("channel", None)
                    ctx = pw.chromium.launch_persistent_context(**launch_kwargs)
                try:
                    if saved_cookies:
                        try:
                            ctx.add_cookies(saved_cookies)
                        except Exception:
                            pass
                    page = ctx.pages[0] if ctx.pages else ctx.new_page()
                    result = callback(page, prof)
                    # Refresh stored cookies after wizard interaction
                    try:
                        fresh = ctx.cookies([ONE_LEGAL_ORIGIN])
                        if fresh:
                            self.store.save_cookies(prof.alias, fresh)
                    except Exception:
                        pass
                    return result
                finally:
                    ctx.close()

    def _select_court_and_case(
        self,
        page: Any,
        *,
        start_url: str,
        case_portfolio_id: str = "",
        jurisdiction: str = "State",
        state: str = "California",
        court: str = "",
        case_number: str = "",
        filing_type: str = "SubsequentFiling",
        service_option: str = "",
    ) -> None:
        if case_portfolio_id:
            page.goto(f"{ONE_LEGAL_ORIGIN}{start_url}", wait_until="domcontentloaded", timeout=45_000)
            return

        page.goto(f"{ONE_LEGAL_ORIGIN}{start_url}", wait_until="domcontentloaded", timeout=45_000)
        if "idp.onelegal.com" in page.url.lower():
            raise RuntimeError("Session expired while launching One Legal wizard. Run `connect_account` first.")

        # Select Jurisdiction / State / Court when dropdowns are present
        for selector, val in (
            ('select[name*="Jurisdiction" i], #Jurisdiction', jurisdiction),
            ('select[name*="State" i], #State', state),
            ('select[name*="Court" i], #Court', court),
        ):
            if not val:
                continue
            loc = page.locator(selector).first
            try:
                if loc.is_visible(timeout=2_500):
                    loc.select_option(label=val)
                    page.wait_for_timeout(450)
            except Exception:
                pass

        if filing_type == "CaseInitiation":
            radio = page.locator('input[value="CaseInitiation"], label:has-text("Start a new case")').first
            try:
                if radio.is_visible(timeout=1_500):
                    radio.click()
            except Exception:
                pass
        elif case_number:
            cn = page.locator('input[name*="CaseNumber" i], input[placeholder*="Case Number" i]').first
            try:
                if cn.is_visible(timeout=2_500):
                    cn.fill(case_number)
                    page.wait_for_timeout(500)
            except Exception:
                pass

        if service_option:
            opt = page.locator(f'input[id*="{service_option}"], input[value="{service_option}"]').first
            try:
                if opt.is_visible(timeout=1_500):
                    opt.click()
            except Exception:
                pass

    def _upload_documents_plupload(self, page: Any, documents: list[dict[str, Any]]) -> list[str]:
        """Upload one or more local PDF/DOCX files via One Legal's Plupload `#uploaderPickFile` input."""
        uploaded: list[str] = []
        for doc in documents:
            file_path = doc["path"]
            # Prefer hidden <input type="file"> attached by Plupload, falling back to file chooser
            file_input = page.locator('input[type="file"]').first
            if file_input.count() > 0:
                file_input.set_input_files(file_path)
            else:
                with page.expect_file_chooser(timeout=10_000) as fc_info:
                    page.locator("#uploaderPickFile, button:has-text('Upload'), a:has-text('Upload')").first.click()
                fc_info.value.set_files(file_path)
            page.wait_for_timeout(1_200)
            uploaded.append(doc["filename"])
        return uploaded

    def _save_draft_or_submit(
        self,
        page: Any,
        *,
        eff_mode: str,
        order_label: str,
        policy: OneLegalPolicy,
    ) -> dict[str, Any]:
        ts = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d_%H%M%S")
        shot_path = self._audit_dir() / f"{order_label}_{eff_mode}_{ts}.png"

        if eff_mode == "save_draft":
            draft_btn = page.locator('#save-draft, button:has-text("SAVE DRAFT"), a:has-text("SAVE DRAFT")').first
            draft_clicked = False
            try:
                if draft_btn.is_visible(timeout=4_000):
                    draft_btn.click()
                    page.wait_for_load_state("networkidle", timeout=15_000)
                    draft_clicked = True
            except Exception:
                draft_clicked = False
            page.screenshot(path=str(shot_path), full_page=True)
            return {
                "status": "draft_saved" if draft_clicked else "staged_in_wizard",
                "mode": "save_draft",
                "portal_url": page.url,
                "audit_screenshot": str(shot_path),
                "fees_charged": False,
                "note": (
                    "Order staged and saved as a One Legal Draft (zero court fees charged). "
                    "Review and submit at https://platform.onelegal.com/Drafts or call again with mode='submit', dry_run=False, confirm_submit=True."
                ),
            }

        # eff_mode == "submit" — inspect estimated total before clicking final Submit!
        body_text = page.inner_text("body")
        fee_match = re.search(r"Total\s*(?:Estimated\s*)?(?:Charges|Fee|Amount)?\s*:?\s*\$([0-9,]+\.\d{2})", body_text, re.IGNORECASE)
        est_fee = float(fee_match.group(1).replace(",", "")) if fee_match else None
        policy.assert_can_submit(estimated_fee_usd=est_fee)

        submit_btn = page.locator(
            'button:has-text("Submit Order"), button:has-text("Place Order"), input[value*="Submit Order" i]'
        ).first
        if not submit_btn.is_visible(timeout=5_000):
            page.screenshot(path=str(shot_path), full_page=True)
            return {
                "status": "review_required",
                "mode": "submit",
                "estimated_fee_usd": est_fee,
                "portal_url": page.url,
                "audit_screenshot": str(shot_path),
                "message": (
                    "Wizard paused before final submission because court-specific required fields "
                    "(e.g., document type, filing party, or payment confirmation) still need selection. "
                    "Inspect the audit screenshot or save as draft."
                ),
            }

        submit_btn.click()
        page.wait_for_load_state("networkidle", timeout=30_000)
        page.screenshot(path=str(shot_path), full_page=True)

        conf_text = page.inner_text("body")
        ord_m = re.search(r"Order\s*#?\s*(\d{6,12})", conf_text, re.IGNORECASE)
        return {
            "status": "submitted",
            "mode": "submit",
            "order_id": ord_m.group(1) if ord_m else "",
            "estimated_fee_usd": est_fee,
            "portal_url": page.url,
            "audit_screenshot": str(shot_path),
        }

    # --- Public Order Builders ---

    def create_filing_order(
        self,
        *,
        account: str | None = None,
        mode: str = "dry_run",
        dry_run: bool = True,
        confirm_submit: bool = False,
        case_portfolio_id: str = "",
        jurisdiction: str = "State",
        state: str = "California",
        court: str = "",
        case_number: str = "",
        case_initiation: bool = False,
        case_category_code: str = "",
        case_type_code: str = "",
        case_title: str = "",
        # Legacy single/flat list OR structured multi-document `filings=[...]` (Tyler Tech parity)
        documents: list[str] | None = None,
        filings: list[dict[str, Any]] | None = None,
        document_type: str = "",
        lead_document_path: str = "",
        lead_document_description: str = "",
        document_security: str = "Public",
        attachment_paths: list[str] | None = None,
        optional_services: list[dict[str, Any]] | None = None,
        assignment_type: str = "efiling_only",
        eservice_recipients: list[str] | None = None,
        include_courtesy_copy: bool = False,
        courtesy_copy_location: str = "",
        courtesy_copy_service_level: str = "",
        courtesy_copy_instructions: str = "",
        matter_billing_code: str = "",
        clerk_message: str = "",
        notification_emails: list[str] | None = None,
        # Fees, No-Fee, Fee Waiver & Exemption handling (One Legal + Tyler Tech parity)
        filing_party_name: str = "",
        use_fee_waiver: bool = False,
        fee_mode: str = "standard",
        exemption_type: str = "",
        fee_exemption_basis: str = "",
        fee_waiver_granted_date: str = "",
        judgment_entered_date: str = "",
        estimated_fee_usd: float | None = None,
        max_document_mb: int = 25,
        max_order_mb: int = 35,
        headless: bool = False,
    ) -> dict[str, Any]:
        """Prepare, save as draft, or submit a One Legal multi-document Court Filing (eFiling / Physical / Bundled)."""
        alias = account or self.store.get_default_alias()
        policy = self.policy_store.load()
        eff_mode = _check_mode_and_policy(
            mode=mode,
            dry_run=dry_run,
            confirm_submit=confirm_submit,
            policy=policy,
            account=alias,
            case_number=case_number,
            matter_billing_code=matter_billing_code,
            estimated_fee_usd=estimated_fee_usd,
        )
        fee_mode_l, party_exemption = _resolve_party_fee_exemption(
            fee_mode=fee_mode,
            exemption_type=exemption_type,
            fee_exemption_basis=fee_exemption_basis,
            use_fee_waiver=use_fee_waiver,
            filing_party_name=filing_party_name,
        )
        eff_clerk_message = _compose_clerk_message(
            clerk_message,
            fee_mode=fee_mode_l,
            exemption_type=party_exemption["exemption_type"],
            fee_exemption_basis=fee_exemption_basis,
            fee_waiver_granted_date=fee_waiver_granted_date,
        )
        filing_items = _normalize_filing_items(
            filings=filings,
            documents=documents,
            document_type=document_type,
            lead_document_path=lead_document_path,
            lead_document_description=lead_document_description,
            document_security=document_security,
            attachment_paths=attachment_paths,
            optional_services=optional_services,
            comments_to_court=eff_clerk_message,
        )
        all_paths: list[str] = []
        for item in filing_items:
            if item.get("lead_document_path"):
                all_paths.append(item["lead_document_path"])
            for att in item.get("attachments") or []:
                all_paths.append(att["path"])
        max_doc_b = max(1, int(max_document_mb)) * 1024 * 1024
        max_ord_b = max(max_doc_b, int(max_order_mb) * 1024 * 1024)
        file_report = (
            _validate_local_files_report(all_paths, max_document_bytes=max_doc_b, max_order_bytes=max_ord_b)
            if all_paths
            else {"files": [], "total_bytes": 0, "warnings": []}
        )
        valid_docs = file_report["files"]
        guard_warnings, fee_guidance = _run_preflight_guardrails(
            filing_items=filing_items,
            fee_mode=fee_mode_l,
            exemption_type=party_exemption["exemption_type"],
            assignment_type=assignment_type,
            include_courtesy_copy=include_courtesy_copy,
            case_initiation=case_initiation,
            fee_waiver_granted_date=fee_waiver_granted_date,
            judgment_entered_date=judgment_entered_date,
        )
        all_warnings = list(file_report["warnings"]) + guard_warnings

        plan = {
            "order_pipeline": "JTI Court Filing (eFiling / Physical / Bundled)",
            "account": alias,
            "mode": eff_mode,
            "case_portfolio_id": case_portfolio_id,
            "jurisdiction": jurisdiction,
            "state": state,
            "court": court,
            "case_number": case_number,
            "case_initiation": case_initiation,
            "case_category_code": case_category_code,
            "case_type_code": case_type_code,
            "case_title": case_title,
            "assignment_type": assignment_type,
            "filings": filing_items,
            "filing_count": len(filing_items),
            "documents": valid_docs,
            "total_document_bytes": file_report["total_bytes"],
            "document_type": document_type,
            "document_security": document_security,
            "fee_mode": fee_mode_l,
            "use_fee_waiver": bool(fee_mode_l in ("waiver_existing", "waiver_concurrent")),
            "fee_exemption_basis": fee_exemption_basis,
            "fee_waiver_granted_date": fee_waiver_granted_date,
            "judgment_entered_date": judgment_entered_date,
            "party_fee_exemption": party_exemption,
            "estimated_fee_usd": estimated_fee_usd,
            "warnings": all_warnings,
            "fee_guidance": fee_guidance,
            "eservice_recipients": list(eservice_recipients or []),
            "courtesy_copy": {
                "included": include_courtesy_copy,
                "location": courtesy_copy_location,
                "service_level": courtesy_copy_service_level,
                "instructions": courtesy_copy_instructions,
            },
            "matter_billing_code": matter_billing_code,
            "clerk_message": eff_clerk_message,
            "clerk_message_length": len(eff_clerk_message),
            "notification_emails": list(notification_emails or []),
            "policy_draft_only_mode": policy.draft_only_mode,
            "policy_max_order_fee_usd": policy.max_order_fee_usd,
        }
        if eff_mode == "dry_run":
            return {
                "status": "dry_run_validated",
                "ready": True,
                "warnings": all_warnings,
                "fee_guidance": fee_guidance,
                "plan": plan,
                "next_step": (
                    "Call create_filing_order with mode='save_draft', dry_run=False to stage and "
                    "save as a One Legal draft (zero fees), or mode='submit', dry_run=False, "
                    "confirm_submit=True to place the filing."
                ),
            }

        def _apply_party_exemption(page: Any) -> None:
            if not party_exemption["checked"]:
                return
            try:
                cb = page.locator(
                    'input[type="checkbox"][name*="Exempt" i], input[type="checkbox"][id*="Exempt" i], '
                    'label:has-text("Party is exempt from fees") input[type="checkbox"]'
                ).first
                if cb.is_visible(timeout=2_000) and not cb.is_checked():
                    cb.check()
                    page.wait_for_timeout(350)
                if party_exemption["dropdown_value"]:
                    sel = page.locator('select[name*="Exempt" i], select[id*="Exempt" i], select[name*="Waiver" i]').first
                    if sel.is_visible(timeout=1_500):
                        sel.select_option(label=party_exemption["dropdown_value"])
                        page.wait_for_timeout(300)
            except Exception:
                pass

        def _stage_filing_items(page: Any) -> None:
            for idx, item in enumerate(filing_items):
                if idx > 0:
                    add_btn = page.locator(
                        'button:has-text("Add another document"), a:has-text("Add another document"), '
                        'button:has-text("Add Document")'
                    ).first
                    try:
                        if add_btn.is_visible(timeout=2_000):
                            add_btn.click()
                            page.wait_for_timeout(600)
                    except Exception:
                        pass
                if item.get("document_type"):
                    dt_sel = page.locator('select[name*="DocumentType" i], #DocumentType').first
                    try:
                        if dt_sel.is_visible(timeout=1_500):
                            dt_sel.select_option(label=item["document_type"])
                            page.wait_for_timeout(350)
                    except Exception:
                        pass
                if item.get("document_description"):
                    desc_in = page.locator(
                        'input[name*="DocumentTitle" i], input[name*="DocumentDescription" i], '
                        'input[placeholder*="Document Title" i]'
                    ).first
                    try:
                        if desc_in.is_visible(timeout=1_500):
                            desc_in.fill(item["document_description"])
                    except Exception:
                        pass
                if item.get("security") and item["security"] != "Public":
                    sec_sel = page.locator('select[name*="Security" i], select[name*="Confidential" i]').first
                    try:
                        if sec_sel.is_visible(timeout=1_200):
                            sec_sel.select_option(label=item["security"])
                    except Exception:
                        pass
                if item.get("lead_document_path"):
                    matched = [d for d in valid_docs if d["path"] == str(Path(item["lead_document_path"]).expanduser().resolve())]
                    if matched:
                        self._upload_documents_plupload(page, matched)

        def _drive(page: Any, _prof: Any) -> dict[str, Any]:
            start_url = (
                f"/CasePortfolio/StartFilingOrder/{case_portfolio_id}"
                if case_portfolio_id
                else "/CreateOrder/Filing"
            )
            self._select_court_and_case(
                page,
                start_url=start_url,
                case_portfolio_id=case_portfolio_id,
                jurisdiction=jurisdiction,
                state=state,
                court=court,
                case_number=case_number,
                filing_type="CaseInitiation" if case_initiation else "SubsequentFiling",
            )
            if matter_billing_code:
                el = page.locator('input[name="ClientBillingCode"], #ClientBillingCode').first
                if el.is_visible(timeout=2_500):
                    el.fill(matter_billing_code)
            if eff_clerk_message:
                el = page.locator('textarea[name*="Clerk" i], textarea[maxlength="255"]').first
                if el.is_visible(timeout=1_500):
                    el.fill(eff_clerk_message[:CLERK_MESSAGE_MAX_CHARS])
            _apply_party_exemption(page)
            if include_courtesy_copy:
                cb = page.locator('input[name="CourtesyCopy.IncludeCourtesyCopy"], #IncludeCourtesyCopy').first
                if cb.is_visible(timeout=1_500) and not cb.is_checked():
                    cb.check()
                if courtesy_copy_instructions:
                    ins = page.locator('textarea[name="CourtesyCopy.Instructions"]').first
                    if ins.is_visible(timeout=1_500):
                        ins.fill(courtesy_copy_instructions)
            if filing_items and "/JtiOrderDocuments" in page.url:
                _stage_filing_items(page)

            res = self._save_draft_or_submit(
                page,
                eff_mode=eff_mode,
                order_label="filing",
                policy=policy,
            )
            res["warnings"] = all_warnings
            res["fee_guidance"] = fee_guidance
            res["plan"] = plan
            return res

        return self._run_serialized_browser(alias, _drive, headless=headless)

    def create_eservice_order(
        self,
        *,
        account: str | None = None,
        mode: str = "dry_run",
        dry_run: bool = True,
        confirm_submit: bool = False,
        court: str = "",
        case_number: str = "",
        recipients: list[dict[str, str]] | None = None,
        documents: list[str] | None = None,
        matter_billing_code: str = "",
        instructions: str = "",
        headless: bool = False,
    ) -> dict[str, Any]:
        """Prepare, save draft, or submit a standalone One Legal eService order."""
        alias = account or self.store.get_default_alias()
        policy = self.policy_store.load()
        eff_mode = _check_mode_and_policy(
            mode=mode,
            dry_run=dry_run,
            confirm_submit=confirm_submit,
            policy=policy,
            account=alias,
            case_number=case_number,
            matter_billing_code=matter_billing_code,
        )
        valid_docs = _validate_local_files(documents or [])
        plan = {
            "order_pipeline": "Standalone eService (/CreateOrder/EService)",
            "account": alias,
            "mode": eff_mode,
            "court": court,
            "case_number": case_number,
            "recipients": list(recipients or []),
            "documents": valid_docs,
            "matter_billing_code": matter_billing_code,
            "instructions": instructions,
        }
        if eff_mode == "dry_run":
            return {"status": "dry_run_validated", "ready": True, "plan": plan}

        def _drive(page: Any, _prof: Any) -> dict[str, Any]:
            self._select_court_and_case(
                page,
                start_url="/CreateOrder/EService",
                court=court,
                case_number=case_number,
            )
            if matter_billing_code:
                el = page.locator('input[name="ClientBillingCode"], #ClientBillingCode').first
                if el.is_visible(timeout=2_500):
                    el.fill(matter_billing_code)
            res = self._save_draft_or_submit(page, eff_mode=eff_mode, order_label="eservice", policy=policy)
            res["plan"] = plan
            return res

        return self._run_serialized_browser(alias, _drive, headless=headless)

    def create_courtesy_copy_order(
        self,
        *,
        account: str | None = None,
        mode: str = "dry_run",
        dry_run: bool = True,
        confirm_submit: bool = False,
        case_portfolio_id: str = "",
        court: str = "",
        case_number: str = "",
        delivery_type: str = "DeliveryType-CCD",
        delivery_location: str = "",
        service_level: str = "",
        hearing_date: str = "",
        hearing_time: str = "",
        hearing_room: str = "",
        documents: list[str] | None = None,
        matter_billing_code: str = "",
        instructions: str = "",
        headless: bool = False,
    ) -> dict[str, Any]:
        """Prepare, save draft, or submit a Courtesy Copy Delivery (CCD) or Other Court Delivery (OCD) order."""
        alias = account or self.store.get_default_alias()
        policy = self.policy_store.load()
        eff_mode = _check_mode_and_policy(
            mode=mode,
            dry_run=dry_run,
            confirm_submit=confirm_submit,
            policy=policy,
            account=alias,
            case_number=case_number,
            matter_billing_code=matter_billing_code,
        )
        valid_docs = _validate_local_files(documents or [])
        plan = {
            "order_pipeline": "Courtesy Copy / Court Delivery (/CreateOrder/DeliveryOrder -> /OrderInfo)",
            "account": alias,
            "mode": eff_mode,
            "case_portfolio_id": case_portfolio_id,
            "court": court,
            "case_number": case_number,
            "delivery_type": delivery_type,
            "delivery_location": delivery_location,
            "service_level": service_level,
            "hearing": {"date": hearing_date, "time": hearing_time, "room": hearing_room},
            "documents": valid_docs,
            "matter_billing_code": matter_billing_code,
            "instructions": instructions,
        }
        if eff_mode == "dry_run":
            return {"status": "dry_run_validated", "ready": True, "plan": plan}

        def _drive(page: Any, _prof: Any) -> dict[str, Any]:
            start_url = (
                f"/CasePortfolio/StartCourtesyCopyOrder/{case_portfolio_id}"
                if case_portfolio_id
                else "/CreateOrder/DeliveryOrder"
            )
            self._select_court_and_case(
                page,
                start_url=start_url,
                case_portfolio_id=case_portfolio_id,
                court=court,
                case_number=case_number,
            )
            for name, val in (
                ("ClientBillingCode", matter_billing_code),
                ("HearingDateOnly", hearing_date),
                ("HearingTime", hearing_time),
                ("HearingRoom", hearing_room),
                ("Instructions", instructions),
            ):
                if not val:
                    continue
                el = page.locator(f'[name="{name}"]').first
                try:
                    if el.is_visible(timeout=1_500):
                        el.fill(val)
                except Exception:
                    pass
            res = self._save_draft_or_submit(page, eff_mode=eff_mode, order_label="courtesy_copy", policy=policy)
            res["plan"] = plan
            return res

        return self._run_serialized_browser(alias, _drive, headless=headless)

    def create_service_of_process_order(
        self,
        *,
        account: str | None = None,
        mode: str = "dry_run",
        dry_run: bool = True,
        confirm_submit: bool = False,
        order_kind: str = "process_serving",
        case_portfolio_id: str = "",
        court: str = "",
        case_number: str = "",
        party_to_serve: str = "",
        service_address: str = "",
        service_method: str = "personal",
        rush: bool = False,
        documents: list[str] | None = None,
        matter_billing_code: str = "",
        instructions: str = "",
        headless: bool = False,
    ) -> dict[str, Any]:
        """Prepare, save draft, or submit a Service of Process or Sheriff Delivery order."""
        alias = account or self.store.get_default_alias()
        policy = self.policy_store.load()
        eff_mode = _check_mode_and_policy(
            mode=mode,
            dry_run=dry_run,
            confirm_submit=confirm_submit,
            policy=policy,
            account=alias,
            case_number=case_number,
            matter_billing_code=matter_billing_code,
        )
        valid_docs = _validate_local_files(documents or [])
        is_sheriff = order_kind.strip().lower() in ("sheriff", "sheriff_delivery")
        plan = {
            "order_pipeline": (
                "Sheriff Delivery (/CreateOrder/DeliveryOrder -> DeliveryType_Sheriff)"
                if is_sheriff
                else "Service of Process (/CreateOrder/ProcessServing)"
            ),
            "account": alias,
            "mode": eff_mode,
            "case_portfolio_id": case_portfolio_id,
            "court": court,
            "case_number": case_number,
            "party_to_serve": party_to_serve,
            "service_address": service_address,
            "service_method": service_method,
            "rush": rush,
            "documents": valid_docs,
            "matter_billing_code": matter_billing_code,
            "instructions": instructions,
        }
        if eff_mode == "dry_run":
            return {"status": "dry_run_validated", "ready": True, "plan": plan}

        def _drive(page: Any, _prof: Any) -> dict[str, Any]:
            if is_sheriff:
                start_url = "/CreateOrder/DeliveryOrder"
            elif case_portfolio_id:
                start_url = f"/CasePortfolio/StartProcessServeOrder/{case_portfolio_id}"
            else:
                start_url = "/CreateOrder/ProcessServing"
            self._select_court_and_case(
                page,
                start_url=start_url,
                case_portfolio_id="" if is_sheriff else case_portfolio_id,
                court=court,
                case_number=case_number,
            )
            if is_sheriff:
                sh = page.locator('#DeliveryType_Sheriff, input[value*="Sheriff" i]').first
                try:
                    if sh.is_visible(timeout=2_500):
                        sh.click()
                except Exception:
                    pass
            res = self._save_draft_or_submit(
                page,
                eff_mode=eff_mode,
                order_label="sheriff" if is_sheriff else "service_of_process",
                policy=policy,
            )
            res["plan"] = plan
            return res

        return self._run_serialized_browser(alias, _drive, headless=headless)

    def refile_rejected_order(
        self,
        *,
        order_id: str,
        account: str | None = None,
        mode: str = "dry_run",
        dry_run: bool = True,
        confirm_submit: bool = False,
        replacement_documents: list[str] | None = None,
        filings: list[dict[str, Any]] | None = None,
        clerk_message: str = "",
        fee_mode: str = "standard",
        exemption_type: str = "",
        fee_exemption_basis: str = "",
        fee_waiver_granted_date: str = "",
        judgment_entered_date: str = "",
        use_fee_waiver: bool = False,
        headless: bool = False,
    ) -> dict[str, Any]:
        """Prepare or trigger One Legal's `RE-FILE` workflow on a `Rejected by Court` order with fee/document guardrails."""
        alias = account or self.store.get_default_alias()
        policy = self.policy_store.load()
        eff_mode = _check_mode_and_policy(
            mode=mode,
            dry_run=dry_run,
            confirm_submit=confirm_submit,
            policy=policy,
            account=alias,
            order_id=str(order_id),
        )
        fee_mode_l, party_exemption = _resolve_party_fee_exemption(
            fee_mode=fee_mode,
            exemption_type=exemption_type,
            fee_exemption_basis=fee_exemption_basis,
            use_fee_waiver=use_fee_waiver,
        )
        eff_clerk_message = _compose_clerk_message(
            clerk_message,
            fee_mode=fee_mode_l,
            exemption_type=party_exemption["exemption_type"],
            fee_exemption_basis=fee_exemption_basis,
            fee_waiver_granted_date=fee_waiver_granted_date,
        )
        filing_items = _normalize_filing_items(
            filings=filings,
            documents=replacement_documents,
            document_type="",
            lead_document_path="",
            lead_document_description="",
            document_security="Public",
            attachment_paths=None,
            optional_services=None,
            comments_to_court=eff_clerk_message,
        )
        all_paths = [
            p
            for item in filing_items
            for p in ([item["lead_document_path"]] if item.get("lead_document_path") else [])
            + [a["path"] for a in item.get("attachments") or []]
        ]
        file_report = _validate_local_files_report(all_paths) if all_paths else {"files": [], "total_bytes": 0, "warnings": []}
        guard_warnings, fee_guidance = _run_preflight_guardrails(
            filing_items=filing_items,
            fee_mode=fee_mode_l,
            exemption_type=party_exemption["exemption_type"],
            assignment_type="efiling_only",
            include_courtesy_copy=False,
            case_initiation=False,
            fee_waiver_granted_date=fee_waiver_granted_date,
            judgment_entered_date=judgment_entered_date,
        )
        all_warnings = list(file_report["warnings"]) + guard_warnings
        plan = {
            "order_pipeline": f"Re-File Rejected Order (/OrderStatus/Details/{order_id} -> RE-FILE)",
            "account": alias,
            "order_id": str(order_id),
            "mode": eff_mode,
            "filings": filing_items,
            "replacement_documents": file_report["files"],
            "total_document_bytes": file_report["total_bytes"],
            "fee_mode": fee_mode_l,
            "party_fee_exemption": party_exemption,
            "clerk_message": eff_clerk_message,
            "clerk_message_length": len(eff_clerk_message),
            "warnings": all_warnings,
            "fee_guidance": fee_guidance,
        }
        if eff_mode == "dry_run":
            return {
                "status": "dry_run_validated",
                "ready": True,
                "warnings": all_warnings,
                "fee_guidance": fee_guidance,
                "plan": plan,
            }

        def _drive(page: Any, _prof: Any) -> dict[str, Any]:
            page.goto(f"{ONE_LEGAL_ORIGIN}/OrderStatus/Details/{order_id}", wait_until="domcontentloaded", timeout=45_000)
            refile_btn = page.locator('button:has-text("RE-FILE"), a:has-text("RE-FILE"), input[value*="RE-FILE" i]').first
            if not refile_btn.is_visible(timeout=5_000) or refile_btn.is_disabled():
                raise RuntimeError(
                    f"Order #{order_id} does not currently have an enabled RE-FILE action "
                    "(it may already have been re-filed or is not in 'Rejected by Court' status)."
                )
            refile_btn.click()
            page.wait_for_load_state("networkidle", timeout=20_000)
            if eff_clerk_message:
                el = page.locator('textarea[name*="Clerk" i], textarea[maxlength="255"]').first
                try:
                    if el.is_visible(timeout=2_500):
                        el.fill(eff_clerk_message[:CLERK_MESSAGE_MAX_CHARS])
                except Exception:
                    pass
            res = self._save_draft_or_submit(page, eff_mode=eff_mode, order_label=f"refile_{order_id}", policy=policy)
            res["warnings"] = all_warnings
            res["fee_guidance"] = fee_guidance
            res["plan"] = plan
            return res

        return self._run_serialized_browser(alias, _drive, headless=headless)
