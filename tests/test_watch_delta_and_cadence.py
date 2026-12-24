"""Zero-PII unit tests for One Legal cheap delta probing, Emissary cadence & auto_star."""

from __future__ import annotations

import inspect
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from one_legal_mcp import roshi_ecosystem as eco
from one_legal_mcp import server as mcp_server
from one_legal_mcp import watch_delta
from one_legal_mcp.cli import build_parser
from one_legal_mcp.policy import PolicyStore
from one_legal_mcp.vault import DocketVault
from one_legal_mcp.watcher import WatchRuleStore, delta_probe_orders


class _FakeOneLegalClient:
    def __init__(self, orders: list[dict[str, Any]], details_map: dict[str, dict[str, Any]] | None = None, *, fail_list: bool = False, fail_detail_ids: set[str] | None = None) -> None:
        self.profile = SimpleNamespace(alias="default")
        self.orders = orders
        self.details_map = details_map or {}
        self.fail_list = fail_list
        self.fail_detail_ids = fail_detail_ids or set()
        self.list_calls = 0
        self.detail_calls: list[str] = []

    def search_orders(self, **kwargs: Any) -> dict[str, Any]:
        self.list_calls += 1
        if self.fail_list:
            raise RuntimeError("portal temporarily unavailable")
        return {"orders": list(self.orders)}

    def get_order_details(self, order_id: str, *, product_id: str = "") -> dict[str, Any]:
        self.detail_calls.append(order_id)
        if order_id in self.fail_detail_ids:
            raise RuntimeError("detail timeout")
        return dict(self.details_map.get(order_id) or {"order_id": order_id, "status": "Complete"})


def test_delta_hash_determinism_and_diffing(tmp_path: Path) -> None:
    o1 = {
        "order_id": "100001",
        "status": "In Progress",
        "sub_status": "Submitted",
        "filing_status": "Pending",
        "last_updated_at": "2026-12-01  09:00 AM",
        "case_number": "26FL000123",
        "has_court_documents": False,
        "attempts": 0,
    }
    o1_ws = dict(o1, last_updated_at="2026-12-01 09:00 AM")
    h1 = watch_delta.compute_item_delta_hash(watch_delta.build_order_summary_tuple(o1))
    h1_ws = watch_delta.compute_item_delta_hash(watch_delta.build_order_summary_tuple(o1_ws))
    assert h1 == h1_ws
    assert len(h1) == 16

    changed, skipped, snaps, meta = watch_delta.diff_delta_snapshots(
        {"OLD-999": {"hash": "deadbeefdeadbeef", "status": "Complete", "updated_at": "2026-11-01"}},
        [o1],
        key_fn=lambda o: str(o["order_id"]),
        hash_fn=lambda o: watch_delta.compute_item_delta_hash(watch_delta.build_order_summary_tuple(o)),
    )
    assert [x["order_id"] for x in changed] == ["100001"]
    assert skipped == []
    assert "OLD-999" in snaps
    assert meta["checked_ids"] == ["100001"]

    changed2, skipped2, _, _ = watch_delta.diff_delta_snapshots(
        snaps,
        [o1_ws],
        key_fn=lambda o: str(o["order_id"]),
        hash_fn=lambda o: watch_delta.compute_item_delta_hash(watch_delta.build_order_summary_tuple(o)),
    )
    assert changed2 == []
    assert [x["order_id"] for x in skipped2] == ["100001"]

    # Doc count change triggers delta even when status stays identical
    o1_docs = dict(o1, has_court_documents=True, raw={"DocumentCount": 2})
    changed3, _, snaps3, _ = watch_delta.diff_delta_snapshots(
        snaps,
        [o1_docs],
        key_fn=lambda o: str(o["order_id"]),
        hash_fn=lambda o: watch_delta.compute_item_delta_hash(watch_delta.build_order_summary_tuple(o)),
    )
    assert [x["order_id"] for x in changed3] == ["100001"]
    assert changed3[0]["_delta_reason"] == "changed"

    # Rollback restores previous hash
    rolled = watch_delta.rollback_failed_snapshot_ids(snaps, snaps3, ["100001"])
    assert rolled["100001"]["hash"] == h1

    # Forced sweep inspects unchanged items
    forced, fskipped, _, fmeta = watch_delta.diff_delta_snapshots(
        snaps,
        [o1_ws],
        key_fn=lambda o: str(o["order_id"]),
        hash_fn=lambda o: watch_delta.compute_item_delta_hash(watch_delta.build_order_summary_tuple(o)),
        force_all=True,
    )
    assert fmeta["full_sweep"] is True
    assert len(forced) == 1 and forced[0]["_delta_reason"] == "forced"
    assert fskipped == []

    # Roundtrip atomic snapshot persistence
    snap_file = tmp_path / "snaps.json"
    watch_delta.save_delta_snapshots(snap_file, snaps, account="default")
    assert watch_delta.load_delta_snapshots(snap_file) == snaps


