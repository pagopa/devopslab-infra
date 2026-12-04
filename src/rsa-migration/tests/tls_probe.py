"""Probe deployed HTTPS endpoints with exact TLS 1.2 and TLS 1.3 versions."""

import argparse
import http.client
import json
import socket
import ssl
import sys
from collections import Counter
from dataclasses import dataclass
from http import HTTPStatus
from pathlib import Path
from typing import Literal
from urllib.parse import SplitResult, urlsplit


VERSIONS = {
    "tls12": ("TLS 1.2", ssl.TLSVersion.TLSv1_2),
    "tls13": ("TLS 1.3", ssl.TLSVersion.TLSv1_3),
}
PREVIEW_BYTES = 160
TIMEOUT_SECONDS = 5
HTTP_PHRASES = {status.value: status.phrase for status in HTTPStatus}


@dataclass(frozen=True)
class Endpoint:
    name: str
    url: SplitResult
    expected: dict[str, str]
    health: bool
    preview: bool


@dataclass
class Result:
    tls: Literal["negotiated", "rejected", "unknown"] = "unknown"
    version: str | None = None
    status: int | None = None
    preview: str | None = None
    issue: str | None = None


def load_endpoints(path: Path) -> list[Endpoint]:
    records = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(records, list) or not records:
        raise ValueError("configuration must be a non-empty array of endpoints")
    endpoints = []
    names = set()
    required = {"name", "url", *VERSIONS}
    for index, record in enumerate(records, 1):
        prefix = f"endpoint #{index}"
        if (not isinstance(record, dict) or not required <= record.keys()
                or record.keys() - (required | {"health", "preview"})):
            raise ValueError(f"{prefix}: expected name, url, tls12, tls13 and optional health, preview")
        name, raw_url = record["name"], record["url"]
        if (not isinstance(name, str) or not name.strip() or not name.isascii()
                or not name.isprintable() or name in names):
            raise ValueError(f"{prefix}: name must be unique, non-empty and printable ASCII")
        if (not isinstance(raw_url, str) or not raw_url.isascii()
                or not raw_url.isprintable() or " " in raw_url):
            raise ValueError(f"{prefix}: use an ASCII HTTPS URL without spaces")
        try:
            url = urlsplit(raw_url)
            if (url.scheme != "https" or not url.hostname or url.username is not None
                    or "#" in raw_url or "\\" in url.netloc or url.port == 0):
                raise ValueError
        except ValueError:
            raise ValueError(f"{prefix}: use a valid HTTPS URL without credentials or a fragment") from None
        if any(record[key] not in ("accept", "reject") for key in VERSIONS):
            raise ValueError(f"{prefix}: tls12 and tls13 must be accept or reject")
        health, preview = record.get("health", False), record.get("preview", False)
        if not isinstance(health, bool) or not isinstance(preview, bool) or (preview and not health):
            raise ValueError(f"{prefix}: health and preview must be booleans; preview requires health")
        names.add(name)
        endpoints.append(Endpoint(name, url, {key: record[key] for key in VERSIONS}, health, preview))
    return endpoints


def probe(endpoint: Endpoint, context: ssl.SSLContext) -> Result:
    url = endpoint.url
    conn = http.client.HTTPSConnection(url.netloc, context=context, timeout=TIMEOUT_SECONDS)
    result = Result()
    try:
        try:
            conn.connect()
        except socket.gaierror:
            return Result(issue="DNS lookup failed")
        except ssl.SSLCertVerificationError:
            return Result(issue="certificate verification failed")
        except ssl.SSLError as exc:
            if exc.reason == "TLSV1_ALERT_PROTOCOL_VERSION":
                return Result(tls="rejected", issue="peer sent a protocol-version alert")
            return Result(issue=f"TLS handshake failed ({exc.reason or 'no alert details'})")
        except TimeoutError:
            return Result(issue="TCP connection or TLS handshake timed out before protocol negotiation")
        except OSError as exc:
            return Result(issue=f"connection or TLS transport failed ({type(exc).__name__})")

        assert isinstance(conn.sock, ssl.SSLSocket)
        result.tls = "negotiated"
        result.version = conn.sock.version()
        target = url.path or "/"
        if url.query:
            target += "?" + url.query
        try:
            conn.request("GET", target)
            with conn.getresponse() as response:
                result.status = response.status
                if (endpoint.preview and 200 <= response.status < 300
                        and response.headers.get_content_type() in ("text/plain", "application/json")
                        and response.headers.get("Content-Encoding", "identity").lower() == "identity"):
                    data = response.read(PREVIEW_BYTES + 1)
                    result.preview = json.dumps(data[:PREVIEW_BYTES].decode("utf-8", errors="replace"))
                    if len(data) > PREVIEW_BYTES:
                        result.preview += f" (truncated to {PREVIEW_BYTES} bytes)"
        except TimeoutError:
            result.issue = "HTTP request or preview timed out after TLS negotiation"
        except (OSError, http.client.HTTPException) as exc:
            result.issue = f"HTTP request or preview failed after TLS negotiation ({type(exc).__name__})"
        return result
    finally:
        conn.close()


