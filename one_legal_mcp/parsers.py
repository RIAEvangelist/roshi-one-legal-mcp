"""HTML & JSON parsers for One Legal ASP.NET MVC pages & BFF responses.

Grounded in live authenticated portal markup observed on https://platform.onelegal.com:
  - /OrderStatus/Details/{orderId}
  - /OrderReceipt/Index/{receiptId}
  - /CasePortfolio
  - /MattersOrderStatus/GetSearchResults
  - /Drafts/GetDraftListItems
"""

from __future__ import annotations

import datetime as dt
import html
import json
import re
from html.parser import HTMLParser
from typing import Any

PRODUCT_TYPE_LABELS: dict[str, str] = {
    "productefiling": "eFiling",
    "producteserve": "eService",
    "productprocessserve": "Service of Process",
    "productcourtesycopy": "Courtesy Copy",
    "productsheriffdelivery": "Sheriff Delivery",
    "productphysicalfiling": "Physical Filing",
    "productconcierge": "Concierge",
    "productlocator": "Locator",
    "productresearch": "Research & Retrieval",
}


def humanize_product_type(raw: str) -> str:
    txt = (raw or "").strip()
    if not txt:
        return ""
    return PRODUCT_TYPE_LABELS.get(txt.lower(), txt)


def _parse_aspnet_date(val: Any) -> str:
    """Convert One Legal ASP.NET `/Date(1795479704337)/` epoch-ms or UTC `YYYY-MM-DD HH:MM:SS` strings to local `YYYY-MM-DD HH:MM AM/PM`."""
    if not val:
        return ""
    s = str(val).strip()
    m = re.search(r"/Date\((-?\d+)(?:[+-]\d{4})?\)/", s)
    if m:
        ms = int(m.group(1))
        try:
            d = dt.datetime.fromtimestamp(ms / 1000.0, tz=dt.timezone.utc).astimezone()
            return d.strftime("%Y-%m-%d %I:%M %p")
        except Exception:
            return s
    m_utc = re.fullmatch(r"(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2}:\d{2})(?:\.\d+)?Z?", s)
    if m_utc:
        try:
            d = dt.datetime.strptime(f"{m_utc.group(1)} {m_utc.group(2)}", "%Y-%m-%d %H:%M:%S").replace(
                tzinfo=dt.timezone.utc
            ).astimezone()
            return d.strftime("%Y-%m-%d %I:%M %p")
        except Exception:
            return s
    return s


def _extract_embedded_model(page_html: str) -> dict[str, Any] | None:
    """Extract One Legal's embedded `var model = {...};` JSON payload from `/OrderStatus/Details/{productId}`."""
    m = re.search(r"var\s+model\s*=\s*(\{[\s\S]*?\});\s*(?:\r?\n|<)", page_html or "")
    if not m:
        return None
    try:
        parsed = json.loads(m.group(1))
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def _clean_text(raw: str) -> str:
    txt = html.unescape(re.sub(r"<[^>]+>", " ", raw or ""))
    return re.sub(r"\s+", " ", txt).strip()


class _LinkCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[dict[str, str]] = []
        self._cur_href: str | None = None
        self._cur_text: list[str] = []
        self._cur_cls: str = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "a":
            attr_map = dict(attrs)
            self._cur_href = attr_map.get("href") or ""
            self._cur_cls = attr_map.get("class") or ""
            self._cur_text = []

    def handle_data(self, data: str) -> None:
        if self._cur_href is not None:
            self._cur_text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "a" and self._cur_href is not None:
            self.links.append(
                {
                    "href": self._cur_href,
                    "class": self._cur_cls,
                    "text": re.sub(r"\s+", " ", "".join(self._cur_text)).strip(),
                }
            )
            self._cur_href = None
            self._cur_text = []
            self._cur_cls = ""


def _extract_section_text(page_html: str, heading_pattern: str) -> str:
    """Extract clean text immediately following a known One Legal uppercase heading."""
    m = re.search(
        heading_pattern + r"\s*</(?:h[1-6]|div|span|strong|label|p|th|dt)>([\s\S]{0,2500}?)(?:<(?:h[1-6]|section)\b|MESSAGE FROM|DOCUMENTS|RELATED ORDERS|CASE INFORMATION|eSERVE RECIPIENTS|CONFIRMATION RECEIPT)",
        page_html,
        re.IGNORECASE,
    )
    if not m:
        return ""
    return _clean_text(m.group(1))


