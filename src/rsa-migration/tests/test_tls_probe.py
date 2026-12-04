import json
import os
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import tls_probe
from tls_probe import resolve_addresses


HERE = Path(__file__).resolve().parent


class HealthHandler(BaseHTTPRequestHandler):
    delay_seconds = 0.0

    def do_GET(self):
        if self.delay_seconds:
            time.sleep(self.delay_seconds)
        forbidden = self.path == "/forbidden"
        self.send_response(403 if forbidden else 200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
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
            ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "30",
             "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost,DNS:test.local",
             "-keyout", str(self.key), "-out", str(self.cert)],
            check=True, capture_output=True, timeout=10,
        )

    def start_server(
        self,
        minimum=ssl.TLSVersion.TLSv1_3,
        maximum=ssl.TLSVersion.TLSv1_3,
        *,
        ciphers: str | None = None,
        delay_seconds: float = 0.0,
    ):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version, context.maximum_version = minimum, maximum
        if ciphers:
            context.set_ciphers(ciphers)
        context.load_cert_chain(self.cert, self.key)

        class ConfiguredHandler(HealthHandler):
            pass

        ConfiguredHandler.delay_seconds = delay_seconds
        server = ThreadingHTTPServer(("127.0.0.1", 0), ConfiguredHandler)
        self.addCleanup(server.server_close)
        server.socket = context.wrap_socket(server.socket, server_side=True)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        url = f"https://localhost:{server.server_port}"
        self.url = url
        return url

    def run_probe(
        self, path, *, trust=True, wrapper=False, default_config=False,
        tls12="reject", tls13="accept", extra_args: list[str] | None = None,
        records: list[dict] | None = None,
    ):
        config = self.root / "local targets.json"
        payload = records if records is not None else [{
            "name": "local health", "url": self.url + path,
            "tls12": tls12, "tls13": tls13, "health": True, "preview": True,
        }]
        config.write_text(json.dumps(payload), encoding="utf-8")
        if default_config:
            shutil.copy2(config, self.root / "endpoints.local.json")
        env = {"PATH": f"{Path(sys.executable).parent}{os.pathsep}{os.defpath}", "HOME": str(self.root),
               "PYTHONIOENCODING": "utf-8"}
        if trust:
            env["SSL_CERT_FILE"] = str(self.cert)
        command = [str(self.root / "run.sh")] if wrapper else [sys.executable, str(HERE / "tls_probe.py")]
        args = [] if wrapper and default_config else [str(config)]
        if extra_args:
            args = [*extra_args, *args]
        return subprocess.run(
            [*command, *args], cwd=self.root, env=env,
            capture_output=True, text=True, timeout=20,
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

    def test_wrapper_accepts_flags_with_default_config(self):
        self.start_server()
        for name in ("run.sh", "tls_probe.py"):
            shutil.copy2(HERE / name, self.root / name)
        result = self.run_probe(
            "/health", wrapper=True, default_config=True, extra_args=["--workers", "2", "--quiet"]
        )
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertIn("Configuration: endpoints.local.json", result.stdout)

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

    def test_report_includes_full_tls_details_cert_and_posture(self):
        self.start_server(ssl.TLSVersion.TLSv1_2, ssl.TLSVersion.TLSv1_3)
        result = self.run_probe("/health", tls12="accept", tls13="accept")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        # Overview matrix and side-by-side TLS 1.2 vs TLS 1.3 comparison
        self.assertIn("Overview", result.stdout)
        self.assertIn("TLS 1.2 vs TLS 1.3", result.stdout)
        self.assertIn("Cipher Suite", result.stdout)
        self.assertIn("Strength / Mode", result.stdout)
        self.assertIn("Key Exchange", result.stdout)
        self.assertIn("Static RSA (kRSA)", result.stdout)
        self.assertIn("N/A (removed in TLS 1.3)", result.stdout)
        self.assertIn("Key differences (TLS 1.2 -> TLS 1.3):", result.stdout)
        self.assertNotIn("TLS 1.0", result.stdout)
        self.assertNotIn("TLS 1.1", result.stdout)
        self.assertIn("Certificate:", result.stdout)
        self.assertIn("RSA 2048-bit", result.stdout)
        self.assertIn("SHA256-RSA", result.stdout)
        self.assertIn("SANs", result.stdout)
        self.assertIn("test.local", result.stdout)
        self.assertIn("HSTS: max-age=31536000; includeSubDomains", result.stdout)
        self.assertNotIn("header-secret", result.stdout)

    def test_static_rsa_krsa_detection_distinguishes_accepted_and_rejected(self):
        # Server allowing only ECDHE on TLS 1.2 must reject kRSA
        ecdhe_url = self.start_server(
            ssl.TLSVersion.TLSv1_2, ssl.TLSVersion.TLSv1_2, ciphers="ECDHE:!kRSA"
        )
        # Server allowing both ECDHE and kRSA on TLS 1.2 negotiates ECDHE normally
        # while the dedicated kRSA posture probe catches Static RSA support.
        krsa_url = self.start_server(
            ssl.TLSVersion.TLSv1_2, ssl.TLSVersion.TLSv1_2, ciphers="ECDHE:kRSA:@SECLEVEL=0"
        )
        records = [
            {"name": "ecdhe-only", "url": ecdhe_url + "/health", "tls12": "accept", "tls13": "reject", "health": True},
            {"name": "static-rsa", "url": krsa_url + "/health", "tls12": "accept", "tls13": "reject", "health": True},
        ]
        result = self.run_probe("/health", records=records)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertIn("Static RSA (kRSA) | rejected", result.stdout)
        self.assertIn("Static RSA (kRSA) | ACCEPTED", result.stdout)
        self.assertIn("NO PFS", result.stdout)

    def test_parallel_execution_preserves_order_and_is_faster_than_sequential(self):
        urls = [
            self.start_server(delay_seconds=0.25),
            self.start_server(delay_seconds=0.25),
            self.start_server(delay_seconds=0.25),
        ]
        records = [
            {"name": f"ep-{idx}", "url": f"{url}/health", "tls12": "reject", "tls13": "accept", "health": True}
            for idx, url in enumerate(urls, 1)
        ]

        t0 = time.monotonic()
        seq = self.run_probe("/health", records=records, extra_args=["--workers", "1", "--quiet"])
        seq_elapsed = time.monotonic() - t0
        self.assertEqual(seq.returncode, 0, seq.stderr + seq.stdout)

        t1 = time.monotonic()
        par = self.run_probe("/health", records=records, extra_args=["--workers", "6", "--quiet"])
        par_elapsed = time.monotonic() - t1
        self.assertEqual(par.returncode, 0, par.stderr + par.stdout)

        # Deterministic endpoint ordering preserved in parallel mode
        pos1 = par.stdout.index("[1/3] ep-1")
        pos2 = par.stdout.index("[2/3] ep-2")
        pos3 = par.stdout.index("[3/3] ep-3")
        self.assertTrue(pos1 < pos2 < pos3)
        # Parallel should finish meaningfully faster than sequential (3 * 0.25s = 0.75s vs ~0.25s)
        self.assertLess(par_elapsed, seq_elapsed)

    def test_analyze_cipher_classifies_tls13_ecdhe_and_static_rsa(self):
        tls13 = tls_probe.analyze_cipher(("TLS_AES_256_GCM_SHA384", "TLSv1.3", 256))
        self.assertTrue(tls13.forward_secrecy)
        self.assertEqual(tls13.cipher_mode, "AEAD")

        ecdhe = tls_probe.analyze_cipher(("ECDHE-ECDSA-AES128-GCM-SHA256", "TLSv1.2", 128))
        self.assertTrue(ecdhe.forward_secrecy)
        self.assertEqual(ecdhe.key_exchange, "ECDHE")
        self.assertEqual(ecdhe.auth, "ECDSA")
        self.assertEqual(ecdhe.cipher_mode, "AEAD")

        static_rsa = tls_probe.analyze_cipher(("AES256-SHA256", "TLSv1.2", 256))
        self.assertFalse(static_rsa.forward_secrecy)
        self.assertEqual(static_rsa.key_exchange, "Static RSA")
        self.assertEqual(static_rsa.auth, "RSA")
        self.assertEqual(static_rsa.cipher_mode, "CBC")

    def test_der_parser_extracts_ecdsa_key_and_signature(self):
        ec_cert = self.root / "ec_cert.pem"
        ec_key = self.root / "ec_key.pem"
        subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
             "-nodes", "-days", "10", "-subj", "/CN=ec.local",
             "-keyout", str(ec_key), "-out", str(ec_cert)],
            check=True, capture_output=True, timeout=10,
        )
        der = ssl.PEM_cert_to_DER_cert(ec_cert.read_text(encoding="utf-8"))
        parsed = tls_probe.parse_x509_der(der)
        self.assertEqual(parsed.key_algorithm, "ECDSA")
        self.assertEqual(parsed.key_size, "P-256")
        self.assertEqual(parsed.signature_algorithm, "ECDSA-SHA256")


if __name__ == "__main__":
    unittest.main()
