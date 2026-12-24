"""Private per-browser recovery for the exercise. Never store API keys or raw session cookies."""
import hashlib
import time
import hmac
import io
import os
from pathlib import Path
import re
import secrets
import sqlite3
import zipfile
from contextlib import closing

FILES = ("cases.sqlite3", "mobile.sqlite3", "sources.sqlite3")
LIMIT = 32*1024*1024


def enabled():
    return bool(os.environ.get("BLOB_READ_WRITE_TOKEN") and len(os.environ.get("ARIADNE_OPERATOR_PASSWORD",""))>=16)


def _seal(value):
    return hmac.new(os.environ["ARIADNE_OPERATOR_PASSWORD"].encode(), b"ariadne-workspace-v1/"+value.encode(), "sha256").hexdigest()


def issue():
    raw=f"{int(time.time()):010d}-"+secrets.token_urlsafe(24)
    return raw+"."+_seal(raw)


def valid(token):
    return bool(token and re.fullmatch(r"[a-zA-Z0-9_-]{43}\.[a-f0-9]{64}",token)
                and hmac.compare_digest(token[44:],_seal(token[:43]))
                and (not re.match(r"^\d{10}-",token) or time.time()-int(token[:10])<28800))


def _key(token):
    return "demo/"+hashlib.sha256(token.encode()).hexdigest()+".zip"


def save(token,folder):
    from vercel.blob import sync as blob
    output=io.BytesIO()
    with zipfile.ZipFile(output,"w",zipfile.ZIP_DEFLATED,compresslevel=2) as archive:
        for filename in FILES:
            p=Path(folder)/filename
            if not p.exists():
                continue
            with closing(sqlite3.connect(p,timeout=3)) as src, closing(sqlite3.connect(":memory:")) as copy:
                src.backup(copy)
                archive.writestr(filename,copy.serialize())
    if sum(f.file_size for f in archive.infolist())>LIMIT:
        raise ValueError("Workspace too large")
    blob.put_blob(_key(token),output.getvalue(),access="private",allow_overwrite=False,
                  content_type="application/zip",cache_control_max_age=60)


def restore(token,folder):
    from vercel.blob import sync as blob
    try:
        data=blob.get_blob(_key(token),access="private").body
    except blob.BlobNotFoundError:
        return False
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if not set(archive.namelist())<=set(FILES) or sum(f.file_size for f in archive.infolist())>LIMIT:
            raise ValueError("Invalid workspace")
        for name in archive.namelist():
            (Path(folder)/name).write_bytes(archive.read(name))
    return True