def parse_order_details_html(order_id: str, page_html: str) -> dict[str, Any]:
    """Parse `/OrderStatus/Details/{productId}` into a structured dossier dict.

    Prefers One Legal's rich embedded `var model = {...}` JSON payload (exact per-document
    OrderDocuments & CourtReturnedDocuments, IsPartialRejection, MessageFromTheClerk,
    DateSubmitted, CompletionDate/StatusDate, and Refile flags), falling back to HTML parsing.
    """
    embedded = _extract_embedded_model(page_html or "")
    if embedded is not None:
        sm = embedded.get("StatusMap") or {}
        raw_status = str(sm.get("Status") or "")
        sub_status = str(sm.get("SubStatus") or "").strip()
        panel_heading = str(sm.get("StatusPanelHeading") or "").strip()
        status_desc = str(sm.get("StatusDescription") or "").strip()
        is_partial = bool(embedded.get("IsPartialRejection")) or (
            "partial" in f"{raw_status} {sub_status} {panel_heading}".lower()
        )
        status = "Partially Rejected" if is_partial else (raw_status or panel_heading)

        filed_at = (
            _parse_aspnet_date(embedded.get("DateSubmitted"))
            or _parse_aspnet_date(embedded.get("CreatedDate"))
            or _parse_aspnet_date(embedded.get("DateReceived"))
        )
        outcome_date = (
            _parse_aspnet_date(embedded.get("CompletionDate"))
            or _parse_aspnet_date(embedded.get("ProcessedDate"))
            or _parse_aspnet_date(embedded.get("ReturnDate"))
        )

        your_files: list[dict[str, Any]] = []
        for d in embedded.get("OrderDocuments") or []:
            did = str(d.get("DocumentId") or "")
            if not did:
                continue
            doc_type = str(d.get("DocumentType") or "").strip()
            cust_name = str(d.get("CustomerFileName") or "").strip()
            title = doc_type or cust_name or f"document_{did}.pdf"
            your_files.append(
                {
                    "doc_id": did,
                    "title": title,
                    "filename": cust_name,
                    "download_path": f"/Document/Index/{did}",
                    "category": "your_files",
                    "doc_status": str(d.get("Status") or "Filed").strip(),
                    "court_message": str(d.get("CourtMessage") or "").strip(),
                    "file_size": str(d.get("FileSize") or "").strip(),
                }
            )

        returned_docs: list[dict[str, Any]] = []
        for d in embedded.get("CourtReturnedDocuments") or []:
            did = str(d.get("DocumentId") or "")
            if not did:
                continue
            doc_type = str(d.get("DocumentType") or "").strip()
            cust_name = str(d.get("CustomerFileName") or "").strip()
            title = doc_type or cust_name or f"returned_{did}.pdf"
            returned_docs.append(
                {
                    "doc_id": did,
                    "title": title,
                    "filename": cust_name,
                    "download_path": f"/Document/Index/{did}",
                    "category": "returned",
                    "doc_status": str(d.get("Status") or "Returned").strip(),
                    "court_message": str(d.get("CourtMessage") or "").strip(),
                    "file_size": str(d.get("FileSize") or "").strip(),
                }
            )

        clerk_parts = [
            str(embedded.get("MessageFromTheClerk") or "").strip(),
            str(embedded.get("RejectionReason") or "").strip(),
            *[
                f"{x['title']}: {x['court_message']}"
                for x in (*your_files, *returned_docs)
                if x.get("court_message")
            ],
        ]
        msg_court_clerk = " | ".join(p for p in clerk_parts if p)

        eserve_recipients: list[dict[str, Any]] = []
        for r in (
            embedded.get("ServiceRecipients")
            or embedded.get("ServiceAndECopyRecipients")
            or embedded.get("ECopyServiceRecipients")
            or []
        ):
            if isinstance(r, dict):
                em = str(r.get("Email") or r.get("EmailAddress") or r.get("RecipientEmail") or "").strip()
                if em:
                    eserve_recipients.append(
                        {
                            "email": em,
                            "name": str(r.get("Name") or r.get("RecipientName") or "").strip(),
                            "notification_sent_at": _parse_aspnet_date(r.get("NotificationSentDate") or r.get("DateSent")),
                            "retrieved_at": _parse_aspnet_date(r.get("RetrievedDate") or r.get("DateRetrieved")),
                            "viewed_at": _parse_aspnet_date(r.get("ViewedDate") or r.get("DateViewed")),
                        }
                    )

        pid = str(embedded.get("ProductId") or order_id)
        oid = str(embedded.get("OrderId") or order_id)
        ost = embedded.get("OrderStatusType") or {}
        prod_type = humanize_product_type(
            str(
                embedded.get("BundleOrderTypeDisplay")
                or (ost.get("ProductType") if isinstance(ost, dict) else "")
                or embedded.get("ProductAssigmentType")
                or embedded.get("AssignmentType")
                or ""
            )
        )
        can_refile = bool(
            embedded.get("ShouldShowRejectionRefileButton")
            and embedded.get("ShouldEnableRejectionRefileButton")
        )
        refiled_id = str(embedded.get("RefileProductId") or "")
        receipt_m = re.search(r"/OrderReceipt/Index/(\d+)", page_html or "", re.IGNORECASE)
        receipt_id = receipt_m.group(1) if receipt_m else ""

        return {
            "order_id": oid,
            "product_id": pid,
            "order_type": prod_type,
            "product_type": prod_type,
            "status": status,
            "sub_status": sub_status,
            "status_panel_heading": panel_heading,
            "status_description": status_desc,
            "is_partial_rejection": is_partial,
            "submitted_at": filed_at,
            "filed_at": filed_at,
            "outcome_date": outcome_date,
            "court_transaction_number": str(embedded.get("CourtTransactionNumber") or ""),
            "message_from_one_legal": status_desc,
            "message_from_court_clerk": msg_court_clerk,
            "returned_documents": returned_docs,
            "your_files": your_files,
            "filed_documents": your_files,
            "download_all_path": f"/Document/DownloadAll/{pid}",
            "eserve_recipients": eserve_recipients,
            "related_orders": [],
            "case_info": {
                "court": str(embedded.get("CourtName") or ""),
                "branch": str(embedded.get("CourtBranch") or ""),
                "case_number": str(embedded.get("CaseNumber") or ""),
                "case_title": str(embedded.get("CaseTitle") or ""),
                "matter_billing_code": str(embedded.get("ClientBillingCode") or ""),
            },
            "receipt_id": receipt_id,
            "receipt_path": f"/OrderReceipt/Index/{receipt_id}" if receipt_id else "",
            "has_invoice": bool(embedded.get("InvoiceDocuments") or "RetrieveInvoicePdf" in (page_html or "")),
            "can_refile": can_refile,
            "refile_url": f"/OrderStatus/Details/{pid}" if can_refile else "",
            "refiled_order_id": refiled_id,
        }

    collector = _LinkCollector()
    collector.feed(page_html or "")

    # Order heading e.g. "Filing Order #29847697" or "eServe Order #..."
    order_type = ""
    h_match = re.search(
        r"([A-Za-z &/+()-]{2,40}?)\s+Order\s*#?\s*" + re.escape(str(order_id)),
        _clean_text(page_html[:12000]),
        re.IGNORECASE,
    )
    if h_match:
        order_type = h_match.group(1).strip()

    # Status detection from known One Legal status banners (check Partial Rejection BEFORE plain Rejected/Complete!)
    known_statuses = [
        "Partially Rejected by Court",
        "Partially Rejected",
        "Partial Rejection",
        "Partially Accepted",
        "Rejected by Court",
        "International Service Complete",
        "Quote Approval Required",
        "Pending Price Quote",
        "Pending Skip Trace",
        "Action Needed",
        "Serve Failed",
        "In Progress",
        "Complete",
        "Accepted",
        "Canceled",
    ]
    status = ""
    # Prefer status inside banner/heading classes first
    banner_m = re.search(
        r'class="[^"]*(?:status|banner|alert|panel-heading)[^"]*"[^>]*>([\s\S]{0,400}?)<',
        page_html,
        re.IGNORECASE,
    )
    banner_txt = _clean_text(banner_m.group(1)) if banner_m else ""
    for st in known_statuses:
        if st.lower() in banner_txt.lower():
            status = st
            break
    if not status:
        clean_top = _clean_text(page_html[:20000])
        for st in known_statuses:
            if re.search(r"\b" + re.escape(st) + r"\b", clean_top, re.IGNORECASE):
                status = st
                break

    # Court Transaction #
    tx_match = re.search(
        r"Court\s+Transaction\s*#?\s*:?\s*([A-Za-z0-9._-]+)",
        _clean_text(page_html),
        re.IGNORECASE,
    )
    court_tx = tx_match.group(1) if tx_match else ""

    # Submitted / Filed timestamp
    clean_header = _clean_text(page_html[:20000])
    sub_match = re.search(
        r"(?:Submitted|Filed)(?:\s+on)?\s*:?\s*([0-9]{1,2}/[0-9]{1,2}/[0-9]{2,4}(?:\s+[0-9]{1,2}:[0-9]{2}(?::[0-9]{2})?(?:\s*(?:AM|PM))?(?:\s*(?:PST|PDT|UTC|EST|EDT|CST|CDT))?)?|[A-Za-z]{3,9}\s+\d{1,2},\s+\d{4}(?:\s+[0-9: AMPSTDTUC]+)?)",
        clean_header,
        re.IGNORECASE,
    )
    submitted_at = sub_match.group(1).strip() if sub_match else ""

    # Outcome timestamp (Completed / Accepted / Rejected / Partially Rejected)
    outcome_match = re.search(
        r"(?:Partially\s+Rejected|Rejected|Accepted|Completed|Processed)(?:\s+on)?\s*:?\s*([0-9]{1,2}/[0-9]{1,2}/[0-9]{2,4}(?:\s+[0-9]{1,2}:[0-9]{2}(?::[0-9]{2})?(?:\s*(?:AM|PM))?(?:\s*(?:PST|PDT|UTC|EST|EDT|CST|CDT))?)?|[A-Za-z]{3,9}\s+\d{1,2},\s+\d{4}(?:\s+[0-9: AMPSTDTUC]+)?)",
        clean_header,
        re.IGNORECASE,
    )
    outcome_date = outcome_match.group(1).strip() if outcome_match else ""

    # Messages from One Legal & Court Clerk
    msg_one_legal = _extract_section_text(page_html, r"MESSAGE\s+FROM\s+ONE\s+LEGAL")
    msg_court_clerk = _extract_section_text(page_html, r"MESSAGE\s+FROM\s+THE\s+COURT\s+CLERK")

    # Documents: classify `/Document/Index/{docId}` into Returned vs Your Files & detect per-document status
    returned_docs: list[dict[str, Any]] = []
    your_files: list[dict[str, Any]] = []
    seen_doc_ids: set[str] = set()

    your_files_pos = page_html.lower().find("your files")
    returned_pos = page_html.lower().find("returned")

    for m in re.finditer(
        r'<a[^>]+href=["\']([^"\']*?/Document/Index/(\d+)[^"\']*)["\'][^>]*>([\s\S]*?)</a>',
        page_html,
        re.IGNORECASE,
    ):
        href, doc_id, inner = m.group(1), m.group(2), _clean_text(m.group(3))
        if doc_id in seen_doc_ids:
            continue
        seen_doc_ids.add(doc_id)
        pos = m.start()
        category = "returned"
        if your_files_pos != -1 and pos > your_files_pos:
            if returned_pos == -1 or your_files_pos > returned_pos:
                category = "your_files"

        # Scope per-document status strictly to the enclosing <tr>/<li> row so sibling rows never bleed!
        before_chunk = page_html[max(0, m.start() - 160) : m.start()]
        after_chunk = page_html[m.end() : min(len(page_html), m.end() + 220)]
        tr_open = before_chunk.lower().rfind("<tr")
        li_open = before_chunk.lower().rfind("<li")
        row_start = max(tr_open, li_open)
        if row_start != -1:
            before_chunk = before_chunk[row_start:]
        row_end_m = re.search(r"</(?:tr|li)>", after_chunk, re.IGNORECASE)
        if row_end_m:
            after_chunk = after_chunk[: row_end_m.start()]
        ctx_window = _clean_text(before_chunk + " " + inner + " " + after_chunk)
        doc_status = ""
        if re.search(r"\bpartially\s+rejected\b", ctx_window, re.IGNORECASE):
            doc_status = "Partially Rejected"
        elif re.search(r"\brejected\b", ctx_window, re.IGNORECASE):
            doc_status = "Rejected"
        elif re.search(r"\baccepted\b|\bfiled[- ]?endorsed\b|\bconformed\b", ctx_window, re.IGNORECASE):
            doc_status = "Accepted"
        elif category == "returned":
            doc_status = "Returned"
        else:
            doc_status = "Filed"

        item = {
            "doc_id": doc_id,
            "title": inner or f"document_{doc_id}.pdf",
            "download_path": href if href.startswith("/") else f"/Document/Index/{doc_id}",
            "category": category,
            "doc_status": doc_status,
        }
        if category == "your_files":
            your_files.append(item)
        else:
            returned_docs.append(item)

    # Detect Partial Rejection from explicit banner, clerk/One Legal text, or mixed accepted+rejected docs
    all_doc_statuses = {d.get("doc_status", "").lower() for d in (*returned_docs, *your_files)}
    has_mixed_docs = ("accepted" in all_doc_statuses and "rejected" in all_doc_statuses)
    combined_notes = f"{status} {banner_txt} {msg_one_legal} {msg_court_clerk}".lower()
    is_partial_rejection = bool(
        "partial" in combined_notes
        and ("reject" in combined_notes or "accept" in combined_notes)
    ) or has_mixed_docs
    if is_partial_rejection and "partial" not in status.lower():
        status = "Partially Rejected"

    # Bulk download path
    download_all_path = ""
    for lnk in collector.links:
        if "/Document/DownloadAll/" in lnk["href"]:
            download_all_path = lnk["href"]
            break

    # Receipt link
    receipt_id = ""
    receipt_path = ""
    for lnk in collector.links:
        rm = re.search(r"/OrderReceipt/Index/(\d+)", lnk["href"], re.IGNORECASE)
        if rm:
            receipt_id = rm.group(1)
            receipt_path = lnk["href"]
            break

    # Re-File capability
    can_refile = False
    refile_url = ""
    refiled_order_id = ""
    refile_form = re.search(
        r'<form[^>]+action=["\']([^"\']*(?:ReFile|Refile|re-file)[^"\']*)["\']',
        page_html,
        re.IGNORECASE,
    )
    if refile_form:
        refile_url = refile_form.group(1)
        can_refile = True
    else:
        for lnk in collector.links:
            if "re-file" in lnk["text"].lower() or "refile" in lnk["href"].lower():
                if "disabled" not in lnk["class"].lower():
                    can_refile = True
                    refile_url = lnk["href"]
            if "view order" in lnk["text"].lower():
                vm = re.search(r"/OrderStatus/Details/(\d+)", lnk["href"], re.IGNORECASE)
                if vm and vm.group(1) != str(order_id):
                    refiled_order_id = vm.group(1)

    # Related orders
    related_orders: list[dict[str, str]] = []
    seen_rel: set[str] = {str(order_id)}
    for lnk in collector.links:
        rm = re.search(r"/OrderStatus/Details/(\d+)", lnk["href"], re.IGNORECASE)
        if rm and rm.group(1) not in seen_rel:
            seen_rel.add(rm.group(1))
            related_orders.append(
                {
                    "order_id": rm.group(1),
                    "label": lnk["text"] or f"Order #{rm.group(1)}",
                    "path": lnk["href"],
                }
            )

    # eServe recipients (extract email + Notification Sent / Retrieved / Viewed timestamps when present)
    eserve_recipients: list[dict[str, Any]] = []
    eserve_block = re.search(
        r"eServe\s+Recipients([\s\S]{0,12000}?)(?:Related\s+Orders|Case\s+Information|Confirmation\s+Receipt|</section>)",
        page_html,
        re.IGNORECASE,
    )
    if eserve_block:
        block_txt = _clean_text(eserve_block.group(1))
        for em in re.finditer(r"([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})", block_txt):
            email = em.group(1)
            window = block_txt[max(0, em.start() - 120) : min(len(block_txt), em.end() + 260)]
            sent_m = re.search(r"Notification\s+Sent\s*:?\s*([0-9/:\sAMP-]+)", window, re.IGNORECASE)
            ret_m = re.search(r"Retrieved\s*:?\s*([0-9/:\sAMP-]+)", window, re.IGNORECASE)
            view_m = re.search(r"Viewed\s*:?\s*([0-9/:\sAMP-]+)", window, re.IGNORECASE)
            eserve_recipients.append(
                {
                    "email": email,
                    "notification_sent_at": sent_m.group(1).strip() if sent_m else "",
                    "retrieved_at": ret_m.group(1).strip() if ret_m else "",
                    "viewed_at": view_m.group(1).strip() if view_m else "",
                }
            )

    # Case Information key-value fields
    case_info: dict[str, str] = {}
    clean_all = _clean_text(page_html)
    for key, pat in (
        ("court", r"Court\s*:\s*([^|]+?)(?:\s+Branch\s*:|\s+Case\s+Number\s*:|$)"),
        ("branch", r"Branch\s*:\s*([^|]+?)(?:\s+Case\s+Number\s*:|\s+Case\s+Title\s*:|$)"),
        ("case_number", r"Case\s+Number\s*:\s*([A-Za-z0-9._/-]+)"),
        ("case_title", r"Case\s+Title\s*:\s*([^|]+?)(?:\s+Matter|\s+Billing|$)"),
        ("matter_billing_code", r"Matter\s*/?\s*Billing\s+Code\s*:\s*([A-Za-z0-9._/# -]{1,80})"),
    ):
        cm = re.search(pat, clean_all, re.IGNORECASE)
        if cm:
            case_info[key] = cm.group(1).strip()

    has_invoice = "RetrieveInvoicePdf" in page_html or "Download Invoice" in page_html

    return {
        "order_id": str(order_id),
        "order_type": order_type,
        "status": status,
        "is_partial_rejection": is_partial_rejection,
        "submitted_at": submitted_at,
        "filed_at": submitted_at,
        "outcome_date": outcome_date,
        "court_transaction_number": court_tx,
        "message_from_one_legal": msg_one_legal,
        "message_from_court_clerk": msg_court_clerk,
        "returned_documents": returned_docs,
        "your_files": your_files,
        "filed_documents": your_files,
        "download_all_path": download_all_path,
        "eserve_recipients": eserve_recipients,
        "related_orders": related_orders,
        "case_info": case_info,
        "receipt_id": receipt_id,
        "receipt_path": receipt_path,
        "has_invoice": has_invoice,
        "can_refile": can_refile,
        "refile_url": refile_url,
        "refiled_order_id": refiled_order_id,
    }


