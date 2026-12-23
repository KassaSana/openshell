# SPDX-License-Identifier: Apache-2.0
"""Regenerate both package layers for the host's guest architecture."""

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]


def regenerate(root, runner=subprocess.run):
    target = root / "packages.lock.json"
    lock = json.loads(target.read_text())
    machine = None
    for distro, suffix in (("ubuntu", ".deb"), ("fedora", ".rpm")):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            shutil.copy(root / "scripts/resolve.py", work)
            shutil.copy(root / "packages.json", work / "requests.json")
            runner(["env", f"TMACHINE_LOCK_DIR={tmp}", "nix", "run", ".#tmachine", "--",
                    "test", distro, "none", "lock-packages"], cwd=root.parents[1], check=True)
            arch, actual, pins = json.loads((work / "result.json").read_text())
        if actual != distro or arch not in lock or machine not in (None, arch) or not pins:
            raise ValueError(f"unexpected guest result for {distro}")
        machine = arch
        names = set()
        for pin in pins:
            url = urlsplit(pin["url"])
            name = Path(url.path).name
            if (url.scheme != "https" or not name.endswith(suffix) or name in names
                    or not re.fullmatch("[a-f0-9]{64}", pin["sha256"])):
                raise ValueError(f"invalid or duplicate package: {name}")
            names.add(name)
        lock[arch][distro] = sorted(pins, key=lambda pin: pin["url"])
    with tempfile.TemporaryDirectory(dir=root) as stage:
        output = Path(stage) / target.name
        output.write_text(json.dumps(lock, indent=2, sort_keys=True) + "\n")
        output.replace(target)


if __name__ == "__main__":
    regenerate(ROOT)
