"""Domain bindings shared by the unattended agent and the human's CaseScript console."""
from dataclasses import dataclass
from typing import Literal

from fabric import Fabric, Table
from .domain import Alert, Model, Observation, Probe, Query

P = Probe


@dataclass(frozen=True)
class Binding:
    name: str
    fields: str
    many: str | None = None


BINDINGS = {
    P.PROCESS: Binding("processes", "pid ppid program name created origin"),
    P.NETWORK: Binding("connections", "tx pid service remote status local_port read_at sent_at", "links"),
    P.LOGINS: Binding("logins", "actor success failed_before second_factor at"),
    P.FILES: Binding("file_changes", "file before after modified_ns"),
    P.PERMIT: Binding("permissions", "ticket actor decision at rule"),
    P.RECEIPT: Binding("receipts", "receipt tx service content_sha256 bytes peer_port accepted_at", "receipts"),
    P.RELEASE: Binding("releases", "expected_sha256 observed_sha256 at"),
    P.MFA: Binding("mfa", "actor issued at"),
}
COMMON = ("node", "session", "source", "ref", "state", "collected_at")


class CaseScript(Model):
    mode: Literal["read_only"] = "read_only"
    command: Literal["SHOW", "TRACE", "VERIFY"]
    table: str
    scope: Literal["case", "all"] = "case"
    limit: int = 50
    on_missing: Literal["unknown"] = "unknown"

    def sql(self):
        op = self.command + " " + self.table
        if op not in TEMPLATES or not 1 <= self.limit <= 200:
            raise ValueError("Недопустимая команда CaseScript")
        return TEMPLATES[op] + " LIMIT :limit"


# Receipts are the starting point. Missing process attribution must survive the JOIN.
DELIVERIES = """
SELECT r.scope_id, r.node, r.receipt, r.service AS recipient, r.bytes,
       r.accepted_at, r.tx, p.program, p.pid, c.sent_at, c.read_at,
       l.actor, a.ticket, a.decision, r.ref AS receipt_ref, c.ref AS network_ref,
       CASE WHEN NULLIF(c.tx, '') IS NULL OR NULLIF(r.receipt, '') IS NULL
              OR p.pid IS NULL OR NULLIF(p.program, '') IS NULL
              OR NULLIF(f.after, '') IS NULL OR NULLIF(r.content_sha256, '') IS NULL
              OR NULLIF(r.service, '') IS NULL OR NULLIF(c.service, '') IS NULL
              OR c.local_port IS NULL OR r.peer_port IS NULL OR COALESCE(r.bytes, 0) <= 0
              OR julianday(c.read_at) IS NULL OR julianday(c.sent_at) IS NULL
              OR julianday(r.accepted_at) IS NULL THEN 'unknown'
            WHEN c.read_at > c.sent_at OR c.sent_at > r.accepted_at THEN 'time_conflict'
            WHEN c.service != r.service OR c.local_port != r.peer_port
              OR r.content_sha256 != f.after THEN 'conflict'
            ELSE 'linked' END AS attribution,
       CASE WHEN a.decision IS NULL OR a.decision NOT IN ('approved','denied')
              OR julianday(a.at) IS NULL OR julianday(r.accepted_at) IS NULL
              OR a.at > r.accepted_at OR a.at > c.sent_at
              OR NULLIF(a.actor, '') IS NULL OR NULLIF(l.actor, '') IS NULL
              OR NULLIF(a.ticket, '') IS NULL OR NULLIF(r.service, '') IS NULL
              OR l.actor != a.actor THEN 'unknown'
            WHEN a.decision = 'denied' OR r.service != 'vault' THEN 'denied'
            ELSE 'allowed' END AS permission
FROM receipts r
LEFT JOIN connections c ON c.scope_id = r.scope_id AND c.tx = r.tx
LEFT JOIN processes p ON p.scope_id = c.scope_id AND p.pid = c.pid AND p.node = r.node
LEFT JOIN file_changes f ON f.scope_id = c.scope_id AND f.session = r.session
LEFT JOIN logins l ON l.scope_id = r.scope_id AND l.session = r.session
LEFT JOIN permissions a ON a.scope_id = r.scope_id AND a.session = r.session
ORDER BY r.accepted_at DESC""".strip()

TEMPLATES = {"SHOW " + b.name: f"SELECT * FROM {b.name} ORDER BY collected_at DESC"
             for b in BINDINGS.values()}