def parse_order_receipt_html(receipt_id: str, page_html: str) -> dict[str, Any]:
    """Parse `/OrderReceipt/Index/{receiptId}` confirmation receipt HTML."""
    clean = _clean_text(page_html)
    out: dict[str, Any] = {
        "receipt_id": str(receipt_id),
        "raw_text": clean[:8000],
        "case_information": _extract_section_text(page_html, r"CASE\s+INFORMATION"),
        "order_details": _extract_section_text(page_html, r"ORDER\s+DETAILS"),
        "documents": _extract_section_text(page_html, r"DOCUMENTS"),
        "email_notifications": _extract_section_text(page_html, r"EMAIL\s+NOTIFICATIONS"),
    }
    return out


def parse_case_portfolio_html(page_html: str) -> list[dict[str, Any]]:
    """Parse `/CasePortfolio` table rows into structured case records."""
    cases: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for m in re.finditer(r"<tr\b[^>]*>([\s\S]*?)</tr>", page_html, re.IGNORECASE):
        row_html = m.group(1)
        id_m = re.search(
            r"/CasePortfolio/Start(?:Filing|ProcessServe|CourtesyCopy)Order/(\d+)",
            row_html,
            re.IGNORECASE,
        )
        if not id_m:
            continue
        case_id = id_m.group(1)
        if case_id in seen_ids:
            continue
        seen_ids.add(case_id)
        cells = [_clean_text(c) for c in re.findall(r"<td\b[^>]*>([\s\S]*?)</td>", row_html, re.IGNORECASE)]
        cases.append(
            {
                "case_id": case_id,
                "case_number": cells[0] if len(cells) > 0 else "",
                "case_title": cells[1] if len(cells) > 1 else "",
                "court": cells[2] if len(cells) > 2 else "",
                "matter_code": cells[3] if len(cells) > 3 else "",
                "start_filing_path": f"/CasePortfolio/StartFilingOrder/{case_id}",
                "start_serve_path": f"/CasePortfolio/StartProcessServeOrder/{case_id}",
                "start_courtesy_copy_path": f"/CasePortfolio/StartCourtesyCopyOrder/{case_id}",
                "start_locator_path": f"/LocatorAppView/Index/{case_id}",
            }
        )
    return cases


