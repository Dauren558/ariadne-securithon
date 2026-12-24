"""Hosted exercise. Synthetic telemetry only, with the same evidence checks as the local lab."""
from contextlib import contextmanager
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
import time

from .node import (ACCOUNTS, NODES, Activity, LabSensor, Probe, Rule, Alert,
                   Observation, now, sha, write_event)


class DemoSensor(LabSensor):
    environment = "simulated"

    def read(self, query):
        if query.probe not in (Probe.PROCESS, Probe.NETWORK):
            return super().read(query)
        if (query.alert_id, query.session, query.node) != (self.alert.id, self.alert.session, self.alert.node):
            raise ValueError("Событие не относится к этому делу.")
        if query.probe == self.offline:
            raise ConnectionError("Датчик недоступен")
        if query.probe == Probe.PROCESS:
            raw = self.proc
            risk = raw["origin"] == "console"
            source = "demo.processes"
            summary = "Ручной запуск" if risk else "Запуск по расписанию"
        else:
            dest = ", ".join(link["service"] for link in self.ports)
            risk = any(link["service"] != "vault" for link in self.ports)
            raw = dict(pid=self.proc["pid"], service=dest, links=self.ports)
            source = "demo.tcp"
            summary = "Получатель — " + dest
        return Observation(query=query, source=source, state="risk" if risk else "ok",
                           summary=summary, raw=raw)


@contextmanager
def simulated(activity: Activity):
    """No OS introspection, sockets, user uploads or child processes on Vercel."""
    node, actor = NODES[activity.rule], ACCOUNTS[activity.rule]
    sid = secrets.token_hex(6)
    proc = dict(pid=secrets.randbelow(48000)+1000, ppid=100, name="demo",
                program="worker.py", origin=activity.origin, created=time.time())
    size = 262144 if activity.rule == Rule.TRANSFER else 128
    with TemporaryDirectory() as directory:
        root = Path(directory)
        expected = sha(f"{sid}-release".encode().ljust(size, b"."))
        payload = f"{sid}-{activity.build}".encode().ljust(size, b".")
        (root/"workspace.dat").write_bytes(payload)
        write_event(root, "manifest", sid, expected_sha256=expected)
        if activity.permit != "missing":
            write_event(root, "changes", sid, actor=actor, node=node, rule=activity.rule,
                        decision=activity.permit, ticket="CHG-"+secrets.token_hex(3).upper())
        attempts = 5 if activity.rule == Rule.ACCESS else 0
        write_event(root, "identity", sid, actor=actor, issued=activity.mfa == "verified")
        write_event(root, "auth", sid, actor=actor, success=True, failed_before=attempts,
                    second_factor=activity.mfa)
        targets = ["vault", "stage"] if activity.destination == "both" else [activity.destination]
        links, receipts = [], []
        for i, name in enumerate(targets):
            tx = secrets.token_hex(6)
            links.append(dict(tx=tx, pid=proc["pid"], local_port=50001+i, service=name,
                              read_at=now(), sent_at=now(), remote=f"demo:{8001+i}", status="ESTABLISHED"))
            if activity.transfer_id == "lost" and name == targets[-1]:
                tx = None
            receipts.append(dict(receipt=secrets.token_hex(5), tx=tx, accepted_at=now(),
                                 service=name, peer_port=50001+i, content_sha256=sha(payload), bytes=size))
        write_event(root, "receipt", sid, receipts=receipts)
        rule = Rule.ACCESS if attempts >= 5 else Rule.TRANSFER if size >= 262144 else Rule.CHANGE
        alert = Alert(id=secrets.token_hex(6), rule=rule, node=node, session=sid, occurred_at=now())
        yield alert, DemoSensor(root, alert, proc, links, sha(b"version=1"), expected, activity.offline)


@contextmanager
def hosted_exercise(activity: Activity):
    """Use only our disposable job, never an arbitrary process or user destination."""
    from contextlib import ExitStack
    from .node import laboratory
    from soc.domain import Query
    import psutil
    import subprocess
    import logging
    with ExitStack() as job:
        try:
            alert, sensor = job.enter_context(laboratory(activity))
            # Fail over explicitly if this runtime cannot read the child process table.
            for probe in (Probe.PROCESS,Probe.NETWORK):
                if probe != activity.offline:
                    sensor.read(Query(alert_id=alert.id,session=alert.session,node=alert.node,probe=probe))
        except (psutil.Error,OSError,LookupError,ValueError,subprocess.SubprocessError,RuntimeError) as exc:
            logging.warning("Hosted lab fallback: %s",type(exc).__name__)
            job.close()
            with simulated(activity) as simulated_job:
                yield simulated_job
            return
        yield alert,sensor
