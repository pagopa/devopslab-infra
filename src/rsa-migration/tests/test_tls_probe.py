import json
import os
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

from tls_probe import resolve_addresses


HERE = Path(__file__).resolve().parent


class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        forbidden = self.path == "/forbidden"
        self.send_response(403 if forbidden else 200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Set-Cookie", "header-secret")
        self.end_headers()
        self.wfile.write(b"body-secret" if forbidden else b"healthy\n" + b"x" * 200)

    def log_message(self, *_):
        pass


@unittest.skipUnless(shutil.which("openssl"), "OpenSSL CLI is required for a local test certificate")
class ProbeTests(unittest.TestCase):
    def test_fresh_dns_precedes_stale_system_cache(self):
        dig_result = mock.Mock(returncode=0, stdout="172.213.152.134\n")
        system_result = [
            (2, 1, 6, "", ("172.205.105.163", 443)),
        ]
        with (
            mock.patch("tls_probe.shutil.which", return_value="/usr/bin/dig"),
            mock.patch("tls_probe.subprocess.run", return_value=dig_result) as dig_run,
            mock.patch("tls_probe.socket.getaddrinfo", return_value=system_result),
        ):
            addresses = resolve_addresses("api.devopslab.pagopa.it", 443)

        self.assertEqual(addresses, ["172.213.152.134", "172.205.105.163"])
        dig_run.assert_called_once_with(
            ["/usr/bin/dig", "+short", "+time=2", "+tries=1",
             "api.devopslab.pagopa.it", "A"],
            check=False, capture_output=True, text=True, timeout=4,
        )

    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.cert = self.root / "cert.pem"
        self.key = self.root / "key.pem"
        subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
             "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost",
             "-keyout", str(self.key), "-out", str(self.cert)],
            check=True, capture_output=True, timeout=10,
        )

    def start_server(self, minimum=ssl.TLSVersion.TLSv1_3, maximum=ssl.TLSVersion.TLSv1_3):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version, context.maximum_version = minimum, maximum
        context.load_cert_chain(self.cert, self.key)
        server = HTTPServer(("127.0.0.1", 0), HealthHandler)
        self.addCleanup(server.server_close)
        server.socket = context.wrap_socket(server.socket, server_side=True)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.url = f"https://localhost:{server.server_port}"

    def run_probe(
        self, path, *, trust=True, wrapper=False, default_config=False,
        tls12="reject", tls13="accept",
    ):
        config = self.root / "local targets.json"
        config.write_text(json.dumps([{
            "name": "local health", "url": self.url + path,
            "tls12": tls12, "tls13": tls13, "health": True, "preview": True,
        }]), encoding="utf-8")
        if default_config:
            shutil.copy2(config, self.root / "endpoints.local.json")
        env = {"PATH": f"{Path(sys.executable).parent}{os.pathsep}{os.defpath}", "HOME": str(self.root),
               "PYTHONIOENCODING": "utf-8"}
        if trust:
            env["SSL_CERT_FILE"] = str(self.cert)
        command = [str(self.root / "run.sh")] if wrapper else [sys.executable, str(HERE / "tls_probe.py")]
        args = [] if wrapper and default_config else [str(config)]
        return subprocess.run(
            [*command, *args], cwd=self.root, env=env,
            capture_output=True, text=True, timeout=15,
        )

    def test_exact_versions_and_wrapper_reuse(self):
        self.start_server()
        for name in ("run.sh", "tls_probe.py"):
            shutil.copy2(HERE / name, self.root / name)
        first = self.run_probe("/health?discard=query-secret", wrapper=True, default_config=True)
        self.assertEqual(first.returncode, 0, first.stderr + first.stdout)
        self.assertIn("Creating .venv", first.stderr)
        second = self.run_probe("/health", wrapper=True)
        self.assertEqual(second.returncode, 0, second.stderr + second.stdout)
        self.assertNotIn("Creating .venv", second.stderr)
        self.assertIn("TLS endpoint report", first.stdout)
        self.assertIn("Configuration: endpoints.local.json", first.stdout)
        self.assertIn("[1/1] local health", first.stdout)
        self.assertIn(f"Endpoint: GET {self.url}/health", first.stdout)
        self.assertIn("Resolved addresses:", first.stdout)
        self.assertIn("TLS 1.2 | expected: reject", first.stdout)
        self.assertIn("TLS 1.3 | expected: accept", first.stdout)
        self.assertIn("TLS 1.2: rejected", first.stdout)
        self.assertIn("TLS 1.3: negotiated", first.stdout)
        self.assertIn("HTTP 200 OK", first.stdout)
        self.assertIn("✅ PASSED", first.stdout)
        self.assertIn("healthy", first.stdout)
        self.assertIn("truncated", first.stdout)
        self.assertNotIn("x" * 161, first.stdout)
        self.assertNotIn("query-secret", first.stdout)
        self.assertNotIn("header-secret", first.stdout)

    def test_required_tls12_cannot_pass_via_tls13_fallback(self):
        self.start_server()
        result = self.run_probe("/health", tls12="accept")
        self.assertEqual(result.returncode, 1, result.stderr + result.stdout)
        self.assertIn("TLS 1.2: rejected", result.stdout)
        self.assertIn("TLS 1.3: negotiated", result.stdout)

    def test_http_failure_preserves_successful_tls(self):
        self.start_server()
        result = self.run_probe("/forbidden")
        self.assertEqual(result.returncode, 1, result.stderr + result.stdout)
        self.assertIn("TLS 1.3: negotiated", result.stdout)
        self.assertIn("HTTP 403 Forbidden", result.stdout)
        self.assertNotIn("body-secret", result.stdout)

    def test_untrusted_certificate_is_inconclusive(self):
        self.start_server()
        result = self.run_probe("/health", trust=False)
        self.assertEqual(result.returncode, 1, result.stderr + result.stdout)
        self.assertIn("certificate verification failed", result.stdout)
        self.assertIn("1 inconclusive", result.stdout)

    def test_tls12_only_server(self):
        self.start_server(ssl.TLSVersion.TLSv1_2, ssl.TLSVersion.TLSv1_2)
        result = self.run_probe("/health", tls12="accept", tls13="reject")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertIn("TLS 1.2: negotiated (TLSv1.2) | HTTP 200 OK", result.stdout)
        self.assertIn("TLS 1.3: rejected", result.stdout)


if __name__ == "__main__":
    unittest.main()