def normalize_order_search_row(row: dict[str, Any]) -> dict[str, Any]:
    """Normalize an item from `POST /MattersOrderStatus/GetSearchResults`."""
    status_map = row.get("StatusMap") or {}
    order_status_type = row.get("OrderStatusType") or {}
    status = str(
        status_map.get("Status")
        or row.get("Status")
        or row.get("FilingStatus")
        or ""
    )
    sub_status = str(status_map.get("SubStatus") or "")
    status_desc = str(status_map.get("StatusDescription") or "")
    panel_heading = str(status_map.get("StatusPanelHeading") or "")
    filing_status = str(row.get("FilingStatus") or "")
    combined_st = f"{status} {sub_status} {status_desc} {panel_heading} {filing_status}".lower()
    is_partial = "partial" in combined_st and ("reject" in combined_st or "accept" in combined_st)
    if is_partial and "partial" not in status.lower():
        status = "Partially Rejected"

    created_at = str(row.get("CreatedDateString") or row.get("CreatedDate") or "")
    last_updated = str(row.get("LastUpdatedDateString") or row.get("LastUpdated") or "")
    terminal_statuses = ("complete", "accepted", "rejected", "partial", "canceled", "failed", "served", "delivered")
    filed_at_local = _parse_aspnet_date(created_at)
    outcome_date = _parse_aspnet_date(last_updated) if any(t in status.lower() for t in terminal_statuses) else ""

    return {
        "order_id": str(row.get("OrderId") or ""),
        "product_id": str(row.get("ProductId") or ""),
        "product_type": humanize_product_type(
            str(
                row.get("ProductTypeName")
                or order_status_type.get("ProductType")
                or ""
            )
        ),
        "assignment_type": str(row.get("AssignmentType") or row.get("ProductAssignmentType") or ""),
        "status": status,
        "is_partial_rejection": is_partial,
        "sub_status": sub_status,
        "status_description": status_desc,
        "status_panel_heading": panel_heading,
        "filing_status": filing_status,
        "case_number": str(row.get("CaseNumber") or ""),
        "case_title": str(row.get("CaseTitle") or ""),
        "plaintiff": str(row.get("Plaintiff") or ""),
        "party_served": str(row.get("PartyServed") or ""),
        "court": str(row.get("Court") or ""),
        "court_id": str(row.get("CourtId") or ""),
        "branch_id": str(row.get("BranchId") or ""),
        "court_transaction_number": str(row.get("CourtTransactionNumber") or ""),
        "matter_billing_code": str(row.get("ClientBillingCode") or ""),
        "created_at": created_at,
        "filed_at": filed_at_local,
        "last_updated_at": last_updated,
        "outcome_date": outcome_date,
        "attempts": row.get("Attempts"),
        "manner_of_service": str(row.get("MannerService") or ""),
        "has_court_documents": bool(row.get("HasCourtDocuments")),
        "has_serve": bool(row.get("HasServe")),
        "case_initiation": bool(row.get("CaseInitiation")),
        "can_refile": bool(row.get("ReFile")),
        "ccd_product_id": str(row.get("CcdProductId") or ""),
        "eserve_product_id": str(row.get("EserveProductId") or ""),
        "document_storage_status": str(row.get("DocumentStorageStatus") or ""),
        "submitter_id": str(row.get("SubmitterId") or ""),
        "raw": row,
    }


