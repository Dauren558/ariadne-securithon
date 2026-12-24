"""Create a portable source + UI bundle using an explicit file allowlist."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
NAME = "ARIADNE-SECURITHON"
FILES = [".gitignore","vercel.json",".python-version","api/index.py","app.py","start.cmd","start-claude.cmd","README.md","requirements.txt","web/index.html",
         "web/package-lock.json","web/package.json"]
for directory in ("soc","lab","fabric","tools","tests","docs","examples","web/src","web/public","web/dist"):
    FILES.extend(str(p.relative_to(ROOT).as_posix()) for p in sorted((ROOT/directory).rglob("*"))
                 if p.is_file() and p.name not in {"jury-review.md","usability.md"} and "__pycache__" not in p.parts and p.suffix not in {".pyc",".log",".db"})
assert "web/dist/index.html" in FILES and "docs/catalog.html" in FILES
for extra in ("output/Ariadne.pptx", "output/pdf/Ariadne-one-page.pdf", "output/pdf/Ariadne-live.pdf", "output/pdf/Ariadne-speaker.pdf"):
    if (ROOT/extra).is_file():
        FILES.append(extra)
with ZipFile(ROOT/(NAME+".zip"), "w", compression=ZIP_DEFLATED) as archive:
    for path in FILES:
        archive.write(ROOT/path, NAME+"/"+path)
    for lib in ("react","react-dom","scheduler","lucide-react","three","@fontsource-variable/inter",
                "@fontsource-variable/golos-text","@fontsource-variable/jetbrains-mono"):
        archive.write(ROOT/"web"/"node_modules"/lib/"LICENSE",
                      NAME+"/licenses/"+lib.replace("/","-")+".txt")
with ZipFile(ROOT/(NAME+".zip")) as archive:
    assert archive.testzip() is None
    print(len(archive.namelist()), "files, ZIP verified")
