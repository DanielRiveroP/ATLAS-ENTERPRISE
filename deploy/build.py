"""Bundle the installer without Git history, models, personal data or credentials."""
from io import BytesIO
from pathlib import Path
import subprocess
import sys
import tarfile
import zipfile

root = Path(__file__).resolve().parents[1]
subprocess.run([sys.executable, str(root / "cloud/build.py")], check=True)
out = root / "data/ATLAS.pyz"
payload = BytesIO()
with tarfile.open(fileobj=payload, mode="w:gz") as archive:
    for f in [*sorted((root / "atlas").glob("*.py")), root / "sip/prepare.py", root / "sip/manage.py"]:
        archive.add(f, arcname=f.relative_to(root).as_posix(), recursive=False)
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    z.write(root / "deploy/home.py", "__main__.py")
    z.write(root / "data/atlas-worker.mjs", "worker.mjs")
    z.writestr("payload.tar.gz", payload.getvalue())
print(out)
