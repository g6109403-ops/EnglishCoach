"""Tests de la mise à jour intégrée (faux GitHub local : aucun appel réseau réel)."""
import io
import os
import re
import shutil
import sys
import tempfile
import threading
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from app import updater  # noqa: E402
from app.updater import ITEMS, Updater, UpdateError, parse_version  # noqa: E402


def release(version, broken=False, drop=None, extra=None):
    """Archive identique à celle de GitHub, avec un autre numéro de version."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for item in ITEMS:
            if item == drop:
                continue
            full = os.path.join(ROOT, item)
            files = [full] if os.path.isfile(full) else [os.path.join(d, f) for d, _, fs in os.walk(full) for f in fs
                                                         if not f.endswith(".pyc")]
            for f in files:
                rel = os.path.relpath(f, ROOT).replace("\\", "/")
                with open(f, "rb") as fh:
                    data = fh.read()
                if rel == "app/config.py":
                    data = re.sub(rb'(?m)^VERSION = "[^"]+"', b'VERSION = "%s"' % version.encode(), data)
                if rel == "app/server.py" and broken:
                    data = b"import module_inexistant\n"
                z.writestr("EnglishCoach-main/" + rel, data)
        for name in extra or []:
            z.writestr(name, "x")
    return buf.getvalue()


class UpdaterTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        os.makedirs(os.path.join(self.dir, "app"))
        self.write("app/config.py", 'VERSION = "1.0.0"\n')
        self.write("app/obsolete.py", "ancien")
        self.write("README.md", "ancien")
        self.files = {}
        files = self.files

        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                data = files.get(self.path)
                self.send_response(200 if data is not None else 404)
                self.send_header("Content-Length", str(len(data or b"")))
                self.end_headers()
                self.wfile.write(data or b"")

            def log_message(self, *a):
                pass

        srv = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.up = Updater(self.dir, "1.0.0", f"http://127.0.0.1:{srv.server_port}")

    def write(self, rel, text):
        with open(os.path.join(self.dir, rel), "w", encoding="utf-8") as f:
            f.write(text)

    def read(self, rel):
        with open(os.path.join(self.dir, rel), encoding="utf-8") as f:
            return f.read()

    def assert_untouched(self):
        self.assertEqual(self.read("app/config.py"), 'VERSION = "1.0.0"\n')
        self.assertEqual(self.read("README.md"), "ancien")
        self.assertFalse(os.path.exists(self.up.work))

    def test_check(self):
        self.assertTrue(self.up.check()["error"])  # 404 : signalé, sans exception
        for version, expected in (("1.0.0", False), ("0.9.9", False), ("1.0.10", True), ("2.0.0", True)):
            self.files["/config.py"] = f'VERSION = "{version}"  # x\n'.encode()
            r = self.up.check(force=True)
            self.assertEqual((r["available"], r["latest"], r["error"]), (expected, version, None))
        self.files["/config.py"] = b'VERSION = "<script>"\n'
        self.assertFalse(self.up.check(force=True)["available"])
        self.assertGreater(parse_version("1.10.0"), parse_version("1.9.9"))

    def test_apply_replaces_everything(self):
        self.files["/main.zip"] = release("1.2.0")
        self.assertEqual(self.up.apply(), "1.2.0")
        self.assertIn('VERSION = "1.2.0"', self.read("app/config.py"))
        self.assertFalse(os.path.exists(os.path.join(self.dir, "app", "obsolete.py")))
        self.assertTrue(all(os.path.exists(os.path.join(self.dir, i)) for i in ITEMS))
        self.assertFalse(os.path.exists(self.up.work))

    def test_bad_archives_change_nothing(self):
        cases = {"corrompue": b"pas un zip", "incomplète": release("1.2.0", drop="web"),
                 "même version": release("1.0.0"), "ne démarre pas": release("1.2.0", broken=True),
                 "chemin piégé": release("1.2.0", extra=["EnglishCoach-main/app/../../evil.py"])}
        for name, data in cases.items():
            with self.subTest(name):
                self.files["/main.zip"] = data
                with self.assertRaises(UpdateError):
                    self.up.apply()
                self.assert_untouched()

    def test_rollback_when_swap_fails(self):
        self.files["/main.zip"] = release("1.2.0")
        real, calls = updater._move, []

        def flaky(src, dst):
            calls.append(src)
            if len(calls) == 3:
                raise PermissionError("verrouillé")
            real(src, dst)

        with mock.patch.object(updater, "_move", flaky), self.assertRaises(UpdateError):
            self.up.apply()
        self.assert_untouched()
        self.assertEqual(self.read("app/obsolete.py"), "ancien")

    def test_git_clone_is_never_overwritten(self):
        os.makedirs(os.path.join(self.dir, ".git"))
        with self.assertRaises(UpdateError):
            self.up.apply()
        self.assert_untouched()

    def test_same_items_as_installer(self):
        with open(os.path.join(ROOT, "tools", "install.ps1"), encoding="utf-8-sig") as f:
            line = re.search(r"\$Items = @\((.*)\)", f.read()).group(1)
        self.assertEqual(tuple(re.findall(r"'([^']+)'", line)), ITEMS)


if __name__ == "__main__":
    unittest.main(verbosity=2)