TEMPLATES.update({
    "TRACE deliveries": DELIVERIES,
    "VERIFY coverage": "SELECT * FROM coverage ORDER BY collected_at DESC",
    "SHOW alerts": "SELECT * FROM alerts ORDER BY occurred_at DESC",
    "TRACE activity": """SELECT a.scope_id, a.node, l.actor, p.pid, p.program, c.service,
       c.tx, c.sent_at, f.file, a.rule, a.verdict
FROM alerts a
LEFT JOIN logins l ON l.scope_id = a.scope_id
LEFT JOIN processes p ON p.scope_id = a.scope_id
LEFT JOIN connections c ON c.scope_id = p.scope_id AND c.pid = p.pid
LEFT JOIN file_changes f ON f.scope_id = a.scope_id
ORDER BY a.occurred_at DESC""",
})


class Catalog:
    """An in-memory session over live adapters or historical observations."""

    def __init__(self, alerts: dict[str, Alert], facts, sensor=None, verdicts=None):
        self.facts = facts
        self.alerts = alerts
        self.sensor = sensor
        self.verdicts = verdicts or {}
        self.tables = [
            Table(binding.name, (*binding.fields.split(), *COMMON),
                  lambda scope, p=p: self._rows(scope, p)) for p, binding in BINDINGS.items()
        ]
        self.tables.extend([
            Table("alerts", ("node", "session", "rule", "occurred_at", "verdict"),
                  lambda scope: [dict(**alerts[scope].model_dump(), verdict=self.verdicts.get(scope))]),
            Table("coverage", (*COMMON, "table_name", "error"), self._coverage),
        ])

    @classmethod
    def live(cls, alert, sensor):
        return cls({alert.id: alert}, {alert.id: {}}, sensor)

    @classmethod
    def archive(cls, reports):
        alerts, facts, verdicts, rankings = {}, {}, {}, {}
        for report in reports:
            a = Alert.model_validate(report["alert"])
            rankings[a.id] = [s for s in report.get("trace", []) if s.get("kind")=="read" and s.get("leading_after")]
            alerts[a.id], facts[a.id], verdicts[a.id] = a, {}, report["verdict"]
            for row in report["observations"]:
                o = Observation.model_validate({k: row[k] for k in Observation.model_fields})
                if o.ref != row["ref"]:
                    raise ValueError("Не совпадает идентификатор наблюдения")
                facts[a.id][o.query.probe] = o
        cat = cls(alerts, facts, verdicts=verdicts)
        cat.rankings = rankings
        return cat

    def _coverage(self, scope):
        for p, b in BINDINGS.items():
            o = self.facts[scope].get(p)
            yield dict(node=self.alerts[scope].node, session=self.alerts[scope].session,
                       table_name=b.name, source=o.source if o else None, ref=o.ref if o else None,
                       state=o.state if o else "not_collected", error=o.error if o else None,
                       collected_at=o.collected_at if o else None)

    def _rows(self, scope, p):
        alert = self.alerts[scope]
        facts = self.facts[scope]
        if p not in facts and self.sensor is not None:
            query = Query(alert_id=scope, node=alert.node, session=alert.session, probe=p)
            try:
                o = self.sensor.read(query)
                if not isinstance(o, Observation) or o.query != query:
                    raise ValueError("Cross-scope result")
            except Exception as exc:
                o = Observation(query=query, source=p.value, state="unknown", raw={},
                                summary="Источник недоступен", error=type(exc).__name__)
            facts[p] = o
        o = facts.get(p)
        if not o or o.state == "unknown":
            return
        binding = BINDINGS[p]
        for row in (o.raw[binding.many] if binding.many else [o.raw]):
            yield {**row, "node": alert.node, "session": alert.session, "ref": o.ref,
                   "source": o.source, "collected_at": o.collected_at, "state": o.state}

    def execute(self, plan: CaseScript):
        sql = plan.sql()
        with Fabric(self.alerts, self.tables) as engine:
            rows = engine.select(sql, {"limit": plan.limit})
            accessed = set(engine.cache)
        return dict(plan=plan.model_dump(), sql=sql, rows=rows, tables=sorted({k for k, _ in accessed}))

    def observe(self, probe):
        plan = CaseScript(command="SHOW", table=BINDINGS[probe].name)
        result = self.execute(plan)
        fact = self.facts[next(iter(self.alerts))][probe]
        return fact, result


def trace_deliveries(alert, facts):
    session = Catalog({alert.id: alert}, {alert.id: facts})
    return session.execute(CaseScript(command="TRACE", table="deliveries", limit=200))