def verdict(endpoint: Endpoint, expected: str, result: Result) -> tuple[str, str]:
    if result.tls == "rejected":
        return ("passed", "expected protocol rejection") if expected == "reject" else (
            "failed", "version should be accepted")
    if result.tls == "unknown":
        return "inconclusive", "no verified handshake or explicit protocol rejection"
    if expected == "reject":
        return "failed", "version should be rejected"
    if result.issue or result.status is None:
        return "inconclusive", "HTTP exchange did not complete"
    if endpoint.health and not 200 <= result.status < 300:
        return "failed", "health endpoint must return HTTP 2xx"
    return "passed", "TLS and health matched" if endpoint.health else "TLS matched; HTTP status not asserted"


def emit(marker: str, message: str, *, stream=sys.stdout) -> None:
    try:
        marker.encode(stream.encoding or "utf-8")
    except UnicodeEncodeError:
        marker = ""
    print(f"{marker} {message}" if marker else message, file=stream, flush=True)


def run(endpoints: list[Endpoint], contexts: dict[str, ssl.SSLContext], config: Path) -> int:
    markers = {"passed": "✅", "failed": "❌", "inconclusive": "⚠️"}
    counts: Counter[str] = Counter()
    total = len(endpoints) * len(VERSIONS)
    print("TLS endpoint report")
    print(f"Configuration: {config.name}")
    print(f"Endpoints: {len(endpoints)}")
    print("Checks per endpoint: TLS 1.2 and TLS 1.3")
    for index, endpoint in enumerate(endpoints):
        url = endpoint.url
        print(f"\n[{index + 1}/{len(endpoints)}] {endpoint.name}", flush=True)
        print(f"Endpoint: GET {url.scheme}://{url.netloc}{url.path or '/'}", flush=True)
        try:
            addresses = list(dict.fromkeys(
                address[0] for _, _, _, _, address in socket.getaddrinfo(
                    url.hostname, url.port or 443, type=socket.SOCK_STREAM
                )
            ))
        except OSError:
            addresses = []
        if addresses:
            print(f"Resolved addresses: {', '.join(addresses)}", flush=True)
        for offset, (key, (label, _)) in enumerate(VERSIONS.items(), 1):
            expected = endpoint.expected[key]
            emit("▶️", f"[{index * len(VERSIONS) + offset}/{total}] {label} | expected: {expected}")
            result = probe(endpoint, contexts[key])
            state, explanation = verdict(endpoint, expected, result)
            counts[state] += 1
            tls = f"{label}: {result.tls}" + (f" ({result.version})" if result.version else "")
            http = "no response"
            if result.status is not None:
                http = f"{result.status} {HTTP_PHRASES.get(result.status, '')}".rstrip()
            emit(markers[state], f"{state.upper()} | {tls} | HTTP {http} | {explanation}")
            if result.issue:
                print(f"   Detail: {result.issue}", flush=True)
            if result.preview is not None:
                print(f"   Body: {result.preview}", flush=True)
    print()
    emit("📊", f"Summary: {total} checks | " + " | ".join(f"{counts[state]} {state}" for state in markers))
    return int(bool(counts["failed"] or counts["inconclusive"]))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path, help="local JSON file containing deployed endpoint URLs and expectations")
    args = parser.parse_args(argv)
    try:
        endpoints = load_endpoints(args.config)
        if not ssl.HAS_TLSv1_2 or not ssl.HAS_TLSv1_3:
            raise ValueError("Python's SSL runtime must support both TLS 1.2 and TLS 1.3")
        contexts = {}
        for key, (_, version) in VERSIONS.items():
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            context.load_default_certs()
            context.minimum_version = context.maximum_version = version
            contexts[key] = context
    except (OSError, ValueError) as exc:
        emit("❌", f"Setup failed: {ascii(str(exc))}", stream=sys.stderr)
        return 2
    return run(endpoints, contexts, args.config)


if __name__ == "__main__":
    raise SystemExit(main())
