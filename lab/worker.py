"""Disposable lab job. No third-party libraries, external addresses or user paths."""
from contextlib import ExitStack
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import secrets
import socket
import sys


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def main():
    origin, ports, size = sys.argv[1:]
    if origin not in ("console", "scheduler") or int(size) not in (128, 262144):
        raise ValueError("Invalid lab job")
    payload = sys.stdin.buffer.readline(2048).strip().ljust(int(size), b".")
    path = Path("workspace.dat")
    path.write_bytes(payload)
    with ExitStack() as stack:
        for port in ports.split(","):
            conn = stack.enter_context(socket.create_connection(("127.0.0.1", int(port)), timeout=6))
            tx = secrets.token_hex(6)
            data = path.read_bytes()
            record = dict(tx=tx, pid=os.getpid(), local_port=conn.getsockname()[1],
                          read_at=timestamp(), sent_at=timestamp())
            with Path("gateway.jsonl").open("a", encoding="utf8") as stream:
                stream.write(json.dumps(record) + "\n")
            conn.sendall(tx.encode() + data)
        conn.settimeout(80)
        conn.recv(1)


if __name__ == "__main__":
    main()