def test_delta_probe_skips_unchanged_redacts_and_rolls_back(tmp_path: Path) -> None:
    cfg = tmp_path / "cfg"
    vault = DocketVault(vault_dir=tmp_path / "vault")
    pol_store = PolicyStore(config_dir=cfg)
    pol = pol_store.load()
    pol.ignored_case_numbers.append("26FL999999")
    pol_store.save(pol, from_cli=True)
    rule_store = WatchRuleStore(config_dir=cfg)

    orders = [
        {"order_id": "OL-101", "product_id": "P-101", "product_type": "eFiling", "status": "In Progress", "case_number": "26FL000123", "last_updated_at": "2026-12-01 08:00 AM"},
        {"order_id": "OL-102", "product_id": "P-102", "product_type": "eFiling", "status": "Complete", "case_number": "26FL999999", "last_updated_at": "2026-12-01 08:00 AM"},
    ]
    client = _FakeOneLegalClient(orders)
    r1 = delta_probe_orders(client, vault, rule_store, pol_store)
    assert r1["status"] == "ok"
    assert r1["checked_items"] == ["OL-101"]
    assert r1["skipped_items"] == []
    assert r1["changed_items"] == ["OL-101"]
    assert r1["unseen_ids"] == ["OL-101"]
    assert r1["any_changed"] is True
    assert r1["new_activity"] is True
    assert r1["errors"] == []
    assert client.detail_calls == []
    assert "26FL999999" not in json.dumps(r1)

    # Tick 2: unchanged order skipped cleanly
    r2 = delta_probe_orders(client, vault, rule_store, pol_store)
    assert r2["checked_items"] == ["OL-101"]
    assert r2["skipped_items"] == ["OL-101"]
    assert r2["changed_items"] == []
    assert r2["unseen_incoming"] == []
    assert r2["any_changed"] is False
    assert r2["new_activity"] is False
    assert client.detail_calls == []

    # Tick 3: order changes, detail fetch fails -> rolled back & partial/error reported
    orders[0] = dict(orders[0], status="Rejected by Court", last_updated_at="2026-12-01 10:00 AM")
    client_fail = _FakeOneLegalClient(orders, fail_detail_ids={"OL-101"})
    r3 = delta_probe_orders(client_fail, vault, rule_store, pol_store, fetch_details_for_changed=True)
    assert r3["status"] == "partial"
    assert len(r3["errors"]) == 1
    assert client_fail.detail_calls == ["OL-101"]

    # Tick 4: retries OL-101 because tick 3 rolled back its snapshot hash, and redacts clerk SSN
    client_ok = _FakeOneLegalClient(
        orders,
        details_map={"OL-101": {"order_id": "OL-101", "status": "Rejected by Court", "message_from_court_clerk": "Jane Doe SSN 123-45-6789 missing form"}},
    )
    r4 = delta_probe_orders(client_ok, vault, rule_store, pol_store, fetch_details_for_changed=True)
    assert r4["status"] == "ok"
    assert r4["changed_items"] == ["OL-101"]
    assert "123-45-6789" not in r4["unseen_incoming"][0]["summary"]
    assert "[REDACTED-SSN]" in r4["unseen_incoming"][0]["summary"]

    # List failure surfaces error cleanly
    err_res = delta_probe_orders(_FakeOneLegalClient([], fail_list=True), vault, rule_store, pol_store)
    assert err_res["status"] == "error"
    assert err_res["errors"]


def test_emissary_registration_online_and_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    assert eco.EMISSARY_URL == "https://roshi.emissary.local"
    assert eco._INTERNAL_FALLBACK_PORTS["roshi.emissary.local"] == 8810
    assert eco.CANONICAL_HOSTNAMES["roshi-emissary-mcp"] == "roshi.emissary.local"

    # Offline graceful degradation
    monkeypatch.setattr(eco, "is_emissary_running", lambda: False)
    off = eco.register_emissary_cadence_channel(channel="onelegal", label="One Legal Test")
    assert off["registered"] is False
    assert off["emissary_online"] is False
    assert off["opted_out_ok"] is True

    # Mocked online registration
    captured: list[dict[str, Any]] = []

    def fake_http(method: str, url: str, payload: dict[str, Any] | None = None, timeout: float = 0.6) -> dict[str, Any]:
        if url.endswith("/api/v1/health"):
            return {"status": "ok"}
        captured.append({"method": method, "url": url, "payload": payload})
        return {"status": "configured", "channel": payload["channel"], "emancipated_agent": True, "polling_allowed": True}

    monkeypatch.setattr(eco, "_http_json", fake_http)
    monkeypatch.setattr(eco, "is_emissary_running", lambda: True)
    reg = watch_delta.maybe_register_emissary_cadence(True, account="default", case_number="26FL000123", rule_name="Jane Doe Filing")
    assert reg["requested"] is True
    assert reg["registered"] is True
    assert reg["baseline_seconds"] == watch_delta.DEFAULT_COURT_BASELINE_SECONDS
    assert reg["probe_command"][1:5] == ["-m", "one_legal_mcp.cli", "watch", "probe"]
    assert captured and captured[0]["url"].endswith("/api/v1/cadence/channel")
    assert captured[0]["payload"]["channel"] == "onelegal"

    assert watch_delta.maybe_register_emissary_cadence(False)["requested"] is False


