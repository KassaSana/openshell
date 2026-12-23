# SPDX-License-Identifier: Apache-2.0
"""Run only inside the disposable guest prepared by lock-packages.yaml."""

import hashlib
import json
import platform
import re
import shutil
import subprocess
import tempfile
import urllib.request
from pathlib import Path


def run(*args):
    return subprocess.check_output(args, text=True).strip()


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def download(url, path, expected):
    with urllib.request.urlopen(url, timeout=120) as source, path.open("wb") as out:
        shutil.copyfileobj(source, out)
    if digest(path) != expected:
        raise ValueError(f"hash mismatch for {url}")
    return {"url": url, "sha256": expected}


def ubuntu(req, arch, work):
    cpu = {"aarch64": "arm64", "x86_64": "amd64"}[arch]
    archive = "ubuntu-ports" if cpu == "arm64" else "ubuntu"
    base = f"https://snapshot.ubuntu.com/{archive}/{req['snapshot']}"
    sources = work / "snapshot.list"
    sources.write_text(f"deb [check-valid-until=no] {base}/ noble main universe restricted multiverse\n")
    opts = ["-o", f"Dir::Etc::sourcelist={sources}", "-o", "Dir::Etc::sourceparts=-"]
    run("apt-get", *opts, "-o", "APT::Update::Error-Mode=any", "update")
    pins = []
    local = []
    for package, hashes in req["docker"].items():
        name = f"{package}_{cpu}.deb"
        url = f"https://download.docker.com/linux/ubuntu/dists/noble/pool/stable/{cpu}/{name}"
        local.append(work / name)
        pins.append(download(url, local[-1], hashes[arch]))
    cache = work / "archives"
    (cache / "partial").mkdir(parents=True)
    run("apt-get", *opts, "-o", f"Dir::Cache::archives={cache}", "--download-only",
        "--no-install-recommends", "--no-remove", "-y", "install", *local, *req["ubuntu"])
    for deb in cache.glob("*.deb"):
        if any(deb.name == path.name for path in local):
            continue
        package = run("dpkg-deb", "-f", deb, "Package")
        version = run("dpkg-deb", "-f", deb, "Version")
        info = run("apt-cache", *opts, "show", f"{package}={version}")
        fields = dict(re.findall(r"^(Filename|SHA256): (.+)$", info, re.M))
        if digest(deb) != fields["SHA256"]:
            raise ValueError(f"unexpected package: {deb}")
        pins.append({"url": base + "/" + fields["Filename"], "sha256": fields["SHA256"]})
    return pins


def fedora(req, work):
    run("dnf", "-y", "--repo=fedora", "--setopt=install_weak_deps=False",
        "install", "--downloadonly", f"--destdir={work}", *req["fedora"])
    pins = []
    for rpm in work.glob("*.rpm"):
        source, cpu = run("rpm", "-qp", "--qf", "%{SOURCERPM} %{ARCH}", rpm).split()
        build = source.removesuffix(".src.rpm").rsplit("-", 2)
        key = re.search(r"key (?:ID )?([0-9a-fA-F]{8,})", run("rpmkeys", "-Kv", rpm), re.I)
        if not key:
            raise ValueError(f"missing signing key for {rpm}")
        directory = f"data/signed/{key[1][-8:].lower()}/{cpu}"
        url = f"https://kojipkgs.fedoraproject.org/packages/{'/'.join(build)}/{directory}/{rpm.name}"
        pins.append(download(url, work / "verified", digest(rpm)))
    return pins


if __name__ == "__main__":
    root = Path(__file__).parent
    requests = json.loads((root / "requests.json").read_text())
    machine = platform.machine()
    distro = platform.freedesktop_os_release()["ID"]
    with tempfile.TemporaryDirectory() as temp:
        if distro == "ubuntu":
            packages = ubuntu(requests, machine, Path(temp))
        elif distro == "fedora":
            packages = fedora(requests, Path(temp))
        else:
            raise ValueError(distro)
    (root / "result.json").write_text(json.dumps([machine, distro, packages]))
