"""Exercise the Firefox resolver with deterministic curl responses on Windows."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
NAME = "FirefoxPortable_161.0_English.paf.exe"

# Use the same curl arguments as the real script, including the encoded path.
MOCK = r"""
$name = 'FirefoxPortable_161.0_English.paf.exe'
$archive = "Mozilla%20Firefox%2C%20Portable%20Ed./release/$name"
function curl.exe {
    $url = $args[$args.IndexOf('--url') + 1]
    $global:LASTEXITCODE = 0
    if ($args -contains '--head') {
        if ($env:SCENARIO -eq '403') {
            $global:LASTEXITCODE = 22
            return 'HTTP/1.1 403 Forbidden'
        }
        return "https://primary.example/$name"
    }
    if ($url -eq "https://primary.example/$name") {
        if ($env:SCENARIO -ne 'primary') { $global:LASTEXITCODE = 22; return }
    } elseif ($url -like 'https://sourceforge.net/projects/portableapps/rss*') {
        return "<rss><channel><item><link>https://sourceforge.net/projects/portableapps/files/$archive/download</link></item></channel></rss>"
    } elseif ($url -ne "https://mirror.example/project/portableapps/$archive" -or $env:SCENARIO -eq 'primary') {
        throw "Unexpected download URL $url"
    }
    $output = $args[$args.IndexOf('--output') + 1]
    [IO.File]::WriteAllBytes($output, [byte[]](77, 90))
    if ($env:SCENARIO -eq 'both-fail') { $global:LASTEXITCODE = 18 }
}
& .\bin\dwl_firefox.ps1 -SetupDir $env:SETUP_FIXTURE -Mirror https://mirror.example
exit $LASTEXITCODE
"""


@unittest.skipUnless(os.name == "nt", "Requires Windows PowerShell")
class FirefoxMirrorTest(unittest.TestCase):
    def test_primary_and_fallback_downloads(self):
        for scenario in ("primary", "403", "primary-download-fails", "both-fail"):
            with self.subTest(scenario=scenario), tempfile.TemporaryDirectory() as setup:
                result = subprocess.run(
                    ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", MOCK],
                    cwd=ROOT, env=dict(os.environ, SCENARIO=scenario, SETUP_FIXTURE=setup),
                    capture_output=True, text=True, timeout=30,
                )
                if scenario == "both-fail":
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(list(Path(setup).iterdir()), [])
                    self.assertEqual(result.stdout.strip(), "")
                else:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout.strip(), NAME)
                    self.assertEqual((Path(setup) / NAME).read_bytes(), b"MZ")
