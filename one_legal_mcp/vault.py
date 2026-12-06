"""Non-destructive SQLite FTS5 Legal Docket & SHA-256 Conformed-Copy Vault.

Stores:
  - Synced orders, cases, matters, drafts, and invoices under `~/RoshiOneLegal/vault.db`
  - Append-only `order_status_history` preserving every status transition, Court Clerk Message,
    and One Legal Message for full litigation auditability & malpractice-defense chain-of-custody
  - `order_documents` tracking SHA-256 hashes of every downloaded conformed copy, returned doc,
    uploaded filing copy, confirmation receipt, and invoice PDF
  - `eserve_events` recording every eService recipient delivery / retrieval / view timestamp
  - Full-text FTS5 index (`docket_fts`) for millisecond local search
  - Export generator writing Markdown, CSV, or JSON docket bundles to `~/OneLegalExports/`
"""

from __future__ import annotations

import csv
import datetime as dt
import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from .config import DEFAULT_EXPORTS_DIR, DEFAULT_VAULT_DIR


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def _safe_slug(val: str, fallback: str = "unassigned") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", (val or "").strip()).strip("_.")
    return cleaned[:96] or fallback


class DocketVault:
    """SQLite FTS5 vault + organized file store for One Legal dockets & conformed copies."""

    def __init__(self, vault_dir: Path | None = None) -> None:
        self.vault_dir = Path(vault_dir or DEFAULT_VAULT_DIR)
        self.vault_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.vault_dir / "vault.db"
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS orders (
                    order_id TEXT PRIMARY KEY,
                    account_alias TEXT NOT NULL DEFAULT 'default',
                    product_id TEXT DEFAULT '',
                    product_type TEXT DEFAULT '',
                    assignment_type TEXT DEFAULT '',
                    status TEXT DEFAULT '',
                    sub_status TEXT DEFAULT '',
                    status_description TEXT DEFAULT '',
                    filing_status TEXT DEFAULT '',
                    case_number TEXT DEFAULT '',
                    case_title TEXT DEFAULT '',
                    plaintiff TEXT DEFAULT '',
                    party_served TEXT DEFAULT '',
                    court TEXT DEFAULT '',
                    branch TEXT DEFAULT '',
                    court_transaction_number TEXT DEFAULT '',
                    matter_billing_code TEXT DEFAULT '',
                    message_from_one_legal TEXT DEFAULT '',
                    message_from_court_clerk TEXT DEFAULT '',
                    attempts INTEGER,
                    manner_of_service TEXT DEFAULT '',
                    has_court_documents INTEGER DEFAULT 0,
                    has_serve INTEGER DEFAULT 0,
                    can_refile INTEGER DEFAULT 0,
                    refiled_order_id TEXT DEFAULT '',
                    receipt_id TEXT DEFAULT '',
                    created_at TEXT DEFAULT '',
                    last_updated_at TEXT DEFAULT '',
                    first_seen_at TEXT NOT NULL,
                    last_synced_at TEXT NOT NULL,
                    raw_json TEXT DEFAULT '{}'
                );

                CREATE TABLE IF NOT EXISTS order_status_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    order_id TEXT NOT NULL,
                    account_alias TEXT NOT NULL,
                    previous_status TEXT DEFAULT '',
                    new_status TEXT NOT NULL,
                    message_from_court_clerk TEXT DEFAULT '',
                    message_from_one_legal TEXT DEFAULT '',
                    observed_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS order_documents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    order_id TEXT NOT NULL,
                    doc_id TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT 'returned',
                    title TEXT DEFAULT '',
                    filename TEXT DEFAULT '',
                    local_path TEXT DEFAULT '',
                    sha256 TEXT DEFAULT '',
                    size_bytes INTEGER DEFAULT 0,
                    content_type TEXT DEFAULT '',
                    downloaded_at TEXT DEFAULT '',
                    UNIQUE(order_id, doc_id, category)
                );

                CREATE TABLE IF NOT EXISTS eserve_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    order_id TEXT NOT NULL,
                    recipient_email TEXT NOT NULL,
                    notification_sent_at TEXT DEFAULT '',
                    retrieved_at TEXT DEFAULT '',
                    viewed_at TEXT DEFAULT '',
                    last_observed_at TEXT NOT NULL,
                    UNIQUE(order_id, recipient_email)
                );

                CREATE TABLE IF NOT EXISTS matters (
                    matter_id TEXT PRIMARY KEY,
                    account_alias TEXT NOT NULL DEFAULT 'default',
                    matter_number TEXT DEFAULT '',
                    case_number TEXT DEFAULT '',
                    case_name TEXT DEFAULT '',
                    court_name TEXT DEFAULT '',
                    status TEXT DEFAULT '',
                    last_order_date_utc TEXT DEFAULT '',
                    raw_json TEXT DEFAULT '{}',
                    last_synced_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS drafts (
                    draft_id TEXT PRIMARY KEY,
                    account_alias TEXT NOT NULL DEFAULT 'default',
                    order_type TEXT DEFAULT '',
                    case_number TEXT DEFAULT '',
                    case_title TEXT DEFAULT '',
                    court TEXT DEFAULT '',
                    updated_at TEXT DEFAULT '',
                    raw_json TEXT DEFAULT '{}',
                    last_synced_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS watch_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    rule_id TEXT DEFAULT '',
                    event_type TEXT NOT NULL,
                    severity TEXT NOT NULL DEFAULT 'info',
                    order_id TEXT DEFAULT '',
                    case_number TEXT DEFAULT '',
                    summary TEXT NOT NULL,
                    details_json TEXT DEFAULT '{}',
                    created_at TEXT NOT NULL
                );

                CREATE VIRTUAL TABLE IF NOT EXISTS docket_fts USING fts5(
                    order_id UNINDEXED,
                    case_number,
                    case_title,
                    court,
                    product_type,
                    status,
                    party_served,
                    matter_billing_code,
                    message_from_court_clerk,
                    message_from_one_legal,
                    document_titles
                );
                """
            )
            # Safe idempotent schema migrations for existing vaults
            order_cols = {r[1] for r in conn.execute("PRAGMA table_info(orders)").fetchall()}
            for col_name, col_def in (
                ("filed_at", "TEXT DEFAULT ''"),
                ("outcome_date", "TEXT DEFAULT ''"),
                ("is_partial_rejection", "INTEGER DEFAULT 0"),
                ("filing_headline", "TEXT DEFAULT ''"),
                ("efm_clerk_comments", "TEXT DEFAULT ''"),
                ("efm_submitter_comments", "TEXT DEFAULT ''"),
                ("efm_reject_reasons_json", "TEXT DEFAULT '[]'"),
                ("efm_doc_notes_json", "TEXT DEFAULT '[]'"),
                ("efm_source_doc_id", "TEXT DEFAULT ''"),
                ("efm_source_title", "TEXT DEFAULT ''"),
                ("efm_court_received_at", "TEXT DEFAULT ''"),
                ("efm_notice_generated_at", "TEXT DEFAULT ''"),
                ("enriched_at", "TEXT DEFAULT ''"),
            ):
                if col_name not in order_cols:
                    conn.execute(f"ALTER TABLE orders ADD COLUMN {col_name} {col_def}")

            doc_cols = {r[1] for r in conn.execute("PRAGMA table_info(order_documents)").fetchall()}
            for col_name, col_def in (
                ("doc_status", "TEXT DEFAULT ''"),
                ("markdown_path", "TEXT DEFAULT ''"),
                ("manifest_path", "TEXT DEFAULT ''"),
                ("markdown_sha256", "TEXT DEFAULT ''"),
                ("page_count", "INTEGER DEFAULT 0"),
                ("stamp_summary", "TEXT DEFAULT ''"),
                ("checkbox_count", "INTEGER DEFAULT 0"),
                ("checked_count", "INTEGER DEFAULT 0"),
                ("converter_engine", "TEXT DEFAULT ''"),
                ("converted_at", "TEXT DEFAULT ''"),
                ("form_codes", "TEXT DEFAULT ''"),
                ("summary_text", "TEXT DEFAULT ''"),
                ("summary_source", "TEXT DEFAULT ''"),
                ("clerk_reject_reason", "TEXT DEFAULT ''"),
                ("summary_updated_at", "TEXT DEFAULT ''"),
            ):
                if col_name not in doc_cols:
                    conn.execute(f"ALTER TABLE order_documents ADD COLUMN {col_name} {col_def}")

            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS document_pages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    order_id TEXT NOT NULL,
                    doc_id TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT 'returned',
                    page_number INTEGER NOT NULL,
                    case_number TEXT DEFAULT '',
                    doc_title TEXT DEFAULT '',
                    markdown_path TEXT DEFAULT '',
                    rendered_png_path TEXT DEFAULT '',
                    text_source TEXT DEFAULT '',
                    is_pleading_layout INTEGER DEFAULT 0,
                    is_scanned INTEGER DEFAULT 0,
                    checkbox_count INTEGER DEFAULT 0,
                    checked_count INTEGER DEFAULT 0,
                    checkboxes_json TEXT DEFAULT '[]',
                    stamp_text TEXT DEFAULT '',
                    vlm_model TEXT DEFAULT '',
                    warnings_json TEXT DEFAULT '[]',
                    text TEXT DEFAULT '',
                    indexed_at TEXT NOT NULL,
                    UNIQUE(order_id, doc_id, category, page_number)
                );

                CREATE VIRTUAL TABLE IF NOT EXISTS document_pages_fts USING fts5(
                    page_row_id UNINDEXED,
                    order_id UNINDEXED,
                    doc_id UNINDEXED,
                    category UNINDEXED,
                    case_number,
                    doc_title,
                    stamp_text,
                    checkbox_labels,
                    text
                );
                """
            )

    def order_storage_dir(self, case_number: str, order_id: str, subdir: str = "returned") -> Path:
        """Canonical local folder: `~/RoshiOneLegal/cases/<case_number>/orders/<order_id>/<subdir>/`."""
        d = (
            self.vault_dir
            / "cases"
            / _safe_slug(case_number, "no_case_number")
            / "orders"
            / _safe_slug(str(order_id), "order")
            / _safe_slug(subdir, "docs")
        )
        d.mkdir(parents=True, exist_ok=True)
        return d

    def upsert_order(
        self,
        order: dict[str, Any],
        *,
        account_alias: str = "default",
    ) -> dict[str, Any]:
        """Insert or update an order, recording any status transition in `order_status_history`."""
        order_id = str(order.get("order_id") or "")
        if not order_id:
            raise ValueError("order_id is required")
        now = _now_iso()
        new_status = str(order.get("status") or "")
        clerk_msg = str(order.get("message_from_court_clerk") or "")
        ol_msg = str(order.get("message_from_one_legal") or "")
        is_partial = int(
            bool(order.get("is_partial_rejection"))
            or ("partial" in new_status.lower() and ("reject" in new_status.lower() or "accept" in new_status.lower()))
        )
        if is_partial and "partial" not in new_status.lower():
            new_status = "Partially Rejected"
        filed_at = str(order.get("filed_at") or order.get("submitted_at") or order.get("created_at") or "")
        last_upd = str(order.get("last_updated_at") or "")
        terminal = any(k in new_status.lower() for k in ("complete", "accepted", "rejected", "partial", "canceled", "failed"))
        outcome_date = str(order.get("outcome_date") or (last_upd if terminal else ""))

        transition: dict[str, Any] | None = None
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT * FROM orders WHERE order_id = ?",
                (order_id,),
            ).fetchone()

            if existing is None:
                conn.execute(
                    """
                    INSERT INTO orders (
                        order_id, account_alias, product_id, product_type, assignment_type,
                        status, sub_status, status_description, filing_status,
                        case_number, case_title, plaintiff, party_served,
                        court, branch, court_transaction_number, matter_billing_code,
                        message_from_one_legal, message_from_court_clerk,
                        attempts, manner_of_service, has_court_documents, has_serve,
                        can_refile, refiled_order_id, receipt_id,
                        created_at, last_updated_at, filed_at, outcome_date, is_partial_rejection,
                        first_seen_at, last_synced_at, raw_json
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        order_id,
                        account_alias,
                        str(order.get("product_id") or ""),
                        str(order.get("product_type") or order.get("order_type") or ""),
                        str(order.get("assignment_type") or ""),
                        new_status,
                        str(order.get("sub_status") or ""),
                        str(order.get("status_description") or ""),
                        str(order.get("filing_status") or ""),
                        str(order.get("case_number") or (order.get("case_info") or {}).get("case_number") or ""),
                        str(order.get("case_title") or (order.get("case_info") or {}).get("case_title") or ""),
                        str(order.get("plaintiff") or ""),
                        str(order.get("party_served") or ""),
                        str(order.get("court") or (order.get("case_info") or {}).get("court") or ""),
                        str(order.get("branch") or (order.get("case_info") or {}).get("branch") or ""),
                        str(order.get("court_transaction_number") or ""),
                        str(order.get("matter_billing_code") or (order.get("case_info") or {}).get("matter_billing_code") or ""),
                        ol_msg,
                        clerk_msg,
                        order.get("attempts"),
                        str(order.get("manner_of_service") or ""),
                        int(bool(order.get("has_court_documents"))),
                        int(bool(order.get("has_serve"))),
                        int(bool(order.get("can_refile"))),
                        str(order.get("refiled_order_id") or ""),
                        str(order.get("receipt_id") or ""),
                        filed_at,
                        last_upd,
                        filed_at,
                        outcome_date,
                        is_partial,
                        now,
                        now,
                        json.dumps(order, default=str),
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO order_status_history
                    (order_id, account_alias, previous_status, new_status, message_from_court_clerk, message_from_one_legal, observed_at)
                    VALUES (?, ?, '', ?, ?, ?, ?)
                    """,
                    (order_id, account_alias, new_status, clerk_msg, ol_msg, now),
                )
                transition = {"kind": "new_order", "previous_status": "", "new_status": new_status}
            else:
                prev_status = existing["status"] or ""
                eff_clerk = clerk_msg or existing["message_from_court_clerk"] or ""
                eff_ol = ol_msg or existing["message_from_one_legal"] or ""
                eff_status = new_status or prev_status
                eff_partial = max(int(existing["is_partial_rejection"] or 0), is_partial)
                if eff_partial and "partial" not in eff_status.lower():
                    eff_status = "Partially Rejected"
                eff_outcome = outcome_date or (now if (eff_status != prev_status and terminal) else "")
                conn.execute(
                    """
                    UPDATE orders SET
                        product_id = COALESCE(NULLIF(?, ''), product_id),
                        product_type = COALESCE(NULLIF(?, ''), product_type),
                        assignment_type = COALESCE(NULLIF(?, ''), assignment_type),
                        status = ?,
                        sub_status = COALESCE(NULLIF(?, ''), sub_status),
                        status_description = COALESCE(NULLIF(?, ''), status_description),
                        filing_status = COALESCE(NULLIF(?, ''), filing_status),
                        case_number = COALESCE(NULLIF(?, ''), case_number),
                        case_title = COALESCE(NULLIF(?, ''), case_title),
                        plaintiff = COALESCE(NULLIF(?, ''), plaintiff),
                        party_served = COALESCE(NULLIF(?, ''), party_served),
                        court = COALESCE(NULLIF(?, ''), court),
                        branch = COALESCE(NULLIF(?, ''), branch),
                        court_transaction_number = COALESCE(NULLIF(?, ''), court_transaction_number),
                        matter_billing_code = COALESCE(NULLIF(?, ''), matter_billing_code),
                        message_from_one_legal = ?,
                        message_from_court_clerk = ?,
                        attempts = COALESCE(?, attempts),
                        manner_of_service = COALESCE(NULLIF(?, ''), manner_of_service),
                        has_court_documents = MAX(has_court_documents, ?),
                        has_serve = MAX(has_serve, ?),
                        can_refile = ?,
                        refiled_order_id = COALESCE(NULLIF(?, ''), refiled_order_id),
                        receipt_id = COALESCE(NULLIF(?, ''), receipt_id),
                        last_updated_at = COALESCE(NULLIF(?, ''), last_updated_at),
                        filed_at = COALESCE(NULLIF(?, ''), filed_at),
                        outcome_date = COALESCE(NULLIF(?, ''), outcome_date),
                        is_partial_rejection = ?,
                        last_synced_at = ?,
                        raw_json = ?
                    WHERE order_id = ?
                    """,
                    (
                        str(order.get("product_id") or ""),
                        str(order.get("product_type") or order.get("order_type") or ""),
                        str(order.get("assignment_type") or ""),
                        eff_status,
                        str(order.get("sub_status") or ""),
                        str(order.get("status_description") or ""),
                        str(order.get("filing_status") or ""),
                        str(order.get("case_number") or (order.get("case_info") or {}).get("case_number") or ""),
                        str(order.get("case_title") or (order.get("case_info") or {}).get("case_title") or ""),
                        str(order.get("plaintiff") or ""),
                        str(order.get("party_served") or ""),
                        str(order.get("court") or (order.get("case_info") or {}).get("court") or ""),
                        str(order.get("branch") or (order.get("case_info") or {}).get("branch") or ""),
                        str(order.get("court_transaction_number") or ""),
                        str(order.get("matter_billing_code") or (order.get("case_info") or {}).get("matter_billing_code") or ""),
                        eff_ol,
                        eff_clerk,
                        order.get("attempts"),
                        str(order.get("manner_of_service") or ""),
                        int(bool(order.get("has_court_documents"))),
                        int(bool(order.get("has_serve"))),
                        int(bool(order.get("can_refile"))) if "can_refile" in order else existing["can_refile"],
                        str(order.get("refiled_order_id") or ""),
                        str(order.get("receipt_id") or ""),
                        last_upd,
                        filed_at,
                        eff_outcome,
                        eff_partial,
                        now,
                        json.dumps(order, default=str),
                        order_id,
                    ),
                )
                if eff_status != prev_status or (clerk_msg and clerk_msg != (existing["message_from_court_clerk"] or "")):
                    conn.execute(
                        """
                        INSERT INTO order_status_history
                        (order_id, account_alias, previous_status, new_status, message_from_court_clerk, message_from_one_legal, observed_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (order_id, account_alias, prev_status, eff_status, eff_clerk, eff_ol, now),
                    )
                    transition = {
                        "kind": "status_changed",
                        "previous_status": prev_status,
                        "new_status": eff_status,
                        "clerk_message": eff_clerk,
                    }

            self._refresh_fts_row(conn, order_id)
        return {"order_id": order_id, "transition": transition}

    def record_document(
        self,
        *,
        order_id: str,
        doc_id: str,
        category: str = "returned",
        title: str = "",
        filename: str = "",
        doc_status: str = "",
        local_path: str = "",
        sha256: str = "",
        size_bytes: int = 0,
        content_type: str = "",
        downloaded_at: str = "",
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO order_documents
                (order_id, doc_id, category, title, filename, doc_status, local_path, sha256, size_bytes, content_type, downloaded_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(order_id, doc_id, category) DO UPDATE SET
                    title = COALESCE(NULLIF(excluded.title, ''), order_documents.title),
                    filename = COALESCE(NULLIF(excluded.filename, ''), order_documents.filename),
                    doc_status = COALESCE(NULLIF(excluded.doc_status, ''), order_documents.doc_status),
                    local_path = COALESCE(NULLIF(excluded.local_path, ''), order_documents.local_path),
                    sha256 = COALESCE(NULLIF(excluded.sha256, ''), order_documents.sha256),
                    size_bytes = CASE WHEN excluded.size_bytes > 0 THEN excluded.size_bytes ELSE order_documents.size_bytes END,
                    content_type = COALESCE(NULLIF(excluded.content_type, ''), order_documents.content_type),
                    downloaded_at = COALESCE(NULLIF(excluded.downloaded_at, ''), order_documents.downloaded_at)
                """,
                (
                    str(order_id),
                    str(doc_id),
                    category,
                    title,
                    filename,
                    doc_status,
                    local_path,
                    sha256,
                    int(size_bytes or 0),
                    content_type,
                    downloaded_at,
                ),
            )
            self._refresh_fts_row(conn, str(order_id))

    def record_document_markdown(
        self,
        *,
        order_id: str,
        doc_id: str,
        category: str = "returned",
        markdown_path: str = "",
        manifest_path: str = "",
        markdown_sha256: str = "",
        page_count: int = 0,
        stamp_summary: str = "",
        checkbox_count: int = 0,
        checked_count: int = 0,
        converter_engine: str = "",
        converted_at: str = "",
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE order_documents SET
                    markdown_path = ?,
                    manifest_path = ?,
                    markdown_sha256 = ?,
                    page_count = ?,
                    stamp_summary = ?,
                    checkbox_count = ?,
                    checked_count = ?,
                    converter_engine = ?,
                    converted_at = ?
                WHERE order_id = ? AND doc_id = ? AND category = ?
                """,
                (
                    markdown_path,
                    manifest_path,
                    markdown_sha256,
                    int(page_count or 0),
                    stamp_summary,
                    int(checkbox_count or 0),
                    int(checked_count or 0),
                    converter_engine,
                    converted_at or _now_iso(),
                    str(order_id),
                    str(doc_id),
                    category,
                ),
            )

    def record_document_pages(
        self,
        *,
        order_id: str,
        doc_id: str,
        category: str,
        case_number: str,
        doc_title: str,
        markdown_path: str,
        pages: list[dict[str, Any]],
    ) -> int:
        now = _now_iso()
        oid = str(order_id)
        did = str(doc_id)
        with self._connect() as conn:
            # Remove prior indexed rows for this document cleanly
            conn.execute(
                "DELETE FROM document_pages_fts WHERE order_id = ? AND doc_id = ? AND category = ?",
                (oid, did, category),
            )
            conn.execute(
                "DELETE FROM document_pages WHERE order_id = ? AND doc_id = ? AND category = ?",
                (oid, did, category),
            )
            inserted = 0
            for pr in pages:
                pnum = int(pr.get("page_number") or 0)
                if pnum <= 0:
                    continue
                cbs = pr.get("checkboxes") or []
                cb_labels = " ; ".join(
                    f"[{'X' if cb.get('checked') else ' '}] {cb.get('label') or ''}"
                    for cb in cbs
                    if cb.get("label")
                )
                stamp_txt = str(pr.get("stamp_text") or "")
                body_txt = str(pr.get("text") or "")
                cur = conn.execute(
                    """
                    INSERT INTO document_pages (
                        order_id, doc_id, category, page_number, case_number, doc_title,
                        markdown_path, rendered_png_path, text_source, is_pleading_layout,
                        is_scanned, checkbox_count, checked_count, checkboxes_json,
                        stamp_text, vlm_model, warnings_json, text, indexed_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        oid,
                        did,
                        category,
                        pnum,
                        case_number,
                        doc_title,
                        markdown_path,
                        str(pr.get("rendered_png_path") or ""),
                        str(pr.get("text_source") or ""),
                        int(bool(pr.get("is_pleading_layout"))),
                        int(bool(pr.get("is_scanned"))),
                        int(pr.get("checkbox_count") or 0),
                        int(pr.get("checked_count") or 0),
                        json.dumps(cbs, ensure_ascii=False),
                        stamp_txt,
                        str(pr.get("vlm_model") or ""),
                        json.dumps(pr.get("warnings") or [], ensure_ascii=False),
                        body_txt,
                        now,
                    ),
                )
                row_id = int(cur.lastrowid or 0)
                conn.execute(
                    """
                    INSERT INTO document_pages_fts (
                        page_row_id, order_id, doc_id, category, case_number,
                        doc_title, stamp_text, checkbox_labels, text
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (row_id, oid, did, category, case_number, doc_title, stamp_txt, cb_labels, body_txt),
                )
                inserted += 1
            return inserted

    def list_documents_for_processing(
        self,
        *,
        categories: list[str] | None = None,
        case_number: str = "",
        order_ids: list[str] | None = None,
        limit: int = 0,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if categories:
            ph = ",".join("?" for _ in categories)
            clauses.append(f"d.category IN ({ph})")
            params.extend(categories)
        if case_number:
            clauses.append("LOWER(o.case_number) LIKE LOWER(?)")
            params.append(f"%{case_number}%")
        if order_ids:
            ph = ",".join("?" for _ in order_ids)
            clauses.append(f"d.order_id IN ({ph})")
            params.extend(str(x) for x in order_ids)
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        lim_sql = " LIMIT ?" if limit and int(limit) > 0 else ""
        if lim_sql:
            params.append(int(limit))
        sql = f"""
            SELECT d.*, o.account_alias, o.product_id, o.case_number, o.case_title, o.court,
                   o.court_transaction_number, o.matter_billing_code, o.status AS order_status,
                   o.filed_at, o.outcome_date, o.is_partial_rejection, o.created_at
            FROM order_documents d
            JOIN orders o ON o.order_id = d.order_id
            {where}
            ORDER BY o.created_at DESC, CAST(d.order_id AS INTEGER) DESC, d.category, d.id
            {lim_sql}
        """
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(sql, params).fetchall()]

    def get_document_record(self, doc_id: str, *, order_id: str = "") -> dict[str, Any] | None:
        with self._connect() as conn:
            if order_id:
                row = conn.execute(
                    """
                    SELECT d.*, o.account_alias, o.case_number, o.matter_billing_code, o.status AS order_status
                    FROM order_documents d JOIN orders o ON o.order_id = d.order_id
                    WHERE d.doc_id = ? AND d.order_id = ? LIMIT 1
                    """,
                    (str(doc_id), str(order_id)),
                ).fetchone()
            else:
                row = conn.execute(
                    """
                    SELECT d.*, o.account_alias, o.case_number, o.matter_billing_code, o.status AS order_status
                    FROM order_documents d JOIN orders o ON o.order_id = d.order_id
                    WHERE d.doc_id = ? LIMIT 1
                    """,
                    (str(doc_id),),
                ).fetchone()
            return dict(row) if row else None

    def list_document_pages(self, doc_id: str, *, order_id: str = "") -> list[dict[str, Any]]:
        """Return indexed page metadata (including checkboxes, stamp, warnings & PNG availability)."""
        with self._connect() as conn:
            if order_id:
                rows = conn.execute(
                    "SELECT page_number, order_id, doc_id, category, case_number, doc_title, "
                    "rendered_png_path, text_source, is_pleading_layout, is_scanned, "
                    "checkbox_count, checked_count, checkboxes_json, stamp_text, warnings_json, text "
                    "FROM document_pages WHERE doc_id = ? AND order_id = ? ORDER BY page_number ASC",
                    (str(doc_id), str(order_id)),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT page_number, order_id, doc_id, category, case_number, doc_title, "
                    "rendered_png_path, text_source, is_pleading_layout, is_scanned, "
                    "checkbox_count, checked_count, checkboxes_json, stamp_text, warnings_json, text "
                    "FROM document_pages WHERE doc_id = ? ORDER BY page_number ASC",
                    (str(doc_id),),
                ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            try:
                item["checkboxes"] = json.loads(item.pop("checkboxes_json", "[]") or "[]")
            except Exception:
                item["checkboxes"] = []
            try:
                item["warnings"] = json.loads(item.pop("warnings_json", "[]") or "[]")
            except Exception:
                item["warnings"] = []
            png = str(item.get("rendered_png_path") or "")
            item["has_rendered_png"] = bool(png and Path(png).is_file())
            out.append(item)
        return out

    def count_indexed_pages(self) -> int:
        with self._connect() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM document_pages").fetchone()[0])

    def search_document_pages(
        self,
        *,
        query: str = "",
        case_number: str = "",
        order_id: str = "",
        order_status: str = "",
        category: str = "",
        doc_status: str = "",
        limit: int = 25,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if case_number:
            clauses.append("LOWER(p.case_number) LIKE LOWER(?)")
            params.append(f"%{case_number}%")
        if order_id:
            clauses.append("p.order_id = ?")
            params.append(str(order_id))
        if order_status:
            if "partial" in order_status.lower():
                clauses.append("(o.is_partial_rejection = 1 OR LOWER(o.status) LIKE '%partial%')")
            else:
                clauses.append("LOWER(o.status) LIKE LOWER(?)")
                params.append(f"%{order_status}%")
        if category:
            cat_norm = "your_files" if category.strip().lower() in ("filed", "your_files") else "returned"
            clauses.append("p.category = ?")
            params.append(cat_norm)
        if doc_status:
            clauses.append("LOWER(d.doc_status) LIKE LOWER(?)")
            params.append(f"%{doc_status}%")

        q = (query or "").strip()
        with self._connect() as conn:
            if q:
                # Build safe FTS5 query while preserving explicit OR operators
                if " OR " in q:
                    parts = [re.findall(r"[A-Za-z0-9_.-]+", seg) for seg in q.split(" OR ")]
                    fts_terms = [" ".join(f'"{t}"*' for t in grp) for grp in parts if grp]
                    fts_expr = " OR ".join(fts_terms)
                else:
                    toks = re.findall(r"[A-Za-z0-9_.-]+", q)
                    fts_expr = " ".join(f'"{t}"*' for t in toks)
                if not fts_expr:
                    return []
                where_extra = (" AND " + " AND ".join(clauses)) if clauses else ""
                sql = f"""
                    SELECT p.*, d.doc_status, d.local_path, o.product_id, o.status AS order_status,
                           o.filed_at, o.outcome_date, o.created_at,
                           bm25(document_pages_fts) AS bm25_rank,
                           snippet(document_pages_fts, 8, '«', '»', ' … ', 32) AS snippet
                    FROM document_pages_fts f
                    JOIN document_pages p ON p.id = f.page_row_id
                    JOIN order_documents d ON d.order_id = p.order_id AND d.doc_id = p.doc_id AND d.category = p.category
                    JOIN orders o ON o.order_id = p.order_id
                    WHERE document_pages_fts MATCH ?{where_extra}
                    ORDER BY bm25(document_pages_fts)
                    LIMIT ?
                """
                rows = conn.execute(sql, [fts_expr, *params, int(limit)]).fetchall()
            else:
                where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
                sql = f"""
                    SELECT p.*, d.doc_status, d.local_path, o.product_id, o.status AS order_status,
                           o.filed_at, o.outcome_date, o.created_at,
                           NULL AS bm25_rank,
                           substr(p.text, 1, 320) AS snippet
                    FROM document_pages p
                    JOIN order_documents d ON d.order_id = p.order_id AND d.doc_id = p.doc_id AND d.category = p.category
                    JOIN orders o ON o.order_id = p.order_id
                    {where_sql}
                    ORDER BY o.created_at DESC, CAST(p.order_id AS INTEGER) DESC, p.page_number ASC
                    LIMIT ?
                """
                rows = conn.execute(sql, [*params, int(limit)]).fetchall()

        out: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            try:
                item["checkboxes"] = json.loads(item.pop("checkboxes_json", "[]") or "[]")
            except Exception:
                item["checkboxes"] = []
            try:
                item["warnings"] = json.loads(item.pop("warnings_json", "[]") or "[]")
            except Exception:
                item["warnings"] = []
            out.append(item)
        return out

    def record_eserve_recipients(
        self,
        order_id: str,
        recipients: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Record eServe recipients and return any newly observed Retrieved/Viewed events."""
        now = _now_iso()
        new_opens: list[dict[str, Any]] = []
        with self._connect() as conn:
            for r in recipients:
                email = str(r.get("email") or "").strip()
                if not email:
                    continue
                sent = str(r.get("notification_sent_at") or "")
                ret = str(r.get("retrieved_at") or "")
                viewed = str(r.get("viewed_at") or "")
                prev = conn.execute(
                    "SELECT retrieved_at, viewed_at FROM eserve_events WHERE order_id=? AND recipient_email=?",
                    (str(order_id), email),
                ).fetchone()
                if prev is not None:
                    if (ret and not prev["retrieved_at"]) or (viewed and not prev["viewed_at"]):
                        new_opens.append(
                            {
                                "order_id": str(order_id),
                                "recipient_email": email,
                                "retrieved_at": ret,
                                "viewed_at": viewed,
                            }
                        )
                conn.execute(
                    """
                    INSERT INTO eserve_events
                    (order_id, recipient_email, notification_sent_at, retrieved_at, viewed_at, last_observed_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(order_id, recipient_email) DO UPDATE SET
                        notification_sent_at = COALESCE(NULLIF(excluded.notification_sent_at, ''), eserve_events.notification_sent_at),
                        retrieved_at = COALESCE(NULLIF(excluded.retrieved_at, ''), eserve_events.retrieved_at),
                        viewed_at = COALESCE(NULLIF(excluded.viewed_at, ''), eserve_events.viewed_at),
                        last_observed_at = excluded.last_observed_at
                    """,
                    (str(order_id), email, sent, ret, viewed, now),
                )
        return new_opens

    def upsert_matter(self, matter: dict[str, Any], *, account_alias: str = "default") -> None:
        mid = str(matter.get("matterId") or matter.get("matter_id") or "")
        if not mid:
            return
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO matters
                (matter_id, account_alias, matter_number, case_number, case_name, court_name, status, last_order_date_utc, raw_json, last_synced_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(matter_id) DO UPDATE SET
                    matter_number = excluded.matter_number,
                    case_number = excluded.case_number,
                    case_name = excluded.case_name,
                    court_name = excluded.court_name,
                    status = excluded.status,
                    last_order_date_utc = excluded.last_order_date_utc,
                    raw_json = excluded.raw_json,
                    last_synced_at = excluded.last_synced_at
                """,
                (
                    mid,
                    account_alias,
                    str(matter.get("matterNumber") or ""),
                    str(matter.get("caseNumber") or ""),
                    str(matter.get("caseName") or ""),
                    str(matter.get("courtName") or ""),
                    str(matter.get("status") or ""),
                    str(matter.get("lastOrderDateUtc") or ""),
                    json.dumps(matter, default=str),
                    _now_iso(),
                ),
            )

    def record_watch_event(
        self,
        *,
        event_type: str,
        summary: str,
        severity: str = "info",
        rule_id: str = "",
        order_id: str = "",
        case_number: str = "",
        details: dict[str, Any] | None = None,
    ) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO watch_events (rule_id, event_type, severity, order_id, case_number, summary, details_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rule_id,
                    event_type,
                    severity,
                    str(order_id),
                    case_number,
                    summary,
                    json.dumps(details or {}, default=str),
                    _now_iso(),
                ),
            )
            return int(cur.lastrowid or 0)

    def _refresh_fts_row(self, conn: sqlite3.Connection, order_id: str) -> None:
        row = conn.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
        if row is None:
            return
        docs = conn.execute(
            "SELECT title, filename FROM order_documents WHERE order_id = ?",
            (order_id,),
        ).fetchall()
        doc_titles = " ".join(
            filter(None, [*(d["title"] for d in docs), *(d["filename"] for d in docs)])
        )
        conn.execute("DELETE FROM docket_fts WHERE order_id = ?", (order_id,))
        conn.execute(
            """
            INSERT INTO docket_fts (
                order_id, case_number, case_title, court, product_type, status,
                party_served, matter_billing_code, message_from_court_clerk,
                message_from_one_legal, document_titles
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                order_id,
                row["case_number"] or "",
                row["case_title"] or "",
                row["court"] or "",
                row["product_type"] or "",
                row["status"] or "",
                row["party_served"] or "",
                row["matter_billing_code"] or "",
                row["message_from_court_clerk"] or "",
                row["message_from_one_legal"] or "",
                doc_titles,
            ),
        )

    # --- Queries ---

    def _enrich_order_dict(self, conn: sqlite3.Connection, d: dict[str, Any]) -> dict[str, Any]:
        oid = str(d.get("order_id") or "")
        docs = [
            dict(r)
            for r in conn.execute(
                "SELECT doc_id, category, title, filename, doc_status, local_path, sha256, size_bytes, downloaded_at, "
                "markdown_path, manifest_path, markdown_sha256, page_count, stamp_summary, checkbox_count, checked_count, "
                "converter_engine, converted_at, form_codes, summary_text, summary_source, clerk_reject_reason "
                "FROM order_documents WHERE order_id = ? ORDER BY category, id",
                (oid,),
            ).fetchall()
        ]
        for x in docs:
            fc = str(x.get("form_codes") or "")
            x["form_codes_list"] = [c for c in fc.split(",") if c]
        filed_docs = [x for x in docs if x.get("category") == "your_files"]
        returned_docs = [x for x in docs if x.get("category") != "your_files"]

        try:
            d["efm_reject_reasons"] = json.loads(d.pop("efm_reject_reasons_json", "[]") or "[]")
        except Exception:
            d["efm_reject_reasons"] = []
        try:
            d["efm_doc_notes"] = json.loads(d.pop("efm_doc_notes_json", "[]") or "[]")
        except Exception:
            d["efm_doc_notes"] = []
        d["has_efm_note"] = bool(
            (d.get("efm_clerk_comments") or "").strip() or d["efm_reject_reasons"]
        )

        st = str(d.get("status") or "")
        st_l = st.lower()
        is_partial = bool(d.get("is_partial_rejection")) or ("partial" in st_l)
        if not is_partial:
            doc_statuses = {str(x.get("doc_status") or "").lower() for x in docs}
            if "accepted" in doc_statuses and "rejected" in doc_statuses:
                is_partial = True

        if is_partial:
            outcome_label = "Partially Rejected"
        elif "reject" in st_l:
            outcome_label = "Rejected"
        elif "accept" in st_l:
            outcome_label = "Accepted"
        elif "complete" in st_l:
            outcome_label = "Completed / Accepted"
        elif "cancel" in st_l:
            outcome_label = "Canceled"
        elif "fail" in st_l:
            outcome_label = "Serve Failed"
        else:
            outcome_label = "In Progress"

        filed_at = d.get("filed_at") or d.get("created_at") or ""
        outcome_date = d.get("outcome_date") or (
            d.get("last_updated_at") or ""
            if outcome_label != "In Progress"
            else ""
        )
        d["filed_at"] = filed_at
        d["outcome_date"] = outcome_date
        d["outcome_label"] = outcome_label
        d["is_partial_rejection"] = is_partial
        d["filed_documents"] = filed_docs
        d["returned_documents"] = returned_docs
        return d

    def list_orders(
        self,
        *,
        account_alias: str = "",
        status: str = "",
        order_type: str = "",
        case_number: str = "",
        matter_billing_code: str = "",
        limit: int = 50,
        include_documents: bool = True,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if account_alias:
            clauses.append("account_alias = ?")
            params.append(account_alias)
        if status:
            if "partial" in status.lower():
                clauses.append("(is_partial_rejection = 1 OR LOWER(status) LIKE '%partial%')")
            else:
                clauses.append("LOWER(status) = LOWER(?)")
                params.append(status)
        if order_type:
            clauses.append("LOWER(product_type) LIKE LOWER(?)")
            params.append(f"%{order_type}%")
        if case_number:
            clauses.append("LOWER(case_number) LIKE LOWER(?)")
            params.append(f"%{case_number}%")
        if matter_billing_code:
            clauses.append("LOWER(matter_billing_code) LIKE LOWER(?)")
            params.append(f"%{matter_billing_code}%")
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        sql = f"SELECT * FROM orders {where} ORDER BY created_at DESC, CAST(order_id AS INTEGER) DESC LIMIT ?"
        params.append(int(limit))
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d.pop("raw_json", None)
                if include_documents:
                    d = self._enrich_order_dict(conn, d)
                out.append(d)
            return out

    def get_order_bundle(self, order_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM orders WHERE order_id = ?", (str(order_id),)).fetchone()
            if row is None:
                return None
            d = dict(row)
            d.pop("raw_json", None)
            d["status_history"] = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM order_status_history WHERE order_id = ? ORDER BY observed_at ASC",
                    (str(order_id),),
                ).fetchall()
            ]
            d["documents"] = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM order_documents WHERE order_id = ? ORDER BY category, id",
                    (str(order_id),),
                ).fetchall()
            ]
            d["eserve_events"] = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM eserve_events WHERE order_id = ? ORDER BY recipient_email",
                    (str(order_id),),
                ).fetchall()
            ]
            return d

    def search_fts(self, query: str, *, limit: int = 25) -> list[dict[str, Any]]:
        tokens = re.findall(r"[A-Za-z0-9_.-]+", query or "")
        if not tokens:
            return []
        fts_query = " ".join(f'"{t}"*' for t in tokens)
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT o.*
                FROM docket_fts f
                JOIN orders o ON o.order_id = f.order_id
                WHERE docket_fts MATCH ?
                ORDER BY bm25(docket_fts)
                LIMIT ?
                """,
                (fts_query, int(limit)),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d.pop("raw_json", None)
                out.append(d)
            return out

    def list_matters(self, *, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM matters ORDER BY last_synced_at DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d.pop("raw_json", None)
                out.append(d)
            return out

    def list_watch_events(self, *, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM watch_events ORDER BY id DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
            return [dict(r) for r in rows]

    def stats(self) -> dict[str, Any]:
        with self._connect() as conn:
            total_orders = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
            total_docs = conn.execute("SELECT COUNT(*) FROM order_documents").fetchone()[0]
            downloaded_docs = conn.execute(
                "SELECT COUNT(*) FROM order_documents WHERE IFNULL(local_path, '') != ''"
            ).fetchone()[0]
            converted_docs = conn.execute(
                "SELECT COUNT(*) FROM order_documents WHERE IFNULL(markdown_path, '') != ''"
            ).fetchone()[0]
            indexed_pages = conn.execute("SELECT COUNT(*) FROM document_pages").fetchone()[0]
            total_matters = conn.execute("SELECT COUNT(*) FROM matters").fetchone()[0]
            by_status = {
                r["status"] or "Unknown": r["cnt"]
                for r in conn.execute(
                    "SELECT status, COUNT(*) AS cnt FROM orders GROUP BY status ORDER BY cnt DESC"
                ).fetchall()
            }
            by_type = {
                r["product_type"] or "Unknown": r["cnt"]
                for r in conn.execute(
                    "SELECT product_type, COUNT(*) AS cnt FROM orders GROUP BY product_type ORDER BY cnt DESC"
                ).fetchall()
            }
        return {
            "vault_dir": str(self.vault_dir),
            "db_path": str(self.db_path),
            "total_orders": total_orders,
            "total_documents_indexed": total_docs,
            "downloaded_documents": downloaded_docs,
            "converted_documents": converted_docs,
            "total_pages_indexed": indexed_pages,
            "total_matters": total_matters,
            "orders_by_status": by_status,
            "orders_by_type": by_type,
        }

    def export_docket(
        self,
        *,
        fmt: str = "markdown",
        case_number: str = "",
        status: str = "",
        output_dir: Path | None = None,
    ) -> dict[str, Any]:
        """Export local docket & SHA-256 document manifest to Markdown, CSV, or JSON."""
        out_root = Path(output_dir or DEFAULT_EXPORTS_DIR)
        out_root.mkdir(parents=True, exist_ok=True)
        orders = self.list_orders(case_number=case_number, status=status, limit=5000)
        ts = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d_%H%M%S")
        tag = _safe_slug(case_number or status or "all_orders")
        fmt_l = fmt.strip().lower()

        if fmt_l == "json":
            path = out_root / f"onelegal_docket_{tag}_{ts}.json"
            bundles = [self.get_order_bundle(o["order_id"]) for o in orders]
            path.write_text(json.dumps({"exported_at": _now_iso(), "orders": bundles}, indent=2), encoding="utf-8")
        elif fmt_l == "csv":
            path = out_root / f"onelegal_docket_{tag}_{ts}.csv"
            cols = [
                "order_id",
                "product_type",
                "status",
                "is_partial_rejection",
                "filed_at",
                "outcome_label",
                "outcome_date",
                "case_number",
                "case_title",
                "court",
                "court_transaction_number",
                "filed_documents",
                "returned_documents",
                "matter_billing_code",
                "party_served",
                "message_from_court_clerk",
            ]
            with path.open("w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=cols)
                writer.writeheader()
                for o in orders:
                    row_out = {c: o.get(c, "") for c in cols}
                    row_out["filed_documents"] = "; ".join(
                        f"{d.get('title') or d.get('filename') or d.get('doc_id')}"
                        + (f" [{d['doc_status']}]" if d.get("doc_status") else "")
                        for d in (o.get("filed_documents") or [])
                    )
                    row_out["returned_documents"] = "; ".join(
                        f"{d.get('title') or d.get('filename') or d.get('doc_id')}"
                        + (f" [{d['doc_status']}]" if d.get("doc_status") else "")
                        for d in (o.get("returned_documents") or [])
                    )
                    writer.writerow(row_out)
        else:
            path = out_root / f"onelegal_docket_{tag}_{ts}.md"
            lines = [
                f"# One Legal Court Docket Report ({tag})",
                f"_Exported: {_now_iso()} · Total Orders: {len(orders)}_",
                "",
                "| Order # | Type | Status | Date Filed | Outcome Date | Case # & Court | Filed Docs | Returned Docs | Clerk / One Legal Note |",
                "|---|---|---|---|---|---|---|---|---|",
            ]
            for o in orders:
                note = (o.get("message_from_court_clerk") or o.get("message_from_one_legal") or "").replace("|", "/").replace("\n", " ")[:140]
                filed_txt = ", ".join(
                    (d.get("title") or d.get("filename") or d.get("doc_id") or "").replace("|", "/")
                    for d in (o.get("filed_documents") or [])
                ) or "—"
                ret_txt = ", ".join(
                    (d.get("title") or d.get("filename") or d.get("doc_id") or "").replace("|", "/")
                    for d in (o.get("returned_documents") or [])
                ) or "—"
                out_str = f"{o.get('outcome_label', '')}: {o.get('outcome_date', '')}".strip(": ") if o.get("outcome_date") else "—"
                lines.append(
                    f"| `{o['order_id']}` | {o.get('product_type','')} | **{o.get('status','')}** | "
                    f"{o.get('filed_at') or '—'} | {out_str} | `{o.get('case_number','')}` · {o.get('court','')} | "
                    f"{filed_txt} | {ret_txt} | {note} |"
                )
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")

        return {
            "path": str(path),
            "format": fmt_l,
            "order_count": len(orders),
        }
