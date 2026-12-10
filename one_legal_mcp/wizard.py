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
VALID_DRAFT_MODES = ("dry_run", "inspect", "save_draft", "submit")
VALID_DOCUMENTS_ACTIONS = ("auto", "keep", "replace_all", "add", "remove_only")
VALID_ESERVICE_ACTIONS = ("replace", "add", "remove")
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
            explicit_desc = str(
                raw.get("document_description")
                or raw.get("lead_document_description")
                or raw.get("filing_description")
                or raw.get("title")
                or ""
            ).strip()
            doc_desc = explicit_desc or (Path(lead_p).stem if lead_p else "")
            sec = str(raw.get("security") or raw.get("lead_document_security") or document_security or "Public")
            items.append(
                {
                    "index": idx,
                    "document_type": doc_type,
                    "filing_code": doc_type,
                    "document_description": doc_desc,
                    "description_explicit": bool(explicit_desc),
                    "complaint": str(raw.get("complaint") or ""),
                    "filing_party_name": str(raw.get("filing_party_name") or ""),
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
        explicit_desc = lead_document_description.strip() if (idx == 1 and lead_document_description) else ""
        desc = explicit_desc or Path(str(p)).stem
        items.append(
            {
                "index": idx,
                "document_type": document_type,
                "filing_code": document_type,
                "document_description": desc,
                "description_explicit": bool(explicit_desc),
                "complaint": "",
                "filing_party_name": "",
                "lead_document_path": str(p),
                "security": document_security or "Public",
                "attachments": atts if idx == 1 else [],
                "optional_services": list(optional_services or []) if idx == 1 else [],
                "comments_to_court": comments_to_court if idx == 1 else "",
            }
        )
    return items


def _norm_lookup(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").strip().lower()).strip()


def _match_kendo_item(items: list[dict[str, Any]], target: str) -> dict[str, Any] | None:
    """Match a One Legal Kendo DropDownList item (`Text`/`Value`) cleanly by exact, normalized, substring, or token overlap."""
    raw = (target or "").strip()
    if not raw or not items:
        return None
    low = raw.lower()
    norm_t = _norm_lookup(raw)

    # 1. Exact value or case-insensitive trimmed Text match
    for it in items:
        txt = str(it.get("Text") or "").strip()
        val = str(it.get("Value") or "").strip()
        if not val and not txt:
            continue
        if low == txt.lower() or low == val.lower():
            return it

    # 2. Punctuation/whitespace normalized exact match
    for it in items:
        txt = str(it.get("Text") or "").strip()
        if txt and _norm_lookup(txt) == norm_t:
            return it

    # 3. Substring match (prefer shortest Text so exact form doesn't lose to long variant)
    sub_hits = [
        it
        for it in items
        if low in str(it.get("Text") or "").strip().lower()
        or (norm_t and norm_t in _norm_lookup(str(it.get("Text") or "")))
    ]
    if sub_hits:
        return min(sub_hits, key=lambda x: len(str(x.get("Text") or "")))

    # 4. Token-set overlap (all meaningful query tokens present in candidate)
    q_tokens = [tok for tok in norm_t.split() if len(tok) >= 2]
    if q_tokens:
        tok_hits = []
        for it in items:
            c_norm = _norm_lookup(str(it.get("Text") or ""))
            c_toks = set(c_norm.split())
            if all(t in c_toks for t in q_tokens):
                tok_hits.append(it)
        if tok_hits:
            return min(tok_hits, key=lambda x: len(str(x.get("Text") or "")))

    return None


def _pick_complaint_item(items: list[dict[str, Any]], complaint_hint: str = "") -> dict[str, Any] | None:
    """Choose the best complaint from `/JtiOrderDocumentAdd/GetComplaints` (hint -> primary Petition/Complaint -> non-appeal -> first)."""
    valid = [it for it in items if str(it.get("Value") or "").strip()]
    if not valid:
        return None
    if complaint_hint.strip():
        matched = _match_kendo_item(valid, complaint_hint)
        if matched is not None:
            return matched
    # Prefer primary Petition / Complaint over Appeal or collateral support filings
    for it in valid:
        low = str(it.get("Text") or "").lower()
        if ("petition" in low or "complaint" in low) and "appeal" not in low:
            return it
    for it in valid:
        low = str(it.get("Text") or "").lower()
        if "appeal" not in low:
            return it
    return valid[0]


def _pick_filing_party_row(
    rows: list[dict[str, Any]],
    *,
    filing_party_name: str = "",
    account_display_name: str = "",
) -> dict[str, Any] | None:
    """Select the best matching Filing Party row from `#divDocumentMetaData` without hardcoding any names."""
    if not rows:
        return None

    primary_roles = {"respondent", "petitioner", "defendant", "plaintiff", "claimant", "appellant", "moving party"}
    avoid_roles = {"minor", "child", "non-party", "witness"}

    def _role_rank(row: dict[str, Any]) -> int:
        r = str(row.get("Role") or "").strip().lower()
        if r in primary_roles:
            return 0
        if r in avoid_roles:
            return 3
        return 1

    def _match_by_name(query: str) -> dict[str, Any] | None:
        q_norm = _norm_lookup(query)
        if not q_norm:
            return None
        q_toks = [t for t in q_norm.split() if len(t) >= 2]
        exact: list[dict[str, Any]] = []
        sub: list[dict[str, Any]] = []
        tok: list[dict[str, Any]] = []
        for r in rows:
            name = str(r.get("PartyDisplayName") or r.get("FullName") or "").strip()
            n_norm = _norm_lookup(name)
            if not n_norm:
                continue
            if n_norm == q_norm:
                exact.append(r)
            elif q_norm in n_norm or n_norm in q_norm:
                sub.append(r)
            elif q_toks and all(t in set(n_norm.split()) for t in q_toks):
                tok.append(r)
        for bucket in (exact, sub, tok):
            if bucket:
                return min(bucket, key=_role_rank)
        return None

    if filing_party_name.strip():
        hit = _match_by_name(filing_party_name)
        if hit is not None:
            return hit

    if account_display_name.strip():
        hit = _match_by_name(account_display_name)
        if hit is not None:
            return hit

    if len(rows) == 1:
        return rows[0]
    return None


def _normalize_assignment_type(raw: str, *, has_eservice_recipients: bool = False) -> str:
    low = re.sub(r"[\s\-]+", "_", (raw or "efiling_only").strip().lower())
    if low in ("efiling_eservice", "efile_eservice", "eservice", "filing_with_eservice", "file_and_eserve"):
        return "efiling_eservice"
    if low in ("efiling_serve", "efile_serve", "efile_and_serve", "process_serving", "filing_with_process_serving"):
        return "efiling_serve"
    if has_eservice_recipients and low in ("efiling_only", "efiling", "filing_only", ""):
        return "efiling_eservice"
    return "efiling_only"


def _extract_estimated_fee_usd(body_text: str) -> float | None:
    """Parse One Legal's Review page `ESTIMATED ORDER TOTAL $XX.XX` or fallback total fee string."""
    for pat in (
        r"ESTIMATED\s+ORDER\s+TOTAL\s*:?\s*\$([0-9,]+\.\d{2})",
        r"Total\s*(?:Estimated\s*)?(?:Charges|Fee|Amount|Order)?\s*:?\s*\$([0-9,]+\.\d{2})",
    ):
        m = re.search(pat, body_text or "", re.IGNORECASE)
        if m:
            try:
                return float(m.group(1).replace(",", ""))
            except ValueError:
                continue
    return None


def _resolve_documents_action(
    documents_action: str,
    *,
    has_new_docs: bool,
    has_remove_docs: bool,
) -> str:
    """Resolve `documents_action` (`auto`/`keep`/`replace_all`/`add`/`remove_only`) cleanly."""
    act = (documents_action or "auto").strip().lower()
    if act not in VALID_DOCUMENTS_ACTIONS:
        raise ValueError(
            f"Invalid documents_action {documents_action!r}. "
            f"Expected one of: {', '.join(VALID_DOCUMENTS_ACTIONS)}"
        )
    if act != "auto":
        return act
    if has_remove_docs and not has_new_docs:
        return "remove_only"
    if has_remove_docs and has_new_docs:
        return "add"
    if has_new_docs:
        return "replace_all"
    return "keep"


def _match_draft_document(row: dict[str, Any], selector: str) -> bool:
    """Match an existing `#DocumentsGrid` row by `DocumentId`, filename, `DocumentTitle`, or `DocumentTypeName`."""
    q = (selector or "").strip().lower()
    if not q:
        return False
    doc_id = str(row.get("DocumentId") or "").strip().lower()
    if doc_id and (q == doc_id or doc_id.startswith(q)):
        return True
    for key in ("CustomerFileName", "DocumentTitle", "DocumentTypeName", "Description"):
        val = str(row.get(key) or "").strip().lower()
        if val and q in val:
            return True
    return False


def _goto_safe(page: Any, url: str, *, timeout_ms: int = 45_000, settle_ms: int = 8_000) -> None:
    """Navigate with `domcontentloaded` + soft `networkidle` settle so telemetry beacons never cause 45s timeouts."""
    page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
    try:
        page.wait_for_load_state("networkidle", timeout=settle_ms)
    except Exception:
        page.wait_for_timeout(1_000)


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
    ) -> dict[str, Any]:
        """Navigate into the order wizard via direct portfolio ID, Recent Cases table, Kendo case lookup, or court dropdowns."""
        if case_portfolio_id:
            _goto_safe(page, f"{ONE_LEGAL_ORIGIN}{start_url}")
            if "idp.onelegal.com" in page.url.lower():
                raise RuntimeError("Session expired while launching One Legal wizard. Run `connect_account` first.")
            return {
                "resolution": "case_portfolio_id",
                "case_portfolio_id": str(case_portfolio_id),
                "url": page.url,
            }

        _goto_safe(page, f"{ONE_LEGAL_ORIGIN}{start_url}")
        if "idp.onelegal.com" in page.url.lower():
            raise RuntimeError("Session expired while launching One Legal wizard. Run `connect_account` first.")

        # Strategy A: Match an existing case in the "Recent Cases" table ("Start a New Order")
        if filing_type != "CaseInitiation" and case_number.strip():
            norm_cn = re.sub(r"\s+", "", case_number.strip()).lower()
            norm_court = _norm_lookup(court)
            recent_matches = page.evaluate(
                """() => {
                  const out = [];
                  for (const tr of document.querySelectorAll('table tr')) {
                    const link = tr.querySelector('a[href*="/CasePortfolio/Start"], a.ol-spinner');
                    if (!link) continue;
                    const txt = (link.innerText || '').trim().toLowerCase();
                    const href = link.getAttribute('href') || '';
                    if (!href && !txt.includes('start a new order')) continue;
                    const cells = Array.from(tr.cells).map(td => (td.innerText || '').trim());
                    out.push({href, cells, rowText: (tr.innerText || '').trim()});
                  }
                  return out;
                }"""
            )
            best_row: dict[str, Any] | None = None
            for row in recent_matches or []:
                cell_norms = [re.sub(r"\s+", "", c).lower() for c in (row.get("cells") or [])]
                row_norm = re.sub(r"\s+", "", str(row.get("rowText") or "")).lower()
                if norm_cn in cell_norms or norm_cn in row_norm:
                    if norm_court and norm_court in _norm_lookup(str(row.get("rowText") or "")):
                        best_row = row
                        break
                    if best_row is None:
                        best_row = row
            if best_row is not None:
                href = str(best_row.get("href") or "")
                m_pid = re.search(r"/Start\w+Order/(\d+)", href)
                resolved_pid = m_pid.group(1) if m_pid else ""
                if href:
                    target_href = href if href.startswith("http") else f"{ONE_LEGAL_ORIGIN}{href}"
                    _goto_safe(page, target_href)
                else:
                    page.locator(f'table tr:has-text("{case_number.strip()}") a:has-text("Start a New Order")').first.click()
                    try:
                        page.wait_for_load_state("networkidle", timeout=15_000)
                    except Exception:
                        page.wait_for_timeout(1_200)
                return {
                    "resolution": "recent_cases_table",
                    "case_portfolio_id": resolved_pid,
                    "url": page.url,
                }

        # Strategy B: Click Subsequent Filing radio -> Kendo #cases autocomplete lookup
        if filing_type == "CaseInitiation":
            radio = page.locator(
                '#FilingType_CaseInitiation, input[value="CaseInitiation"], label:has-text("Case Initiation")'
            ).first
            try:
                if radio.is_visible(timeout=2_000):
                    radio.click()
                    page.wait_for_timeout(800)
            except Exception:
                pass
        else:
            sub_radio = page.locator(
                '#FilingType_SubsequentFiling, input[value="SubsequentFiling"], label:has-text("Subsequent Filing")'
            ).first
            try:
                if sub_radio.is_visible(timeout=2_000):
                    sub_radio.click()
                    page.wait_for_timeout(900)
            except Exception:
                pass

            if case_number.strip():
                cases_input = page.locator('#cases, input[name="cases"]').first
                try:
                    if cases_input.is_visible(timeout=2_500):
                        cases_input.click()
                        cases_input.fill(case_number.strip())
                        page.wait_for_timeout(1_500)
                        ac_item = page.locator(
                            '.k-animation-container li, ul#cases_listbox li, ul.k-list li'
                        ).filter(has_text=case_number.strip()).first
                        if ac_item.is_visible(timeout=3_000):
                            ac_item.click()
                            page.wait_for_timeout(700)
                            cont_btn = page.locator(
                                '#btnCaseLookupAndCourtInfoContinueCaseLookup, button:has-text("CONTINUE")'
                            ).first
                            if cont_btn.is_visible(timeout=2_500) and not cont_btn.is_disabled():
                                cont_btn.click()
                                page.wait_for_load_state("networkidle", timeout=30_000)
                                return {
                                    "resolution": "case_lookup_autocomplete",
                                    "case_portfolio_id": "",
                                    "url": page.url,
                                }
                except Exception:
                    pass

                # Strategy C: Switch to "Search by court location" if case wasn't in portfolio
                court_radio = page.locator('#btnCaseLookupAndCourtInfoSelectCourtInfo').first
                try:
                    if court_radio.is_visible(timeout=1_500):
                        court_radio.click()
                        page.wait_for_timeout(900)
                except Exception:
                    pass

        # Fallback: Standard Jurisdiction / State / Court selects + CaseNumber input
        for selector, val in (
            ('select[name*="Jurisdiction" i], #Jurisdiction', jurisdiction),
            ('select[name*="State" i], #State', state),
            ('select[name*="Court" i], #Court', court),
        ):
            if not val:
                continue
            loc = page.locator(selector).first
            try:
                if loc.is_visible(timeout=2_000):
                    loc.select_option(label=val)
                    page.wait_for_timeout(450)
            except Exception:
                pass

        if filing_type != "CaseInitiation" and case_number.strip():
            cn = page.locator('input[name*="CaseNumber" i], input[placeholder*="Case Number" i]').first
            try:
                if cn.is_visible(timeout=2_000):
                    cn.fill(case_number.strip())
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

        return {
            "resolution": "manual_form_or_fallback",
            "case_portfolio_id": "",
            "url": page.url,
        }

    def _upload_documents_plupload(self, page: Any, documents: list[dict[str, Any]]) -> list[str]:
        """Upload one or more local PDF/DOCX files via One Legal's Plupload `#uploader-hidden-file-input` hook."""
        uploaded: list[str] = []
        for doc in documents:
            file_path = doc["path"]
            hidden_in = page.locator("#uploader-hidden-file-input")
            html5_in = page.locator('input[type="file"][id^="html5_"]').first
            any_in = page.locator('input[type="file"]').first
            if hidden_in.count() > 0:
                hidden_in.set_input_files(file_path)
            elif html5_in.count() > 0:
                html5_in.set_input_files(file_path)
            elif any_in.count() > 0:
                any_in.set_input_files(file_path)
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
        extra_meta: dict[str, Any] | None = None,
        expected_draft_id: str = "",
    ) -> dict[str, Any]:
        ts = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d_%H%M%S")
        shot_path = self._audit_dir() / f"{order_label}_{eff_mode}_{ts}.png"
        review_url = page.url
        body_text = ""
        try:
            body_text = page.inner_text("body")
        except Exception:
            body_text = ""
        est_fee = _extract_estimated_fee_usd(body_text)

        submit_btn = page.locator(
            '#Submit, button:has-text("Submit Order"), button:has-text("Place Order"), input[value*="Submit Order" i]'
        ).first
        submit_visible = False
        submit_enabled = False
        try:
            submit_visible = submit_btn.is_visible(timeout=1_500)
            if submit_visible:
                submit_enabled = not submit_btn.is_disabled()
        except Exception:
            submit_visible = False
            submit_enabled = False

        if eff_mode == "save_draft":
            # Capture audit screenshot on the Review/final page BEFORE SAVE DRAFT redirects to /Drafts
            page.screenshot(path=str(shot_path), full_page=True)
            draft_clicked = False
            draft_confirmed = False
            draft_error = ""
            draft_btn = None
            for dsel in (
                'button[id^="SaveAsDraft"]:visible',
                '#save-draft:visible',
                'button:has-text("SAVE DRAFT"):visible',
                'a:has-text("SAVE DRAFT"):visible',
                '#btnSaveDraft:visible',
            ):
                cand = page.locator(dsel).first
                try:
                    if cand.is_visible(timeout=1_200) and not cand.is_disabled():
                        draft_btn = cand
                        break
                except Exception:
                    continue
            draft_id = (expected_draft_id or "").strip()
            if draft_btn is not None:
                try:
                    # Capture POST /SaveAsDraft/Post AJAX response directly (One Legal saves in place or redirects to /Drafts)
                    try:
                        with page.expect_response(
                            lambda r: "saveasdraft" in r.url.lower() and r.request.method.upper() == "POST",
                            timeout=18_000,
                        ) as save_resp_info:
                            draft_btn.click()
                            draft_clicked = True
                        save_resp = save_resp_info.value
                        if 200 <= int(save_resp.status) < 400:
                            draft_confirmed = True
                            try:
                                body_txt = save_resp.text()
                                m_guid = re.search(
                                    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
                                    body_txt or "",
                                    re.I,
                                )
                                if m_guid:
                                    draft_id = m_guid.group(0)
                            except Exception:
                                pass
                    except Exception:
                        # Fallback if button navigated synchronously without an AJAX /SaveAsDraft/Post call
                        if not draft_clicked:
                            draft_btn.click()
                            draft_clicked = True
                        try:
                            page.wait_for_url("**/Drafts**", timeout=12_000)
                            draft_confirmed = True
                        except Exception:
                            page.wait_for_timeout(1_200)
                            if "/drafts" in page.url.lower():
                                draft_confirmed = True

                    # Wait briefly for post-save redirect/toast and fetch newest draft ID from /Drafts/GetDraftListItems
                    try:
                        page.wait_for_load_state("networkidle", timeout=8_000)
                    except Exception:
                        pass
                    if not draft_id and draft_clicked:
                        try:
                            latest = page.evaluate(
                                """async () => {
                                  const r = await fetch('/Drafts/GetDraftListItems?allContacts=false&page=1&pageSize=5', {credentials: 'same-origin'});
                                  if (!r.ok) return null;
                                  const d = await r.json();
                                  return (d && d.Items && d.Items[0]) ? d.Items[0] : null;
                                }"""
                            )
                            if isinstance(latest, dict) and latest.get("Id"):
                                draft_id = str(latest["Id"])
                                draft_confirmed = True
                        except Exception:
                            pass
                except Exception as exc:
                    draft_error = str(exc)
                    draft_clicked = False

            final_status = "draft_saved" if (draft_clicked and draft_confirmed) else "staged_in_wizard"
            out: dict[str, Any] = {
                "status": final_status,
                "mode": "save_draft",
                "draft_saved": bool(final_status == "draft_saved"),
                "draft_id": draft_id,
                "submit_ready": submit_enabled,
                "estimated_fee_usd": est_fee,
                "review_url": review_url,
                "portal_url": page.url,
                "drafts_url": f"{ONE_LEGAL_ORIGIN}/Drafts/Index",
                "audit_screenshot": str(shot_path),
                "fees_charged": False,
                "note": (
                    "Order walked through One Legal wizard and saved as a Draft (zero court fees charged). "
                    "Review and submit at https://platform.onelegal.com/Drafts/Index or call again with "
                    "mode='submit', dry_run=False, confirm_submit=True."
                    if final_status == "draft_saved"
                    else f"Wizard reached {review_url} but could not confirm SAVE DRAFT POST/redirect"
                    + (f" ({draft_error})" if draft_error else "")
                    + ". Inspect audit_screenshot and portal_url."
                ),
            }
            if draft_error:
                out["draft_error"] = draft_error
            if extra_meta:
                out.update(extra_meta)
            return out

        # eff_mode == "submit" — inspect estimated total before clicking final Submit!
        policy.assert_can_submit(estimated_fee_usd=est_fee)

        if not submit_visible or not submit_enabled:
            page.screenshot(path=str(shot_path), full_page=True)
            out = {
                "status": "review_required",
                "mode": "submit",
                "submit_ready": False,
                "estimated_fee_usd": est_fee,
                "portal_url": page.url,
                "audit_screenshot": str(shot_path),
                "message": (
                    "Wizard paused before final submission because `#Submit` is disabled or not yet visible "
                    "(e.g., required filing party, document metadata, or payment confirmation still needs review). "
                    "Inspect the audit screenshot or save as draft."
                ),
            }
            if extra_meta:
                out.update(extra_meta)
            return out

        submit_btn.click()
        page.wait_for_load_state("networkidle", timeout=30_000)
        page.screenshot(path=str(shot_path), full_page=True)

        conf_text = page.inner_text("body")
        ord_m = re.search(r"Order\s*#?\s*(\d{6,12})", conf_text, re.IGNORECASE)
        out = {
            "status": "submitted",
            "mode": "submit",
            "order_id": ord_m.group(1) if ord_m else "",
            "estimated_fee_usd": est_fee,
            "portal_url": page.url,
            "audit_screenshot": str(shot_path),
        }
        if extra_meta:
            out.update(extra_meta)
        return out

    # --- Public Order Builders ---

    def create_filing_order(
        self,
        *,
        account: str | None = None,
        draft_id: str = "",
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
        complaint: str = "",
        filing_party_name: str = "",
        consent_to_eservice: bool = True,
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
        """Prepare, save as draft, or submit a One Legal multi-document Court Filing (eFiling / Physical / Bundled).

        If `draft_id` is provided, delegates to `update_draft(...)` so the existing saved draft is
        modified IN PLACE (same `draft_id`, zero duplicate drafts).
        """
        if (draft_id or "").strip():
            return self.update_draft(
                draft_id=draft_id,
                account=account,
                mode=mode,
                dry_run=dry_run,
                confirm_submit=confirm_submit,
                documents_action="auto",
                documents=documents,
                filings=filings,
                document_type=document_type,
                lead_document_path=lead_document_path,
                lead_document_description=lead_document_description,
                document_security=document_security,
                attachment_paths=attachment_paths,
                optional_services=optional_services,
                assignment_type=assignment_type if assignment_type != "efiling_only" or eservice_recipients else None,
                eservice_recipients=eservice_recipients,
                eservice_action="replace",
                include_courtesy_copy=True if include_courtesy_copy else None,
                courtesy_copy_instructions=courtesy_copy_instructions or None,
                matter_billing_code=matter_billing_code or None,
                clerk_message=clerk_message or None,
                complaint=complaint,
                filing_party_name=filing_party_name,
                consent_to_eservice=consent_to_eservice,
                use_fee_waiver=True if use_fee_waiver else None,
                fee_mode=fee_mode if fee_mode != "standard" else None,
                exemption_type=exemption_type,
                fee_exemption_basis=fee_exemption_basis,
                fee_waiver_granted_date=fee_waiver_granted_date,
                judgment_entered_date=judgment_entered_date,
                estimated_fee_usd=estimated_fee_usd,
                max_document_mb=max_document_mb,
                max_order_mb=max_order_mb,
                headless=headless,
            )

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
            "effective_assignment_type": _normalize_assignment_type(
                assignment_type, has_eservice_recipients=bool(eservice_recipients)
            ),
            "complaint": complaint,
            "filing_party_name": filing_party_name,
            "consent_to_eservice": bool(consent_to_eservice),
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

        def _wait_for_kendo_dd_items(page: Any, selector: str, timeout_ms: int = 12_000) -> list[dict[str, Any]]:
            deadline = dt.datetime.now(dt.timezone.utc) + dt.timedelta(milliseconds=timeout_ms)
            while dt.datetime.now(dt.timezone.utc) < deadline:
                items = page.evaluate(
                    """(sel) => {
                      if (!window.jQuery) return [];
                      const dd = jQuery(sel).data('kendoDropDownList');
                      if (!dd || !dd.dataSource) return [];
                      const arr = dd.dataSource.data().toJSON();
                      return Array.isArray(arr) ? arr : [];
                    }""",
                    selector,
                )
                if items:
                    return list(items)
                page.wait_for_timeout(300)
            return []

        def _set_kendo_dd_value(page: Any, selector: str, value: str) -> dict[str, Any]:
            return page.evaluate(
                """([sel, val]) => {
                  const dd = jQuery(sel).data('kendoDropDownList');
                  if (!dd) return {ok: false};
                  dd.value(String(val));
                  dd.trigger('change');
                  return {ok: true, value: dd.value(), text: dd.text()};
                }""",
                [selector, value],
            )

        def _fill_jti_order_info(page: Any, progress: dict[str, Any]) -> None:
            if "/jtiorderinfo" not in page.url.lower():
                return
            eff_assign = _normalize_assignment_type(
                assignment_type, has_eservice_recipients=bool(eservice_recipients)
            )
            radio_id = {
                "efiling_eservice": "#efiling_eservice",
                "efiling_serve": "#efiling_serve",
                "efiling_only": "#efiling_only",
            }[eff_assign]
            rb = page.locator(radio_id).first
            if rb.is_visible(timeout=2_500):
                rb.check()
                page.wait_for_timeout(250)
            progress["assignment_type_selected"] = eff_assign

            if matter_billing_code:
                el = page.locator('#ClientBillingCode, input[name="ClientBillingCode"]').first
                if el.is_visible(timeout=2_500):
                    el.fill(matter_billing_code)

            if eff_clerk_message:
                el = page.locator('#Instructions, textarea[name="Instructions"], textarea[name*="Clerk" i], textarea[maxlength="255"]').first
                if el.is_visible(timeout=1_500):
                    el.fill(eff_clerk_message[:CLERK_MESSAGE_MAX_CHARS])

            if include_courtesy_copy:
                ccd_btn = page.locator("#CCDSubBtn").first
                try:
                    if ccd_btn.is_visible(timeout=1_000):
                        ccd_btn.click()
                        page.wait_for_timeout(500)
                except Exception:
                    pass
                cb = page.locator('input[name="CourtesyCopy.IncludeCourtesyCopy"], #IncludeCourtesyCopy').first
                try:
                    if cb.is_visible(timeout=1_500) and not cb.is_checked():
                        cb.check()
                    if courtesy_copy_instructions:
                        ins = page.locator('textarea[name="CourtesyCopy.Instructions"]').first
                        if ins.is_visible(timeout=1_500):
                            ins.fill(courtesy_copy_instructions)
                except Exception:
                    pass

            cont = page.locator('#Continue, input[type="submit"][value="CONTINUE"], button:has-text("CONTINUE")').first
            if cont.is_visible(timeout=4_000) and not cont.is_disabled():
                cont.click()
                page.wait_for_load_state("networkidle", timeout=30_000)
                page.wait_for_timeout(800)
            progress["steps_completed"].append("JtiOrderInfo")

        def _stage_jti_documents(page: Any, prof: Any, progress: dict[str, Any]) -> None:
            if "/jtiorderdocuments" not in page.url.lower():
                return
            if not filing_items:
                raise RuntimeError("No documents provided to upload on /JtiOrderDocuments.")

            acct_name = (
                getattr(prof, "contact_name", "")
                or getattr(prof, "customer_name", "")
                or getattr(prof, "display_name", "")
                or ""
            ).strip()

            for idx, item in enumerate(filing_items):
                if idx > 0 or (
                    page.locator("#addDocument").is_visible(timeout=800)
                    and not page.locator("#formDocument").is_visible(timeout=400)
                ):
                    add_btn = page.locator(
                        '#addDocument, button:has-text("ADD DOCUMENT"), button:has-text("Add another document")'
                    ).first
                    add_btn.click()
                    page.wait_for_timeout(1_200)
                    try:
                        page.wait_for_load_state("networkidle", timeout=15_000)
                    except Exception:
                        pass

                # 1. Select Complaint (#ComplaintId Kendo DropDownList)
                comp_hint = (item.get("complaint") or complaint or "").strip()
                comp_items = _wait_for_kendo_dd_items(page, "#ComplaintId", timeout_ms=10_000)
                matched_comp: dict[str, Any] | None = None
                if comp_items:
                    matched_comp = _pick_complaint_item(comp_items, comp_hint)
                    if matched_comp is not None:
                        _set_kendo_dd_value(page, "#ComplaintId", str(matched_comp.get("Value") or ""))
                        page.wait_for_timeout(1_200)

                # 2. Select Document Type (#DocumentType Kendo DropDownList)
                doc_type_req = (item.get("document_type") or document_type or "").strip()
                if not doc_type_req:
                    raise ValueError(
                        f"Document #{item['index']} ({Path(item['lead_document_path']).name}) is missing `document_type`. "
                        "Pass an exact court Document Type (e.g. 'Proof - Electronic Service', 'Request for Order')."
                    )
                dt_items = _wait_for_kendo_dd_items(page, "#DocumentType", timeout_ms=12_000)
                matched_dt = _match_kendo_item(dt_items, doc_type_req)
                if matched_dt is None:
                    sample_types = [str(x.get("Text") or "").strip() for x in dt_items[:12] if x.get("Text")]
                    raise ValueError(
                        f"DocumentType {doc_type_req!r} not found in this court's JTI catalog "
                        f"({len(dt_items)} document types available; e.g. {', '.join(sample_types[:6])})."
                    )
                _set_kendo_dd_value(page, "#DocumentType", str(matched_dt.get("Value") or ""))
                page.wait_for_timeout(1_600)
                try:
                    page.wait_for_load_state("networkidle", timeout=15_000)
                except Exception:
                    pass

                # 3. Fill optional explicit Description (#Description) without duplicating DocumentType prefix
                if item.get("description_explicit") and item.get("document_description"):
                    desc_in = page.locator("#Description").first
                    try:
                        if desc_in.is_visible(timeout=1_500) and not desc_in.is_disabled():
                            desc_val = str(item["document_description"]).strip()
                            dt_label = str(matched_dt.get("Text") or "").strip()
                            if desc_val.lower() != dt_label.lower():
                                desc_in.fill(desc_val[:250])
                    except Exception:
                        pass

                # 4. Select Security level if a security dropdown exists
                if item.get("security") and item["security"] != "Public":
                    sec_sel = page.locator('select[name*="Security" i], select[name*="Confidential" i]').first
                    try:
                        if sec_sel.is_visible(timeout=1_000):
                            sec_sel.select_option(label=item["security"])
                    except Exception:
                        pass

                # 5. Wait for #divDocumentMetaData Filing Party/On Behalf Of Kendo Grid AJAX load, then select party!
                party_hint = (item.get("filing_party_name") or filing_party_name or "").strip()
                selected_party_label = ""
                party_grids: list[dict[str, Any]] = []
                pg_deadline = dt.datetime.now(dt.timezone.utc) + dt.timedelta(milliseconds=10_000)
                while dt.datetime.now(dt.timezone.utc) < pg_deadline:
                    party_grids = page.evaluate(
                        """() => {
                          const root = document.querySelector('#divDocumentMetaData');
                          if (!root || !window.jQuery) return [];
                          return Array.from(root.querySelectorAll('[data-role="grid"]')).map(g => {
                            const kg = jQuery(g).data('kendoGrid');
                            const items = kg ? kg.dataSource.data().toJSON() : [];
                            const hasRole = items.some(it => it && it.Role && it.Role !== 'Attorney');
                            return {id: g.id, hasRole, count: items.length, items: items.map((it, idx) => ({
                              rowIdx: idx,
                              PartyId: it.PartyId || '',
                              FullName: it.FullName || '',
                              PartyDisplayName: it.PartyDisplayName || it.FullName || '',
                              Role: it.Role || ''
                            }))};
                          });
                        }"""
                    ) or []
                    if any(g.get("hasRole") and g.get("items") for g in party_grids):
                        break
                    page.wait_for_timeout(350)
                party_grid = next((g for g in party_grids if g.get("hasRole") and g.get("items")), None)
                if party_grid is None:
                    party_grid = next((g for g in party_grids if g.get("items")), None)
                if party_grid is not None:
                    picked = _pick_filing_party_row(
                        party_grid["items"],
                        filing_party_name=party_hint,
                        account_display_name=acct_name,
                    )
                    if picked is not None:
                        gid = party_grid["id"]
                        ridx = int(picked["rowIdx"])
                        cb = page.locator(f'#{gid} tbody tr').nth(ridx).locator('input.chkbx, input[type="checkbox"]').first
                        if cb.is_visible(timeout=2_500):
                            if not cb.is_checked():
                                cb.click()
                                page.wait_for_timeout(1_000)
                                try:
                                    page.wait_for_load_state("networkidle", timeout=10_000)
                                except Exception:
                                    pass
                            selected_party_label = f"{picked.get('PartyDisplayName') or picked.get('FullName')} ({picked.get('Role')})"
                    else:
                        avail_names = [f"{r.get('PartyDisplayName')} ({r.get('Role')})" for r in party_grid["items"][:8]]
                        progress["wizard_warnings"].append(
                            f"Could not auto-match Filing Party for doc #{item['index']}; pass `filing_party_name`. "
                            f"Available parties: {', '.join(avail_names)}"
                        )

                # 6. Upload the lead PDF via One Legal's official Plupload hook `#uploader-hidden-file-input`
                lead_path = str(Path(item["lead_document_path"]).expanduser().resolve())
                rows_before = page.locator("#DocumentsGrid tbody tr").count()
                try:
                    with page.expect_navigation(wait_until="networkidle", timeout=45_000):
                        page.locator("#uploader-hidden-file-input").set_input_files(lead_path)
                except Exception:
                    # Check if an inline portal validation/upload error appeared (no reload occurred)
                    page.wait_for_timeout(1_500)
                    err_msg = page.evaluate(
                        """() => {
                          const msgs = [];
                          for (const sel of ['#spanException', '#spanTopLevelUploaderException', '#uploaderConsole', '.field-validation-error']) {
                            for (const el of document.querySelectorAll(sel)) {
                              const t = (el.innerText || '').trim();
                              if (t && el.offsetParent !== null) msgs.push(t);
                            }
                          }
                          return msgs.join(' | ');
                        }"""
                    )
                    rows_after = page.locator("#DocumentsGrid tbody tr").count()
                    if err_msg and rows_after <= rows_before:
                        raise RuntimeError(f"One Legal rejected document upload ({Path(lead_path).name}): {err_msg}")
                    if rows_after <= rows_before:
                        raise RuntimeError(
                            f"Document upload did not complete on /JtiOrderDocuments for {Path(lead_path).name} "
                            f"(DocumentsGrid rows remained {rows_after})."
                        )
                page.wait_for_timeout(700)
                progress["uploaded_documents"].append(
                    {
                        "filename": Path(lead_path).name,
                        "requested_document_type": doc_type_req,
                        "matched_document_type": str(matched_dt.get("Text") or "").strip(),
                        "complaint": str((matched_comp or {}).get("Text") or "").strip(),
                        "filing_party": selected_party_label,
                    }
                )

            # Advance from /JtiOrderDocuments -> /JtiOrderFilerInfo (or /OrderEService / /JtiOrderReview)
            cont = page.locator('#Continue, button:has-text("CONTINUE")').first
            if not cont.is_visible(timeout=5_000) or cont.is_disabled():
                raise RuntimeError(
                    "CONTINUE button remained disabled on /JtiOrderDocuments after document upload."
                )
            cont.click()
            page.wait_for_load_state("networkidle", timeout=30_000)
            page.wait_for_timeout(800)
            progress["steps_completed"].append("JtiOrderDocuments")

        def _handle_jti_filer_info(page: Any, progress: dict[str, Any]) -> None:
            if "/jtiorderfilerinfo" not in page.url.lower():
                return
            rows = page.locator("table tbody tr")
            row_count = rows.count()
            verified_rows: list[dict[str, Any]] = []
            all_consent_yes = row_count > 0

            for ridx in range(row_count):
                row = rows.nth(ridx)
                row_txt = (row.inner_text() or "").strip()
                row_low = row_txt.lower()
                edit_link = row.locator("a.k-grid-Edit, a[aria-label='Edit']").first
                if not edit_link.is_visible(timeout=1_500):
                    continue

                # Read existing party flags BEFORE opening modal (modal leaves #EfspFeeWaiverFiled unchecked!)
                had_fee_waiver = "fee exemption: fee waiver" in row_low
                had_govt_exempt = "fee exemption: government" in row_low
                had_first_app_paid = "first appearance fees paid: yes" in row_low
                had_consent_yes = "consent to eservice: yes" in row_low

                want_eservice = bool(consent_to_eservice)
                want_existing_waiver = (fee_mode_l == "waiver_existing") or (
                    had_fee_waiver and fee_mode_l == "standard" and not use_fee_waiver
                )
                want_concurrent_waiver = fee_mode_l == "waiver_concurrent"
                want_govt_exempt = (party_exemption["exemption_type"] == "government_agency") or (
                    had_govt_exempt and fee_mode_l == "standard"
                )
                want_first_app_paid = had_first_app_paid

                needs_edit = (
                    (want_eservice != had_consent_yes)
                    or (want_existing_waiver and not had_fee_waiver)
                    or want_concurrent_waiver
                    or (want_govt_exempt and not had_govt_exempt)
                )
                if needs_edit:
                    edit_link.click()
                    save_btn = page.locator("#saveAdditionalInfoTags").first
                    save_btn.wait_for(state="visible", timeout=5_000)

                    def _set_cb(sel: str, desired: bool) -> None:
                        el = page.locator(sel).first
                        try:
                            if el.is_visible(timeout=800):
                                if desired and not el.is_checked():
                                    el.check()
                                elif not desired and el.is_checked():
                                    el.uncheck()
                        except Exception:
                            pass

                    _set_cb("#EfspFirstAppearancePaid", want_first_app_paid)
                    _set_cb("#EfspFeeWaiverFiled", want_existing_waiver)
                    _set_cb("#EfspGovermentExempt", want_govt_exempt)
                    if want_concurrent_waiver:
                        _set_cb("#FeesWaived", True)
                        page.wait_for_timeout(300)
                        _set_kendo_dd_value(page, "#FeesType", "FEE_WAIVER")
                    elif want_govt_exempt and not page.locator("#EfspGovermentExempt").is_visible(timeout=300):
                        _set_cb("#FeesWaived", True)
                        page.wait_for_timeout(300)
                        _set_kendo_dd_value(page, "#FeesType", "GOVT_ENTITY")
                    _set_cb("#EService", want_eservice)

                    save_btn.click()
                    page.wait_for_timeout(1_200)
                    try:
                        page.wait_for_load_state("networkidle", timeout=15_000)
                    except Exception:
                        pass

                # Re-read row text AFTER save to verify Consent to eService & Fee exemption!
                after_txt = re.sub(r"\s+", " ", (page.locator("table tbody tr").nth(ridx).inner_text() or "").strip())
                consent_ok = "consent to eservice: yes" in after_txt.lower()
                if want_eservice and not consent_ok:
                    all_consent_yes = False
                verified_rows.append(
                    {
                        "row_text": after_txt,
                        "consent_to_eservice_yes": consent_ok,
                        "fee_waiver_active": "fee exemption: fee waiver" in after_txt.lower(),
                    }
                )

            progress["filer_info_parties"] = verified_rows
            progress["consent_to_eservice_verified"] = bool(verified_rows and all_consent_yes) if consent_to_eservice else None

            cont = page.locator('#Continue, button:has-text("CONTINUE")').first
            if cont.is_visible(timeout=4_000) and not cont.is_disabled():
                cont.click()
                page.wait_for_load_state("networkidle", timeout=30_000)
                page.wait_for_timeout(800)
            progress["steps_completed"].append("JtiOrderFilerInfo")

        def _handle_jti_eservice(page: Any, progress: dict[str, Any]) -> None:
            if "/ordereservice" not in page.url.lower():
                return
            wanted = [str(r).strip() for r in (eservice_recipients or []) if str(r).strip()]
            if not wanted:
                skip_btn = page.locator('#Skip, button:has-text("SKIP E-SERVICE")').first
                if skip_btn.is_visible(timeout=2_500):
                    skip_btn.click()
                    page.wait_for_load_state("networkidle", timeout=30_000)
                    page.wait_for_timeout(800)
                progress["steps_completed"].append("OrderEService(skipped)")
                return

            selected: list[dict[str, str]] = []
            unmatched: list[str] = []
            rows_data = page.evaluate(
                """() => {
                  const trs = Array.from(document.querySelectorAll('#ServiceRecipient tbody tr'));
                  return trs.map((tr, idx) => {
                    const cells = Array.from(tr.cells).map(td => (td.innerText || '').trim());
                    return {idx, name: cells[1] || '', email: cells[2] || '', text: (tr.innerText || '').trim()};
                  });
                }"""
            )
            used_indices: set[int] = set()
            for req in wanted:
                req_low = req.lower()
                hit_row = None
                # Match by exact email first, then email substring, then name substring
                for r in rows_data or []:
                    if r["idx"] in used_indices:
                        continue
                    if (r.get("email") or "").strip().lower() == req_low:
                        hit_row = r
                        break
                if hit_row is None:
                    for r in rows_data or []:
                        if r["idx"] in used_indices:
                            continue
                        if req_low in (r.get("email") or "").lower() or req_low in (r.get("name") or "").lower():
                            hit_row = r
                            break
                if hit_row is not None:
                    used_indices.add(hit_row["idx"])
                    cb = page.locator("#ServiceRecipient tbody tr").nth(hit_row["idx"]).locator('input[type="checkbox"]').first
                    if cb.is_visible(timeout=2_000):
                        if not cb.is_checked():
                            cb.click()
                            page.wait_for_timeout(350)
                        selected.append({"name": hit_row.get("name", ""), "email": hit_row.get("email", "")})
                else:
                    unmatched.append(req)

            progress["selected_eservice_recipients"] = selected
            if unmatched:
                progress["unmatched_eservice_recipients"] = unmatched
                progress["wizard_warnings"].append(
                    f"Some requested eService recipients were not found in One Legal's Service List: {', '.join(unmatched)}. "
                    "Add them manually on /OrderEService ('ADD NEW RECORD') before submitting."
                )

            if selected:
                cont = page.locator('#order-e-service-continue, #Continue, button:has-text("CONTINUE")').first
                if cont.is_visible(timeout=3_000) and not cont.is_disabled():
                    cont.click()
                    page.wait_for_load_state("networkidle", timeout=30_000)
                    page.wait_for_timeout(800)
            else:
                progress["wizard_warnings"].append(
                    "No eService recipients were matched/selected on /OrderEService; staying on /OrderEService before SAVE DRAFT."
                )
            progress["steps_completed"].append("OrderEService")

        def _drive(page: Any, prof: Any) -> dict[str, Any]:
            progress: dict[str, Any] = {
                "steps_completed": [],
                "uploaded_documents": [],
                "filer_info_parties": [],
                "consent_to_eservice_verified": None,
                "selected_eservice_recipients": [],
                "unmatched_eservice_recipients": [],
                "wizard_warnings": [],
            }
            start_url = (
                f"/CasePortfolio/StartFilingOrder/{case_portfolio_id}"
                if case_portfolio_id
                else "/CreateOrder/Filing"
            )
            sel_info = self._select_court_and_case(
                page,
                start_url=start_url,
                case_portfolio_id=case_portfolio_id,
                jurisdiction=jurisdiction,
                state=state,
                court=court,
                case_number=case_number,
                filing_type="CaseInitiation" if case_initiation else "SubsequentFiling",
            )
            progress["case_selection"] = sel_info
            if "/createorder/filing" in page.url.lower():
                raise RuntimeError(
                    f"Could not advance past /CreateOrder/Filing for case_number={case_number!r} "
                    f"(court={court!r}). Check that the case appears in Recent Cases or pass `case_portfolio_id`."
                )

            # Step 1: /JtiOrderInfo (Matter/Billing, Clerk Message, Assignment Type -> CONTINUE)
            _fill_jti_order_info(page, progress)

            # Step 2: /JtiOrderDocuments (Complaint, DocumentType, Filing Party, Plupload -> CONTINUE)
            _stage_jti_documents(page, prof, progress)

            # Step 3: /JtiOrderFilerInfo (Verify/set Consent to eService: Yes & preserve/apply Fee Waiver -> CONTINUE)
            _handle_jti_filer_info(page, progress)

            # Step 4: /OrderEService (Select requested eService recipients -> CONTINUE)
            _handle_jti_eservice(page, progress)

            # Step 5: /JtiOrderReview -> SAVE DRAFT or SUBMIT
            res = self._save_draft_or_submit(
                page,
                eff_mode=eff_mode,
                order_label="filing",
                policy=policy,
                extra_meta={
                    "steps_completed": progress["steps_completed"],
                    "case_selection": progress["case_selection"],
                    "uploaded_documents": progress["uploaded_documents"],
                    "filer_info_parties": progress["filer_info_parties"],
                    "consent_to_eservice_verified": progress["consent_to_eservice_verified"],
                    "selected_eservice_recipients": progress["selected_eservice_recipients"],
                    "unmatched_eservice_recipients": progress["unmatched_eservice_recipients"],
                },
            )
            res["warnings"] = list(all_warnings) + list(progress["wizard_warnings"])
            res["fee_guidance"] = fee_guidance
            res["plan"] = plan
            return res

        return self._run_serialized_browser(alias, _drive, headless=headless)

    def create_eservice_order(
        self,
        *,
        account: str | None = None,
        draft_id: str = "",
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
        draft_id: str = "",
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
        draft_id: str = "",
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
        draft_id: str = "",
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

    def delete_draft(
        self,
        *,
        draft_id: str,
        account: str | None = None,
        dry_run: bool = True,
        confirm_delete: bool = False,
    ) -> dict[str, Any]:
        """Preview or permanently remove an existing saved One Legal draft via `POST /Drafts/RemoveDraft/{draft_id}`."""
        from .client import OneLegalClient

        did = (draft_id or "").strip()
        if not did or not re.fullmatch(r"[0-9a-fA-F-]{8,64}", did):
            raise ValueError(f"Invalid One Legal draft_id {draft_id!r}.")
        alias = account or self.store.get_default_alias()
        policy = self.policy_store.load()
        policy.assert_allowed(account=alias)

        draft_rec: dict[str, Any] | None = None
        if not dry_run or confirm_delete:
            with OneLegalClient(store=self.store, alias=alias) as client:
                draft_rec = client.find_draft(did)
                if draft_rec is None:
                    raise RuntimeError(f"Saved draft {did!r} was not found in One Legal /Drafts.")
                policy.assert_allowed(
                    account=alias,
                    case_number=str(draft_rec.get("CaseNumber") or ""),
                    matter_number=str(draft_rec.get("ClientBillingCode") or ""),
                )
                if dry_run or not confirm_delete:
                    return {
                        "status": "dry_run_validated",
                        "action": "delete_draft",
                        "draft_id": did,
                        "draft": draft_rec,
                        "note": "Pass dry_run=False and confirm_delete=True to remove this saved draft permanently.",
                    }
                rem = client.remove_draft(did)
                return {
                    "status": "draft_deleted" if rem.get("status") == "removed" else "error",
                    "draft_id": did,
                    "http_status": rem.get("http_status"),
                    "deleted_draft": draft_rec,
                }

        return {
            "status": "dry_run_validated",
            "action": "delete_draft",
            "account": alias,
            "draft_id": did,
            "note": "Pass dry_run=False and confirm_delete=True to remove this saved draft permanently.",
        }

    def update_draft(
        self,
        *,
        draft_id: str,
        account: str | None = None,
        mode: str = "dry_run",
        dry_run: bool = True,
        confirm_submit: bool = False,
        # Document mutations (None / "auto" preserves existing documents when no new docs/removals given)
        documents_action: str = "auto",
        remove_documents: list[str] | None = None,
        documents: list[str] | None = None,
        filings: list[dict[str, Any]] | None = None,
        document_type: str = "",
        lead_document_path: str = "",
        lead_document_description: str = "",
        document_security: str = "Public",
        attachment_paths: list[str] | None = None,
        optional_services: list[dict[str, Any]] | None = None,
        # Order Info overrides (`None` = preserve whatever is currently saved in the draft!)
        assignment_type: str | None = None,
        matter_billing_code: str | None = None,
        clerk_message: str | None = None,
        include_courtesy_copy: bool | None = None,
        courtesy_copy_instructions: str | None = None,
        # eService Recipient overrides (`None` = preserve currently checked recipients on the draft!)
        eservice_recipients: list[str] | None = None,
        eservice_action: str = "replace",
        # Filer Info / Fee Waiver / Consent to eService (`consent_to_eservice=True` default per eFiling invariants)
        complaint: str = "",
        filing_party_name: str = "",
        consent_to_eservice: bool | None = True,
        use_fee_waiver: bool | None = None,
        fee_mode: str | None = None,
        exemption_type: str = "",
        fee_exemption_basis: str = "",
        fee_waiver_granted_date: str = "",
        judgment_entered_date: str = "",
        estimated_fee_usd: float | None = None,
        max_document_mb: int = 25,
        max_order_mb: int = 35,
        headless: bool = False,
    ) -> dict[str, Any]:
        """Inspect, modify in place, or submit an existing saved One Legal draft WITHOUT creating duplicate drafts.

        Restores `GET /Drafts/Restore/{draft_id}` into the serialized Playwright wizard session,
        applies only the requested overrides (leaving unspecified Order Info, Documents, Filer Info,
        and eService recipients intact), verifies `Consent to eService: Yes` and Fee Waiver
        preservation on `/JtiOrderFilerInfo`, and saves back to the EXACT SAME `draft_id` via
        `POST /SaveAsDraft/Post` (or inspects read-only with `mode='inspect'`).
        """
        did = (draft_id or "").strip()
        if not did or not re.fullmatch(r"[0-9a-fA-F-]{8,64}", did):
            raise ValueError(f"Invalid One Legal draft_id {draft_id!r}. Call `list_drafts()` to inspect saved draft IDs.")

        raw_mode = (mode or "dry_run").strip().lower()
        if raw_mode not in VALID_DRAFT_MODES:
            raise ValueError(f"Invalid mode {mode!r}. Expected one of: {', '.join(VALID_DRAFT_MODES)}")
        eff_mode = "inspect" if raw_mode == "inspect" else ("dry_run" if dry_run else raw_mode)

        es_act = (eservice_action or "replace").strip().lower()
        if es_act not in VALID_ESERVICE_ACTIONS:
            raise ValueError(
                f"Invalid eservice_action {eservice_action!r}. Expected one of: {', '.join(VALID_ESERVICE_ACTIONS)}"
            )

        alias = account or self.store.get_default_alias()
        policy = self.policy_store.load()
        policy.assert_allowed(
            account=alias,
            matter_number=matter_billing_code or "",
        )
        if eff_mode == "submit":
            if not confirm_submit:
                raise PolicyViolationError(
                    "Refusing live One Legal submission without `confirm_submit=True` and `dry_run=False`. "
                    "Use `mode='save_draft'` to update the saved draft safely first."
                )
            policy.assert_can_submit(estimated_fee_usd=estimated_fee_usd)

        # Fee mode resolution (`None` preserves existing fee waiver / exemption on the draft)
        fee_override_explicit = (fee_mode is not None) or (use_fee_waiver is not None) or bool(exemption_type)
        eff_fee_mode_in = fee_mode or "standard"
        eff_use_waiver = bool(use_fee_waiver) if use_fee_waiver is not None else False
        fee_mode_l, party_exemption = _resolve_party_fee_exemption(
            fee_mode=eff_fee_mode_in,
            exemption_type=exemption_type,
            fee_exemption_basis=fee_exemption_basis,
            use_fee_waiver=eff_use_waiver,
            filing_party_name=filing_party_name,
        )

        eff_clerk_message: str | None = None
        if clerk_message is not None:
            if clerk_message == "":
                eff_clerk_message = ""
            else:
                eff_clerk_message = _compose_clerk_message(
                    clerk_message,
                    fee_mode=fee_mode_l if fee_override_explicit else "standard",
                    exemption_type=party_exemption["exemption_type"] if fee_override_explicit else "",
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
            comments_to_court=eff_clerk_message or "",
        )
        rem_selectors = [str(x).strip() for x in (remove_documents or []) if str(x).strip()]
        eff_docs_action = _resolve_documents_action(
            documents_action,
            has_new_docs=bool(filing_items),
            has_remove_docs=bool(rem_selectors),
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
        guard_warnings, fee_guidance = (
            _run_preflight_guardrails(
                filing_items=filing_items,
                fee_mode=fee_mode_l if fee_override_explicit else "standard",
                exemption_type=party_exemption["exemption_type"] if fee_override_explicit else "",
                assignment_type=assignment_type or "efiling_only",
                include_courtesy_copy=bool(include_courtesy_copy),
                case_initiation=False,
                fee_waiver_granted_date=fee_waiver_granted_date,
                judgment_entered_date=judgment_entered_date,
            )
            if filing_items or fee_override_explicit
            else ([], [])
        )
        all_warnings = list(file_report["warnings"]) + guard_warnings

        plan: dict[str, Any] = {
            "order_pipeline": f"Update Saved Draft In Place (/Drafts/Restore/{did} -> /SaveAsDraft/Post)",
            "account": alias,
            "draft_id": did,
            "mode": eff_mode,
            "documents_action": eff_docs_action,
            "remove_documents": rem_selectors,
            "new_filings": filing_items,
            "new_documents": file_report["files"],
            "total_new_document_bytes": file_report["total_bytes"],
            "order_info_overrides": {
                "assignment_type": assignment_type,
                "matter_billing_code": matter_billing_code,
                "clerk_message": eff_clerk_message,
                "include_courtesy_copy": include_courtesy_copy,
                "courtesy_copy_instructions": courtesy_copy_instructions,
            },
            "eservice_overrides": {
                "eservice_recipients": eservice_recipients,
                "eservice_action": es_act,
            },
            "filer_info_overrides": {
                "consent_to_eservice": consent_to_eservice,
                "fee_mode": fee_mode_l if fee_override_explicit else None,
                "exemption_type": party_exemption["exemption_type"] if fee_override_explicit else None,
            },
            "warnings": all_warnings,
            "fee_guidance": fee_guidance,
        }
        if eff_mode == "dry_run":
            return {
                "status": "dry_run_validated",
                "ready": True,
                "draft_id": did,
                "warnings": all_warnings,
                "fee_guidance": fee_guidance,
                "plan": plan,
                "next_step": (
                    f"Call update_draft(draft_id='{did}', mode='inspect') to read live contents, or "
                    f"mode='save_draft', dry_run=False to update this exact draft in place (zero duplicate drafts, $0 charged)."
                ),
            }

        def _wait_kendo_dd(page: Any, selector: str, timeout_ms: int = 12_000) -> list[dict[str, Any]]:
            deadline = dt.datetime.now(dt.timezone.utc) + dt.timedelta(milliseconds=timeout_ms)
            while dt.datetime.now(dt.timezone.utc) < deadline:
                items = page.evaluate(
                    """(sel) => {
                      if (!window.jQuery) return [];
                      const dd = jQuery(sel).data('kendoDropDownList');
                      if (!dd || !dd.dataSource) return [];
                      const arr = dd.dataSource.data().toJSON();
                      return Array.isArray(arr) ? arr : [];
                    }""",
                    selector,
                )
                if items:
                    return list(items)
                page.wait_for_timeout(300)
            return []

        def _set_kendo_dd(page: Any, selector: str, value: str) -> dict[str, Any]:
            return page.evaluate(
                """([sel, val]) => {
                  const dd = jQuery(sel).data('kendoDropDownList');
                  if (!dd) return {ok: false};
                  dd.value(String(val));
                  dd.trigger('change');
                  return {ok: true, value: dd.value(), text: dd.text()};
                }""",
                [selector, value],
            )

        def _read_docs_grid(page: Any) -> list[dict[str, Any]]:
            return list(
                page.evaluate(
                    """() => {
                      if (!window.jQuery) return [];
                      const grid = jQuery('#DocumentsGrid').data('kendoGrid');
                      if (!grid || !grid.dataSource) return [];
                      return grid.dataSource.data().toJSON().map(r => ({
                        DocumentId: r.DocumentId || '',
                        DocumentLabel: r.DocumentLabel || '',
                        DocumentType: r.DocumentType || '',
                        DocumentTypeName: r.DocumentTypeName || '',
                        DocumentTitle: r.DocumentTitle || '',
                        Description: r.Description || '',
                        CustomerFileName: r.CustomerFileName || '',
                        PageCount: r.PageCount || 0,
                        FileSizeDisplay: r.FileSizeDisplay || '',
                        ComplaintId: r.ComplaintId || '',
                      }));
                    }"""
                )
                or []
            )

        def _drive(page: Any, prof: Any) -> dict[str, Any]:
            progress: dict[str, Any] = {
                "steps_completed": [],
                "order_info_before": {},
                "order_info_after": {},
                "documents_before": [],
                "documents_removed": [],
                "documents_added": [],
                "documents_after": [],
                "filer_info_parties": [],
                "consent_to_eservice_verified": None,
                "eservice_recipients_before": [],
                "selected_eservice_recipients": [],
                "unmatched_eservice_recipients": [],
                "wizard_warnings": [],
            }

            # 1. Restore the exact saved draft into the live ASP.NET wizard session
            _goto_safe(page, f"{ONE_LEGAL_ORIGIN}/Drafts/Restore/{did}")
            if "idp.onelegal.com" in page.url.lower():
                raise RuntimeError("Session expired while restoring One Legal draft. Run `connect_account` first.")
            if "/drafts" in page.url.lower() and "/restore/" not in page.url.lower():
                raise RuntimeError(
                    f"One Legal redirected back to {page.url} instead of restoring draft {did!r}. "
                    "Verify the draft still exists via `list_drafts()`."
                )

            # 2. /JtiOrderInfo — read current state & apply only explicit overrides
            if "/jtiorderinfo" not in page.url.lower():
                _goto_safe(page, f"{ONE_LEGAL_ORIGIN}/JtiOrderInfo")
            oi_before = page.evaluate(
                """() => {
                  const billing = (document.querySelector('#ClientBillingCode') || {}).value || '';
                  const instr = (document.querySelector('#Instructions') || {}).value || '';
                  const checkedRadio = document.querySelector('input[name="AssignmentType"]:checked');
                  const assignId = checkedRadio ? checkedRadio.id : '';
                  const assignVal = checkedRadio ? checkedRadio.value : '';
                  const caseTxt = (document.querySelector('.caseInfo, #CaseInfo') || document.body).innerText || '';
                  const mCase = caseTxt.match(/Case\\s*Number\\s*:?\\s*([A-Z0-9-]+)/i);
                  return {
                    matter_billing_code: billing,
                    clerk_message: instr,
                    assignment_type_id: assignId,
                    assignment_type_value: assignVal,
                    case_number: mCase ? mCase[1] : '',
                  };
                }"""
            ) or {}
            progress["order_info_before"] = oi_before
            policy.assert_allowed(
                account=alias,
                case_number=str(oi_before.get("case_number") or ""),
                matter_number=str(matter_billing_code if matter_billing_code is not None else oi_before.get("matter_billing_code") or ""),
            )

            if eff_mode != "inspect":
                target_assign: str | None = None
                if assignment_type is not None:
                    target_assign = _normalize_assignment_type(
                        assignment_type, has_eservice_recipients=bool(eservice_recipients)
                    )
                elif eservice_recipients and es_act in ("replace", "add") and oi_before.get("assignment_type_id") == "efiling_only":
                    target_assign = "efiling_eservice"

                if target_assign is not None:
                    rb = page.locator(
                        {
                            "efiling_eservice": "#efiling_eservice",
                            "efiling_serve": "#efiling_serve",
                            "efiling_only": "#efiling_only",
                        }[target_assign]
                    ).first
                    if rb.is_visible(timeout=2_500):
                        rb.check()
                        page.wait_for_timeout(250)

                if matter_billing_code is not None:
                    el = page.locator('#ClientBillingCode, input[name="ClientBillingCode"]').first
                    if el.is_visible(timeout=2_500):
                        el.fill(matter_billing_code)

                if eff_clerk_message is not None:
                    el = page.locator('#Instructions, textarea[name="Instructions"]').first
                    if el.is_visible(timeout=2_000):
                        el.fill(eff_clerk_message[:CLERK_MESSAGE_MAX_CHARS])

                if include_courtesy_copy is True:
                    ccd_btn = page.locator("#CCDSubBtn").first
                    try:
                        if ccd_btn.is_visible(timeout=1_000):
                            ccd_btn.click()
                            page.wait_for_timeout(500)
                    except Exception:
                        pass
                    cb = page.locator('input[name="CourtesyCopy.IncludeCourtesyCopy"], #IncludeCourtesyCopy').first
                    try:
                        if cb.is_visible(timeout=1_500) and not cb.is_checked():
                            cb.check()
                        if courtesy_copy_instructions:
                            ins = page.locator('textarea[name="CourtesyCopy.Instructions"]').first
                            if ins.is_visible(timeout=1_500):
                                ins.fill(courtesy_copy_instructions)
                    except Exception:
                        pass

                oi_after = page.evaluate(
                    """() => {
                      const checkedRadio = document.querySelector('input[name="AssignmentType"]:checked');
                      return {
                        matter_billing_code: (document.querySelector('#ClientBillingCode') || {}).value || '',
                        clerk_message: (document.querySelector('#Instructions') || {}).value || '',
                        assignment_type_id: checkedRadio ? checkedRadio.id : '',
                        assignment_type_value: checkedRadio ? checkedRadio.value : '',
                      };
                    }"""
                ) or {}
                progress["order_info_after"] = oi_after

                cont = page.locator('#Continue, input[type="submit"][value="CONTINUE"], button:has-text("CONTINUE")').first
                if cont.is_visible(timeout=4_000) and not cont.is_disabled():
                    cont.click()
                    try:
                        page.wait_for_url("**/JtiOrderDocuments**", timeout=25_000)
                    except Exception:
                        try:
                            page.wait_for_load_state("networkidle", timeout=15_000)
                        except Exception:
                            pass
                    page.wait_for_timeout(800)
            else:
                progress["order_info_after"] = oi_before
                _goto_safe(page, f"{ONE_LEGAL_ORIGIN}/JtiOrderDocuments")
            progress["steps_completed"].append("JtiOrderInfo")

            # 3. /JtiOrderDocuments — read existing rows, remove/replace/add as requested!
            if "/jtiorderdocuments" in page.url.lower():
                docs_before = _read_docs_grid(page)
                progress["documents_before"] = docs_before

                if eff_mode != "inspect":
                    to_remove: list[dict[str, Any]] = []
                    if eff_docs_action == "replace_all":
                        to_remove = list(docs_before)
                    elif rem_selectors:
                        for row in docs_before:
                            if any(_match_draft_document(row, sel) for sel in rem_selectors):
                                to_remove.append(row)

                    if to_remove:
                        for row in to_remove:
                            doc_guid = str(row.get("DocumentId") or "").strip()
                            if not doc_guid:
                                continue
                            rm_status = page.evaluate(
                                """async (guid) => {
                                  const r = await fetch('/JtiOrderDocuments/RemoveDocumentItem/' + encodeURIComponent(guid), {
                                    method: 'POST',
                                    credentials: 'same-origin'
                                  });
                                  return r.status;
                                }""",
                                doc_guid,
                            )
                            if 200 <= int(rm_status or 0) < 300:
                                progress["documents_removed"].append(
                                    {
                                        "DocumentId": doc_guid,
                                        "DocumentTitle": row.get("DocumentTitle", ""),
                                        "CustomerFileName": row.get("CustomerFileName", ""),
                                    }
                                )
                        _goto_safe(page, f"{ONE_LEGAL_ORIGIN}/JtiOrderDocuments")
                        page.wait_for_timeout(800)

                    # Upload any new / replacement filings cleanly
                    if filing_items and eff_docs_action in ("replace_all", "add"):
                        acct_name = (
                            getattr(prof, "contact_name", "")
                            or getattr(prof, "customer_name", "")
                            or getattr(prof, "display_name", "")
                            or ""
                        ).strip()
                        # Preserve existing complaint/doc_type from removed row if caller omitted them on replace!
                        fallback_comp_id = str((to_remove[0] if to_remove else (docs_before[0] if docs_before else {})).get("ComplaintId") or "")
                        fallback_doc_type = str((to_remove[0] if to_remove else {}).get("DocumentTypeName") or "")

                        for idx, item in enumerate(filing_items):
                            if page.locator("#addDocument").is_visible(timeout=800) and not page.locator("#formDocument").is_visible(timeout=400):
                                page.locator("#addDocument").first.click()
                                page.wait_for_timeout(1_200)
                                try:
                                    page.wait_for_load_state("networkidle", timeout=10_000)
                                except Exception:
                                    pass

                            comp_hint = (item.get("complaint") or complaint or fallback_comp_id or "").strip()
                            comp_items = _wait_kendo_dd(page, "#ComplaintId", timeout_ms=10_000)
                            matched_comp = _pick_complaint_item(comp_items, comp_hint) if comp_items else None
                            if matched_comp is not None:
                                _set_kendo_dd(page, "#ComplaintId", str(matched_comp.get("Value") or ""))
                                page.wait_for_timeout(1_200)

                            doc_type_req = (item.get("document_type") or document_type or fallback_doc_type or "").strip()
                            if not doc_type_req:
                                raise ValueError(
                                    f"Replacement/added document #{item['index']} ({Path(item['lead_document_path']).name}) "
                                    "is missing `document_type`."
                                )
                            dt_items = _wait_kendo_dd(page, "#DocumentType", timeout_ms=12_000)
                            matched_dt = _match_kendo_item(dt_items, doc_type_req)
                            if matched_dt is None:
                                sample_types = [str(x.get("Text") or "").strip() for x in dt_items[:8] if x.get("Text")]
                                raise ValueError(
                                    f"DocumentType {doc_type_req!r} not found in court catalog "
                                    f"({len(dt_items)} types; e.g. {', '.join(sample_types[:6])})."
                                )
                            _set_kendo_dd(page, "#DocumentType", str(matched_dt.get("Value") or ""))
                            page.wait_for_timeout(1_500)
                            try:
                                page.wait_for_load_state("networkidle", timeout=10_000)
                            except Exception:
                                pass

                            if item.get("description_explicit") and item.get("document_description"):
                                desc_in = page.locator("#Description").first
                                try:
                                    if desc_in.is_visible(timeout=1_500) and not desc_in.is_disabled():
                                        desc_val = str(item["document_description"]).strip()
                                        dt_label = str(matched_dt.get("Text") or "").strip()
                                        if desc_val.lower() != dt_label.lower():
                                            desc_in.fill(desc_val[:250])
                                except Exception:
                                    pass

                            # Wait for async Filing Party grid & select party
                            party_hint = (item.get("filing_party_name") or filing_party_name or "").strip()
                            selected_party_label = ""
                            party_grids: list[dict[str, Any]] = []
                            pg_deadline = dt.datetime.now(dt.timezone.utc) + dt.timedelta(milliseconds=10_000)
                            while dt.datetime.now(dt.timezone.utc) < pg_deadline:
                                party_grids = page.evaluate(
                                    """() => {
                                      const root = document.querySelector('#divDocumentMetaData');
                                      if (!root || !window.jQuery) return [];
                                      return Array.from(root.querySelectorAll('[data-role="grid"]')).map(g => {
                                        const kg = jQuery(g).data('kendoGrid');
                                        const items = kg ? kg.dataSource.data().toJSON() : [];
                                        const hasRole = items.some(it => it && it.Role && it.Role !== 'Attorney');
                                        return {id: g.id, hasRole, count: items.length, items: items.map((it, ridx) => ({
                                          rowIdx: ridx,
                                          PartyId: it.PartyId || '',
                                          FullName: it.FullName || '',
                                          PartyDisplayName: it.PartyDisplayName || it.FullName || '',
                                          Role: it.Role || ''
                                        }))};
                                      });
                                    }"""
                                ) or []
                                if any(g.get("hasRole") and g.get("items") for g in party_grids):
                                    break
                                page.wait_for_timeout(350)
                            party_grid = next((g for g in party_grids if g.get("hasRole") and g.get("items")), None) or next(
                                (g for g in party_grids if g.get("items")), None
                            )
                            if party_grid is not None:
                                picked = _pick_filing_party_row(
                                    party_grid["items"],
                                    filing_party_name=party_hint,
                                    account_display_name=acct_name,
                                )
                                if picked is not None:
                                    gid = party_grid["id"]
                                    cb = page.locator(f'#{gid} tbody tr').nth(int(picked["rowIdx"])).locator('input.chkbx, input[type="checkbox"]').first
                                    if cb.is_visible(timeout=2_500):
                                        if not cb.is_checked():
                                            cb.click()
                                            page.wait_for_timeout(900)
                                        selected_party_label = f"{picked.get('PartyDisplayName') or picked.get('FullName')} ({picked.get('Role')})"

                            lead_path = str(Path(item["lead_document_path"]).expanduser().resolve())
                            rows_before = page.locator("#DocumentsGrid tbody tr").count()
                            try:
                                with page.expect_navigation(wait_until="domcontentloaded", timeout=45_000):
                                    page.locator("#uploader-hidden-file-input").set_input_files(lead_path)
                            except Exception:
                                page.wait_for_timeout(1_500)
                                rows_after = page.locator("#DocumentsGrid tbody tr").count()
                                if rows_after <= rows_before:
                                    raise RuntimeError(
                                        f"Failed to upload replacement/added PDF {Path(lead_path).name} on /JtiOrderDocuments."
                                    )
                            try:
                                page.wait_for_load_state("networkidle", timeout=8_000)
                            except Exception:
                                page.wait_for_timeout(800)
                            progress["documents_added"].append(
                                {
                                    "filename": Path(lead_path).name,
                                    "matched_document_type": str(matched_dt.get("Text") or "").strip(),
                                    "complaint": str((matched_comp or {}).get("Text") or "").strip(),
                                    "filing_party": selected_party_label,
                                }
                            )

                progress["documents_after"] = _read_docs_grid(page)
                if eff_mode != "inspect":
                    cont = page.locator('#Continue, button:has-text("CONTINUE")').first
                    if cont.is_visible(timeout=4_000) and not cont.is_disabled():
                        cont.click()
                        try:
                            page.wait_for_load_state("networkidle", timeout=15_000)
                        except Exception:
                            page.wait_for_timeout(1_200)
                else:
                    _goto_safe(page, f"{ONE_LEGAL_ORIGIN}/JtiOrderFilerInfo")
                progress["steps_completed"].append("JtiOrderDocuments")

            # 4. /JtiOrderFilerInfo — read party rows, enforce Consent to eService & preserve/override Fee Waiver
            if "/jtiorderfilerinfo" in page.url.lower():
                rows = page.locator("table tbody tr")
                row_count = rows.count()
                verified_rows: list[dict[str, Any]] = []
                all_consent_yes = row_count > 0

                for ridx in range(row_count):
                    row = rows.nth(ridx)
                    row_txt = re.sub(r"\s+", " ", (row.inner_text() or "").strip())
                    row_low = row_txt.lower()
                    edit_link = row.locator("a.k-grid-Edit, a[aria-label='Edit']").first
                    if eff_mode != "inspect" and edit_link.is_visible(timeout=1_500):
                        had_fee_waiver = "fee exemption: fee waiver" in row_low
                        had_govt_exempt = "fee exemption: government" in row_low
                        had_first_app_paid = "first appearance fees paid: yes" in row_low
                        had_consent_yes = "consent to eservice: yes" in row_low

                        want_eservice = had_consent_yes if consent_to_eservice is None else bool(consent_to_eservice)
                        if fee_override_explicit:
                            want_existing_waiver = fee_mode_l == "waiver_existing"
                            want_concurrent_waiver = fee_mode_l == "waiver_concurrent"
                            want_govt_exempt = party_exemption["exemption_type"] == "government_agency"
                        else:
                            want_existing_waiver = had_fee_waiver
                            want_concurrent_waiver = False
                            want_govt_exempt = had_govt_exempt

                        needs_edit = (
                            (want_eservice != had_consent_yes)
                            or (want_existing_waiver != had_fee_waiver)
                            or want_concurrent_waiver
                            or (want_govt_exempt != had_govt_exempt)
                        )
                        if needs_edit:
                            edit_link.click()
                            save_btn = page.locator("#saveAdditionalInfoTags").first
                            save_btn.wait_for(state="visible", timeout=5_000)

                            def _set_cb(sel: str, desired: bool) -> None:
                                el = page.locator(sel).first
                                try:
                                    if el.is_visible(timeout=800):
                                        if desired and not el.is_checked():
                                            el.check()
                                        elif not desired and el.is_checked():
                                            el.uncheck()
                                except Exception:
                                    pass

                            _set_cb("#EfspFirstAppearancePaid", had_first_app_paid)
                            _set_cb("#EfspFeeWaiverFiled", want_existing_waiver)
                            _set_cb("#EfspGovermentExempt", want_govt_exempt)
                            if want_concurrent_waiver:
                                _set_cb("#FeesWaived", True)
                                page.wait_for_timeout(300)
                                _set_kendo_dd(page, "#FeesType", "FEE_WAIVER")
                            _set_cb("#EService", want_eservice)

                            save_btn.click()
                            page.wait_for_timeout(1_200)
                            try:
                                page.wait_for_load_state("networkidle", timeout=10_000)
                            except Exception:
                                pass

                    after_txt = re.sub(r"\s+", " ", (page.locator("table tbody tr").nth(ridx).inner_text() or "").strip())
                    consent_ok = "consent to eservice: yes" in after_txt.lower()
                    if consent_to_eservice and not consent_ok:
                        all_consent_yes = False
                    verified_rows.append(
                        {
                            "row_text": after_txt,
                            "consent_to_eservice_yes": consent_ok,
                            "fee_waiver_active": "fee exemption: fee waiver" in after_txt.lower(),
                        }
                    )

                progress["filer_info_parties"] = verified_rows
                progress["consent_to_eservice_verified"] = bool(verified_rows and all_consent_yes) if verified_rows else None

                if eff_mode != "inspect":
                    cont = page.locator('#Continue, button:has-text("CONTINUE")').first
                    if cont.is_visible(timeout=4_000) and not cont.is_disabled():
                        cont.click()
                        try:
                            page.wait_for_load_state("networkidle", timeout=15_000)
                        except Exception:
                            page.wait_for_timeout(1_200)
                else:
                    _goto_safe(page, f"{ONE_LEGAL_ORIGIN}/OrderEService")
                progress["steps_completed"].append("JtiOrderFilerInfo")

            # 5. /OrderEService — read currently checked recipients; apply replace/add/remove ONLY if requested
            if "/ordereservice" in page.url.lower():
                rows_data = page.evaluate(
                    """() => {
                      const trs = Array.from(document.querySelectorAll('#ServiceRecipient tbody tr'));
                      return trs.map((tr, idx) => {
                        const cells = Array.from(tr.cells).map(td => (td.innerText || '').trim());
                        const cb = tr.querySelector('input[type="checkbox"]');
                        return {idx, name: cells[1] || '', email: cells[2] || '', checked: !!(cb && cb.checked)};
                      });
                    }"""
                ) or []
                progress["eservice_recipients_before"] = [
                    {"name": r["name"], "email": r["email"]} for r in rows_data if r.get("checked")
                ]

                if eff_mode != "inspect" and eservice_recipients is not None:
                    wanted = [str(r).strip() for r in eservice_recipients if str(r).strip()]
                    if es_act == "replace":
                        # Determine exact row indices to keep checked
                        keep_indices: set[int] = set()
                        unmatched: list[str] = []
                        for req in wanted:
                            req_low = req.lower()
                            hit = next(
                                (r for r in rows_data if r["idx"] not in keep_indices and (r["email"] or "").lower() == req_low),
                                None,
                            ) or next(
                                (
                                    r
                                    for r in rows_data
                                    if r["idx"] not in keep_indices
                                    and (req_low in (r["email"] or "").lower() or req_low in (r["name"] or "").lower())
                                ),
                                None,
                            )
                            if hit is not None:
                                keep_indices.add(hit["idx"])
                            else:
                                unmatched.append(req)
                        # Uncheck rows no longer wanted, check rows newly wanted
                        for r in rows_data:
                            should_check = r["idx"] in keep_indices
                            if bool(r["checked"]) != should_check:
                                cb = page.locator("#ServiceRecipient tbody tr").nth(r["idx"]).locator('input[type="checkbox"]').first
                                if cb.is_visible(timeout=1_500):
                                    cb.click()
                                    page.wait_for_timeout(300)
                        progress["unmatched_eservice_recipients"] = unmatched
                    elif es_act == "add":
                        used = {r["idx"] for r in rows_data if r.get("checked")}
                        unmatched = []
                        for req in wanted:
                            req_low = req.lower()
                            # Already checked?
                            if any(
                                r["idx"] in used
                                and (req_low == (r["email"] or "").lower() or req_low in (r["name"] or "").lower())
                                for r in rows_data
                            ):
                                continue
                            hit = next(
                                (r for r in rows_data if r["idx"] not in used and (r["email"] or "").lower() == req_low),
                                None,
                            ) or next(
                                (
                                    r
                                    for r in rows_data
                                    if r["idx"] not in used
                                    and (req_low in (r["email"] or "").lower() or req_low in (r["name"] or "").lower())
                                ),
                                None,
                            )
                            if hit is not None:
                                used.add(hit["idx"])
                                cb = page.locator("#ServiceRecipient tbody tr").nth(hit["idx"]).locator('input[type="checkbox"]').first
                                if cb.is_visible(timeout=1_500) and not cb.is_checked():
                                    cb.click()
                                    page.wait_for_timeout(300)
                            else:
                                unmatched.append(req)
                        progress["unmatched_eservice_recipients"] = unmatched
                    elif es_act == "remove":
                        for req in wanted:
                            req_low = req.lower()
                            for r in rows_data:
                                if r.get("checked") and (
                                    req_low == (r["email"] or "").lower()
                                    or req_low in (r["email"] or "").lower()
                                    or req_low in (r["name"] or "").lower()
                                ):
                                    cb = page.locator("#ServiceRecipient tbody tr").nth(r["idx"]).locator('input[type="checkbox"]').first
                                    if cb.is_visible(timeout=1_500) and cb.is_checked():
                                        cb.click()
                                        page.wait_for_timeout(300)

                # Re-read final checked recipients
                final_es = page.evaluate(
                    """() => {
                      const out = [];
                      for (const tr of document.querySelectorAll('#ServiceRecipient tbody tr')) {
                        const cb = tr.querySelector('input[type="checkbox"]');
                        if (cb && cb.checked) {
                          const cells = Array.from(tr.cells).map(td => (td.innerText || '').trim());
                          out.push({name: cells[1] || '', email: cells[2] || ''});
                        }
                      }
                      return out;
                    }"""
                ) or []
                progress["selected_eservice_recipients"] = final_es
                if progress["unmatched_eservice_recipients"]:
                    progress["wizard_warnings"].append(
                        f"Some eService recipients were not found in One Legal's Service List: "
                        f"{', '.join(progress['unmatched_eservice_recipients'])}."
                    )

                if eff_mode != "inspect":
                    if final_es:
                        cont = page.locator('#order-e-service-continue, #Continue, button:has-text("CONTINUE")').first
                        if cont.is_visible(timeout=3_000) and not cont.is_disabled():
                            cont.click()
                            try:
                                page.wait_for_load_state("networkidle", timeout=15_000)
                            except Exception:
                                page.wait_for_timeout(1_200)
                    else:
                        skip_btn = page.locator('#Skip, button:has-text("SKIP E-SERVICE")').first
                        if skip_btn.is_visible(timeout=2_500):
                            skip_btn.click()
                            try:
                                page.wait_for_load_state("networkidle", timeout=15_000)
                            except Exception:
                                page.wait_for_timeout(1_200)
                else:
                    _goto_safe(page, f"{ONE_LEGAL_ORIGIN}/JtiOrderReview")
                progress["steps_completed"].append("OrderEService")

            # 6. /JtiOrderReview — read-only inspect OR save back in place (same draft_id!) OR submit
            if eff_mode == "inspect":
                if "/jtiorderreview" not in page.url.lower():
                    _goto_safe(page, f"{ONE_LEGAL_ORIGIN}/JtiOrderReview")
                body_txt = page.inner_text("body")
                est_fee = _extract_estimated_fee_usd(body_txt)
                sub_btn = page.locator("#Submit").first
                sub_ready = False
                try:
                    sub_ready = sub_btn.is_visible(timeout=1_200) and not sub_btn.is_disabled()
                except Exception:
                    sub_ready = False
                return {
                    "status": "draft_inspected",
                    "mode": "inspect",
                    "draft_id": did,
                    "submit_ready": sub_ready,
                    "estimated_fee_usd": est_fee,
                    "review_url": page.url,
                    "order_info": progress["order_info_before"],
                    "documents": progress["documents_before"],
                    "filer_info_parties": progress["filer_info_parties"],
                    "consent_to_eservice_verified": progress["consent_to_eservice_verified"],
                    "selected_eservice_recipients": progress["selected_eservice_recipients"],
                    "fees_charged": False,
                }

            res = self._save_draft_or_submit(
                page,
                eff_mode=eff_mode,
                order_label=f"update_draft_{did[:8]}",
                policy=policy,
                expected_draft_id=did,
                extra_meta={
                    "updated_in_place": True,
                    "steps_completed": progress["steps_completed"],
                    "order_info_before": progress["order_info_before"],
                    "order_info_after": progress["order_info_after"],
                    "documents_before": progress["documents_before"],
                    "documents_removed": progress["documents_removed"],
                    "documents_added": progress["documents_added"],
                    "documents_after": progress["documents_after"],
                    "filer_info_parties": progress["filer_info_parties"],
                    "consent_to_eservice_verified": progress["consent_to_eservice_verified"],
                    "eservice_recipients_before": progress["eservice_recipients_before"],
                    "selected_eservice_recipients": progress["selected_eservice_recipients"],
                    "unmatched_eservice_recipients": progress["unmatched_eservice_recipients"],
                },
            )
            if not res.get("draft_id"):
                res["draft_id"] = did
            res["warnings"] = list(all_warnings) + list(progress["wizard_warnings"])
            res["fee_guidance"] = fee_guidance
            res["plan"] = plan
            return res

        return self._run_serialized_browser(alias, _drive, headless=headless)
