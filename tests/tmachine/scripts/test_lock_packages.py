# SPDX-License-Identifier: Apache-2.0
import json
import runpy
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
regenerate = runpy.run_path(str(HERE / "lock-packages.py"))["regenerate"]
resolve = runpy.run_path(str(HERE / "resolve.py"))


class LockTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "tests/tmachine"
        (self.root / "scripts").mkdir(parents=True)
        shutil.copy(HERE / "resolve.py", self.root / "scripts")
        shutil.copy(HERE.parent / "packages.json", self.root)
        self.target = self.root / "packages.lock.json"
        shutil.copy(HERE.parent / self.target.name, self.target)
        self.before = self.target.read_bytes()

    def guest(self, args, **kwargs):
        distro = args[-3]
        suffix = "rpm" if distro == "fedora" else "deb"
        pins = [{"url": f"https://example.org/{n}.{suffix}", "sha256": "a" * 64}
                for n in ["z", "a"]]
        result = Path(args[1].split("=", 1)[1]) / "result.json"
        result.write_text(json.dumps(["x86_64", distro, pins]))

    def test_stable_and_scoped(self):
        regenerate(self.root, self.guest)
        first = self.target.read_bytes()
        regenerate(self.root, self.guest)
        self.assertEqual(first, self.target.read_bytes())
        lock = json.loads(first)
        self.assertEqual(lock["aarch64"], json.loads(self.before)["aarch64"])
        self.assertTrue(lock["x86_64"]["ubuntu"][0]["url"].endswith("/a.deb"))

    def test_second_guest_failure(self):
        def fail(args, **kwargs):
            if args[-3] == "fedora":
                raise RuntimeError
            self.guest(args)

        with self.assertRaises(RuntimeError):
            regenerate(self.root, fail)
        self.assertEqual(self.before, self.target.read_bytes())

    def test_wrong_hash(self):
        with patch("urllib.request.urlopen", return_value=self.target.open("rb")):
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                resolve["download"]("https://example.org/a", self.root / "a", "0" * 64)

    def test_signed_subpackage(self):
        rpm = self.root / "git-core-1-2.fc44.x86_64.rpm"
        rpm.write_bytes(b"fixture")
        fn = resolve["fedora"]
        with patch.dict(fn.__globals__, run=lambda *args: {
            "dnf": "", "rpm": "git-1-2.fc44.src.rpm x86_64",
            "rpmkeys": "Signature, key ID 0123456789ABCDEF: OK",
        }[args[0]], download=lambda url, *_: url):
            self.assertEqual(fn({"fedora": ["git-core"]}, self.root), [
                "https://kojipkgs.fedoraproject.org/packages/git/1/2.fc44/"
                "data/signed/89abcdef/x86_64/" + rpm.name
            ])


if __name__ == "__main__":
    unittest.main()
