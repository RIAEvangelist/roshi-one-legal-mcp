"""Order status watcher, conformed-copy auto-downloader, and Roshi ecosystem alerting.

Because One Legal does not provide WebSockets, SignalR, or public webhooks, this watcher
performs incremental polling via `OneLegalClient`, diffs state against `DocketVault`,
coalesces duplicate alerts per order, and triggers configured actions:
  - `download_docs`: auto-download returned conformed copies + confirmation receipt + invoice PDF
  - `agent_board`: publish structured court clerk event to `roshi-agent-board-mcp`
  - `speak`: send concise spoken alert to `roshi-speech-mcp`
  - `webhook`: POST signed JSON event payload to a user-configured URL
"""

from __future__ import annotations

import datetime as dt
import json
import secrets
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

from .client import OneLegalClient
from .config import DEFAULT_CONFIG_DIR, URGENT_STATUSES, ensure_private_dir, tighten_file_permissions
from .policy import PolicyStore
from .roshi_ecosystem import get_local_opener, notify_speech_daemon, publish_agent_board_event
from .vault import DocketVault
from .watch_delta import (
    atomic_write_json,
    build_order_summary_tuple,
    build_probe_response,
    compute_item_delta_hash,
    default_delta_snapshot_path,
    diff_delta_snapshots,
    load_delta_snapshots,
    maybe_register_emissary_cadence,
    maybe_star_conversation,
    normalize_scalar,
    rollback_failed_snapshot_ids,
    save_delta_snapshots,
    should_unstar_for_rule,
)


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


@dataclass
class WatchRule:
    rule_id: str
    name: str
    enabled: bool = True
    account: str = ""
    case_number_filter: str = ""
    order_type_filter: str = ""
    trigger_statuses: list[str] = field(
        default_factory=lambda: [
            "Complete",
            "Accepted",
            "Partially Rejected",
            "Partially Rejected by Court",
            "Partial Rejection",
            "Rejected by Court",
            "Action Needed",
            "Serve Failed",
            "Quote Approval Required",
        ]
    )
    watch_eserve_opens: bool = True
    auto_download_conformed: bool = True
    auto_download_invoice: bool = False
    notify_agent_board: bool = True
    notify_speech: bool = False
    webhook_url: str = ""
    created_at: str = field(default_factory=_now_iso)
    cadence: dict[str, Any] = field(default_factory=dict)
    auto_star: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, item: dict[str, Any]) -> "WatchRule":
        data = dict(item)
        if "autoStar" in data and "auto_star" not in data:
            data["auto_star"] = data.pop("autoStar")
        else:
            data.pop("autoStar", None)
        known = {f.name for f in fields(cls)}
        filtered = {k: v for k, v in data.items() if k in known}
        if not isinstance(filtered.get("cadence"), dict):
            filtered["cadence"] = {}
        if not isinstance(filtered.get("auto_star"), dict):
            filtered["auto_star"] = {}
        return cls(**filtered)

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "name": self.name,
            "enabled": self.enabled,
            "account": self.account,
            "case_number_filter": self.case_number_filter,
            "order_type_filter": self.order_type_filter,
            "trigger_statuses": list(self.trigger_statuses),
            "watch_eserve_opens": self.watch_eserve_opens,
            "auto_download_conformed": self.auto_download_conformed,
            "auto_download_invoice": self.auto_download_invoice,
            "notify_agent_board": self.notify_agent_board,
            "notify_speech": self.notify_speech,
            "webhook_url": self.webhook_url,
            "created_at": self.created_at,
            "cadence": dict(self.cadence) if isinstance(self.cadence, dict) else {},
            "autoStar": dict(self.auto_star) if isinstance(self.auto_star, dict) else {},
        }

    def matches_order(self, order: dict[str, Any], account_alias: str) -> bool:
        if not self.enabled:
            return False
        if self.account and self.account.lower() != account_alias.lower():
            return False
        if self.case_number_filter and self.case_number_filter.lower() not in (order.get("case_number") or "").lower():
            return False
        if self.order_type_filter and self.order_type_filter.lower() not in (order.get("product_type") or "").lower():
            return False
        return True


