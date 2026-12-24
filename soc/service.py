"""Live, read-only Fabric bindings for the Python service itself."""
from datetime import datetime, timezone
from ipaddress import ip_address
from itertools import islice
from pathlib import Path
import socket
import stat
import sys
from time import time

import psutil

from fabric import Table
from .catalog import Catalog
from .domain import now


ROOT = Path(__file__).absolute().parents[1]
MAX_ROWS = 200
NODE = "local"
COMMON = ("node", "source", "collected_at")


def _iso(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat(timespec="microseconds")


def _stats(proc):
    cpu = proc.cpu_times()
    return dict(pid=proc.pid, memory_mb=round(proc.memory_info().rss / (1024 ** 2), 3),
                thread_count=proc.num_threads(), cpu_seconds=round(cpu.user + cpu.system, 6))


def _processes():
    proc = psutil.Process()
    with proc.oneshot():
        started = proc.create_time()
        name = proc.name()
        script = getattr(sys.modules.get("__main__"), "__file__", None)
        app = script and Path(script).absolute() == ROOT / "app.py"
        yield dict(**_stats(proc), ppid=proc.ppid(), program="app.py" if app else name,
                   name=name, started_at=_iso(started), created=started, origin="local")


def _metrics():
    proc = psutil.Process()
    with proc.oneshot():
        yield dict(**_stats(proc), uptime_seconds=round(max(0, time()-proc.create_time()), 3))


def _threads():
    proc = psutil.Process()
    for thread in proc.threads():
        yield dict(pid=proc.pid, thread_id=thread.id, user_seconds=thread.user_time,
                   system_seconds=thread.system_time,
                   cpu_seconds=round(thread.user_time + thread.system_time, 6))


def _loopback(endpoint):
    if not endpoint:
        return None
    try:
        address = ip_address(endpoint[0].split("%", 1)[0])
    except ValueError:
        return None
    mapped = getattr(address, "ipv4_mapped", None)
    if (mapped or address).is_loopback:
        return str(address)
    return None


def _connections():
    proc = psutil.Process()
    protocols = {socket.SOCK_STREAM:"TCP", socket.SOCK_DGRAM:"UDP"}
    for row in proc.net_connections(kind="inet"):
        local, peer = _loopback(row.laddr), _loopback(row.raddr)
        if not local or (row.raddr and not peer) or row.type not in protocols:
            continue
        yield dict(pid=proc.pid, protocol=protocols[row.type], status=row.status,
                   local_address=local, local_port=row.laddr[1],
                   remote_address=peer, remote_port=row.raddr[1] if peer else None)


def _metadata(path, check_type):
    try:
        info = path.stat(follow_symlinks=False)
    except OSError:
        return None
    # Also exclude Windows junctions, which may not look like ordinary symlinks.
    if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        return None
    if check_type(info.st_mode):
        return info
    return None


def _project_paths():
    yield ROOT / "app.py"
    for name in ("soc", "lab", "fabric"):
        directory = ROOT / name
        if not _metadata(directory, stat.S_ISDIR):
            continue
        # No recursion into subdirectories, environment folders, or external paths.
        try:
            yield from sorted(directory.glob("*.py"))
        except OSError:
            continue


def _files():
    if not _metadata(ROOT, stat.S_ISDIR):
        return
    for path in _project_paths():
        info = _metadata(path, stat.S_ISREG)
        if not info or info.st_nlink > 1:
            continue
        yield dict(path=path.relative_to(ROOT).as_posix(), name=path.name,
                   size_bytes=info.st_size, modified_at=_iso(info.st_mtime),
                   modified_ns=info.st_mtime_ns)


def _bind(name, fields, source, reader):
    def read(scope):
        if scope != NODE:
            raise ValueError("Выбранный узел не относится к локальному сервису.")
        timestamp = now()
        try:
            for row in islice(reader(), MAX_ROWS):
                yield dict(**row, node=NODE, source=source, collected_at=timestamp)
        except (psutil.Error, OSError) as exc:
            raise ValueError("Не удалось получить данные локального сервиса.") from exc

    return Table(name, (*fields.split(), *COMMON), read)


class _ServiceCatalog(Catalog):
    def _coverage(self, scope):
        # There is no investigation history in this live scope.
        return ()


def catalog() -> Catalog:
    """Building the catalog performs no collection. Each table reads on demand."""
    binding = _ServiceCatalog({NODE: None}, {NODE: {}})
    binding.tables = [
        _bind("processes", "pid ppid program name started_at created memory_mb thread_count cpu_seconds origin",
              "psutil.processes", _processes),
        _bind("connections", "pid protocol local_address local_port remote_address remote_port status",
              "psutil.net_connections", _connections),
        _bind("threads", "pid thread_id user_seconds system_seconds cpu_seconds",
              "psutil.threads", _threads),
        _bind("files", "path name size_bytes modified_at modified_ns", "project.stat", _files),
        _bind("metrics", "pid uptime_seconds memory_mb cpu_seconds thread_count",
              "psutil.metrics", _metrics),
    ]
    return binding
