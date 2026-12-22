"""Exercise build_all with temporary profiles and a local stand-in for build.bat."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


@unittest.skipUnless(os.name == "nt", "Requires cmd.exe")
class BuildAllTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="senv build ")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for folder in ("adm", "custom", "builds"):
            (self.root / folder).mkdir()
        script = Path(__file__).resolve().parents[1] / "adm" / "build_all.bat"
        shutil.copy(script, self.root / "adm")
        (self.root / "adm" / "build.bat").write_text(
            '@echo off\n'
            '>>"%~dp0calls.txt" echo %1\n'
            'if "%1"=="%FAIL_PROFILE%" exit /b 1\n'
            'exit /b 0\n',
            encoding="ascii",
        )
        self.log = self.root / "builds" / "build_all.log"

    def run_build(self, fail=""):
        return subprocess.run(
            ["cmd.exe", "/d", "/c", r"adm\build_all.bat"],
            cwd=self.root, env=dict(os.environ, FAIL_PROFILE=fail),
            capture_output=True, timeout=15,
        )

    def test_builds_each_profile_once_and_reports_failure(self):
        profiles = ["team", "team_a", "team_b_test"]
        for name in profiles:
            (self.root / "custom" / f"setupsdir_{name}.bat").touch()
        calls = self.root / "adm" / "calls.txt"
        self.assertEqual(self.run_build("team_a").returncode, 1)
        self.assertCountEqual(calls.read_text().splitlines(), profiles)
        self.assertEqual(self.log.read_text().strip(), "build.bat team_a failed")
        calls.unlink()
        self.assertEqual(self.run_build().returncode, 0)
        self.assertCountEqual(calls.read_text().splitlines(), profiles)
        self.assertFalse(self.log.exists())

    def test_missing_profiles_is_an_error(self):
        self.assertEqual(self.run_build().returncode, 1)


@unittest.skipUnless(os.name == "nt", "Requires robocopy and fc.exe")
class CopyArchiveTest(unittest.TestCase):
    def test_detects_an_old_archive_with_the_same_size_and_time(self):
        with tempfile.TemporaryDirectory(prefix="senv copy ") as tmp:
            root = Path(tmp)
            script = Path(__file__).resolve().parents[1] / "adm" / "copy_archive.bat"
            shutil.copy(script, root)
            source, target = root / "source", root / "team share"
            source.mkdir()
            target.mkdir()
            archive = source / "profile.exe"
            remote = target / archive.name
            command = ["cmd.exe", "/d", "/c", "copy_archive.bat",
                       source.name, target.name, archive.name, "verify"]

            def copy():
                return subprocess.run(command, cwd=root, capture_output=True, timeout=30)

            self.assertNotEqual(copy().returncode, 0)
            archive.write_bytes(b"new")
            self.assertEqual(copy().returncode, 0)
            self.assertEqual(remote.read_bytes(), archive.read_bytes())
            remote.write_bytes(b"old")
            shutil.copystat(archive, remote)
            self.assertNotEqual(copy().returncode, 0)
