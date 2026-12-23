"""Use private process names and ephemeral loopback ports, never the installed Px."""
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest
import uuid

ROOT = Path(__file__).resolve().parents[1]
SYSTEM = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"


@unittest.skipUnless(os.name == "nt", "Needs Windows PowerShell")
class PxControlTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="senv px ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.env = dict(os.environ, HOME=str(self.root), PRGS=str(self.root),
                        HTTPS_PROXY="http://127.0.0.1:1", FATALNOEXIT="1", NOCOLORS="1")
        self.listener = socket.socket()
        self.addCleanup(self.listener.close)
        self.listener.bind(("127.0.0.1", 0))
        self.port = self.listener.getsockname()[1]
        self.listener.listen()
        self.name = "senv" + uuid.uuid4().hex[:10]
        script = (ROOT / "bin/px-control.ps1").read_text()
        self.assertIn("$launcher = 'px'", script)
        self.assertIn("$port = 3128", script)
        script = script.replace("$launcher = 'px'", f"$launcher = '{self.name}'")
        script = script.replace("$port = 3128", f"$port = {self.port}")
        self.helper = self.bin / "px-control.ps1"
        self.helper.write_text(script)
        for name in ("px.bat", "pxkill.bat", "ensure_internet.bat"):
            batch = (ROOT / "bin" / name).read_bytes()
            self.assertNotIn(b"taskkill", batch.lower())
            (self.bin / name).write_bytes(batch)

    def invoke(self, name):
        return subprocess.run([SYSTEM / "cmd.exe", "/d", "/c", ".\\" + name], cwd=self.bin,
                              env=self.env, stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, encoding="oem", errors="replace", timeout=15,
                              creationflags=subprocess.CREATE_NO_WINDOW)

    def test_shutdown_waits_for_listener_after_launcher_exits(self):
        # A harmless launcher with a unique name. The listener outlives it.
        exe = self.root / (self.name + ".exe")
        shutil.copyfile(SYSTEM / "ping.exe", exe)
        proc = subprocess.Popen([exe, "-t", "127.0.0.1"], stdout=subprocess.DEVNULL,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        self.addCleanup(proc.wait, 5)
        self.addCleanup(proc.kill)

        def delayed_close():
            proc.wait()
            time.sleep(0.6)
            self.listener.close()

        closer = threading.Thread(target=delayed_close, daemon=True)
        closer.start()
        result = self.invoke("pxkill.bat")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIsNotNone(proc.poll())
        self.assertEqual(self.listener.fileno(), -1)
        self.assertIn(f"port {self.port} is free", result.stdout)

    def test_free_port_without_launcher(self):
        self.listener.close()
        result = self.invoke("pxkill.bat")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_direct_start_refuses_an_unrelated_listener(self):
        result = self.invoke("px.bat")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(f"port {self.port} is already in use", result.stderr)

    def test_failed_listener_inspection_blocks_stop_and_start(self):
        self.helper.write_text(self.helper.read_text().replace(
            "function Test-PxListener {", "function Test-PxListener { throw 'inspection failed'"))
        for batch in ("pxkill.bat", "px.bat"):
            result = self.invoke(batch)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("inspection failed", result.stderr)

    def offline(self):
        shutil.copytree(ROOT / "batcolors", self.root / "batcolors",
                        ignore=shutil.ignore_patterns(".git", "*.png"))
        (self.bin / "testinternet.bat").write_text("@echo check>>checks\n@exit /b 1\n")

    def test_busy_port_without_launcher_blocks_automatic_restart(self):
        self.offline()
        (self.bin / "px.bat").write_text("@echo unexpected>restarted\n@exit /b 0\n")
        result = self.invoke("ensure_internet.bat")
        self.assertEqual(result.returncode, 22, result.stderr)
        self.assertIn(f"port {self.port} is still in use", result.stderr)
        self.assertFalse((self.bin / "restarted").exists())
        with socket.create_connection(("127.0.0.1", self.port), timeout=1):
            pass

    def test_failed_start_stops_before_second_network_check(self):
        self.offline()
        self.listener.close()
        # PRGS contains no Px executable.
        result = self.invoke("ensure_internet.bat")
        self.assertEqual(result.returncode, 23, result.stderr)
        self.assertIn("Px Start failed", result.stderr)
        self.assertEqual((self.bin / "checks").read_text().splitlines(), ["check"])
