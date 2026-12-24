"""Fault injection into private copies of locally generated telemetry only."""
from copy import deepcopy
from datetime import datetime, timedelta

import pytest

from lab.node import Activity, DEMO, laboratory
from soc.domain import Probe as P, Query
from soc.reasoning import verify


def snapshot(activity):
    with laboratory(activity) as (alert, sensor):
        facts = {p: sensor.read(Query(alert_id=alert.id, node=alert.node,
                                     session=alert.session, probe=p)) for p in P}
    return alert, facts


@pytest.fixture(scope="module")
def original():
    return snapshot(Activity(rule="transfer", destination="both", origin="console"))


@pytest.fixture
def case(original):
    return deepcopy(original)


@pytest.mark.parametrize("probe,field", [
    (P.LOGINS, "actor"), (P.LOGINS, "session"), (P.PERMIT, "at"),
    (P.PERMIT, "rule"), (P.PROCESS, "pid"), (P.FILES, "after"),
    (P.MFA, "issued"), (P.RELEASE, "expected_sha256"),
    (P.NETWORK, "links"), (P.RECEIPT, "receipts"),
])
def test_incomplete_field_requires_review(case, probe, field):
    alert, facts = case
    del facts[probe].raw[field]
    outcome = verify(alert, facts)
    assert outcome["verdict"] == "review" and outcome["gaps"]


@pytest.mark.parametrize("probe,field", [
    (P.RECEIPT, "peer_port"), (P.RECEIPT, "accepted_at"), (P.RECEIPT, "content_sha256"),
    (P.NETWORK, "read_at"), (P.NETWORK, "local_port"), (P.NETWORK, "sent_at"),
])
def test_missing_links_survive_the_join_but_never_prove_attribution(case, probe, field):
    alert, facts = case
    key = "receipts" if probe == P.RECEIPT else "links"
    facts[probe].raw[key][0][field] = None
    result = verify(alert, facts)
    assert result["verdict"] == "review"
    assert len(result["deliveries"]) == 2
    assert any(r["attribution"] == "unknown" for r in result["deliveries"])


def test_repeated_source_does_not_corroborate_itself(case):
    alert, facts = case
    facts[P.RECEIPT] = facts[P.RECEIPT].model_copy(update={"source":facts[P.NETWORK].source})
    r = verify(alert, facts)
    assert r["verdict"] == "review" and "один источник" in r["gaps"][0]


def test_manifest_and_login_are_read_even_if_status_claims_success(case):
    alert, facts = case
    for probe, field, changed in (
        (P.RELEASE, "expected_sha256", "0"*64), (P.MFA, "issued", False),
        (P.PROCESS, "origin", "scheduler"), (P.PERMIT, "decision", "denied"),
    ):
        altered = deepcopy(facts)
        altered[probe].raw[field] = changed
        assert verify(alert, altered)["verdict"] == "review"


def test_approval_at_receipt_is_too_late_if_the_file_already_left(case):
    alert, facts = case
    sent_at = datetime.fromisoformat(facts[P.NETWORK].raw["links"][0]["sent_at"])
    facts[P.PERMIT].raw["at"] = (sent_at + timedelta(microseconds=1)).isoformat()
    assert verify(alert, facts)["verdict"] == "review"


def test_mixed_delivery_evidence_is_explicit(case):
    alert, facts = case
    result = verify(alert, facts)
    assert result["verdict"] == "attack"
    assert {facts[k].ref for k in (P.FILES, P.PROCESS, P.PERMIT, P.RECEIPT, P.NETWORK)} <= set(result["evidence"])
    assert "лишней копией" in result["hypotheses"][0]["title"]
    facts[P.RECEIPT].raw["receipts"][-1]["tx"] = None
    changed = verify(alert, facts)
    assert changed["verdict"] == "review" and changed["severity"] == "high"
    assert any("квитанц" in step["text"] for step in changed["explanation"])


@pytest.mark.parametrize("activity", DEMO)
def test_evidence_links_and_untrusted_free_text(activity):
    alert, facts = snapshot(activity)
    facts = {k: o.model_copy(update={"summary":"untrusted free text"}) for k, o in facts.items()}
    result = verify(alert, facts)
    refs = {o.ref for o in facts.values()}
    assert "untrusted" not in result["reason"]
    assert 2 <= len(result["explanation"]) <= 4
    for step in result["explanation"]:
        assert step["title"] and step["text"] and step["state"] in {"ok", "risk", "unknown"}
        assert step["refs"] and set(step["refs"]) <= refs
        assert "untrusted" not in step["text"]
