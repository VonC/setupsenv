"""Exercise the Windows startup scripts without launching desktop programs."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.name == "nt", "Requires cmd.exe")
class StartupTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="startup test ")
        self.addCleanup(temp.cleanup)
        self.cwd = Path(temp.name)
        self.bin = self.cwd / "home bin"
        self.bin.mkdir()
        self.launcher = self.bin / "startup.bat"
        self.local = self.bin / "startup.local.bat"
        self.tray = self.cwd / "git/message-harbor/mhtray.cmd"
        self.tray.parent.mkdir(parents=True)
        self.source = ROOT / "bin/startup.bat"

    def batch(self, command, status=0):
        result = subprocess.run(
            "cmd.exe /d /c call " + command,
            cwd=self.cwd, env=dict(os.environ, PROG=str(self.cwd)),
            capture_output=True, timeout=15,
        )
        self.assertEqual(result.returncode, status, result)
        return result.stdout.splitlines()

    def install(self):
        self.batch(f'"{ROOT / "installs/install_startup.bat"}" "{self.bin}"')

    def test_only_the_sibling_extension_runs_without_a_tray(self):
        (self.cwd / self.local.name).write_text("@exit /b 31\n")
        self.install()
        self.assertFalse(self.launcher.exists())
        self.local.write_text("@echo %~1 %~2\n@exit /b 17\n")
        self.install()
        lines = self.batch(f'"{self.launcher}" "two words" three', 17)
        self.assertEqual(lines, [b"two words three"])

    def test_tray_failure_does_not_skip_local_startup(self):
        self.tray.write_text("@echo tray\n@exit /b 7\n")
        self.install()
        self.assertEqual(self.batch(f'"{self.launcher}"', 7), [b"tray"])
        self.local.write_text("@echo local\n@exit /b 0\n")
        self.assertEqual(self.batch(f'"{self.launcher}"'), [b"tray", b"local"])
        self.tray.unlink()
        self.local.unlink()
        self.assertEqual(self.batch(f'"{self.launcher}"'), [])

    def test_upgrade_preserves_personal_scripts(self):
        previous = (
            "@echo off\n"
            "rem wtp.startup.bat has already loaded the global senv.\n"
            'if not exist "%PROG%\\git\\message-harbor\\mhtray.cmd" exit /b 0\n'
            'call "%PROG%\\git\\message-harbor\\mhtray.cmd"\n'
            "exit /b %errorlevel%\n"
        )
        self.local.write_text("@echo local\n")
        self.launcher.write_text(previous + "rem personal\n")
        self.install()
        self.assertEqual(self.launcher.read_text(), previous + "rem personal\n")
        self.launcher.write_text(previous)
        self.install()
        self.assertEqual(self.launcher.read_bytes(), self.source.read_bytes())
        self.assertEqual(self.local.read_text(), "@echo local\n")
