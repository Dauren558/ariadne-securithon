"""Fetch a pinned official portable CLI. No MSI, service, registry or PATH changes."""
from hashlib import sha256
from pathlib import Path
import platform
import sys
from urllib.request import urlopen
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1] / ".runtime"
VERSION = "5.24.1"
PACKAGE = f"osquery-{VERSION}.windows_x86_64"
SHA256 = "a71d6d3f57b9fb051988c341fd5186c548fcf83bc94f73cc2cc0a83d702391e9"

if __name__ == "__main__":
    if sys.platform != "win32" or platform.machine().lower() not in {"amd64", "x86_64"}:
        sys.exit("Portable package is for Windows x64. Use an existing osqueryi or psutil.")
    ROOT.mkdir(exist_ok=True)
    archive = ROOT / f"osquery-{VERSION}.zip"
    if not archive.exists() or sha256(archive.read_bytes()).hexdigest() != SHA256:
        url = f"https://github.com/osquery/osquery/releases/download/{VERSION}/{PACKAGE}.zip"
        with urlopen(url, timeout=75) as src:
            data = src.read(22_000_000)
        if sha256(data).hexdigest() != SHA256:
            sys.exit("Unexpected release digest")
        archive.write_bytes(data)
    with ZipFile(archive) as z:
        cli = z.read(PACKAGE + "/Program Files/osquery/osqueryi.exe")
    target = ROOT / "osqueryi.exe"
    target.write_bytes(cli)
    print("Portable osqueryi installed in .runtime. SHA-256", sha256(cli).hexdigest())