def mask_payment_method(card: dict[str, Any]) -> dict[str, Any]:
    """Return strictly masked billing payment method metadata (never raw PAN/CVV)."""
    raw_num = str(card.get("CardNumber") or "")
    last4 = re.sub(r"\D", "", raw_num)[-4:] if raw_num else ""
    return {
        "credit_card_id": card.get("CustomerCreditCardId"),
        "nickname": card.get("CardNickName") or "",
        "card_type": card.get("CardType") or "",
        "masked_number": f"****-{last4}" if last4 else "****",
        "expiration": card.get("CardExpiration") or "",
        "name_on_card": card.get("NameOnCard") or "",
        "is_active": bool(card.get("IsActive")),
        "is_primary": bool(card.get("IsPrimary") or card.get("IsCustomerPrimary")),
        "is_expired": bool(card.get("IsCreditCartExpired")),
    }


def _float_or_none(val: Any) -> float | None:
    if val is None or val == "":
        return None
    if isinstance(val, (int, float)):
        return float(val)
    cleaned = re.sub(r"[^0-9.-]", "", str(val))
    if not cleaned:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


_WAIVER_FORM_RE = re.compile(r"(fw[-_\s]?00[1-9]|fee\s*waiver)", re.I)
_CONFIDENTIAL_CODE_RE = re.compile(
    r"(fw[-_\s]?001|fw[-_\s]?003|clets[-_\s]?001|mc[-_\s]?120|confidential|under\s+seal|\bsealed\b)",
    re.I,
)
_NO_FEE_NAME_RE = re.compile(
    r"(\bno[\s-]*fee\b|\$0(?:\.00)?\b|fee\s*waiver|proof\s+of\s+(?:electronic\s+|personal\s+)?service|pos[-_\s]?0\d{2}|fw[-_\s]?00[1-9]|clets[-_\s]?001|consent\s+to\s+electronic\s+service)",
    re.I,
)


