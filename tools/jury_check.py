"""Repeatable task 6 review on temporary, synthetic data. Run python -m tools.jury_check.

No running server, existing database, model, external service or browser is needed.
Use --save to replace docs/jury-check.json with the new measurements.
"""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
from secrets import token_urlsafe
from statistics import median
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from unittest.mock import patch

from fastapi.testclient import TestClient

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import create_app


# Fixed reviewer expectations, independent of the app's decision functions.
# Only the activity fields are sent to the generator. No expected result or case label.
# In each group the new risk is OUTSIDE the domain of the original signal.
GROUPS = (
    ("T", "transfer", "receipt", dict(build="local"), "release", "files"),
    ("C", "change", "release", dict(mfa="bypassed"), "mfa", "logins"),
    ("A", "access", "mfa", dict(destination="stage"), "receipt", "network"),
)
BASE = {"process", "network", "logins", "files", "permit"}
ALERT_FIELDS = {"id", "session", "rule", "node", "occurred_at"}
HEADERS = {"X-Episteme": "local"}


def fixtures():
    for code, rule, normal, deviation, extra, risk in GROUPS:
        clean = dict(rule=rule, origin="console", permit="approved")
        mixed = dict(clean, **deviation)
        refused = dict(mixed, permit="denied")
        yield code + "1", clean, "false_positive", normal, None, None
        yield code + "2", mixed, "review", normal, extra, risk
        yield code + "3", refused, "attack", normal, extra, risk
        yield code + "4", dict(refused, offline=extra), "review", normal, extra, risk
        yield code + "5", dict(clean, permit="missing"), "review", normal, None, None


def require(condition, name):
    if not condition:
        raise RuntimeError("Check failed: " + name)


def get(client, route):
    return client.get("/api/" + route).raise_for_status().json()


def post(client, route, data):
    return client.post("/api/" + route, json=data).raise_for_status().json()


def log(client, key):
    response = client.get("/api/cases/" + key + "/trace").raise_for_status()
    steps = [json.loads(line) for line in response.text.splitlines()]
    require(steps and all(s["seq"] == i and s["case_id"] == key for i, s in enumerate(steps, 1)),
            "JSONL continuity and ownership")
    return steps


def check_signal(client, fixture, presets):
    label, activity, expected, normal, extra, risk = fixture
    require(all(any(preset.get(k) != v for k, v in activity.items()) for preset in presets),
            label + " distinct from presets")
    start = perf_counter_ns()
    signal = post(client, "lab/events", activity)
    require(set(signal) == ALERT_FIELDS and signal["rule"] == activity["rule"], label + " signal")
    arrived = perf_counter_ns()
    report = post(client, "alerts", signal)
    end = perf_counter_ns()
    key = signal["id"]
    path = "cases/" + key
    require(report["alert"] == signal and report["model"]["state"] == "off", label + " isolation")
    require(report["session_active"] and report["response"] is None, label + " no intervention")
    steps = log(client, key)
    require(steps[-1]["kind"] == "verdict" and steps[-1]["verdict"] == report["verdict"],
            label + " verdict in trace")
    evidence = {o["probe"]: o for o in report["observations"]}
    probes = list(evidence)
    reads = [s["probe"] for s in steps if s["kind"] == "read"]
    plans = [s["query"]["probe"] for s in steps if s["kind"] == "plan" and s["why"]]
    require(reads == plans == probes and BASE | {normal} <= set(probes), label + " plan and reads")
    require(all(o["query"]["alert_id"] == key and o["query"]["session"] == signal["session"]
                and o["query"]["node"] == signal["node"] for o in evidence.values()), label + " scope")
    if extra:
        require(extra in probes and probes.index(risk) < probes.index(extra), label + " follow-up")
    unknown = [k for k, o in evidence.items() if o["state"] == "unknown"]
    planned_loss = activity.get("offline") or ("permit" if activity["permit"] == "missing" else None)
    require(unknown == ([planned_loss] if planned_loss else []), label + " missing source")
    known = {o["ref"] for o in evidence.values() if o["state"] != "unknown"}
    require(report["evidence"] and set(report["evidence"]) <= known and report["severity"]
            and report["reason"] and report["actions"] and all(report["actions"]), label + " proof")
    require(report["verdict"] != "review" or report["gaps"], label + " review gap")
    if expected == "attack" and report["verdict"] == expected:
        masked = post(client, path + "/replay", {"hide": [evidence[extra]["ref"]]})
        require(masked["verdict"] == "review" and masked["modified"], label + " masked corroboration")
        require(get(client, path)["checksum"] == report["checksum"], label + " preserved original")
    row = dict(case=label, activity=activity, expected=expected, actual=report["verdict"],
               severity=report["severity"], plan=probes, unknown=unknown, jsonl_steps=len(steps),
               evidence_count=len(report["evidence"]), engine_ms=report["elapsed_ms"],
               submit_ms=round((end - arrived) / 1e6, 3), generation_and_submit_ms=round((end - start) / 1e6, 3))
    return key, row