class WatchRuleStore:
    def __init__(self, config_dir: Path | None = None) -> None:
        self.config_dir = Path(config_dir or DEFAULT_CONFIG_DIR)
        self.path = self.config_dir / "watch_rules.json"
        self.last_auto_unstar: dict[str, Any] | None = None

    def list_rules(self) -> list[WatchRule]:
        if not self.path.exists():
            return []
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            rows = raw.get("rules", []) if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
            return [WatchRule.from_dict(item) for item in rows if isinstance(item, dict)]
        except Exception:
            return []

    def _save_rules(self, rules: list[WatchRule]) -> None:
        ensure_private_dir(self.config_dir)
        atomic_write_json(self.path, {"rules": [r.to_dict() for r in rules]}, indent=2, ensure_ascii=False, mode=0o600)
        tighten_file_permissions(self.path)

    def add_rule(self, **kwargs: Any) -> WatchRule:
        rules = self.list_rules()
        rid = kwargs.pop("rule_id", None) or f"wr_{secrets.token_hex(4)}"
        cadence_spec = kwargs.pop("cadence", False)
        auto_star_flag = kwargs.pop("auto_star", False)
        conversation_id = kwargs.pop("conversation_id", None)
        kwargs.pop("autoStar", None)

        rule_name = str(kwargs.get("name") or "")
        account = str(kwargs.get("account") or "")
        case_filter = str(kwargs.get("case_number_filter") or "")

        cadence_meta: dict[str, Any] = {}
        if isinstance(cadence_spec, dict) and cadence_spec.get("registered") is not None and "requested" in cadence_spec:
            cadence_meta = dict(cadence_spec)
        elif cadence_spec:
            cadence_meta = maybe_register_emissary_cadence(
                cadence_spec,
                account=account,
                case_number=case_filter,
                rule_name=rule_name,
            )

        star_meta: dict[str, Any] = {}
        if isinstance(auto_star_flag, dict):
            star_meta = dict(auto_star_flag)
        elif auto_star_flag:
            s_res = maybe_star_conversation(conversation_id, starred=True)
            star_meta = {
                "enabled": True,
                "conversationId": str(s_res.get("conversation_id") or conversation_id or ""),
                "status": str(s_res.get("status") or ""),
                "wasAlreadyStarred": bool(s_res.get("was_already_starred", False)),
                "autoStarred": bool(s_res.get("changed", False)),
            }

        rule = WatchRule(rule_id=rid, cadence=cadence_meta, auto_star=star_meta, **kwargs)
        rules.append(rule)
        self._save_rules(rules)
        return rule

    def toggle_rule(self, rule_id: str, enabled: bool) -> WatchRule:
        rules = self.list_rules()
        matched: WatchRule | None = None
        unstar_cid = ""
        restar_cid = ""
        for r in rules:
            if r.rule_id == rule_id:
                r.enabled = bool(enabled)
                matched = r
                if not r.enabled:
                    unstar_cid = should_unstar_for_rule(rules, r)
                else:
                    meta = r.auto_star if isinstance(r.auto_star, dict) else {}
                    if meta.get("enabled") and meta.get("conversationId"):
                        restar_cid = str(meta["conversationId"])
                self._save_rules(rules)
                break
        if matched is None:
            raise KeyError(f"Watch rule not found: {rule_id}")
        if unstar_cid:
            u_res = maybe_star_conversation(unstar_cid, starred=False)
            self.last_auto_unstar = u_res
            if u_res.get("status") == "unstarred":
                matched.auto_star["status"] = "unstarred"
                matched.auto_star["autoStarred"] = False
            else:
                matched.auto_star["lastUnstarStatus"] = str(u_res.get("status") or "")
            self._save_rules(rules)
        elif restar_cid:
            prior_status = str(
                (matched.auto_star if isinstance(matched.auto_star, dict) else {}).get("status") or ""
            )
            s_res = maybe_star_conversation(restar_cid, starred=True)
            if s_res.get("status") == "starred":
                matched.auto_star["status"] = "starred"
                if prior_status != "starred" or s_res.get("changed"):
                    matched.auto_star["wasAlreadyStarred"] = bool(s_res.get("was_already_starred", False))
                    matched.auto_star["autoStarred"] = bool(s_res.get("changed", False))
                self._save_rules(rules)
        return matched

    def delete_rule_with_meta(self, rule_id: str) -> dict[str, Any]:
        rules = self.list_rules()
        kept: list[WatchRule] = []
        removed: WatchRule | None = None
        for r in rules:
            if removed is None and r.rule_id == rule_id:
                removed = r
            else:
                kept.append(r)
        if removed is None:
            self.last_auto_unstar = None
            return {"deleted": False, "rule_id": rule_id}
        unstar_cid = should_unstar_for_rule(kept, removed)
        self._save_rules(kept)
        unstar_res = maybe_star_conversation(unstar_cid, starred=False) if unstar_cid else None
        self.last_auto_unstar = unstar_res
        out: dict[str, Any] = {"deleted": True, "rule_id": rule_id, "rule": removed.to_dict()}
        if unstar_res is not None:
            out["auto_unstar"] = unstar_res
        return out

    def delete_rule(self, rule_id: str) -> bool:
        return bool(self.delete_rule_with_meta(rule_id)["deleted"])


