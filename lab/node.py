from __future__ import annotations

import contextlib
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from typing import Literal

import psutil

from soc.domain import Alert, Model, Observation, Probe, Query, Rule, now
from .host import snapshot


class Activity(Model):
    rule: Rule
    origin: Literal["scheduler", "console"] = "scheduler"
    destination: Literal["vault", "stage", "both"] = "vault"
    transfer_id: Literal["present", "lost"] = "present"
    mfa: Literal["verified", "bypassed"] = "verified"
    build: Literal["release", "local"] = "release"
    permit: Literal["approved", "denied", "missing"] = "approved"
    offline: Probe | None = None


# Input to the lab only. No expected label, preset id or activity reaches the agent.
DEMO = (
    Activity(rule=Rule.TRANSFER, destination="stage", origin="console", permit="denied"),
    Activity(rule=Rule.TRANSFER),
    Activity(rule=Rule.CHANGE, build="local", origin="console", permit="denied"),
    Activity(rule=Rule.CHANGE),
    Activity(rule=Rule.ACCESS, mfa="bypassed", origin="console", permit="denied"),
    Activity(rule=Rule.ACCESS),
)
NODES = {Rule.TRANSFER: "data-01", Rule.ACCESS: "auth-01", Rule.CHANGE: "app-02"}
ACCOUNTS = {Rule.TRANSFER: "svc.backup", Rule.ACCESS: "ops.admin", Rule.CHANGE: "svc.deploy"}
SOURCES = {
    Probe.PROCESS: "psutil.process", Probe.NETWORK: "psutil.tcp",
    Probe.LOGINS: "lab.auth", Probe.FILES: "lab.file_integrity",
    Probe.PERMIT: "lab.change_control", Probe.RECEIPT: "lab.receiver",
    Probe.RELEASE: "lab.manifest", Probe.MFA: "lab.identity_provider",
}


def sha(data: bytes) -> str:
    return sha256(data).hexdigest()


def write_event(folder: Path, name: str, session: str, **fields):
    event = dict(session=session, at=now(), **fields)
    (folder / name).write_text(json.dumps(event), encoding="utf8")


def dispose(worker: subprocess.Popen):
    if worker.stdin:
        worker.stdin.close()
    try:
        worker.wait(timeout=1)
    except subprocess.TimeoutExpired:
        worker.kill()  # Only this disposable subprocess, never an arbitrary host PID.
        worker.wait(timeout=2)