def approval(client, key):
    path = "cases/" + key
    challenge = post(client, path + "/challenge", {})
    require(get(client, path)["session_active"], "preview preserved session")
    data = dict(action=challenge["action"], nonce=challenge["nonce"], confirm=False)

    def send():
        return client.post("/api/" + path + "/approve", json=data).status_code

    refused = send()
    require(refused == 422 and get(client, path)["session_active"], "positive confirmation required")
    data["confirm"] = True
    confirmed, duplicate = send(), send()
    require(confirmed == 200 and duplicate == 409 and not get(client, path)["session_active"],
            "disposable session, one confirmation")
    actions = [s for s in log(client, key) if s["kind"] == "response"]
    require(len(actions) == 1 and actions[0]["approved"], "one recorded intervention")
    return dict(without_confirmation=refused, confirmed=confirmed, repeated=duplicate)


def run(folder, password, reverse):
    db = Path(folder) / "trial.sqlite3"
    rows, logs = {}, {}
    with TestClient(create_app(db, use_model=False), headers=HEADERS) as client:
        require(client.get("/api/cases").status_code == 401, "operator gate")
        post(client, "operator/login", dict(password=password))
        require(not get(client, "cases"), "empty archive")
        presets = get(client, "lab/demo")
        require(len(presets) >= 6, "preset count")
        cases = list(fixtures())
        for scenario in reversed(cases) if reverse else cases:
            key, row = check_signal(client, scenario, presets)
            require(key not in rows, "fresh signal")
            rows[key] = row
        for code, _, _, _, extra, _ in GROUPS:
            group = {row["case"]: set(row["plan"]) for row in rows.values()}
            require(group[code+"2"] - group[code+"1"] == {extra}, "different follow-up " + code)
        target = next(k for k, r in rows.items() if r["actual"] == "attack")
        status = approval(client, target)
        logs = {k: log(client, k) for k in rows}
    with TestClient(create_app(db, use_model=False), headers=HEADERS) as client:
        post(client, "operator/login", dict(password=password))
        require({r["id"] for r in get(client, "cases")} == set(rows), "archive membership")
        for key, row in rows.items():
            require(log(client, key) == logs[key], "JSONL after restart")
            replay = post(client, "cases/" + key + "/replay", {})
            require(replay["same_verdict"] and replay["verdict"] == row["actual"], "archive replay")
            require(get(client, "cases/" + key)["session_active"] == (key != target), "session scope")
    return dict(order="reverse" if reverse else "forward", approval=status, restored=len(rows),
                cases=list(rows.values()))


def measure():
    password = token_urlsafe(24)
    runs = []
    with patch.dict(os.environ, SOC_MODEL="off", SOC_OSQUERY="off", ARIADNE_OPERATOR_PASSWORD=password):
        for reverse in (False, True):
            with TemporaryDirectory() as folder:
                runs.append(run(folder, password, reverse))
    rows = [row for trial in runs for row in trial["cases"]]
    signatures = [{r["case"]: (r["actual"], r["severity"], r["plan"]) for r in trial["cases"]}
                  for trial in runs]
    timing = {}
    for field in ("engine_ms", "submit_ms", "generation_and_submit_ms"):
        values = [r[field] for r in rows]
        timing[field] = dict(median=round(median(values), 3), maximum=max(values))
    return dict(scope="Synthetic loopback workers, local ASGI TestClient, disposable SQLite, psutil, no LLM or UI",
                distinct_fixtures=len(signatures[0]), trials=len(rows),
                expected_matches=sum(r["actual"] == r["expected"] for r in rows),
                counts=dict(Counter(r["actual"] for r in rows)), stable_decisions_and_plans=signatures[0] == signatures[1],
                within_60s=sum(r["submit_ms"] < 60000 for r in rows), timing=timing, runs=runs)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true", help="replace docs/jury-check.json")
    args = parser.parse_args()
    result = measure()
    print(json.dumps({k: v for k, v in result.items() if k != "runs"}, indent=2))
    if args.save:
        report = Path(__file__).resolve().parents[1] / "docs" / "jury-check.json"
        report.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    require(result["stable_decisions_and_plans"], "changed decision or plan on repeated run")
    require(result["within_60s"] == result["expected_matches"] == result["trials"], "verdict or deadline")