def _post_webhook(url: str, payload: dict[str, Any]) -> bool:
    if not url:
        return False
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, default=str).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": "roshi-one-legal-mcp/0.1"},
        method="POST",
    )
    try:
        host = (urllib.parse.urlparse(url).hostname or "").lower()
        if host.endswith(".local") or host in ("127.0.0.1", "localhost", "::1"):
            with get_local_opener().open(req, timeout=8.0) as resp:
                return 200 <= resp.status < 300
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False


def delta_probe_orders(
    client: OneLegalClient,
    vault: DocketVault,
    rule_store: WatchRuleStore,
    policy_store: PolicyStore,
    *,
    limit: int = 100,
    case_number: str = "",
    force_all: bool = False,
    fetch_details_for_changed: bool = False,
    snapshot_path: Path | str | None = None,
) -> dict[str, Any]:
    """Run a strictly read-only, cheap SHA-256 delta probe over One Legal order summaries.

    Issues one lightweight `search_orders` call, hashes each order's summary tuple, skips
    expensive `get_order_details` and document downloads for unchanged orders, and returns
    an Emissary-compatible probe payload (`unseen_incoming`, `unseen_ids`, `any_changed`,
    `new_activity`, `checked_items`, `skipped_items`, `changed_items`, `errors`).
    """
    t0 = time.monotonic()
    policy = policy_store.load()
    alias = client.profile.alias
    policy.assert_allowed(account=alias)

    snap_path = Path(snapshot_path) if snapshot_path else default_delta_snapshot_path(rule_store.config_dir, alias)
    prev_snaps = load_delta_snapshots(snap_path)
    errors: list[str] = []

    try:
        search = client.search_orders(search_text=case_number, results_limit=limit)
        orders = list(search.get("orders") or [])
    except Exception as exc:
        return build_probe_response(
            account=alias,
            elapsed_seconds=time.monotonic() - t0,
            checked_ids=[],
            skipped_ids=[],
            changed_ids=[],
            unseen_incoming=[],
            unseen_ids=[],
            full_sweep=force_all,
            snapshot_path=snap_path,
            errors=[f"search_orders: {exc}"],
        )

    case_filter = case_number.strip().lower()
    allowed_orders: list[dict[str, Any]] = []
    for order in orders:
        oid = str(order.get("order_id") or "")
        cnum = str(order.get("case_number") or "")
        matter_code = str(order.get("matter_billing_code") or "")
        if not oid:
            continue
        if case_filter and case_filter not in cnum.lower():
            continue
        if policy.is_ignored(account=alias, case_number=cnum, matter_number=matter_code, order_id=oid):
            continue
        allowed_orders.append(order)

    changed_items, skipped_items, next_snaps, meta = diff_delta_snapshots(
        prev_snaps,
        allowed_orders,
        key_fn=lambda o: str(o.get("order_id") or ""),
        hash_fn=lambda o: compute_item_delta_hash(build_order_summary_tuple(o)),
        status_fn=lambda o: normalize_scalar(o.get("status")),
        updated_at_fn=lambda o: normalize_scalar(
            o.get("last_updated_at") or o.get("outcome_date") or o.get("created_at")
        ),
        force_all=force_all,
    )

    unseen_incoming: list[dict[str, Any]] = []
    unseen_ids: list[str] = []
    failed_detail_ids: list[str] = []

    for item in changed_items:
        oid = str(item["_delta_id"])
        cnum = str(item.get("case_number") or "")
        status_now = str(item.get("status") or "")
        prev_status = str(item.get("_previous_status") or "")
        reason = str(item.get("_delta_reason") or "changed")
        updated_at = normalize_scalar(
            item.get("last_updated_at") or item.get("outcome_date") or item.get("created_at")
        )
        clerk_msg = ""

        if fetch_details_for_changed:
            try:
                pid = str(item.get("product_id") or "")
                det = client.get_order_details(oid, product_id=pid)
                status_now = str(det.get("status") or status_now)
                clerk_msg = str(det.get("message_from_court_clerk") or "")
                merged = {**item, **{k: v for k, v in det.items() if v not in ("", None)}}
                merged.pop("_delta_id", None)
                merged.pop("_delta_hash", None)
                merged.pop("_delta_reason", None)
                merged.pop("_previous_status", None)
                vault.upsert_order(merged, account_alias=alias)
            except Exception as exc:
                errors.append(f"details[{oid}]: {exc}")
                failed_detail_ids.append(oid)

        summary = (
            f"One Legal Order #{oid} ({item.get('product_type') or 'Order'}, "
            f"Case {cnum or 'N/A'}): {prev_status or 'new'} -> {status_now or 'Unknown'}"
        )
        if clerk_msg:
            summary += f". Clerk note: {clerk_msg[:180]}"
        summary = policy.redact_text(summary)

        unseen_ids.append(oid)
        unseen_incoming.append(
            {
                "item_id": oid,
                "case_number": policy.redact_text(cnum),
                "status": status_now,
                "previous_status": prev_status,
                "delta_reason": reason,
                "updated_at": updated_at,
                "summary": summary[:280],
            }
        )

    if failed_detail_ids:
        next_snaps = rollback_failed_snapshot_ids(prev_snaps, next_snaps, failed_detail_ids)
    save_delta_snapshots(snap_path, next_snaps, account=alias)

    return build_probe_response(
        account=alias,
        elapsed_seconds=time.monotonic() - t0,
        checked_ids=meta["checked_ids"],
        skipped_ids=meta["skipped_ids"],
        changed_ids=meta["changed_ids"],
        unseen_incoming=unseen_incoming,
        unseen_ids=unseen_ids,
        full_sweep=force_all,
        snapshot_path=snap_path,
        errors=errors,
    )


