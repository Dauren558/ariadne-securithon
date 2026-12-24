"""Two scoped OS tables. SQL comes from constants and an owned child PID only."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess

import psutil

LOCAL = Path(__file__).resolve().parents[1] / ".runtime" / "osqueryi.exe"
PIN = "3df132e4531bfd4e897f5768b272cc0360045c9777cdfc147073e395d2e1d295"
PROCESS = "SELECT pid, parent, name, start_time FROM processes WHERE pid = {pid}"
TCP = ("SELECT pid, local_port, remote_port, state FROM process_open_sockets "
       "WHERE pid = {pid} AND remote_address = '127.0.0.1' AND protocol = 6")


def executable():
    if os.getenv("SOC_OSQUERY") != "on":
        return None
    if LOCAL.is_file() and sha256(LOCAL.read_bytes()).hexdigest() == PIN:
        return str(LOCAL)
    return shutil.which("osqueryi")


def snapshot(proc: psutil.Process, *, connections=False):
    if not proc.is_running():
        raise LookupError("Worker exited")
    cli = executable()
    note = {}
    if cli:
        sql = (TCP if connections else PROCESS).format(pid=int(proc.pid))
        try:
            raw = subprocess.run(
                [cli, "--json", "--disable_extensions=true", "--disable_logging=true", sql],
                stdin=subprocess.DEVNULL, capture_output=True, timeout=2,
                check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
            )
            rows = json.loads(raw.stdout)
            if not proc.is_running() or not rows or any(int(r["pid"]) != proc.pid for r in rows):
                raise LookupError("Missing worker")
            return "osquery", rows, {"osquery_sql": sql}
        except (subprocess.SubprocessError, OSError, ValueError, KeyError, LookupError) as exc:
            note = {"osquery_fallback": type(exc).__name__}
    if connections:
        rows = [dict(pid=proc.pid, local_port=c.laddr.port, remote_port=c.raddr.port, state=c.status)
                for c in proc.net_connections(kind="tcp") if c.raddr and c.raddr.ip == "127.0.0.1"]
    else:
        rows = [dict(pid=proc.pid, parent=proc.ppid(), name=proc.name(), start_time=proc.create_time())]
    return "psutil", rows, note
