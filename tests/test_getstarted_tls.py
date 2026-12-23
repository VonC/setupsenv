"""Exercise onboarding with Windows curl and a temporary loopback HTTPS site."""
import http.server
import os
from pathlib import Path
import shutil
import ssl
import subprocess
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
SYSTEM = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"


class Releases(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_HEAD(self):
        if self.path.endswith("/latest"):
            self.send_response(302)
            self.send_header("Location", self.path.removesuffix("latest") + "tag/v1.2.3")
        else:
            self.send_response(200)
        self.end_headers()

    def do_GET(self):
        if self.path == "/downgrade":
            self.send_response(302)
            self.send_header("Location", f"http://localhost:{self.server.server_port}/installer")
            self.end_headers()
            return
        body = b"test archive"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@unittest.skipUnless(os.name == "nt" and shutil.which("openssl"), "Needs Windows and OpenSSL")
class OnboardingTlsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.cert = Path(temp.name) / "cert.pem"
        key = Path(temp.name) / "key.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                        "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost",
                        "-days", "1", "-keyout", key, "-out", cls.cert],
                       check=True, capture_output=True, timeout=30)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cls.cert, key)
        server = http.server.HTTPServer(("127.0.0.1", 0), Releases)
        cls.addClassCleanup(server.server_close)
        server.socket = context.wrap_socket(server.socket, server_side=True)
        cls.url = f"https://localhost:{server.server_port}"
        threading.Thread(target=server.serve_forever, daemon=True).start()
        cls.addClassCleanup(server.shutdown)

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="senv onboarding ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.archives = self.root / "setups"
        self.archives.mkdir()
        # Leave only PeaZip (release lookup) and VS Code (direct URL) to fetch.
        for name in ("PortableGit-test.exe", "gum_test_Windows_x86_64.zip",
                     "npp.test.portable.x64.zip", "SysinternalsSuite-test.zip"):
            (self.archives / name).touch()
        (self.root / "custom" / ".git").mkdir(parents=True)
        (self.root / "custom" / "setup.ini.bat").write_text("@exit /b 0\n")
        shutil.copytree(ROOT / "batcolors", self.root / "batcolors",
                        ignore=shutil.ignore_patterns(".git", "*.png"))
        (self.root / "setup.bat").write_text("@echo setup>installed\n@exit /b 0\n")
        self.env = {k: v for k, v in os.environ.items() if not k.upper().endswith("_PROXY")}
        self.env.update(HOME=str(self.root / "home"), PRGS=str(self.root / "prgs"),
                        PROG=str(self.root / "git"), NOCOLORS="1", NO_PROXY="*",
                        CURL_HOME=str(self.root))
        # An insecure user setting must not override bootstrap verification.
        (self.root / "_curlrc").write_text("insecure\n")
        (self.root / ".curlrc").write_text("insecure\n")
        self.script = (ROOT / "getstarted.bat").read_text()
        for host in ("github.com", "download.sysinternals.com", "update.code.visualstudio.com"):
            self.script = self.script.replace("https://" + host + "/", self.url + "/")

    def bootstrap(self):
        (self.root / "getstarted.bat").write_text(self.script)
        return subprocess.run([SYSTEM / "cmd.exe", "/d", "/c", r".\getstarted.bat"],
                              cwd=self.root, env=self.env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, encoding="oem", errors="replace",
                              timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)

    def check_rejected(self, stage, error=r"curl: \(60\)|SEC_E_UNTRUSTED_ROOT|CERT_TRUST_IS_UNTRUSTED_ROOT"):
        before = set(self.archives.iterdir())
        result = self.bootstrap()
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 5, output)
        self.assertIn(stage, output)
        self.assertRegex(output, error)
        self.assertFalse((self.root / "installed").exists(), output)
        self.assertEqual({p for p in self.archives.iterdir() if not p.name.startswith("_")}, before)

    def test_untrusted_release_lookup_stops_before_install(self):
        self.check_rejected("unable to resolve the latest release")

    def test_untrusted_installer_stops_before_install(self):
        (self.archives / "peazip_portable-test.zip").touch()
        self.check_rejected("download failed")

    def trust_test_site(self):
        # Trust this certificate for these two curl commands only.
        call = '"%syscurl%" -q '
        self.assertEqual(self.script.count(call), 2)
        self.script = self.script.replace(call, call + f'--cacert "{self.cert}" ')

    def test_trusted_site_cannot_redirect_installer_to_http(self):
        self.trust_test_site()
        (self.archives / "peazip_portable-test.zip").touch()
        self.script = self.script.replace("/latest/win32-x64-user/stable", "/downgrade")
        self.check_rejected("download failed", r"curl: \(1\).*http")

    def test_explicitly_trusted_site_resolves_tag_and_downloads(self):
        self.trust_test_site()
        result = self.bootstrap()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((self.root / "installed").is_file())
        for name in ("peazip_portable-1.2.3.WIN64.zip", "VSCodeUserSetup-x64-stable.exe"):
            self.assertEqual((self.archives / name).read_bytes(), b"test archive")