def _extract_catalog_rows(payload: Any) -> list[Any]:
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ("Data", "data", "Results", "results", "items", "Items"):
            if isinstance(payload.get(key), list):
                return payload[key]
    return []


def parse_document_types(
    payload: Any,
    *,
    search: str = "",
    no_fee_only: bool = False,
    source: str = "live",
) -> list[dict[str, Any]]:
    """Normalize One Legal Document Types / Filing Codes with explicit Fee vs No-Fee flags.

    Schema aligns with `roshi-tyler-tech-mcp`'s `parse_filing_codes` (`code`, `name`,
    `fee_usd`, `is_no_fee`, `is_waiver_form`, `is_confidential_default`, `allow_multiple`).
    Accepts One Legal Kendo `Text`/`Value` items, JTI dicts, Tyler-style dicts, or plain strings.
    """
    rows = _extract_catalog_rows(payload)
    q = (search or "").strip().lower()
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for item in rows:
        if isinstance(item, str):
            name = item.strip()
            if not name or name.lower() in ("select document type...", "select...", "any type"):
                continue
            code = name
            fee: float | None = None
            explicit_no_fee = False
            explicit_conf = False
            allow_multiple = True
        elif isinstance(item, dict):
            code = str(
                item.get("Code")
                or item.get("code")
                or item.get("DocumentTypeCode")
                or item.get("DocumentTypeId")
                or item.get("FilingCode")
                or item.get("filingCode")
                or item.get("Value")
                or item.get("value")
                or item.get("Id")
                or item.get("id")
                or ""
            ).strip()
            name = str(
                item.get("Name")
                or item.get("name")
                or item.get("DocumentTypeName")
                or item.get("DocumentType")
                or item.get("Description")
                or item.get("description")
                or item.get("Text")
                or item.get("text")
                or code
            ).strip()
            if not name or name.lower() in ("select document type...", "select...", "any type"):
                continue
            if not code:
                code = name
            raw_fee = None
            for fk in ("Fee", "fee", "DefaultFee", "defaultFee", "CourtFee", "courtFee", "FilingFee", "Amount"):
                if item.get(fk) is not None and item.get(fk) != "":
                    raw_fee = item.get(fk)
                    break
            fee = _float_or_none(raw_fee)
            explicit_no_fee = bool(
                item.get("IsNoFee") is True
                or item.get("isNoFee") is True
                or item.get("IsWaiver") is True
                or item.get("isWaiver") is True
                or item.get("NoFee") is True
            )
            explicit_conf = bool(
                item.get("IsConfidential")
                or item.get("isConfidential")
                or item.get("DefaultConfidential")
                or item.get("defaultConfidential")
            )
            allow_multiple = bool(item.get("AllowMultiple", item.get("allowMultiple", True)))
        else:
            continue

        joined = f"{code} {name}"
        is_waiver = bool(_WAIVER_FORM_RE.search(joined))
        if fee is not None and fee > 0.0:
            is_no_fee = False
        else:
            is_no_fee = bool(
                (fee is not None and fee == 0.0)
                or explicit_no_fee
                or is_waiver
                or _NO_FEE_NAME_RE.search(name)
            )
        if no_fee_only and not is_no_fee:
            continue
        if q and q not in joined.lower():
            continue
        dedup_key = (code.lower(), name.lower())
        if dedup_key in seen:
            continue
        seen.add(dedup_key)
        out.append(
            {
                "code": code,
                "name": name,
                "fee_usd": fee,
                "is_no_fee": is_no_fee,
                "is_waiver_form": is_waiver,
                "is_confidential_default": bool(explicit_conf or _CONFIDENTIAL_CODE_RE.search(joined)),
                "allow_multiple": allow_multiple,
                "source": source,
            }
        )
    return out