@contextlib.contextmanager
def laboratory(activity: Activity):
    """Generate a new service operation before emitting a minimal alert."""
    node, user = NODES[activity.rule], ACCOUNTS[activity.rule]
    sid = secrets.token_hex(6)
    size = 262144 if activity.rule == Rule.TRANSFER else 128
    payload = f"version=2 job={sid} channel={activity.build}".encode()
    expected = f"version=2 job={sid} channel=release".encode().ljust(size, b".")
    with contextlib.ExitStack() as stack:
        root = Path(stack.enter_context(TemporaryDirectory(prefix="episteme-")))
        path = root / "workspace.dat"
        path.write_bytes(b"version=1")
        before = sha(path.read_bytes())
        write_event(root, "manifest", sid, expected_sha256=sha(expected))
        if activity.permit != "missing":
            write_event(root, "changes", sid, actor=user, node=node, rule=activity.rule,
                        decision=activity.permit, ticket="CHG-" + secrets.token_hex(3).upper())
        attempts = 5 if activity.rule == Rule.ACCESS else 0
        write_event(root, "identity", sid, actor=user, issued=activity.mfa == "verified")
        write_event(root, "auth", sid, actor=user, success=True, failed_before=attempts,
                    second_factor=activity.mfa)
        services = {}
        for name in ("vault", "stage"):
            listener = stack.enter_context(socket.socket())
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            listener.settimeout(5)
            services[name] = listener
        ports = {sock.getsockname()[1]: name for name, sock in services.items()}
        targets = list(services.values()) if activity.destination == "both" else [services[activity.destination]]
        target_ports = ",".join(str(t.getsockname()[1]) for t in targets)
        # Windows venv python.exe may be a launcher with no socket of its own.
        # The worker only uses the stdlib, so run the interpreter directly.
        python = getattr(sys, "_base_executable", None) or sys.executable
        worker = subprocess.Popen(
            [python, "-I", str(Path(__file__).with_name("worker.py").resolve()),
             activity.origin, target_ports, str(size)],
            cwd=root, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
            env={k:os.environ[k] for k in ("PATH","LD_LIBRARY_PATH","SYSTEMROOT","WINDIR","LANG") if k in os.environ},
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        stack.callback(dispose, worker)
        worker.stdin.write(payload + b"\n")
        worker.stdin.flush()
        receipts = []
        for target in targets:
            conn, peer = target.accept()
            stack.enter_context(conn)
            conn.settimeout(3)
            buf = bytearray()
            while len(buf) < size + 12:
                chunk = conn.recv(size + 12 - len(buf))
                if not chunk:
                    raise OSError("Incomplete lab transfer")
                buf.extend(chunk)
            tx = bytes(buf[:12]).decode("ascii")
            if activity.transfer_id == "lost" and target is targets[-1]:
                tx = None
            receipts.append(dict(receipt=secrets.token_hex(5), tx=tx, accepted_at=now(),
                                 service=ports[conn.getsockname()[1]], peer_port=peer[1],
                                 content_sha256=sha(buf[12:]), bytes=len(buf)-12))
        write_event(root, "receipt", sid, receipts=receipts)
        # Raise the signal from observed effects, with identical thresholds in each pair.
        auth = json.loads((root / "auth").read_text(encoding="utf8"))
        if auth["success"] and auth["failed_before"] >= 5:
            detected = Rule.ACCESS
        elif sum(r["bytes"] for r in receipts) >= 262144:
            detected = Rule.TRANSFER
        elif sha(path.read_bytes()) != before:
            detected = Rule.CHANGE
        else:
            raise LookupError("No trigger")
        alert = Alert(id=secrets.token_hex(6), rule=detected, node=node, session=sid,
                      occurred_at=now())
        yield alert, LabSensor(root, alert, psutil.Process(worker.pid), ports,
                               before, sha(expected), activity.offline)


class LabSensor:
    def __init__(self, root, alert, proc, ports, before, expected, offline):
        self.root, self.alert, self.proc, self.ports = root, alert, proc, ports
        self.before, self.expected, self.offline = before, expected, offline

    def read(self, query: Query) -> Observation:
        p = query.probe
        if (query.alert_id, query.node, query.session) != (
            self.alert.id, self.alert.node, self.alert.session
        ):
            raise ValueError("Query outside alert scope")

        def result(risk, text, *, source=None, **data):
            return Observation(query=query, source=source or SOURCES[p], state="risk" if risk else "ok",
                               summary=text, raw=data)

        def event(name):
            data = json.loads((self.root / name).read_text(encoding="utf8"))
            if data["session"] != query.session or data["at"] > self.alert.occurred_at:
                raise ValueError("Unrelated record")
            return data

        if p == self.offline:
            raise ConnectionError("Lab sensor offline")
        if p == Probe.PROCESS:
            engine, records, meta = snapshot(self.proc)
            row = records[0]
            origin = self.proc.cmdline()[-3]
            if origin not in ("console", "scheduler") or not self.proc.is_running():
                raise ValueError("Unexpected lab process")
            manual = origin == "console"
            return result(manual, "Ручной запуск из консоли" if manual else "Запуск по расписанию",
                          source=engine+".processes", pid=int(row["pid"]), ppid=int(row["parent"]),
                          name=row["name"], program="worker.py", origin=origin,
                          created=float(row["start_time"]), **meta)
        if p == Probe.NETWORK:
            engine, records, meta = snapshot(self.proc, connections=True)
            gateway = [json.loads(line) for line in
                       (self.root / "gateway.jsonl").read_text(encoding="utf8").splitlines()]
            links = []
            for row in records:
                remote, local = int(row["remote_port"]), int(row["local_port"])
                if remote not in self.ports or row["state"].upper() != "ESTABLISHED":
                    continue
                matches = [g for g in gateway if g["local_port"] == local and g["pid"] == self.proc.pid]
                if len(matches) != 1:
                    raise LookupError("Ambiguous gateway entry")
                links.append(dict(**matches[0], service=self.ports[remote],
                                  remote=f"127.0.0.1:{remote}", status=row["state"]))
            if not links or len(links) != len(gateway):
                raise LookupError("Incomplete lab connections")
            links.sort(key=lambda link: link["sent_at"])
            dest = ", ".join(link["service"] for link in links)
            bad = any(link["service"] != "vault" for link in links)
            return result(bad, "Адресаты — " + dest + (". Маршрут stage запрещён" if bad else ". Маршрут разрешён"),
                          source=engine+".tcp", pid=self.proc.pid, service=dest, links=links, **meta)
        if p == Probe.FILES:
            path = self.root / "workspace.dat"
            actual = sha(path.read_bytes())
            mismatch = actual != self.expected
            return result(mismatch, "Хеш файла отличается от эталона" if mismatch else
                          "Новая версия файла соответствует эталону", file=path.name,
                          modified_ns=path.stat().st_mtime_ns, before=self.before, after=actual)
        if p == Probe.LOGINS:
            row = event("auth")
            bad = row["second_factor"] != "verified"
            return result(bad, f"{row['actor']} · отказов до входа — {row['failed_before']}, " +
                          ("вход без MFA" if bad else "MFA пройдена"), **row)
        if p == Probe.PERMIT:
            row = event("changes")
            if row["node"] != query.node or row["rule"] != self.alert.rule:
                raise ValueError("Unrelated change")
            bad = row["decision"] == "denied"
            return result(bad, row["ticket"] + (" · работы запрещены" if bad else " · работы согласованы"), **row)
        if p == Probe.MFA:
            row = event("identity")
            return result(not row["issued"], "Провайдер подтвердил второй фактор" if row["issued"]
                          else "Провайдер зафиксировал вход без выдачи второго фактора", **row)
        if p == Probe.RECEIPT:
            row = event("receipt")
            receipts = row["receipts"]
            summary = ", ".join(f"{r['service']} — {r['bytes']:,} байт".replace(",", " ") for r in receipts)
            return result(any(r["service"] != "vault" for r in receipts), "Получено на " + summary, **row)
        if p == Probe.RELEASE:
            row = event("manifest")
            actual = sha((self.root / "workspace.dat").read_bytes())
            bad = actual != row["expected_sha256"]
            return result(bad, "Сборка расходится с манифестом" if bad else
                          "Манифест подтверждает сборку", observed_sha256=actual, **row)
        raise ValueError("Unsupported probe")