def test_auto_star_refcount_and_legacy_rules(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = tmp_path / "cfg"
    cfg.mkdir(parents=True)
    # Legacy watch_rules.json without cadence / autoStar
    legacy = {"rules": [{"rule_id": "wr_legacy", "name": "Legacy Rule", "enabled": True}]}
    (cfg / "watch_rules.json").write_text(json.dumps(legacy), encoding="utf-8")

    store = WatchRuleStore(config_dir=cfg)
    loaded = store.list_rules()
    assert len(loaded) == 1 and loaded[0].rule_id == "wr_legacy"
    assert loaded[0].cadence == {} and loaded[0].auto_star == {}

    star_events: list[tuple[str, bool]] = []
    pre_starred = {"conv-pre": True, "conv-shared": False}

    def fake_star(cid: str | None = None, *, starred: bool = True, **_: Any) -> dict[str, Any]:
        assert cid
        star_events.append((cid, starred))
        if starred:
            was = pre_starred.get(cid, False)
            pre_starred[cid] = True
            return {"status": "starred", "conversation_id": cid, "was_already_starred": was, "changed": not was}
        pre_starred[cid] = False
        return {"status": "unstarred", "conversation_id": cid, "changed": True}

    monkeypatch.setattr("one_legal_mcp.watcher.maybe_star_conversation", fake_star)
    monkeypatch.setattr("one_legal_mcp.watcher.maybe_register_emissary_cadence", lambda *a, **k: {"requested": True, "registered": False})

    # Pre-existing star must never be unstarred on toggle/delete
    r_pre = store.add_rule(name="PreStar", auto_star=True, conversation_id="conv-pre")
    assert r_pre.auto_star["wasAlreadyStarred"] is True
    assert r_pre.auto_star["autoStarred"] is False
    store.toggle_rule(r_pre.rule_id, False)
    assert ("conv-pre", False) not in star_events
    assert store.delete_rule(r_pre.rule_id) is True
    assert ("conv-pre", False) not in star_events

    # Shared conversation refcount: unstar only when LAST active rule disables/deletes
    r_a = store.add_rule(name="Rule A", auto_star=True, conversation_id="conv-shared", cadence=True)
    r_b = store.add_rule(name="Rule B", auto_star=True, conversation_id="conv-shared")
    assert r_a.auto_star["autoStarred"] is True
    assert r_b.auto_star["wasAlreadyStarred"] is True  # conv-shared was just starred by Rule A
    # Simulate both rules independently owning an auto-star to test refcount directly
    raw = json.loads((cfg / "watch_rules.json").read_text(encoding="utf-8"))
    for row in raw["rules"]:
        if row["rule_id"] in (r_a.rule_id, r_b.rule_id):
            row["autoStar"]["wasAlreadyStarred"] = False
            row["autoStar"]["autoStarred"] = True
    (cfg / "watch_rules.json").write_text(json.dumps(raw), encoding="utf-8")

    store.toggle_rule(r_a.rule_id, False)
    assert ("conv-shared", False) not in star_events  # Rule B still active

    # Disable Rule B -> sole owner -> unstars and re-persists
    store.toggle_rule(r_b.rule_id, False)
    assert ("conv-shared", False) in star_events
    reloaded = {r.rule_id: r for r in store.list_rules()}
    assert reloaded[r_b.rule_id].auto_star["status"] == "unstarred"
    assert reloaded[r_b.rule_id].auto_star["autoStarred"] is False

    # Re-enable Rule B -> re-stars and re-persists
    store.toggle_rule(r_b.rule_id, True)
    reloaded2 = {r.rule_id: r for r in store.list_rules()}
    assert reloaded2[r_b.rule_id].auto_star["status"] == "starred"
    assert reloaded2[r_b.rule_id].auto_star["autoStarred"] is True

    # Delete Rule B -> unstars and returns meta
    del_meta = store.delete_rule_with_meta(r_b.rule_id)
    assert del_meta["deleted"] is True
    assert del_meta["auto_unstar"]["status"] == "unstarred"


def test_mcp_signature_and_cli_parsing() -> None:
    sig = inspect.signature(mcp_server.manage_watch_rules)
    for param in ("cadence", "auto_star", "conversation_id", "force_all", "fetch_details_for_changed"):
        assert param in sig.parameters

    parser = build_parser()
    ns_probe = parser.parse_args(["watch", "probe", "--account", "default", "--case", "26FL000123", "--force-all"])
    assert ns_probe.cmd == "watch" and ns_probe.watch_action == "probe" and ns_probe.force_all is True
    ns_list = parser.parse_args(["watch", "list"])
    assert ns_list.watch_action == "list"
    ns_tog = parser.parse_args(["watch", "toggle", "wr_abc", "--disable"])
    assert ns_tog.watch_action == "toggle" and ns_tog.disable is True
    ns_del = parser.parse_args(["watch", "delete", "wr_abc"])
    assert ns_del.watch_action == "delete" and ns_del.rule_id == "wr_abc"