# Cross-MCP naming parity alias matching roshi-tyler-tech-mcp
parse_filing_codes = parse_document_types


def parse_catalog_items(payload: Any, *, search: str = "") -> list[dict[str, Any]]:
    """Normalize One Legal reference catalog items (case categories, types, party types, optional services, service levels)."""
    rows = _extract_catalog_rows(payload)
    q = (search or "").strip().lower()
    out: list[dict[str, Any]] = []
    for item in rows:
        if isinstance(item, str):
            name = item.strip()
            if not name:
                continue
            if q and q not in name.lower():
                continue
            out.append({"code": name, "name": name})
            continue
        if not isinstance(item, dict):
            continue
        code = str(
            item.get("Code")
            or item.get("code")
            or item.get("LocationCode")
            or item.get("CourtId")
            or item.get("Value")
            or item.get("value")
            or item.get("Id")
            or item.get("id")
            or ""
        ).strip()
        name = str(
            item.get("Name")
            or item.get("name")
            or item.get("LocationName")
            or item.get("CourtLocation")
            or item.get("Description")
            or item.get("description")
            or item.get("Text")
            or item.get("text")
            or code
        ).strip()
        if not name or name.lower() in ("any court", "any type", "any status", "select..."):
            continue
        if not code:
            code = name
        if q and q not in f"{code} {name}".lower():
            continue
        entry: dict[str, Any] = {"code": code, "name": name}
        raw_fee = None
        for fk in ("Fee", "fee", "Price", "price", "Amount", "DefaultFee"):
            if item.get(fk) is not None and item.get(fk) != "":
                raw_fee = item.get(fk)
                break
        fee = _float_or_none(raw_fee)
        if fee is not None:
            entry["fee_usd"] = fee
        if "IsRequired" in item or "isRequired" in item:
            entry["is_required"] = bool(item.get("IsRequired", item.get("isRequired")))
        if "HasMultiplier" in item or "hasMultiplier" in item or "multiplier" in item:
            entry["has_multiplier"] = bool(
                item.get("HasMultiplier") or item.get("hasMultiplier") or item.get("multiplier")
            )
        if "IsConfidential" in item or "isConfidential" in item:
            entry["is_confidential"] = bool(item.get("IsConfidential", item.get("isConfidential")))
        out.append(entry)
    return out
