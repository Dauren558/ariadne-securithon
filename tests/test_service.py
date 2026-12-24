from datetime import datetime
import os
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import pytest

from fabric import Fabric
from soc import service
from soc.catalog import Catalog


def read(sql):
    c = service.catalog()
    with Fabric(c.alerts, c.tables) as db:
        return db.select(sql)


def test_live_service_only():
    c = service.catalog()
    assert isinstance(c, Catalog)
    assert c.alerts == {"local":None} and c.facts == {"local":{}}
    assert {t.name for t in c.tables} == {"processes","connections","threads","files","metrics"}
    [proc] = read("SELECT * FROM processes")
    assert proc["pid"] == os.getpid() and proc["ppid"] == os.getppid()
    assert proc["scope_id"] == proc["node"] == "local"
    assert datetime.fromisoformat(proc["started_at"]).tzinfo
    assert proc["thread_count"] >= 1 and proc["memory_mb"] > 0 and proc["cpu_seconds"] >= 0
    assert not {"cmdline","path","username","exe","environment"}.intersection(proc)
    rows = read("""SELECT p.pid,t.thread_id,t.cpu_seconds,m.uptime_seconds
                   FROM processes p JOIN threads t ON p.pid=t.pid
                   JOIN metrics m ON p.pid=m.pid""")
    assert rows and all(r["pid"] == os.getpid() and r["uptime_seconds"] >= 0 for r in rows)


def test_lazy_read_once_per_query(monkeypatch):
    calls = []
    def metrics():
        calls.append("metrics")
        yield {"pid":os.getpid(), "uptime_seconds":1}
    def other():
        raise AssertionError("An unrelated source was accessed")
    monkeypatch.setattr(service, "_metrics", metrics)
    for name in ("_processes","_threads","_files","_connections"):
        monkeypatch.setattr(service, name, other)
    c = service.catalog()
    assert not calls
    with Fabric(c.alerts, c.tables) as db:
        assert db.select("SELECT a.pid FROM metrics a JOIN metrics b ON a.pid=b.pid") == [{"pid":os.getpid()}]
        assert calls == ["metrics"]


def test_filters_foreign_addresses_and_empty_results(monkeypatch):
    streams = []
    def add(local, peer=None):
        streams.append(SimpleNamespace(type=socket.SOCK_STREAM, laddr=(local,7654),
                                       raddr=(peer,54321) if peer else (), status="LISTEN" if not peer else "ESTABLISHED"))
    proc = SimpleNamespace(pid=os.getpid(),net_connections=lambda kind:streams)
    monkeypatch.setattr(service.psutil,"Process",lambda:proc)
    add("0.0.0.0")
    add("::")
    add("127.0.0.1","203.0.113.4")
    add("192.0.2.1","127.0.0.1")
    assert read("SELECT * FROM connections") == []
    add("127.0.0.1")
    add("::1","::1")
    rows = read("SELECT * FROM connections")
    assert len(rows) == 2
    assert rows[0]["remote_address"] is None and rows[0]["remote_port"] is None
    assert rows[1]["remote_address"] == "::1"
    assert {r["pid"] for r in rows} == {os.getpid()}


def test_file_metadata_restricted_to_project_sources(monkeypatch):
    with TemporaryDirectory() as tmp:
        root = Path(tmp) / "project"
        for name in ("soc", "lab", "fabric", "other"):
            (root/name).mkdir(parents=True)
            (root/name/"test.py").write_text("placeholder",encoding="utf8")
        (root/"app.py").touch()
        (root/"secrets.py").touch()
        (root/"soc"/"ignore.log").touch()
        (root/"soc"/"nested").mkdir()
        (root/"soc"/"nested"/"other.py").touch()
        monkeypatch.setattr(service,"ROOT",root)
        rows = read("SELECT * FROM files")
        assert {r["path"] for r in rows} == {"app.py","soc/test.py","fabric/test.py","lab/test.py"}
        assert all(r["size_bytes"] >= 0 and r["modified_ns"] > 0 for r in rows)
        assert all(str(root) not in str(row) and "content" not in row for row in rows)


def test_reparse_points_are_not_followed():
    class LinkEntry:
        def stat(self, *, follow_symlinks):
            assert follow_symlinks is False
            return SimpleNamespace(st_file_attributes=service.stat.FILE_ATTRIBUTE_REPARSE_POINT)
    assert service._metadata(LinkEntry(), lambda mode:True) is None


def test_boundaries_and_row_limit(monkeypatch):
    monkeypatch.setattr(service,"_threads",lambda:({"thread_id":i} for i in range(250)))
    assert len(read("SELECT * FROM threads")) == 200
    for table in service.catalog().tables:
        with pytest.raises(ValueError):
            list(table.read("other"))