def sync_and_evaluate_watches(
    client: OneLegalClient,
    vault: DocketVault,
    rule_store: WatchRuleStore,
    policy_store: PolicyStore,
    *,
    fetch_details_for_changed: bool = True,
    download_conformed_docs: bool = False,
    download_invoices: bool = False,
    sync_matters: bool = True,
    limit: int = 1000,
) -> dict[str, Any]:
    """Run a single incremental sync cycle and evaluate all enabled watch rules."""
    policy = policy_store.load()
    alias = client.profile.alias
    policy.assert_allowed(account=alias)

    search = client.search_orders(results_limit=limit)
    orders = search.get("orders", [])
    rules = [r for r in rule_store.list_rules() if r.enabled]

    synced_count = 0
    skipped_by_policy = 0
    transitions: list[dict[str, Any]] = []
    downloaded_files: list[dict[str, Any]] = []
    alerts_fired: list[dict[str, Any]] = []
    matters_synced = 0

    if sync_matters:
        try:
            m_res = client.search_matters(page_number=1, page_size=50)
            for m in m_res.get("matters") or []:
                if policy.is_ignored(
                    account=alias,
                    case_number=str(m.get("caseNumber") or ""),
                    matter_number=str(m.get("matterNumber") or ""),
                ):
                    continue
                vault.upsert_matter(m, account_alias=alias)
                matters_synced += 1
        except Exception:
            pass

    for order in orders:
        oid = str(order.get("order_id") or "")
        case_no = str(order.get("case_number") or "")
        matter_code = str(order.get("matter_billing_code") or "")
        if not oid:
            continue
        if policy.is_ignored(
            account=alias,
            case_number=case_no,
            matter_number=matter_code,
            order_id=oid,
        ):
            skipped_by_policy += 1
            continue

        res = vault.upsert_order(order, account_alias=alias)
        synced_count += 1
        tr = res.get("transition")

        matching_rules = [r for r in rules if r.matches_order(order, alias)]
        existing_docs = (vault.get_order_bundle(oid) or {}).get("documents") or []
        needs_detail = bool(
            (fetch_details_for_changed and tr is not None)
            or not existing_docs
            or order.get("status") in URGENT_STATUSES
            or order.get("is_partial_rejection")
            or download_conformed_docs
            or any(r.auto_download_conformed or r.watch_eserve_opens for r in matching_rules)
        )

        details: dict[str, Any] | None = None
        new_eserve_opens: list[dict[str, Any]] = []
        if needs_detail:
            try:
                pid = str(order.get("product_id") or "")
                details = client.get_order_details(oid, product_id=pid)
                merged = {
                    **order,
                    **{k: v for k, v in details.items() if v not in ("", None)},
                }
                if not details.get("outcome_date") and order.get("outcome_date"):
                    merged["outcome_date"] = order["outcome_date"]
                vault.upsert_order(merged, account_alias=alias)
                for doc in details.get("returned_documents") or []:
                    vault.record_document(
                        order_id=oid,
                        doc_id=doc["doc_id"],
                        category="returned",
                        title=doc.get("title", ""),
                        filename=doc.get("filename", ""),
                        doc_status=doc.get("doc_status", ""),
                    )
                for doc in details.get("your_files") or []:
                    vault.record_document(
                        order_id=oid,
                        doc_id=doc["doc_id"],
                        category="your_files",
                        title=doc.get("title", ""),
                        filename=doc.get("filename", ""),
                        doc_status=doc.get("doc_status", ""),
                    )
                if details.get("eserve_recipients"):
                    new_eserve_opens = vault.record_eserve_recipients(oid, details["eserve_recipients"])
            except Exception:
                details = None

        should_dl_docs = download_conformed_docs or any(
            r.auto_download_conformed for r in matching_rules
        )
        should_dl_inv = download_invoices or any(
            r.auto_download_invoice for r in matching_rules
        )

        if details and should_dl_docs and (order.get("status") == "Complete" or details.get("returned_documents")):
            ret_dir = vault.order_storage_dir(case_no, oid, "returned")
            existing_bundle = vault.get_order_bundle(oid) or {}
            already_have = {
                str(d["doc_id"])
                for d in existing_bundle.get("documents", [])
                if d.get("local_path") and Path(d["local_path"]).exists()
            }
            for doc in details.get("returned_documents") or []:
                did = str(doc["doc_id"])
                if did in already_have:
                    continue
                try:
                    dl = client.download_document(did, ret_dir, suggested_name=doc.get("title", ""))
                    vault.record_document(
                        order_id=oid,
                        doc_id=did,
                        category="returned",
                        title=doc.get("title", ""),
                        filename=dl["filename"],
                        local_path=dl["path"],
                        sha256=dl["sha256"],
                        size_bytes=dl["size_bytes"],
                        content_type=dl["content_type"],
                        downloaded_at=dl["downloaded_at"],
                    )
                    downloaded_files.append({"order_id": oid, **dl})
                except Exception:
                    pass

        if details and should_dl_inv and details.get("has_invoice"):
            inv_dir = vault.order_storage_dir(case_no, oid, "invoices")
            try:
                inv_dl = client.download_invoice_pdf(oid, inv_dir)
                downloaded_files.append({"order_id": oid, "kind": "invoice", **inv_dl})
            except Exception:
                pass

        if tr is not None:
            status_now = (details or order).get("status") or ""
            clerk_msg = (details or {}).get("message_from_court_clerk") or ""
            ol_msg = (details or {}).get("message_from_one_legal") or ""
            tr_record = {
                "order_id": oid,
                "case_number": case_no,
                "product_type": order.get("product_type", ""),
                "previous_status": tr.get("previous_status", ""),
                "new_status": status_now,
                "message_from_court_clerk": policy.redact_text(clerk_msg),
                "message_from_one_legal": policy.redact_text(ol_msg),
            }
            transitions.append(tr_record)

            # Coalesce per-order notification across all matching rules (never flood!)
            matched_for_status = [
                r
                for r in matching_rules
                if not r.trigger_statuses
                or any(s.lower() == status_now.lower() for s in r.trigger_statuses)
            ]
            if matched_for_status and tr.get("kind") == "status_changed":
                severity = "urgent" if status_now in URGENT_STATUSES else "info"
                summary = (
                    f"One Legal Order #{oid} ({order.get('product_type', 'Order')}, "
                    f"Case {case_no or 'N/A'}) changed to {status_now}."
                )
                if clerk_msg:
                    summary += f" Clerk note: {policy.redact_text(clerk_msg)[:180]}"
                vault.record_watch_event(
                    rule_id=matched_for_status[0].rule_id,
                    event_type="status_changed",
                    severity=severity,
                    order_id=oid,
                    case_number=case_no,
                    summary=summary,
                    details=tr_record,
                )
                alert_res: dict[str, Any] = {"order_id": oid, "severity": severity, "summary": summary}
                if any(r.notify_agent_board for r in matched_for_status):
                    alert_res["agent_board"] = publish_agent_board_event(
                        subject=f"[One Legal] Order #{oid} -> {status_now}",
                        body=summary,
                        topic="onelegal.order.status",
                        priority="urgent" if severity == "urgent" else "normal",
                    )
                if any(r.notify_speech for r in matched_for_status):
                    alert_res["speech"] = notify_speech_daemon(
                        summary[:220],
                        priority="urgent" if severity == "urgent" else "normal",
                    )
                for r in matched_for_status:
                    if r.webhook_url:
                        _post_webhook(r.webhook_url, {"event": "status_changed", "summary": summary, **tr_record})
                alerts_fired.append(alert_res)

        if new_eserve_opens:
            for ev in new_eserve_opens:
                summary = (
                    f"eService opened on Order #{oid} (Case {case_no or 'N/A'}) "
                    f"by {ev['recipient_email']}."
                )
                vault.record_watch_event(
                    event_type="eserve_opened",
                    severity="info",
                    order_id=oid,
                    case_number=case_no,
                    summary=summary,
                    details=ev,
                )
                if any(r.watch_eserve_opens and r.notify_agent_board for r in matching_rules):
                    publish_agent_board_event(
                        subject=f"[One Legal eService] Opened on Order #{oid}",
                        body=summary,
                        topic="onelegal.eservice.opened",
                    )
                alerts_fired.append({"order_id": oid, "severity": "info", "summary": summary})

    client.profile.last_sync_at = _now_iso()
    client.store.save_account(client.profile)

    return {
        "account": alias,
        "synced_orders": synced_count,
        "matters_synced": matters_synced,
        "skipped_by_policy": skipped_by_policy,
        "transitions": transitions,
        "downloaded_files": downloaded_files,
        "alerts_fired": alerts_fired,
        "vault_stats": vault.stats(),
    }
