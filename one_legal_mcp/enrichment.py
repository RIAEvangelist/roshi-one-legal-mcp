"""EFM return-document clerk-note extraction & local document summarization.

Parses California Superior Court (Tyler/One Legal EFM):
  - `NOTICE OF COURT REJECTION OF ELECTRONIC FILING` (`EFM Rejected` / `EFM Rejection`)
  - `NOTICE OF CONFIRMATION OF ELECTRONIC FILING` (`Notice of E-Filing Confirmation`)
to extract hidden Clerk's Comments (including on `Complete` / Accepted orders!),
per-document `Reject Reason(s)`, `Submitter's Comments`, court Transaction/Submission
numbers, and court received / notice generated timestamps.

Also generates crisp, instant extractive document summaries (with optional 1-click
local LLM upgrade via Roshi Model Manager / llama.cpp / vLLM / Ollama) and clean
human-readable filing headlines for every order card in the Sanctuary UI.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import sqlite3
import urllib.request
from pathlib import Path
from typing import Any

from .roshi_ecosystem import get_local_opener

_FORM_CODE_RE = re.compile(
    r"\b("
    r"(?:FL|FW|DV|POS|APP|MC|RA|CIV|CM|EJ|SC|CH|EA|GV|WV|JV|GC|DE|CR|TR|SUBP|WG|ADR|AT|CD|CP|DISC|EFS|FAM|INT|JUD|LA|LD|NCM|NC|PLD|PR|SUM|UD|VN)"
    r"-\d{2,3}[A-Z]?(?:\([A-Z0-9]+\))?"
    r"|CLETS-001"
    r")\b"
)

_FORM_DESCRIPTIONS: dict[str, str] = {
    "FL-100": "Petition — Marriage/Domestic Partnership",
    "FL-105": "UCCJEA Declaration (Child Custody Jurisdiction)",
    "FL-110": "Summons (Family Law)",
    "FL-120": "Response — Marriage/Domestic Partnership",
    "FL-140": "Declaration of Disclosure",
    "FL-141": "Declaration Regarding Service of Disclosure",
    "FL-142": "Schedule of Assets and Debts",
    "FL-150": "Income and Expense Declaration",
    "FL-160": "Property Declaration",
    "FL-180": "Judgment (Family Law)",
    "FL-190": "Notice of Entry of Judgment",
    "FL-300": "Request for Order (RFO)",
    "FL-303": "Declaration Re: Notice of Ex Parte / Temporary Emergency Orders",
    "FL-305": "Temporary Emergency (Ex Parte) Orders",
    "FL-306": "Request to Reschedule Hearing",
    "FL-309": "Order on Request to Reschedule Hearing",
    "FL-311": "Child Custody and Visitation Application Attachment",
    "FL-312": "Request for Child Abduction Prevention Orders",
    "FL-320": "Responsive Declaration to Request for Order",
    "FL-330": "Proof of Personal Service",
    "FL-334": "Declaration Regarding Address Verification",
    "FL-335": "Proof of Service by Mail",
    "FL-340": "Findings and Order After Hearing",
    "FL-341": "Child Custody and Visitation Order Attachment",
    "FL-342": "Child Support Information and Order Attachment",
    "FW-001": "Request to Waive Court Fees",
    "FW-002": "Request to Waive Additional Court Fees",
    "FW-003": "Order on Court Fee Waiver (Superior Court)",
    "FW-020": "Request for Court Reporter by Party with Fee Waiver",
    "DV-100": "Request for Domestic Violence Restraining Order",
    "DV-105": "Request for Child Custody and Visitation Orders (DV)",
    "DV-109": "Notice of Court Hearing (DV)",
    "DV-110": "Temporary Restraining Order (DV)",
    "DV-115": "Request to Continue Court Hearing (DV)",
    "DV-120": "Response to Request for DV Restraining Order",
    "DV-130": "Restraining Order After Hearing (DV)",
    "DV-140": "Child Custody and Visitation Order (DV)",
    "DV-150": "Supervised Visitation and Exchange Order",
    "DV-200": "Proof of Personal Service (DV)",
    "DV-250": "Proof of Service by Mail (DV)",
    "CLETS-001": "Confidential Law Enforcement Information (CLETS)",
    "POS-040": "Proof of Service — Civil",
    "POS-050": "Proof of Electronic Service",
    "RA-010": "Notice of Remote Appearance",
    "APP-002": "Notice of Appeal / Cross-Appeal",
    "APP-003": "Appellant's Notice Designating Record on Appeal",
    "MC-025": "Attachment to Judicial Council Form",
    "MC-030": "Declaration",
    "MC-031": "Attached Declaration",
    "MC-050": "Substitution of Attorney",
}

_BOILERPLATE_DOC_TITLES = (
    "notice of e-filing confirmation",
    "efm rejected",
    "efm rejection",
    "receipt",
    "invoice",
)

_FOOTER_NOISE_RE = re.compile(
    r"(?:\b\d{2}/\d{2}/\d{4}\s+)?E-FILING\s+REJECTION\s+NOTICE.*$"
    r"|NOTICE\s+OF\s+CONFIRMATION\s+OF\s+(?:ELECTRONIC\s+)?FILING.*$"
    r"|\bPage:\s*\d+(?:\s+of\s+\d+)?\b.*$",
    re.I | re.M,
)


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def _clean_ws(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def _norm_title(text: str) -> str:
    s = re.sub(r"\([A-Z]{2,5}-\d{2,3}[^)]*\)", " ", (text or ""))
    s = re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()
    return s


def extract_form_codes(title: str = "", text: str = "", *, limit: int = 5) -> list[str]:
    """Extract unique California Judicial Council form codes (e.g. FL-300, FW-001, POS-050)."""
    seen: list[str] = []
    # Prioritize codes explicitly named in the title, then scan first ~1800 chars of page 1
    for blob in (title or "", (text or "")[:1800]):
        for m in _FORM_CODE_RE.finditer(blob.upper()):
            code = m.group(1)
            if code.endswith("-INFO"):
                continue
            if code not in seen:
                seen.append(code)
                if len(seen) >= limit:
                    return seen
    return seen


def _strip_efm_footers(text: str) -> str:
    out = _FOOTER_NOISE_RE.sub("", text or "")
    out = re.sub(r"\n{2,}", "\n", out)
    return _clean_ws(out)


def _is_boilerplate_comment(val: str) -> bool:
    v = _clean_ws(val).lower()
    if not v or v in ("none", "n/a", "na", "-", "--", "."):
        return True
    for prefix in (
        "electronic filing service provider",
        "service provider:",
        "notice of confirmation of",
        "clerk's comment",
        "clerk’s comment",
        "e-filing rejection notice",
        "contact: one legal",
    ):
        if v.startswith(prefix):
            return True
    return False


def parse_efm_return_document(
    full_text: str,
    *,
    title: str = "",
    doc_id: str = "",
) -> dict[str, Any]:
    """Parse structured clerk comments, rejection reasons & per-doc statuses from an EFM notice."""
    raw = (full_text or "").replace("\r\n", "\n").replace("\r", "\n")
    tl = (title or "").strip().lower()
    upper = raw[:2000].upper()

    is_rejection = (
        tl.startswith("efm reject")
        or "NOTICE OF COURT REJECTION OF ELECTRONIC FILING" in upper
        or "E-FILING REJECTION NOTICE" in raw.upper()
    )
    is_confirmation = (
        "notice of e-filing" in tl
        or "NOTICE OF CONFIRMATION OF ELECTRONIC FILING" in upper
    )
    kind = "efm_rejection" if is_rejection else ("efm_confirmation" if is_confirmation else "other")

    txn = ""
    m_txn = re.search(r"(?:Transaction|Submission)\s+Number:\s*([A-Za-z0-9-]+)", raw, re.I)
    if m_txn:
        txn = m_txn.group(1).strip()

    ref_no = ""
    m_ref = re.search(r"Reference\s+Number:\s*([A-Za-z0-9-]+)", raw, re.I)
    if m_ref:
        ref_no = m_ref.group(1).strip()

    rec_date = re.search(r"Court\s+[Rr]eceived\s+Date:\s*([^\n]+)", raw)
    rec_time = re.search(r"Court\s+[Rr]eceived\s+Time:\s*([^\n]+)", raw)
    court_received_at = _clean_ws(
        f"{rec_date.group(1) if rec_date else ''} {rec_time.group(1) if rec_time else ''}"
    )

    gen_date = re.search(r"Notice\s+Generated\s+Date:\s*([^\n]+)", raw)
    gen_time = re.search(r"Notice\s+Generated\s+Time:\s*([^\n]+)", raw)
    notice_generated_at = _clean_ws(
        f"{gen_date.group(1) if gen_date else ''} {gen_time.group(1) if gen_time else ''}"
    )

    clerk_comments = ""
    m_cc = re.search(
        r"Clerk['’]?s\s+Comments?:\s*(.*?)"
        r"(?=\n\s*(?:Electronic\s+Filing\s+Service\s+Provider|Service\s+Provider\s*:|"
        r"NOTICE\s+OF\s+CONFIRMATION|Fees\b|Payment\b|E-FILING\s+REJECTION|"
        r"\d{2}/\d{2}/\d{4}\s+E-FILING|$))",
        raw,
        re.I | re.S,
    )
    if m_cc:
        cand = _strip_efm_footers(m_cc.group(1))
        if not _is_boilerplate_comment(cand):
            clerk_comments = cand

    submitter_comments = ""
    m_sc = re.search(
        r"Submitter['’]?s\s+Comments?:\s*(.*?)"
        r"(?=\n\s*(?:Clerk['’]?s\s+Comments?\s*:|Electronic\s+Filing\s+Service\s+Provider|"
        r"NOTICE\s+OF\s+CONFIRMATION|$))",
        raw,
        re.I | re.S,
    )
    if m_sc:
        cand = _strip_efm_footers(m_sc.group(1))
        if not _is_boilerplate_comment(cand):
            submitter_comments = cand

    reject_reasons: list[str] = []
    document_statuses: list[dict[str, str]] = []

    if kind == "efm_rejection":
        m_docs = re.search(
            r"Documents?\s+Electronically\s+Rejected\s*\n(.*?)"
            r"(?=\n\s*This\s+electronic\s+filing\s+was\s+rejected|\n\s*Reject\s+Reason|$)",
            raw,
            re.I | re.S,
        )
        rejected_titles: list[str] = []
        if m_docs:
            for ln in m_docs.group(1).splitlines():
                cl = _strip_efm_footers(ln)
                if cl and len(cl) >= 2:
                    rejected_titles.append(cl)

        m_rsn = re.search(
            r"(?:based\s+on\s+the\s+following\s+reason\(s\)|Reject\s+Reason(?:s|\(s\))?)\s*(.*?)"
            r"(?=\n\s*(?:\d{2}/\d{2}/\d{4}\s+E-FILING|E-FILING\s+REJECTION\s+NOTICE|Page:\s*\d|"
            r"Electronic\s+Filing\s+Service\s+Provider|$))",
            raw,
            re.I | re.S,
        )
        if m_rsn:
            block = m_rsn.group(1).strip()
            # Remove page footer lines inside multi-page rejection notices
            cleaned_lines: list[str] = []
            for ln in block.splitlines():
                if _FOOTER_NOISE_RE.search(ln):
                    continue
                s = ln.strip()
                if s:
                    cleaned_lines.append(s)
            joined = "\n".join(cleaned_lines)
            parts = re.split(r"(?i)(?=\bReject\s+Reason\b)", joined)
            for p in parts:
                txt = re.sub(r"(?i)^Reject\s+Reason(?:\s*\(s\))?(?:\s+Other)?\s*:?\s*", "", p).strip()
                txt = _clean_ws(txt)
                if txt and txt not in reject_reasons:
                    reject_reasons.append(txt)

        summary_rsn = " | ".join(reject_reasons)
        for dt_title in rejected_titles:
            document_statuses.append(
                {
                    "title": dt_title,
                    "status": "Rejected",
                    "reject_reason": summary_rsn,
                }
            )

    elif kind == "efm_confirmation":
        # Parse "Documents Electronically Filed/Received    Status" table including inline Reject Reason(s)
        m_tbl = re.search(
            r"Documents?\s+Electronically\s+Filed/Received\s+Status\s*\n(.*?)"
            r"(?=\n\s*Comments\b|\n\s*Submitter['’]?s\s+Comments|\n\s*Clerk['’]?s\s+Comments|"
            r"\n\s*Electronic\s+Filing\s+Service\s+Provider|$)",
            raw,
            re.I | re.S,
        )
        if m_tbl:
            tbl_lines = m_tbl.group(1).splitlines()
            cur_doc: dict[str, str] | None = None
            in_reason = False
            reason_buf: list[str] = []

            def _flush_reason() -> None:
                nonlocal in_reason, reason_buf
                if cur_doc is not None and reason_buf:
                    rsn = _clean_ws(" ".join(reason_buf))
                    rsn = re.sub(r"(?i)^Other:\s*", "", rsn).strip()
                    if rsn:
                        cur_doc["reject_reason"] = (
                            f"{cur_doc['reject_reason']} | {rsn}" if cur_doc["reject_reason"] else rsn
                        )
                        if rsn not in reject_reasons:
                            reject_reasons.append(f"{cur_doc['title']}: {rsn}")
                in_reason = False
                reason_buf = []

            for raw_ln in tbl_lines:
                ln = raw_ln.strip()
                if not ln:
                    continue
                if _FOOTER_NOISE_RE.search(ln) or re.match(r"^NOTICE\s+OF\s+CONFIRMATION", ln, re.I):
                    continue
                if re.match(r"^Documents?\s+Electronically\s+Filed/Received", ln, re.I):
                    continue
                if re.match(r"^Reject\s+Reason(?:\(s\))?\s*:", ln, re.I):
                    in_reason = True
                    after = re.sub(r"(?i)^Reject\s+Reason(?:\(s\))?\s*:\s*", "", ln).strip()
                    if after:
                        reason_buf.append(after)
                    continue
                m_row = re.match(
                    r"^(.+?)\s{2,}(Accepted|Rejected|Received|Filed|Pending|Canceled|Cancelled)\s*$",
                    ln,
                    re.I,
                )
                if m_row:
                    _flush_reason()
                    cur_doc = {
                        "title": _clean_ws(m_row.group(1)),
                        "status": m_row.group(2).strip().capitalize(),
                        "reject_reason": "",
                    }
                    document_statuses.append(cur_doc)
                    continue
                if in_reason:
                    reason_buf.append(ln)
                elif cur_doc is not None and len(ln) <= 72 and not re.match(r"^Fee\b|\$\d", ln, re.I):
                    # Wrapped second line of document title (e.g. "(FW-020)")
                    if cur_doc["title"] and (ln.startswith("(") or len(ln.split()) <= 6):
                        cur_doc["title"] = _clean_ws(cur_doc["title"] + " " + ln)
            _flush_reason()

    has_notable_note = bool(clerk_comments or reject_reasons)
    return {
        "kind": kind,
        "source_doc_id": str(doc_id or ""),
        "source_title": str(title or ""),
        "transaction_number": txn,
        "reference_number": ref_no,
        "court_received_at": court_received_at,
        "notice_generated_at": notice_generated_at,
        "clerk_comments": clerk_comments,
        "submitter_comments": submitter_comments,
        "reject_reasons": reject_reasons,
        "document_statuses": document_statuses,
        "has_notable_note": has_notable_note,
    }


def _shared_twin_roshi_dir() -> Path:
    """Resolve the shared OS-native TWiN/Roshi-MCP user configuration folder."""
    override = os.environ.get("TWIN_ROSHI_HOME", "").strip()
    if override:
        return Path(override).expanduser() / "shared"
    if os.name == "nt":
        local_app = os.environ.get("LOCALAPPDATA", "").strip()
        base = Path(local_app) if local_app else (Path.home() / "AppData" / "Local")
        return base / "TWiN" / "Roshi-MCP" / "shared"
    import sys as _sys
    if _sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "TWiN" / "Roshi-MCP" / "shared"
    xdg = os.environ.get("XDG_DATA_HOME", "").strip()
    base = Path(xdg).expanduser() if xdg else (Path.home() / ".local" / "share")
    return base / "TWiN" / "Roshi-MCP" / "shared"


def _load_extra_caption_skip_patterns() -> list[str]:
    """Load optional user-supplied caption/party boilerplate prefixes from local shared config."""
    cfg_file = _shared_twin_roshi_dir() / "caption_skip_patterns.txt"
    if not cfg_file.is_file():
        return []
    out: list[str] = []
    try:
        for raw in cfg_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            out.append(re.escape(line))
    except OSError:
        return []
    return out


def _extract_caption_or_lead(
    text: str,
    *,
    max_len: int = 230,
    extra_skip_patterns: list[str] | None = None,
) -> str:
    """Pull the first meaningful non-boilerplate line/sentence from a pleading or attachment."""
    if not text:
        return ""
    user_terms = list(extra_skip_patterns) if extra_skip_patterns is not None else _load_extra_caption_skip_patterns()
    extra_clause = ("|" + "|".join(user_terms)) if user_terms else ""
    skip_re = re.compile(
        r"^(?:"
        r"superior\s+court|county\s+of|branch\s+name|mailing\s+address|city\s+and\s+zip|"
        r"street\s+address|courthouse|for\s+court\s+use\s+only|"
        r"attorney\s+or\s+party\s+without|telephone\s+no|fax\s+no|e-?mail\s+address|"
        r"attorney\s+for|state\s+bar|in\s+pro\s+per|self-represented|"
        r"case\s+number|case\s+name|short\s+title|petitioner|respondent|"
        r"electronically\s+filed|by:\s*\w+|deputy\s+clerk|form\s+adopted|judicial\s+council|"
        r"page\s+\d+\s+of\s+\d+|www\.courts\.ca\.gov|"
        r"\[filing\s+stamp|---|\d{1,2}/\d{1,2}/\d{2,4}\s+at\s+\d|"
        r"hearing\s+date|dept\.?:|room:|time:"
        + extra_clause
        + r")",
        re.I,
    )
    good: list[str] = []
    for raw_ln in text[:4000].splitlines():
        # Strip leading California 28-line pleading margin numbers ("  1  text")
        ln = re.sub(r"^\s*\d{1,2}\s{2,}", "", raw_ln)
        ln = re.sub(r"\[[ xX]\]", "", ln)
        ln = _clean_ws(ln)
        if len(ln) < 18:
            continue
        if re.fullmatch(r"[\d\W_]+", ln):
            continue
        if skip_re.match(ln):
            continue
        # Skip phone/email/street address header lines
        if re.search(r"@\w+\.\w{2,}|(?:\(\d{3}\)|\d{3}-)\s*\d{3}-\d{4}", ln) and len(ln) < 75:
            continue
        if re.match(r"^\d{2,5}\s+[A-Z][a-z]+.*\bCA\s+\d{5}\b", ln):
            continue
        if ln not in good:
            good.append(ln)
        joined = " — ".join(good) if len(good) <= 2 else " ".join(good)
        if len(joined) >= max_len:
            break
    out = " ".join(good)
    if len(out) > max_len:
        out = out[: max_len - 1].rsplit(" ", 1)[0].rstrip(" ,;:-") + "…"
    return out


def _trim_at_word_boundary(text: str, max_len: int) -> str:
    """Truncate cleanly at a word boundary without slicing words or leaving dangling parentheses."""
    s = _clean_ws(text)
    if len(s) <= max_len:
        if s.count("(") > s.count(")"):
            cleaned = s.rsplit("(", 1)[0].rstrip(" ,;:-")
            if cleaned:
                return cleaned
        return s.rstrip(" ,;:-(")
    cut = s[: max_len - 1]
    if s[max_len - 1] != " " and " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    cut = cut.rstrip(" ,;:-(")
    if cut.count("(") > cut.count(")"):
        cut = cut.rsplit("(", 1)[0].rstrip(" ,;:-")
    return (cut or s[: max_len - 1].rstrip()) + "…"


def _expand_truncated_checkbox_label(raw_lbl: str, page_text_ws: str) -> str:
    """Repair legacy converter checkbox labels that were hard-sliced mid-word (e.g. 44–50 chars)."""
    lbl = _clean_ws(raw_lbl)
    if not lbl:
        return ""
    if page_text_ws and len(lbl) >= 24:
        # Exact prefix match inside flattened page text
        m = re.search(re.escape(lbl) + r"([^\[\]]{0,90})", page_text_ws, re.I)
        if m:
            tail = m.group(1)
            # Stop before next numbered clause or sentence terminator where helpful
            tail_cut = re.split(r"(?:\.\s+(?=[A-Z0-9(])|\s{2,})", tail, maxsplit=1)[0]
            expanded = _clean_ws(lbl + tail_cut)
            if expanded:
                return expanded
        # Fallback: complete just the final chopped word using the last 3 words as anchor
        toks = lbl.split(" ")
        if len(toks) >= 3 and re.search(r"[A-Za-z]$", lbl):
            anchor = " ".join(toks[-3:])
            mw = re.search(re.escape(anchor) + r"([A-Za-z/-]{1,24})", page_text_ws, re.I)
            if mw:
                return lbl + mw.group(1)
    # If still an unmatched legacy mid-word slice (converter capped at ~42-52 chars), drop trailing stub
    stripped_paren = False
    if lbl.count("(") > lbl.count(")"):
        no_open = lbl.rsplit("(", 1)[0].rstrip(" ,;:-")
        if len(no_open) >= 6:
            lbl = no_open
            stripped_paren = True
    if not stripped_paren and len(raw_lbl.strip()) >= 42 and re.search(r"[A-Za-z]$", lbl) and " " in lbl:
        last_tok = lbl.rsplit(" ", 1)[1]
        if page_text_ws and not re.search(r"\b" + re.escape(last_tok) + r"\b", page_text_ws, re.I):
            lbl = lbl.rsplit(" ", 1)[0].rstrip(" ,;:-(") + "…"
    return lbl


def build_extractive_doc_summary(
    *,
    title: str,
    first_pages_text: str,
    form_codes: list[str] | None = None,
    stamp_text: str = "",
    checked_labels: list[str] | None = None,
    page_count: int = 0,
    doc_status: str = "",
    efm_parsed: dict[str, Any] | None = None,
) -> str:
    """Build a crisp, accurate, zero-hallucination plain-English extractive summary."""
    codes = form_codes if form_codes is not None else extract_form_codes(title, first_pages_text)
    tl = (title or "").strip().lower()

    if efm_parsed and efm_parsed.get("kind") == "efm_rejection":
        rsns = efm_parsed.get("reject_reasons") or []
        n_rej = len(efm_parsed.get("document_statuses") or [])
        prefix = f"Court rejected {n_rej} document(s)" if n_rej else "Court rejection notice"
        if rsns:
            return _trim_at_word_boundary(f"{prefix}: {rsns[0]}", 250)
        return f"{prefix}. Inspect the rejection PDF/MD for full details."

    if efm_parsed and efm_parsed.get("kind") == "efm_confirmation":
        dstats = efm_parsed.get("document_statuses") or []
        acc = sum(1 for d in dstats if d.get("status", "").lower() == "accepted")
        rej = sum(1 for d in dstats if d.get("status", "").lower() == "rejected")
        parts = [f"Official E-Filing Confirmation ({acc} accepted" + (f", {rej} rejected" if rej else "") + ")" if dstats else "Official E-Filing Confirmation"]
        if efm_parsed.get("clerk_comments"):
            parts.append(f"Clerk note: {efm_parsed['clerk_comments']}")
        elif efm_parsed.get("reject_reasons"):
            parts.append(f"Reject: {efm_parsed['reject_reasons'][0]}")
        elif efm_parsed.get("submitter_comments"):
            parts.append(f"Note: {efm_parsed['submitter_comments']}")
        return _trim_at_word_boundary(" · ".join(parts), 255)

    if tl in ("receipt", "invoice") or tl.startswith("receipt "):
        m_tot = re.search(r"(?:Total|Amount\s+Paid|Grand\s+Total)[^\n$]{0,20}(\$[0-9,.]+)", first_pages_text or "", re.I)
        amt = f" ({m_tot.group(1)})" if m_tot else ""
        return f"Court / One Legal filing fee receipt{amt} · {page_count or 1}p."

    parts: list[str] = []
    if codes:
        primary_code = codes[0]
        base_code = re.sub(r"\([^)]*\)$", "", primary_code)
        desc = _FORM_DESCRIPTIONS.get(primary_code) or _FORM_DESCRIPTIONS.get(base_code)
        if desc:
            parts.append(f"{primary_code} ({desc})")
        else:
            parts.append(f"Form {primary_code}")

    # Clean checked box labels for Judicial Council forms (expand legacy mid-word slices + word-boundary trim!)
    page_text_ws = _clean_ws(first_pages_text or "")
    useful_checks: list[str] = []
    for raw_lbl in checked_labels or []:
        lbl = _expand_truncated_checkbox_label(raw_lbl, page_text_ws)
        if len(lbl) < 5 or re.fullmatch(r"[\d().a-zA-Z]{1,4}", lbl):
            continue
        if lbl.lower() in ("yes", "no", "other", "petitioner", "respondent"):
            continue
        short = _trim_at_word_boundary(lbl, 64)
        if short and short not in useful_checks:
            useful_checks.append(short)
        if len(useful_checks) >= 3:
            break

    if useful_checks and codes:
        parts.append("Checked: " + "; ".join(useful_checks))
    else:
        lead = _extract_caption_or_lead(first_pages_text, max_len=190)
        if lead:
            parts.append(lead)
        elif useful_checks:
            parts.append("Checked: " + "; ".join(useful_checks))

    if not parts:
        pg_note = f"{page_count}-page document" if page_count else "Document"
        st_note = f" ({doc_status})" if doc_status else ""
        return f"{title or pg_note}{st_note}."

    return _trim_at_word_boundary(" — ".join(parts), 255)


def derive_filing_headline(
    order: dict[str, Any],
    filed_docs: list[dict[str, Any]],
    returned_docs: list[dict[str, Any]],
    efm_data: dict[str, Any] | None = None,
) -> str:
    """Create a clear human-readable title summarizing what this One Legal order actually filed."""
    pool = filed_docs or returned_docs
    substantive: list[str] = []
    seen_norm: set[str] = set()
    for d in pool:
        raw_t = _clean_ws(str(d.get("title") or d.get("filename") or ""))
        if not raw_t:
            continue
        if raw_t.lower() in _BOILERPLATE_DOC_TITLES or raw_t.lower().startswith("efm reject"):
            continue
        # Remove trailing punctuation / duplicate spaces / file extensions
        t = re.sub(r"\.pdf$", "", raw_t, flags=re.I).strip(" ._-")
        codes = [c for c in str(d.get("form_codes") or "").split(",") if c]
        nt = _norm_title(t)
        if nt in seen_norm:
            continue
        seen_norm.add(nt)
        short = t if len(t) <= 58 else (t[:56].rsplit(" ", 1)[0].rstrip(" ,;:-") + "…")
        if codes and codes[0].lower() not in short.lower():
            short = f"{short} ({codes[0]})"
        substantive.append(short)
        if len(substantive) >= 2:
            break

    total_substantive = len(
        {
            _norm_title(str(d.get("title") or d.get("filename") or ""))
            for d in pool
            if _clean_ws(str(d.get("title") or "")).lower() not in _BOILERPLATE_DOC_TITLES
            and not _clean_ws(str(d.get("title") or "")).lower().startswith("efm reject")
        }
    )
    if substantive:
        extra = max(0, total_substantive - len(substantive))
        headline = " + ".join(substantive)
        if extra > 0:
            headline += f" (+{extra} more)"
        return headline

    ptype = str(order.get("product_type") or "Court Order").replace("Bundle Type:", "").strip()
    if efm_data and efm_data.get("kind") == "efm_rejection":
        return f"Rejected {ptype}"
    return f"{ptype} #{order.get('order_id', '')}".strip()


def _match_doc_reject_reason(doc_title: str, doc_statuses: list[dict[str, str]]) -> str:
    """Match an EFM confirmation per-document reject reason to a vault order_documents row."""
    nt = _norm_title(doc_title)
    if not nt:
        return ""
    for ds in doc_statuses:
        if (ds.get("status") or "").lower() != "rejected":
            continue
        rsn = (ds.get("reject_reason") or "").strip()
        if not rsn:
            continue
        dn = _norm_title(ds.get("title") or "")
        if not dn:
            continue
        if nt == dn or nt in dn or dn in nt:
            return rsn
        # Token Jaccard fallback for shortened titles ("Order (Proposed)" vs "Proposed Order...")
        st_a = set(nt.split())
        st_b = set(dn.split())
        if st_a and st_b:
            overlap = len(st_a & st_b) / min(len(st_a), len(st_b))
            if overlap >= 0.72:
                return rsn
    return ""


def enrich_vault_orders_and_docs(
    vault: Any,
    *,
    order_id: str = "",
    overwrite_ai_summaries: bool = False,
) -> dict[str, Any]:
    """Extract EFM clerk notes, form codes, headlines & extractive summaries into vault.db."""
    now = _now_iso()
    orders_updated = 0
    docs_updated = 0
    orders_with_clerk_notes = 0
    orders_with_reject_reasons = 0
    orders_with_submitter_notes = 0

    with sqlite3.connect(str(vault.db_path), timeout=30.0) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")

        if order_id:
            orders = conn.execute("SELECT * FROM orders WHERE order_id = ?", (str(order_id),)).fetchall()
        else:
            orders = conn.execute("SELECT * FROM orders ORDER BY created_at DESC, CAST(order_id AS INTEGER) DESC").fetchall()

        for orow in orders:
            oid = str(orow["order_id"])
            odict = dict(orow)
            drows = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM order_documents WHERE order_id = ? ORDER BY category, id",
                    (oid,),
                ).fetchall()
            ]

            # Gather EFM return / confirmation / rejection docs first
            efm_records: list[dict[str, Any]] = []
            efm_by_doc_id: dict[str, dict[str, Any]] = {}
            for d in drows:
                tl = (d.get("title") or "").strip().lower()
                if d.get("category") != "your_files" and (
                    tl.startswith("efm reject") or "notice of e-filing" in tl
                ):
                    pgs = conn.execute(
                        "SELECT text FROM document_pages WHERE order_id=? AND doc_id=? AND category=? ORDER BY page_number ASC",
                        (oid, str(d["doc_id"]), str(d["category"])),
                    ).fetchall()
                    full_txt = "\n".join(str(p["text"] or "") for p in pgs)
                    if full_txt.strip():
                        parsed = parse_efm_return_document(
                            full_txt,
                            title=str(d.get("title") or ""),
                            doc_id=str(d.get("doc_id") or ""),
                        )
                        if parsed["kind"] != "other":
                            efm_records.append(parsed)
                            efm_by_doc_id[str(d["doc_id"])] = parsed

            # Merge extracted EFM metadata (prefer rejection notice if multiple, keep confirmation comments too)
            efm_clerk_parts: list[str] = []
            efm_sub_parts: list[str] = []
            efm_reasons: list[str] = []
            efm_doc_statuses: list[dict[str, str]] = []
            src_doc_id = ""
            src_title = ""
            court_rec_at = ""
            notice_gen_at = ""
            txn_no = str(odict.get("court_transaction_number") or "")

            for rec in efm_records:
                if not src_doc_id or rec["has_notable_note"]:
                    src_doc_id = rec["source_doc_id"]
                    src_title = rec["source_title"]
                if not court_rec_at and rec["court_received_at"]:
                    court_rec_at = rec["court_received_at"]
                if not notice_gen_at and rec["notice_generated_at"]:
                    notice_gen_at = rec["notice_generated_at"]
                if not txn_no and rec["transaction_number"]:
                    txn_no = rec["transaction_number"]
                if rec["clerk_comments"] and rec["clerk_comments"] not in efm_clerk_parts:
                    efm_clerk_parts.append(rec["clerk_comments"])
                if rec["submitter_comments"] and rec["submitter_comments"] not in efm_sub_parts:
                    efm_sub_parts.append(rec["submitter_comments"])
                for rsn in rec["reject_reasons"]:
                    if rsn not in efm_reasons:
                        efm_reasons.append(rsn)
                efm_doc_statuses.extend(rec["document_statuses"])

            # Enrich every document row in this order
            for d in drows:
                did = str(d["doc_id"])
                cat = str(d["category"])
                first_pgs = conn.execute(
                    "SELECT page_number, text, checkboxes_json FROM document_pages "
                    "WHERE order_id=? AND doc_id=? AND category=? AND page_number <= 2 "
                    "ORDER BY page_number ASC",
                    (oid, did, cat),
                ).fetchall()
                fp_text = "\n".join(str(p["text"] or "") for p in first_pgs)
                checked_lbls: list[str] = []
                for p in first_pgs:
                    try:
                        for cb in json.loads(p["checkboxes_json"] or "[]"):
                            if cb.get("checked") and cb.get("label"):
                                checked_lbls.append(str(cb["label"]))
                    except Exception:
                        pass

                codes = extract_form_codes(str(d.get("title") or ""), fp_text)
                codes_csv = ",".join(codes)
                d["form_codes"] = codes_csv

                doc_reject = ""
                if (d.get("doc_status") or "").lower().find("reject") >= 0 or (
                    efm_records and efm_records[0]["kind"] == "efm_rejection" and cat == "your_files"
                ):
                    doc_reject = _match_doc_reject_reason(str(d.get("title") or ""), efm_doc_statuses)
                    if not doc_reject and efm_records and efm_records[0]["kind"] == "efm_rejection" and efm_reasons:
                        doc_reject = efm_reasons[0]

                cur_src = str(d.get("summary_source") or "")
                keep_ai = cur_src.startswith("ai:") and bool(d.get("summary_text")) and not overwrite_ai_summaries
                if keep_ai:
                    new_sum = str(d["summary_text"])
                    new_sum_src = cur_src
                else:
                    new_sum = build_extractive_doc_summary(
                        title=str(d.get("title") or ""),
                        first_pages_text=fp_text,
                        form_codes=codes,
                        stamp_text=str(d.get("stamp_summary") or ""),
                        checked_labels=checked_lbls,
                        page_count=int(d.get("page_count") or 0),
                        doc_status=str(d.get("doc_status") or ""),
                        efm_parsed=efm_by_doc_id.get(did),
                    )
                    new_sum_src = "extractive"

                conn.execute(
                    """
                    UPDATE order_documents
                    SET form_codes = ?, summary_text = ?, summary_source = ?,
                        clerk_reject_reason = ?, summary_updated_at = ?
                    WHERE order_id = ? AND doc_id = ? AND category = ?
                    """,
                    (codes_csv, new_sum, new_sum_src, doc_reject, now, oid, did, cat),
                )
                docs_updated += 1

            filed_docs = [x for x in drows if x.get("category") == "your_files"]
            returned_docs = [x for x in drows if x.get("category") != "your_files"]
            headline = derive_filing_headline(
                odict,
                filed_docs,
                returned_docs,
                efm_records[0] if efm_records else None,
            )
            efm_clerk_str = " | ".join(efm_clerk_parts)
            efm_sub_str = " | ".join(efm_sub_parts)
            if efm_clerk_str:
                orders_with_clerk_notes += 1
            if efm_reasons:
                orders_with_reject_reasons += 1
            if efm_sub_str:
                orders_with_submitter_notes += 1

            conn.execute(
                """
                UPDATE orders SET
                    filing_headline = ?,
                    efm_clerk_comments = ?,
                    efm_submitter_comments = ?,
                    efm_reject_reasons_json = ?,
                    efm_doc_notes_json = ?,
                    efm_source_doc_id = ?,
                    efm_source_title = ?,
                    efm_court_received_at = ?,
                    efm_notice_generated_at = ?,
                    court_transaction_number = COALESCE(NULLIF(court_transaction_number, ''), ?),
                    enriched_at = ?
                WHERE order_id = ?
                """,
                (
                    headline,
                    efm_clerk_str,
                    efm_sub_str,
                    json.dumps(efm_reasons, ensure_ascii=False),
                    json.dumps(efm_doc_statuses, ensure_ascii=False),
                    src_doc_id,
                    src_title,
                    court_rec_at,
                    notice_gen_at,
                    txn_no,
                    now,
                    oid,
                ),
            )
            orders_updated += 1
        conn.commit()

    return {
        "status": "ok",
        "orders_updated": orders_updated,
        "documents_updated": docs_updated,
        "orders_with_clerk_comments": orders_with_clerk_notes,
        "orders_with_reject_reasons": orders_with_reject_reasons,
        "orders_with_submitter_comments": orders_with_submitter_notes,
        "enriched_at": now,
    }


def summarize_document_with_local_llm(
    vault: Any,
    doc_id: str,
    *,
    model: str = "",
    base_url: str = "",
) -> dict[str, Any]:
    """Generate and cache a concise plain-English AI summary of one converted court document."""
    from .decisions import DEFAULT_OLLAMA_URL, discover_local_decision_models

    rec = vault.get_document_record(doc_id)
    if not rec:
        raise FileNotFoundError(f"Document {doc_id} not found")

    oid = str(rec["order_id"])
    cat = str(rec["category"])
    with sqlite3.connect(str(vault.db_path), timeout=30.0) as conn:
        conn.row_factory = sqlite3.Row
        pgs = conn.execute(
            "SELECT page_number, text, stamp_text, checkboxes_json FROM document_pages "
            "WHERE order_id=? AND doc_id=? AND category=? ORDER BY page_number ASC LIMIT 12",
            (oid, str(doc_id), cat),
        ).fetchall()

    if not pgs:
        return {
            "status": "no_text",
            "doc_id": doc_id,
            "summary_text": rec.get("summary_text") or "",
            "summary_source": rec.get("summary_source") or "extractive",
        }

    disc = discover_local_decision_models(base_url=base_url)
    eff_model = (model or "").strip()
    eff_url = (base_url or "").strip().rstrip("/")
    eff_proto = "openai_chat" if (eff_url and ":11434" not in eff_url) else "ollama_chat"

    llm_pool = [m for m in (disc.get("general_models") or []) if m.get("running") and m.get("base_url")]
    if not eff_model:
        if llm_pool:
            pick = llm_pool[0]
            eff_model = str(pick["name"])
            eff_url = str(pick["base_url"])
            eff_proto = str(pick.get("protocol") or "ollama_chat")
        else:
            return {
                "status": "no_local_llm",
                "doc_id": doc_id,
                "message": "No local LLM is running right now (start one in Roshi Model Manager / Ollama to generate AI summaries; showing instant extractive summary instead).",
                "summary_text": rec.get("summary_text") or "",
                "summary_source": rec.get("summary_source") or "extractive",
                "local_models": disc,
            }
    elif not eff_url:
        hit = next((m for m in llm_pool if str(m.get("name") or "").lower() == eff_model.lower()), None)
        eff_url = str(hit["base_url"]) if hit else DEFAULT_OLLAMA_URL
        eff_proto = str(hit.get("protocol") or "ollama_chat") if hit else "ollama_chat"

    chunks: list[str] = []
    budget = 14000
    for p in pgs:
        t = str(p["text"] or "")[:3000]
        hdr = f"--- Page {p['page_number']} ---"
        if p["stamp_text"]:
            hdr += f" [Stamp: {p['stamp_text']}]"
        piece = f"{hdr}\n{t}"
        if sum(len(c) for c in chunks) + len(piece) > budget:
            break
        chunks.append(piece)

    sys_msg = (
        "You summarize California court filings for a litigant reviewing their docket. "
        "Write 2 to 3 crisp, plain-English sentences covering: (1) who filed this and what form/type it is, "
        "(2) the key requests, orders, factual claims, or clerk actions, and (3) any key dates, amounts, or rejections. "
        "Base EVERY fact strictly on the provided excerpt — never invent or guess details."
    )
    user_msg = (
        f"Document title: {rec.get('title')}\n"
        f"Case: {rec.get('case_number')} | Order #{oid} | Category: {cat} | Status: {rec.get('doc_status')}\n"
        f"Pages shown: {len(chunks)} of {rec.get('page_count') or len(chunks)}\n\n"
        + "\n\n".join(chunks)
    )

    opener = get_local_opener()
    if eff_proto == "openai_chat":
        endpoint = f"{eff_url}/chat/completions" if eff_url.endswith("/v1") else f"{eff_url}/v1/chat/completions"
        payload = {
            "model": eff_model,
            "temperature": 0.1,
            "messages": [{"role": "system", "content": sys_msg}, {"role": "user", "content": user_msg}],
        }
    else:
        endpoint = f"{eff_url}/api/chat"
        payload = {
            "model": eff_model,
            "stream": False,
            "keep_alive": "5m",
            "options": {"temperature": 0.1, "num_ctx": 12288},
            "messages": [{"role": "system", "content": sys_msg}, {"role": "user", "content": user_msg}],
        }

    req = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with opener.open(req, timeout=90.0) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        if eff_proto == "openai_chat":
            summary = _clean_ws(str((((data.get("choices") or [{}])[0].get("message") or {}).get("content")) or ""))
        else:
            summary = _clean_ws(str((data.get("message") or {}).get("content") or ""))

    if not summary:
        raise RuntimeError(f"Local LLM {eff_model} returned an empty summary")

    now = _now_iso()
    src_tag = f"ai:{eff_model}"
    with sqlite3.connect(str(vault.db_path), timeout=30.0) as conn:
        conn.execute(
            "UPDATE order_documents SET summary_text = ?, summary_source = ?, summary_updated_at = ? "
            "WHERE order_id = ? AND doc_id = ? AND category = ?",
            (summary[:900], src_tag, now, oid, str(doc_id), cat),
        )
        conn.commit()

    return {
        "status": "ok",
        "doc_id": str(doc_id),
        "order_id": oid,
        "summary_text": summary[:900],
        "summary_source": src_tag,
        "summary_updated_at": now,
    }
