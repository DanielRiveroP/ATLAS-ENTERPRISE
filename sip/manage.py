"""Change only this pilot's timer after the owner has confirmed the call."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def manage(limit):
    if not 0 <= limit <= 6 or os.getuid() != 0:
        raise SystemExit("Límite inválido o faltan permisos.")
    path = Path("/etc/atlas-sip.json")
    config = json.loads(path.read_text())
    config["daily_limit"] = limit
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
        json.dump(config, f)
    shutil.chown(f.name, user="root", group="asterisk")
    os.chmod(f.name, 0o640)
    os.replace(f.name, path)
    subprocess.run(["systemctl", "enable" if limit else "disable", "--now", "atlas-sip.timer"], check=True)


if __name__ == "__main__":
    manage(int(sys.argv[1]))
