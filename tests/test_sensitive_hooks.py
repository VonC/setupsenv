"""Check the upgrade of hooks left by old profile archives."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
HEADER = "#!/bin/sh\n# llm-shared managed sensitive hook v1\n"


@unittest.skipUnless(shutil.which("powershell.exe") and shutil.which("git"),
                     "Requires Windows PowerShell and Git")
class SensitiveHookUpgradeTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "old profile"
        subprocess.run(["git", "init", "-q", self.root], check=True)
        self.hooks = self.root / ".git/hooks"
        (self.root / "adm").mkdir()
        self.script = self.root / "adm/repair_sensitive_hooks.ps1"
        shutil.copyfile(ROOT / "adm" / self.script.name, self.script)

    def upgrade(self):
        return subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-File", self.script], check=True, capture_output=True,
            text=True, timeout=30,
        ).stdout

    def test_upgrade_twice_and_run_both_hooks(self):
        python = (self.root / "missing/Scripts/python.exe").as_posix()
        for name in ("pre-commit", "commit-msg"):
            directory = self.hooks / (name + ".d")
            directory.mkdir()
            adapter = "sensitive_" + name.replace("-", "_") + ".py"
            command = f"""exec '{python}' 'C:/old/tools/sensitive_history/{adapter}' "$@"\n"""
            (directory / "90-sensitive").write_bytes((HEADER + command).encode())
            (self.hooks / name).write_bytes(
                f'#!/bin/sh\nexec .git/hooks/{name}.d/90-sensitive "$@"\n'.encode()
            )
        self.assertEqual(self.upgrade().count("Updated "), 2)
        self.assertEqual(self.upgrade(), "")
        for name in ("pre-commit", "commit-msg"):
            result = subprocess.run(
                ["git", "hook", "run", name], cwd=self.root, capture_output=True,
                check=True, text=True, timeout=30,
            )
            self.assertIn("WARNING: sensitive commit check skipped", result.stderr)
            self.assertNotIn("No such file", result.stderr)

    def test_preserve_custom_entry_and_leave_missing_entry_absent(self):
        custom = self.hooks / "pre-commit.d/90-sensitive"
        custom.parent.mkdir()
        content = (HEADER + "exit 7\n").encode()
        custom.write_bytes(content)
        self.assertEqual(self.upgrade(), "")
        self.assertEqual(custom.read_bytes(), content)
        self.assertFalse((self.hooks / "commit-msg.d/90-sensitive").exists())
