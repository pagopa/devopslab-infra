"""Probe deployed HTTPS endpoints in parallel and render a full TLS report."""

from __future__ import annotations

import argparse
import hashlib
import http.client
import ipaddress
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timezone
from http import HTTPStatus
from pathlib import Path
from typing import Literal, TextIO
from urllib.parse import SplitResult, urlsplit


HERE = Path(__file__).resolve().parent
DEFAULT_CONFIG = HERE / "endpoints.local.json"

VERSIONS: dict[str, tuple[str, ssl.TLSVersion]] = {
    "tls12": ("TLS 1.2", ssl.TLSVersion.TLSv1_2),
    "tls13": ("TLS 1.3", ssl.TLSVersion.TLSv1_3),
}
POSTURE_PROBES: tuple[tuple[str, str], ...] = (
    ("krsa", "Static RSA (kRSA)"),
)

PREVIEW_BYTES = 160
HSTS_MAX_CHARS = 160
MAX_DISPLAY_SANS = 5
EXPIRY_WARNING_DAYS = 30
DEFAULT_TIMEOUT_SECONDS = 5.0
DEFAULT_MAX_WORKERS = 12
HTTP_PHRASES = {status.value: status.phrase for status in HTTPStatus}

POSTURE_REJECTION_REASONS = frozenset({
    "TLSV1_ALERT_PROTOCOL_VERSION",
    "SSLV3_ALERT_HANDSHAKE_FAILURE",
    "TLSV1_ALERT_INSUFFICIENT_SECURITY",
    "UNSUPPORTED_PROTOCOL",
    "NO_PROTOCOLS_AVAILABLE",
    "UNEXPECTED_EOF_WHILE_READING",
})

SIGNATURE_OIDS: dict[str, str] = {
    "1.2.840.113549.1.1.5": "SHA1-RSA",
    "1.2.840.113549.1.1.10": "RSASSA-PSS",
    "1.2.840.113549.1.1.11": "SHA256-RSA",
    "1.2.840.113549.1.1.12": "SHA384-RSA",
    "1.2.840.113549.1.1.13": "SHA512-RSA",
    "1.2.840.10045.4.1": "ECDSA-SHA1",
    "1.2.840.10045.4.3.2": "ECDSA-SHA256",
    "1.2.840.10045.4.3.3": "ECDSA-SHA384",
    "1.2.840.10045.4.3.4": "ECDSA-SHA512",
    "1.3.101.112": "Ed25519",
    "1.3.101.113": "Ed448",
}

EC_CURVE_OIDS: dict[str, str] = {
    "1.2.840.10045.3.1.7": "P-256",
    "1.3.132.0.34": "P-384",
    "1.3.132.0.35": "P-521",
    "1.3.132.0.10": "secp256k1",
}


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Endpoint:
    name: str
    url: SplitResult
    expected: dict[str, str]
    health: bool
    preview: bool


@dataclass(frozen=True)
class CipherInfo:
    name: str
    protocol: str
    bits: int
    key_exchange: str
    forward_secrecy: bool
    cipher_mode: str
    auth: str

    @property
    def short_bulk_label(self) -> str:
        upper = self.name.upper()
        if "CHACHA20" in upper:
            return "CHACHA20"
        if "AES_256_GCM" in upper or "AES256-GCM" in upper:
            return "AES256-GCM"
        if "AES_128_GCM" in upper or "AES128-GCM" in upper:
            return "AES128-GCM"
        if "AES_256_CCM" in upper or "AES256-CCM" in upper:
            return "AES256-CCM"
        if "AES_128_CCM" in upper or "AES128-CCM" in upper:
            return "AES128-CCM"
        if "AES256" in upper or "AES_256" in upper:
            return f"AES256-{self.cipher_mode}"
        if "AES128" in upper or "AES_128" in upper:
            return f"AES128-{self.cipher_mode}"
        return f"{self.bits}b-{self.cipher_mode}"

    @property
    def kex_label(self) -> str:
        if self.key_exchange == "TLS 1.3 Ephemeral":
            return "Ephemeral (mandatory PFS)"
        pfs = "PFS" if self.forward_secrecy else "NO PFS"
        return f"{self.key_exchange} ({pfs})"

    def format_line(self) -> str:
        parts = [
            f"{self.name} ({self.bits}-bit, {self.cipher_mode})",
            f"Key Exchange: {self.kex_label}",
        ]
        if self.auth != "Cert":
            parts.append(f"Auth: {self.auth}")
        return " | ".join(parts)


@dataclass(frozen=True)
class DerCertSummary:
    key_algorithm: str | None = None
    key_size: str | None = None
    signature_algorithm: str | None = None
    subject_cn: str | None = None
    issuer_cn: str | None = None

    @property
    def key_label(self) -> str:
        if self.key_algorithm and self.key_size:
            return f"{self.key_algorithm} {self.key_size}"
        return self.key_algorithm or "unknown"


@dataclass(frozen=True)
class ChainEntry:
    subject: str
    key_label: str


@dataclass(frozen=True)
class CertInfo:
    subject: str
    issuer: str
    sans: tuple[str, ...]
    key_algorithm: str | None
    key_size: str | None
    signature_algorithm: str | None
    not_before: datetime | None
    not_after: datetime | None
    days_remaining: int | None
    serial: str | None
    sha256_fingerprint: str
    chain: tuple[ChainEntry, ...] = ()

    @property
    def key_label(self) -> str:
        if self.key_algorithm and self.key_size:
            return f"{self.key_algorithm} {self.key_size}"
        return self.key_algorithm or "unknown"

    @property
    def short_key_label(self) -> str:
        if self.key_algorithm and self.key_size:
            return f"{self.key_algorithm} {self.key_size.removesuffix('-bit')}"
        return self.key_algorithm or "-"


@dataclass(frozen=True)
class ProbeTimings:
    tcp_ms: float | None = None
    tls_ms: float | None = None
    total_ms: float | None = None

    def format_inline(self) -> str:
        parts = []
        if self.tcp_ms is not None:
            parts.append(f"tcp {self.tcp_ms:.0f}ms")
        if self.tls_ms is not None:
            parts.append(f"tls {self.tls_ms:.0f}ms")
        if self.total_ms is not None:
            parts.append(f"total {self.total_ms:.0f}ms")
        return " · ".join(parts)


@dataclass
class ProbeResult:
    tls: Literal["negotiated", "rejected", "unknown"] = "unknown"
    version: str | None = None
    cipher: CipherInfo | None = None
    cert: CertInfo | None = None
    alpn: str | None = None
    compression: str | None = None
    hsts: str | None = None
    status: int | None = None
    preview: str | None = None
    issue: str | None = None
    alert_reason: str | None = None
    address: str | None = None
    timings: ProbeTimings = field(default_factory=ProbeTimings)


@dataclass(frozen=True)
class PostureResult:
    key: str
    label: str
    status: Literal["accepted", "rejected", "unknown", "unsupported"]
    version: str | None = None
    cipher: CipherInfo | None = None
    alert_reason: str | None = None
    issue: str | None = None
    address: str | None = None
    duration_ms: float = 0.0


@dataclass(frozen=True)
class CheckReport:
    version_key: str
    label: str
    expected: str
    result: ProbeResult
    state: Literal["passed", "failed", "inconclusive"]
    explanation: str


@dataclass(frozen=True)
class EndpointReport:
    endpoint: Endpoint
    addresses: list[str]
    checks: dict[str, CheckReport]
    posture: dict[str, PostureResult]


@dataclass(frozen=True)
class RunReport:
    config_name: str
    endpoints: list[EndpointReport]
    counts: Counter[str]
    wall_ms: float
    dns_ms: float
    probes_wall_ms: float
    cumulative_ms: float
    workers: int


# ---------------------------------------------------------------------------
# Configuration loading and validation
# ---------------------------------------------------------------------------


def _validate_endpoint(index: int, record: object, seen_names: set[str]) -> Endpoint:
    prefix = f"endpoint #{index}"
    required = {"name", "url", *VERSIONS}
    allowed = required | {"health", "preview"}

    if not isinstance(record, dict) or not required <= record.keys() or record.keys() - allowed:
        raise ValueError(
            f"{prefix}: expected name, url, tls12, tls13 and optional health, preview"
        )

    name = record["name"]
    if (
        not isinstance(name, str)
        or not name.strip()
        or not name.isascii()
        or not name.isprintable()
        or name in seen_names
    ):
        raise ValueError(f"{prefix}: name must be unique, non-empty and printable ASCII")

    raw_url = record["url"]
    if not isinstance(raw_url, str) or not raw_url.isascii() or not raw_url.isprintable() or " " in raw_url:
        raise ValueError(f"{prefix}: use an ASCII HTTPS URL without spaces")

    try:
        url = urlsplit(raw_url)
        if (
            url.scheme != "https"
            or not url.hostname
            or url.username is not None
            or "#" in raw_url
            or "\\" in url.netloc
            or url.port == 0
        ):
            raise ValueError
    except ValueError:
        raise ValueError(
            f"{prefix}: use a valid HTTPS URL without credentials or a fragment"
        ) from None

    if any(record[key] not in ("accept", "reject") for key in VERSIONS):
        raise ValueError(f"{prefix}: tls12 and tls13 must be accept or reject")

    health = record.get("health", False)
    preview = record.get("preview", False)
    if not isinstance(health, bool) or not isinstance(preview, bool) or (preview and not health):
        raise ValueError(f"{prefix}: health and preview must be booleans; preview requires health")

    seen_names.add(name)
    return Endpoint(
        name=name,
        url=url,
        expected={key: record[key] for key in VERSIONS},
        health=health,
        preview=preview,
    )


def load_endpoints(path: Path) -> list[Endpoint]:
    records = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(records, list) or not records:
        raise ValueError("configuration must be a non-empty array of endpoints")
    seen_names: set[str] = set()
    return [_validate_endpoint(idx, rec, seen_names) for idx, rec in enumerate(records, 1)]


# ---------------------------------------------------------------------------
# Minimal ASN.1 DER X.509 parser & certificate / cipher analysis
# ---------------------------------------------------------------------------


def _read_tlv(data: bytes, offset: int) -> tuple[int, bytes, int]:
    if offset >= len(data):
        raise ValueError("unexpected end of DER input")
    tag = data[offset]
    offset += 1
    if offset >= len(data):
        raise ValueError("truncated DER length")
    first_len = data[offset]
    offset += 1
    if first_len < 0x80:
        length = first_len
    else:
        num_bytes = first_len & 0x7F
        if num_bytes == 0 or offset + num_bytes > len(data):
            raise ValueError("invalid DER length")
        length = int.from_bytes(data[offset : offset + num_bytes], "big")
        offset += num_bytes
    end = offset + length
    if end > len(data):
        raise ValueError("DER value exceeds buffer")
    return tag, data[offset:end], end


def _decode_oid(raw: bytes) -> str:
    if not raw:
        raise ValueError("empty OID")
    first = min(2, raw[0] // 40)
    second = raw[0] - 40 * first
    parts = [first, second]
    value = 0
    for byte in raw[1:]:
        value = (value << 7) | (byte & 0x7F)
        if not (byte & 0x80):
            parts.append(value)
            value = 0
    return ".".join(str(part) for part in parts)


def _decode_asn1_string(tag: int, value: bytes) -> str:
    if tag == 0x1E:  # BMPString (UTF-16-BE)
        return value.decode("utf-16-be", errors="replace")
    return value.decode("utf-8", errors="replace")


def _extract_name_cn(name_bytes: bytes) -> str | None:
    cn: str | None = None
    org: str | None = None
    offset = 0
    while offset < len(name_bytes):
        set_tag, set_val, offset = _read_tlv(name_bytes, offset)
        if set_tag != 0x31:
            continue
        inner = 0
        while inner < len(set_val):
            seq_tag, seq_val, inner = _read_tlv(set_val, inner)
            if seq_tag != 0x30:
                continue
            oid_tag, oid_raw, pos = _read_tlv(seq_val, 0)
            if oid_tag != 0x06:
                continue
            oid = _decode_oid(oid_raw)
            val_tag, val_bytes, _ = _read_tlv(seq_val, pos)
            text = _decode_asn1_string(val_tag, val_bytes)
            if oid == "2.5.4.3":
                cn = text
            elif oid == "2.5.4.10" and org is None:
                org = text
    return cn or org


def parse_x509_der(der: bytes) -> DerCertSummary:
    """Extract key algorithm, key size, signature algorithm, and CNs from DER X.509 bytes."""
    try:
        cert_tag, cert_body, _ = _read_tlv(der, 0)
        if cert_tag != 0x30:
            return DerCertSummary()

        tbs_tag, tbs_body, pos = _read_tlv(cert_body, 0)
        if tbs_tag != 0x30:
            return DerCertSummary()

        sig_alg_tag, sig_alg_body, _ = _read_tlv(cert_body, pos)
        sig_alg: str | None = None
        if sig_alg_tag == 0x30:
            oid_tag, oid_raw, _ = _read_tlv(sig_alg_body, 0)
            if oid_tag == 0x06:
                oid = _decode_oid(oid_raw)
                sig_alg = SIGNATURE_OIDS.get(oid, oid)

        # Walk TBSCertificate: optional [0] version, serial, signature, issuer, validity, subject, spki
        tbs_pos = 0
        tag, _, next_pos = _read_tlv(tbs_body, tbs_pos)
        if tag == 0xA0:
            tbs_pos = next_pos
        _, _, tbs_pos = _read_tlv(tbs_body, tbs_pos)  # serialNumber
        _, _, tbs_pos = _read_tlv(tbs_body, tbs_pos)  # signature
        _, issuer_val, tbs_pos = _read_tlv(tbs_body, tbs_pos)
        _, _, tbs_pos = _read_tlv(tbs_body, tbs_pos)  # validity
        _, subject_val, tbs_pos = _read_tlv(tbs_body, tbs_pos)
        spki_tag, spki_val, _ = _read_tlv(tbs_body, tbs_pos)

        issuer_cn = _extract_name_cn(issuer_val)
        subject_cn = _extract_name_cn(subject_val)

        if spki_tag != 0x30:
            return DerCertSummary(
                signature_algorithm=sig_alg, subject_cn=subject_cn, issuer_cn=issuer_cn
            )

        alg_tag, alg_val, spki_pos = _read_tlv(spki_val, 0)
        key_bit_tag, key_bit_val, _ = _read_tlv(spki_val, spki_pos)

        key_alg: str | None = None
        key_size: str | None = None
        if alg_tag == 0x30:
            oid_tag, oid_raw, alg_pos = _read_tlv(alg_val, 0)
            if oid_tag == 0x06:
                alg_oid = _decode_oid(oid_raw)
                if alg_oid == "1.2.840.113549.1.1.1":  # rsaEncryption
                    key_alg = "RSA"
                    if key_bit_tag == 0x03 and len(key_bit_val) > 1:
                        rsa_tag, rsa_seq, _ = _read_tlv(key_bit_val[1:], 0)
                        if rsa_tag == 0x30:
                            mod_tag, mod_bytes, _ = _read_tlv(rsa_seq, 0)
                            if mod_tag == 0x02:
                                bits = int.from_bytes(mod_bytes, "big").bit_length()
                                key_size = f"{bits}-bit"
                elif alg_oid == "1.2.840.10045.2.1":  # id-ecPublicKey
                    key_alg = "ECDSA"
                    if alg_pos < len(alg_val):
                        param_tag, param_raw, _ = _read_tlv(alg_val, alg_pos)
                        if param_tag == 0x06:
                            curve_oid = _decode_oid(param_raw)
                            key_size = EC_CURVE_OIDS.get(curve_oid, curve_oid)
                elif alg_oid == "1.3.101.112":
                    key_alg, key_size = "Ed25519", "256-bit"
                elif alg_oid == "1.3.101.113":
                    key_alg, key_size = "Ed448", "448-bit"
                else:
                    key_alg = alg_oid

        return DerCertSummary(
            key_algorithm=key_alg,
            key_size=key_size,
            signature_algorithm=sig_alg,
            subject_cn=subject_cn,
            issuer_cn=issuer_cn,
        )
    except (ValueError, IndexError):
        return DerCertSummary()


def _format_x509_name(rdns: tuple[tuple[tuple[str, str], ...], ...] | None) -> str:
    if not rdns:
        return "unknown"
    attrs: dict[str, str] = {}
    for rdn in rdns:
        for key, value in rdn:
            attrs[key] = value
    parts = []
    if "organizationName" in attrs and attrs.get("organizationName") != attrs.get("commonName"):
        parts.append(attrs["organizationName"])
    if "commonName" in attrs:
        parts.append(f"CN={attrs['commonName']}")
    if parts:
        return " / ".join(parts)
    return ", ".join(f"{k}={v}" for k, v in attrs.items())


def extract_cert_info(sock: ssl.SSLSocket) -> CertInfo | None:
    der = sock.getpeercert(binary_form=True)
    if not der:
        return None
    parsed_dict = sock.getpeercert(binary_form=False) or {}
    der_summary = parse_x509_der(der)

    not_before: datetime | None = None
    not_after: datetime | None = None
    days_remaining: int | None = None
    if isinstance(parsed_dict.get("notBefore"), str):
        not_before = datetime.fromtimestamp(
            ssl.cert_time_to_seconds(parsed_dict["notBefore"]), tz=timezone.utc
        )
    if isinstance(parsed_dict.get("notAfter"), str):
        not_after = datetime.fromtimestamp(
            ssl.cert_time_to_seconds(parsed_dict["notAfter"]), tz=timezone.utc
        )
        delta = not_after - datetime.now(tz=timezone.utc)
        days_remaining = delta.days

    raw_sans = parsed_dict.get("subjectAltName", ())
    sans = tuple(value for kind, value in raw_sans if kind in ("DNS", "IP Address"))

    digest = hashlib.sha256(der).hexdigest().upper()
    fingerprint = ":".join(digest[i : i + 2] for i in range(0, len(digest), 2))

    chain_entries: list[ChainEntry] = []
    get_chain = getattr(sock, "get_verified_chain", None)
    if callable(get_chain):
        try:
            for item_der in get_chain():
                item = parse_x509_der(item_der)
                chain_entries.append(
                    ChainEntry(
                        subject=item.subject_cn or "unknown",
                        key_label=item.key_label.removesuffix("-bit"),
                    )
                )
        except ssl.SSLError:
            pass

    subject_rdns = parsed_dict.get("subject")
    issuer_rdns = parsed_dict.get("issuer")
    subject = _format_x509_name(subject_rdns) if subject_rdns else (der_summary.subject_cn or "unknown")
    issuer = _format_x509_name(issuer_rdns) if issuer_rdns else (der_summary.issuer_cn or "unknown")

    return CertInfo(
        subject=subject,
        issuer=issuer,
        sans=sans,
        key_algorithm=der_summary.key_algorithm,
        key_size=der_summary.key_size,
        signature_algorithm=der_summary.signature_algorithm,
        not_before=not_before,
        not_after=not_after,
        days_remaining=days_remaining,
        serial=parsed_dict.get("serialNumber"),
        sha256_fingerprint=fingerprint,
        chain=tuple(chain_entries),
    )


def analyze_cipher(cipher_tuple: tuple[str, str, int] | None) -> CipherInfo | None:
    """Classify OpenSSL cipher tuple into key exchange, forward secrecy, auth, and mode."""
    if not cipher_tuple:
        return None
    name, protocol, bits = cipher_tuple
    upper = name.upper()

    if "GCM" in upper or "CHACHA20" in upper or "CCM" in upper:
        mode = "AEAD"
    elif "RC4" in upper:
        mode = "Stream (RC4)"
    else:
        mode = "CBC"

    if protocol == "TLSv1.3" or upper.startswith("TLS_"):
        return CipherInfo(
            name=name,
            protocol=protocol,
            bits=bits,
            key_exchange="TLS 1.3 Ephemeral",
            forward_secrecy=True,
            cipher_mode=mode,
            auth="Cert",
        )

    if upper.startswith("ECDHE-"):
        kex, pfs = "ECDHE", True
    elif upper.startswith(("DHE-", "EDH-")):
        kex, pfs = "DHE", True
    elif upper.startswith("ECDH-"):
        kex, pfs = "Static ECDH", False
    elif upper.startswith("DH-"):
        kex, pfs = "Static DH", False
    elif upper.startswith("PSK-"):
        kex, pfs = "PSK", False
    else:
        kex, pfs = "Static RSA", False

    if "-ECDSA-" in upper:
        auth = "ECDSA"
    elif "-RSA-" in upper or kex == "Static RSA":
        auth = "RSA"
    elif "-DSS-" in upper:
        auth = "DSS"
    else:
        auth = "Other"

    return CipherInfo(
        name=name,
        protocol=protocol,
        bits=bits,
        key_exchange=kex,
        forward_secrecy=pfs,
        cipher_mode=mode,
        auth=auth,
    )


# ---------------------------------------------------------------------------
# DNS resolution & TLS / HTTP probing
# ---------------------------------------------------------------------------


def resolve_addresses(hostname: str, port: int) -> list[str]:
    """Resolve IP addresses preferring fresh `dig` A answers over OS DNS cache."""
    addresses: list[str] = []
    dig = shutil.which("dig")
    if dig:
        try:
            completed = subprocess.run(
                [dig, "+short", "+time=2", "+tries=1", hostname, "A"],
                check=False,
                capture_output=True,
                text=True,
                timeout=4,
            )
        except (OSError, subprocess.TimeoutExpired):
            completed = None
        if completed is not None and completed.returncode == 0:
            for line in completed.stdout.splitlines():
                try:
                    addresses.append(str(ipaddress.ip_address(line.strip())))
                except ValueError:
                    continue

    try:
        records = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except OSError:
        records = []
    addresses.extend(str(address[0]) for _, _, _, _, address in records)
    return list(dict.fromkeys(addresses))


def _sanitize_header_value(raw: str | None, limit: int = HSTS_MAX_CHARS) -> str | None:
    if raw is None:
        return None
    cleaned = " ".join(raw.split())
    if not cleaned:
        return None
    if len(cleaned) > limit:
        return cleaned[:limit] + " (truncated)"
    return cleaned


def _build_ssl_contexts() -> tuple[dict[str, ssl.SSLContext], dict[str, ssl.SSLContext | None]]:
    if not ssl.HAS_TLSv1_2 or not ssl.HAS_TLSv1_3:
        raise ValueError("Python's SSL runtime must support both TLS 1.2 and TLS 1.3")

    version_contexts: dict[str, ssl.SSLContext] = {}
    for key, (_, version) in VERSIONS.items():
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.load_default_certs()
        ctx.minimum_version = ctx.maximum_version = version
        try:
            ctx.set_alpn_protocols(["http/1.1"])
        except NotImplementedError:
            pass
        version_contexts[key] = ctx

    posture_contexts: dict[str, ssl.SSLContext | None] = {}
    try:
        krsa_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        krsa_ctx.load_default_certs()
        krsa_ctx.set_ciphers("kRSA:!aNULL:!eNULL:@SECLEVEL=0")
        krsa_ctx.minimum_version = krsa_ctx.maximum_version = ssl.TLSVersion.TLSv1_2
        posture_contexts["krsa"] = krsa_ctx
    except (ssl.SSLError, ValueError):
        posture_contexts["krsa"] = None

    return version_contexts, posture_contexts


def probe(
    endpoint: Endpoint,
    context: ssl.SSLContext,
    addresses: list[str],
    *,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> ProbeResult:
    """Execute one exact-version TLS handshake and HTTP GET against the endpoint."""
    url = endpoint.url
    if not addresses:
        return ProbeResult(issue="DNS lookup failed")

    last_transport_issue = "connection failed"
    port = url.port or 443

    for address in addresses:
        conn = http.client.HTTPSConnection(url.netloc, context=context, timeout=timeout)
        started = time.perf_counter()

        try:
            conn.sock = socket.create_connection((address, port), timeout=timeout)
        except TimeoutError:
            last_transport_issue = f"TCP connection timed out for {address} before TLS negotiation"
            conn.close()
            continue
        except OSError as exc:
            last_transport_issue = (
                f"TCP connection to {address} failed ({type(exc).__name__}) before TLS negotiation"
            )
            conn.close()
            continue

        tcp_done = time.perf_counter()
        tcp_ms = (tcp_done - started) * 1000.0

        try:
            conn.sock = context.wrap_socket(conn.sock, server_hostname=url.hostname)
        except ssl.SSLCertVerificationError as exc:
            conn.close()
            reason = exc.verify_message or exc.reason or "verification error"
            return ProbeResult(
                issue=f"certificate verification failed ({reason})",
                alert_reason=reason,
                address=address,
                timings=ProbeTimings(tcp_ms=tcp_ms, total_ms=(time.perf_counter() - started) * 1000.0),
            )
        except ssl.SSLError as exc:
            conn.close()
            elapsed = (time.perf_counter() - started) * 1000.0
            if exc.reason == "TLSV1_ALERT_PROTOCOL_VERSION":
                return ProbeResult(
                    tls="rejected",
                    issue="peer sent a protocol-version alert",
                    alert_reason=exc.reason,
                    address=address,
                    timings=ProbeTimings(tcp_ms=tcp_ms, total_ms=elapsed),
                )
            return ProbeResult(
                issue=f"TLS handshake failed ({exc.reason or 'no alert details'})",
                alert_reason=exc.reason,
                address=address,
                timings=ProbeTimings(tcp_ms=tcp_ms, total_ms=elapsed),
            )
        except TimeoutError:
            conn.close()
            last_transport_issue = f"TLS handshake timed out for {address}"
            continue
        except OSError as exc:
            conn.close()
            last_transport_issue = f"TLS handshake with {address} failed ({type(exc).__name__})"
            continue

        tls_done = time.perf_counter()
        tls_ms = (tls_done - tcp_done) * 1000.0

        result = ProbeResult(address=address)
        try:
            assert isinstance(conn.sock, ssl.SSLSocket)
            result.tls = "negotiated"
            result.version = conn.sock.version()
            result.cipher = analyze_cipher(conn.sock.cipher())
            result.cert = extract_cert_info(conn.sock)
            result.alpn = conn.sock.selected_alpn_protocol()
            result.compression = conn.sock.compression()

            target = url.path or "/"
            if url.query:
                target += "?" + url.query
            conn.request("GET", target)
            with conn.getresponse() as response:
                result.status = response.status
                result.hsts = _sanitize_header_value(response.headers.get("Strict-Transport-Security"))
                if (
                    endpoint.preview
                    and 200 <= response.status < 300
                    and response.headers.get_content_type() in ("text/plain", "application/json")
                    and response.headers.get("Content-Encoding", "identity").lower() == "identity"
                ):
                    data = response.read(PREVIEW_BYTES + 1)
                    result.preview = json.dumps(
                        data[:PREVIEW_BYTES].decode("utf-8", errors="replace")
                    )
                    if len(data) > PREVIEW_BYTES:
                        result.preview += f" (truncated to {PREVIEW_BYTES} bytes)"
        except TimeoutError:
            result.issue = "HTTP request or preview timed out after TLS negotiation"
        except (OSError, http.client.HTTPException) as exc:
            result.issue = (
                f"HTTP request or preview failed after TLS negotiation ({type(exc).__name__})"
            )
        finally:
            result.timings = ProbeTimings(
                tcp_ms=tcp_ms,
                tls_ms=tls_ms,
                total_ms=(time.perf_counter() - started) * 1000.0,
            )
            conn.close()
        return result

    return ProbeResult(issue=last_transport_issue)


def probe_posture(
    endpoint: Endpoint,
    key: str,
    label: str,
    context: ssl.SSLContext | None,
    addresses: list[str],
    *,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> PostureResult:
    """Run a handshake-only TLS 1.2+ posture probe (Static RSA kRSA)."""
    if context is None:
        return PostureResult(
            key=key, label=label, status="unsupported", issue="not supported by local OpenSSL"
        )
    if not addresses:
        return PostureResult(key=key, label=label, status="unknown", issue="DNS lookup failed")

    url = endpoint.url
    port = url.port or 443
    last_issue = "connection failed"
    started = time.perf_counter()

    for address in addresses:
        raw_sock: socket.socket | None = None
        tls_sock: ssl.SSLSocket | None = None
        try:
            raw_sock = socket.create_connection((address, port), timeout=timeout)
        except TimeoutError:
            last_issue = f"TCP connection timed out for {address}"
            continue
        except OSError as exc:
            last_issue = f"TCP connection failed ({type(exc).__name__})"
            continue

        try:
            tls_sock = context.wrap_socket(raw_sock, server_hostname=url.hostname)
            version = tls_sock.version()
            cipher = analyze_cipher(tls_sock.cipher())
            return PostureResult(
                key=key,
                label=label,
                status="accepted",
                version=version,
                cipher=cipher,
                address=address,
                duration_ms=(time.perf_counter() - started) * 1000.0,
            )
        except ssl.SSLCertVerificationError as exc:
            reason = exc.verify_message or exc.reason or "verification error"
            return PostureResult(
                key=key,
                label=label,
                status="unknown",
                alert_reason=reason,
                issue=f"certificate verification failed ({reason})",
                address=address,
                duration_ms=(time.perf_counter() - started) * 1000.0,
            )
        except ssl.SSLError as exc:
            reason = exc.reason or "SSL_ERROR"
            elapsed = (time.perf_counter() - started) * 1000.0
            if reason in POSTURE_REJECTION_REASONS:
                return PostureResult(
                    key=key,
                    label=label,
                    status="rejected",
                    alert_reason=reason,
                    address=address,
                    duration_ms=elapsed,
                )
            return PostureResult(
                key=key,
                label=label,
                status="unknown",
                alert_reason=reason,
                issue=f"TLS handshake error ({reason})",
                address=address,
                duration_ms=elapsed,
            )
        except TimeoutError:
            last_issue = f"TLS handshake timed out for {address}"
            continue
        except OSError as exc:
            last_issue = f"TLS handshake failed ({type(exc).__name__})"
            continue
        finally:
            if tls_sock is not None:
                tls_sock.close()
            elif raw_sock is not None:
                raw_sock.close()

    return PostureResult(
        key=key,
        label=label,
        status="unknown",
        issue=last_issue,
        duration_ms=(time.perf_counter() - started) * 1000.0,
    )


def verdict(
    endpoint: Endpoint, expected: str, result: ProbeResult
) -> tuple[Literal["passed", "failed", "inconclusive"], str]:
    if result.tls == "rejected":
        if expected == "reject":
            return "passed", "expected protocol rejection"
        return "failed", "version should be accepted"
    if result.tls == "unknown":
        return "inconclusive", "no verified handshake or explicit protocol rejection"
    if expected == "reject":
        return "failed", "version should be rejected"
    if result.issue or result.status is None:
        return "inconclusive", "HTTP exchange did not complete"
    if endpoint.health and not 200 <= result.status < 300:
        return "failed", "health endpoint must return HTTP 2xx"
    if endpoint.health:
        return "passed", "TLS and health matched"
    return "passed", "TLS matched; HTTP status not asserted"


# ---------------------------------------------------------------------------
# Concurrent orchestration
# ---------------------------------------------------------------------------


def execute_all(
    endpoints: list[Endpoint],
    version_contexts: dict[str, ssl.SSLContext],
    posture_contexts: dict[str, ssl.SSLContext | None],
    *,
    config_name: str,
    workers: int,
    timeout: float,
    on_progress: Callable[[int, int], None] | None = None,
) -> RunReport:
    """Resolve DNS and run all TLS version and posture probes concurrently."""
    wall_start = time.perf_counter()

    unique_targets = {
        (ep.url.hostname or "", ep.url.port or 443) for ep in endpoints if ep.url.hostname
    }
    resolved_map: dict[tuple[str, int], list[str]] = {}

    def _safe_resolve(host: str, port: int) -> list[str]:
        try:
            return resolve_addresses(host, port)
        except (OSError, subprocess.TimeoutExpired):
            return []

    dns_workers = max(1, min(workers, len(unique_targets)))
    with ThreadPoolExecutor(max_workers=dns_workers) as pool:
        future_to_target = {
            pool.submit(_safe_resolve, host, port): (host, port)
            for host, port in unique_targets
        }
        for future in as_completed(future_to_target):
            resolved_map[future_to_target[future]] = future.result()

    probes_start = time.perf_counter()
    dns_ms = (probes_start - wall_start) * 1000.0

    version_results: dict[tuple[int, str], ProbeResult] = {}
    posture_results: dict[tuple[int, str], PostureResult] = {}

    total_tasks = len(endpoints) * (len(VERSIONS) + len(POSTURE_PROBES))
    completed_tasks = 0
    progress_lock = threading.Lock()

    def _notify_progress() -> None:
        nonlocal completed_tasks
        if on_progress is None:
            return
        with progress_lock:
            completed_tasks += 1
            on_progress(completed_tasks, total_tasks)

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        future_meta: dict[object, tuple[str, int, str]] = {}

        for ep_idx, ep in enumerate(endpoints):
            addresses = resolved_map.get((ep.url.hostname or "", ep.url.port or 443), [])
            for v_key in VERSIONS:
                fut = pool.submit(probe, ep, version_contexts[v_key], addresses, timeout=timeout)
                future_meta[fut] = ("version", ep_idx, v_key)
            for p_key, p_label in POSTURE_PROBES:
                fut = pool.submit(
                    probe_posture,
                    ep,
                    p_key,
                    p_label,
                    posture_contexts.get(p_key),
                    addresses,
                    timeout=timeout,
                )
                future_meta[fut] = ("posture", ep_idx, p_key)

        for fut in as_completed(future_meta):
            kind, ep_idx, sub_key = future_meta[fut]
            if kind == "version":
                version_results[(ep_idx, sub_key)] = fut.result()
            else:
                posture_results[(ep_idx, sub_key)] = fut.result()
            _notify_progress()

    probes_wall_ms = (time.perf_counter() - probes_start) * 1000.0

    counts: Counter[str] = Counter()
    endpoint_reports: list[EndpointReport] = []
    cumulative_ms = 0.0

    for ep_idx, ep in enumerate(endpoints):
        addresses = resolved_map.get((ep.url.hostname or "", ep.url.port or 443), [])
        checks: dict[str, CheckReport] = {}
        for v_key, (label, _) in VERSIONS.items():
            res = version_results[(ep_idx, v_key)]
            if res.timings.total_ms is not None:
                cumulative_ms += res.timings.total_ms
            expected = ep.expected[v_key]
            state, explanation = verdict(ep, expected, res)
            counts[state] += 1
            checks[v_key] = CheckReport(
                version_key=v_key,
                label=label,
                expected=expected,
                result=res,
                state=state,
                explanation=explanation,
            )

        posture: dict[str, PostureResult] = {}
        for p_key, _ in POSTURE_PROBES:
            p_res = posture_results[(ep_idx, p_key)]
            cumulative_ms += p_res.duration_ms
            posture[p_key] = p_res

        endpoint_reports.append(
            EndpointReport(
                endpoint=ep,
                addresses=addresses,
                checks=checks,
                posture=posture,
            )
        )

    wall_ms = (time.perf_counter() - wall_start) * 1000.0
    return RunReport(
        config_name=config_name,
        endpoints=endpoint_reports,
        counts=counts,
        wall_ms=wall_ms,
        dns_ms=dns_ms,
        probes_wall_ms=probes_wall_ms,
        cumulative_ms=cumulative_ms,
        workers=workers,
    )


# ---------------------------------------------------------------------------
# Report rendering
# ---------------------------------------------------------------------------


class _Style:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    RED = "\033[31m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    CYAN = "\033[36m"

    def __init__(self, *, use_color: bool, unicode_output: bool) -> None:
        self.use_color = use_color
        self.unicode_output = unicode_output

    def wrap(self, text: str, *codes: str) -> str:
        if not self.use_color or not codes:
            return text
        return "".join(codes) + text + self.RESET

    def marker(self, emoji: str) -> str:
        return emoji if self.unicode_output else ""


def _can_encode_unicode(stream: TextIO) -> bool:
    try:
        "✅❌⚠️▶️📊⏱️".encode(stream.encoding or "utf-8")
        return True
    except UnicodeEncodeError:
        return False


def _truncate(text: str, max_len: int) -> str:
    if len(text) <= max_len:
        return text
    return text[: max_len - 3] + "..."


def _endpoint_certs(ep_report: EndpointReport) -> list[tuple[str, CertInfo]]:
    """Collect unique certificates seen across TLS 1.2 and TLS 1.3 for an endpoint."""
    certs_by_version: list[tuple[str, CertInfo]] = []
    for key in ("tls13", "tls12"):
        cert = ep_report.checks[key].result.cert
        if cert is not None:
            certs_by_version.append((VERSIONS[key][0], cert))
    if not certs_by_version:
        return []
    if len(certs_by_version) == 2 and (
        certs_by_version[0][1].sha256_fingerprint == certs_by_version[1][1].sha256_fingerprint
    ):
        return [("", certs_by_version[0][1])]
    return certs_by_version


def _endpoint_hsts(ep_report: EndpointReport) -> tuple[bool, str | None]:
    any_http = False
    for key in ("tls13", "tls12"):
        res = ep_report.checks[key].result
        if res.status is not None:
            any_http = True
        if res.hsts:
            return True, res.hsts
    return any_http, None


def _short_version_cell(check: CheckReport) -> tuple[str, str]:
    """Return (plain_label, tone) for the overview matrix, including cipher and handshake ms."""
    res = check.result
    tls_state = res.tls

    def _negotiated_suffix() -> str:
        parts = []
        if res.cipher:
            bulk = res.cipher.short_bulk_label
            if not res.cipher.forward_secrecy:
                bulk += " NO-PFS"
            parts.append(bulk)
        if res.timings.tls_ms is not None:
            parts.append(f"{res.timings.tls_ms:.0f}ms")
        return f" ({', '.join(parts)})" if parts else ""

    if check.state == "passed":
        if tls_state == "negotiated":
            tone = "warn" if (res.cipher and not res.cipher.forward_secrecy) else "ok"
            return f"accept{_negotiated_suffix()}", tone
        return "reject", "ok"
    if check.state == "failed":
        if tls_state == "negotiated":
            return f"accept!{_negotiated_suffix()}", "fail"
        return "reject!", "fail"
    return "inconc", "warn"


def _short_posture_cell(posture: PostureResult) -> tuple[str, str]:
    if posture.status == "rejected":
        return "reject", "ok"
    if posture.status == "accepted":
        return "ACCEPT!", "warn"
    if posture.status == "unsupported":
        return "n/a", "dim"
    return "unknown", "dim"


def _format_table(
    headers: list[str],
    rows: list[list[tuple[str, str]]],
    style: _Style,
    *,
    indent: str = "",
) -> list[str]:
    widths = [len(h) for h in headers]
    for row in rows:
        for idx, (text, _) in enumerate(row):
            widths[idx] = max(widths[idx], len(text))

    last_col = len(headers) - 1
    sep = indent + "-" * (sum(widths) + 3 * (len(widths) - 1))
    header_line = " | ".join(
        h if i == last_col else h.ljust(widths[i]) for i, h in enumerate(headers)
    )
    lines = [sep, indent + style.wrap(header_line, style.BOLD), sep]

    tone_map = {
        "ok": (style.GREEN,),
        "fail": (style.RED, style.BOLD),
        "warn": (style.YELLOW, style.BOLD),
        "dim": (style.DIM,),
        "plain": (),
    }
    for row in rows:
        cells = []
        for idx, (text, tone) in enumerate(row):
            padded = text if idx == last_col else text.ljust(widths[idx])
            cells.append(style.wrap(padded, *tone_map.get(tone, ())))
        lines.append(indent + " | ".join(cells))
    lines.append(sep)
    return lines


def _render_overview(report: RunReport, style: _Style, stream: TextIO) -> None:
    print(f"\n{style.wrap('Overview', style.BOLD, style.CYAN)}", file=stream)
    headers = [
        "Endpoint",
        "Status",
        "TLS 1.2",
        "TLS 1.3",
        "1.2 kRSA",
        "Cert Key",
        "Exp",
        "HSTS",
    ]
    rows: list[list[tuple[str, str]]] = []

    for ep_rep in report.endpoints:
        states = {chk.state for chk in ep_rep.checks.values()}
        if "failed" in states:
            ep_status = ("FAIL", "fail")
        elif "inconclusive" in states:
            ep_status = ("WARN", "warn")
        else:
            ep_status = ("PASS", "ok")

        t12 = _short_version_cell(ep_rep.checks["tls12"])
        t13 = _short_version_cell(ep_rep.checks["tls13"])
        krsa = _short_posture_cell(ep_rep.posture["krsa"])

        certs = _endpoint_certs(ep_rep)
        if certs:
            primary_cert = certs[0][1]
            key_cell = (primary_cert.short_key_label, "plain")
            if primary_cert.days_remaining is None:
                exp_cell = ("-", "dim")
            elif primary_cert.days_remaining < 0:
                exp_cell = ("EXPIRED", "fail")
            elif primary_cert.days_remaining < EXPIRY_WARNING_DAYS:
                exp_cell = (f"{primary_cert.days_remaining}d!", "warn")
            else:
                exp_cell = (f"{primary_cert.days_remaining}d", "ok")
        else:
            key_cell = ("-", "dim")
            exp_cell = ("-", "dim")

        any_http, hsts_val = _endpoint_hsts(ep_rep)
        if hsts_val:
            hsts_cell = ("yes", "ok")
        elif any_http:
            hsts_cell = ("no", "dim")
        else:
            hsts_cell = ("-", "dim")

        rows.append([
            (_truncate(ep_rep.endpoint.name, 42), "plain"),
            ep_status,
            t12,
            t13,
            krsa,
            key_cell,
            exp_cell,
            hsts_cell,
        ])

    for line in _format_table(headers, rows, style):
        print(line, file=stream)


def _protocol_cell(chk: CheckReport) -> tuple[str, str]:
    res = chk.result
    if res.tls == "negotiated":
        tone = "ok" if chk.state == "passed" else "fail"
        return f"{res.version or chk.label} (negotiated)", tone
    if res.tls == "rejected":
        reason = f" ({res.alert_reason})" if res.alert_reason else ""
        tone = "ok" if chk.state == "passed" else "fail"
        return f"rejected{reason}", tone
    return "inconclusive", "warn"


def _krsa_cell(posture: PostureResult) -> tuple[str, str]:
    if posture.status == "rejected":
        reason = f" ({posture.alert_reason})" if posture.alert_reason else ""
        return f"rejected{reason}", "ok"
    if posture.status == "accepted":
        extra_parts = []
        if posture.cipher:
            extra_parts.append(posture.cipher.name)
            if not posture.cipher.forward_secrecy:
                extra_parts.append("NO PFS")
        extra = f" ({', '.join(extra_parts)})" if extra_parts else ""
        return f"ACCEPTED{extra}", "warn"
    if posture.status == "unsupported":
        return "unsupported", "dim"
    return "unknown", "dim"


def _handshake_cell(
    res: ProbeResult, *, compare_to_ms: float | None = None
) -> tuple[str, str]:
    if res.timings.tls_ms is None:
        return "-", "dim"
    detail_parts = []
    if res.timings.tcp_ms is not None:
        detail_parts.append(f"tcp {res.timings.tcp_ms:.0f}ms")
    if res.timings.total_ms is not None:
        detail_parts.append(f"total {res.timings.total_ms:.0f}ms")
    details = f" ({' · '.join(detail_parts)})" if detail_parts else ""
    delta_str = ""
    tone = "plain"
    if compare_to_ms is not None and compare_to_ms > 0:
        ms12 = round(compare_to_ms)
        ms13 = round(res.timings.tls_ms)
        diff = ms13 - ms12
        pct = (diff / ms12) * 100.0 if ms12 > 0 else 0.0
        sign = "+" if diff > 0 else ""
        delta_str = f" [{sign}{diff}ms, {sign}{pct:.0f}%]"
        if diff < -5:
            tone = "ok"
    return f"{res.timings.tls_ms:.0f}ms{details}{delta_str}", tone


def _alpn_http_cell(res: ProbeResult) -> tuple[str, str]:
    parts = []
    if res.alpn:
        parts.append(res.alpn)
    if res.status is not None:
        phrase = HTTP_PHRASES.get(res.status, "")
        parts.append(f"HTTP {res.status} {phrase}".rstrip())
    if not parts:
        return "-", "dim"
    return " · ".join(parts), "plain"


def _build_version_diff_notes(ep_rep: EndpointReport) -> list[str]:
    """Summarize the concrete differences between TLS 1.2 and TLS 1.3 for one endpoint."""
    r12 = ep_rep.checks["tls12"].result
    r13 = ep_rep.checks["tls13"].result
    krsa = ep_rep.posture["krsa"]
    notes: list[str] = []

    if r12.tls == "negotiated" and r13.tls == "negotiated":
        # Handshake RTT / latency delta
        if r12.timings.tls_ms is not None and r13.timings.tls_ms is not None:
            ms12, ms13 = round(r12.timings.tls_ms), round(r13.timings.tls_ms)
            diff = ms13 - ms12
            if ms13 < ms12 and ms13 > 0:
                ratio = ms12 / ms13
                notes.append(
                    f"Handshake: {ms12}ms -> {ms13}ms "
                    f"({diff}ms, {ratio:.1f}x faster; 1-RTT vs 2-RTT)"
                )
            else:
                sign = "+" if diff > 0 else ""
                notes.append(f"Handshake: {ms12}ms -> {ms13}ms ({sign}{diff}ms)")

        # Cipher strength / mode delta
        if r12.cipher and r13.cipher:
            c12, c13 = r12.cipher, r13.cipher
            if c12.bits != c13.bits or c12.cipher_mode != c13.cipher_mode:
                notes.append(
                    f"Cipher: {c12.bits}-bit {c12.cipher_mode} -> {c13.bits}-bit {c13.cipher_mode} "
                    f"({c12.short_bulk_label} -> {c13.short_bulk_label})"
                )
            else:
                notes.append(
                    f"Cipher: both {c13.bits}-bit {c13.cipher_mode} "
                    "(TLS 1.3 decouples KEX/Auth from the cipher suite)"
                )

        # Forward secrecy / Static RSA delta
        if krsa.status == "accepted" or (r12.cipher and not r12.cipher.forward_secrecy):
            notes.append(
                "Static RSA risk: TLS 1.2 still accepts Static RSA (kRSA, NO PFS); "
                "TLS 1.3 removes it and mandates ephemeral PFS"
            )
        else:
            notes.append(
                "Forward Secrecy: both use ephemeral PFS "
                "(Static RSA kRSA rejected on TLS 1.2, removed in TLS 1.3)"
            )

        # Certificate delta
        if r12.cert and r13.cert:
            if r12.cert.sha256_fingerprint != r13.cert.sha256_fingerprint:
                notes.append(
                    f"Certificate: DIFFERENT leaf certs — TLS 1.2 serves {r12.cert.key_label}, "
                    f"TLS 1.3 serves {r13.cert.key_label}"
                )
            else:
                notes.append(
                    f"Certificate: identical leaf cert served on both versions ({r13.cert.key_label})"
                )
    elif r13.tls == "negotiated" and r12.tls == "rejected":
        c13_desc = f"{r13.cipher.bits}-bit {r13.cipher.cipher_mode}" if r13.cipher else "AEAD"
        notes.append(
            f"Protocol: TLS 1.3-only endpoint (TLS 1.2 rejected; only 1-RTT {c13_desc} with mandatory PFS)"
        )
    elif r12.tls == "negotiated" and r13.tls == "rejected":
        krsa_note = (
            "Static RSA (kRSA) ACCEPTED (NO PFS)"
            if krsa.status == "accepted"
            else "Static RSA (kRSA) rejected"
        )
        notes.append(
            f"Protocol: TLS 1.2-only endpoint (TLS 1.3 rejected; 2-RTT handshake, {krsa_note})"
        )
    else:
        notes.append(
            f"Protocol: TLS 1.2 {r12.tls}, TLS 1.3 {r13.tls}"
        )

    return notes


def _render_version_comparison(
    ep_rep: EndpointReport, style: _Style, stream: TextIO
) -> None:
    chk12 = ep_rep.checks["tls12"]
    chk13 = ep_rep.checks["tls13"]
    r12, r13 = chk12.result, chk13.result
    krsa = ep_rep.posture["krsa"]

    def _cipher_cell(res: ProbeResult) -> tuple[str, str]:
        if not res.cipher:
            return "-", "dim"
        return res.cipher.name, "plain"

    def _strength_cell(res: ProbeResult) -> tuple[str, str]:
        if not res.cipher:
            return "-", "dim"
        tone = "warn" if res.cipher.cipher_mode == "CBC" else "ok"
        return f"{res.cipher.bits}-bit · {res.cipher.cipher_mode}", tone

    def _kex_cell(res: ProbeResult) -> tuple[str, str]:
        if not res.cipher:
            return "-", "dim"
        tone = "ok" if res.cipher.forward_secrecy else "warn"
        return res.cipher.kex_label, tone

    certs_differ = bool(
        r12.cert and r13.cert and r12.cert.sha256_fingerprint != r13.cert.sha256_fingerprint
    )

    def _auth_cert_cell(res: ProbeResult, *, is_tls13: bool) -> tuple[str, str]:
        if res.tls != "negotiated":
            return "-", "dim"
        cert_key = res.cert.key_label if res.cert else "unknown"
        tone = "warn" if certs_differ else "plain"
        if is_tls13:
            return f"{cert_key} (decoupled from cipher)", tone
        auth = res.cipher.auth if res.cipher else "unknown"
        return f"{auth} (cert: {cert_key})", tone

    rows: list[list[tuple[str, str]]] = [
        [("Protocol", "plain"), _protocol_cell(chk12), _protocol_cell(chk13)],
        [("Cipher Suite", "plain"), _cipher_cell(r12), _cipher_cell(r13)],
        [("Strength / Mode", "plain"), _strength_cell(r12), _strength_cell(r13)],
        [("Key Exchange", "plain"), _kex_cell(r12), _kex_cell(r13)],
        [
            ("Static RSA (kRSA)", "plain"),
            _krsa_cell(krsa),
            ("N/A (removed in TLS 1.3)", "dim"),
        ],
        [
            ("Auth / Cert Key", "plain"),
            _auth_cert_cell(r12, is_tls13=False),
            _auth_cert_cell(r13, is_tls13=True),
        ],
        [
            ("TLS Handshake", "plain"),
            _handshake_cell(r12),
            _handshake_cell(r13, compare_to_ms=r12.timings.tls_ms),
        ],
        [("ALPN / HTTP", "plain"), _alpn_http_cell(r12), _alpn_http_cell(r13)],
    ]

    if r12.compression or r13.compression:
        rows.append([
            ("Compression", "plain"),
            (r12.compression or "none", "warn" if r12.compression else "dim"),
            (r13.compression or "none", "warn" if r13.compression else "dim"),
        ])

    print(f"\n  {style.wrap('TLS 1.2 vs TLS 1.3', style.BOLD, style.CYAN)}", file=stream)
    for line in _format_table(["Property", "TLS 1.2", "TLS 1.3"], rows, style, indent="  "):
        print(line, file=stream)

    diff_notes = _build_version_diff_notes(ep_rep)
    if diff_notes:
        print(f"  {style.wrap('Key differences (TLS 1.2 -> TLS 1.3):', style.BOLD)}", file=stream)
        for note in diff_notes:
            print(f"     • {note}", file=stream)


def _render_certificate_block(
    label_prefix: str, cert: CertInfo, style: _Style, stream: TextIO
) -> None:
    heading = f"Certificate ({label_prefix}):" if label_prefix else "Certificate:"
    print(f"  {style.wrap(heading, style.BOLD)}", file=stream)
    print(f"     Subject: {cert.subject} | Issuer: {cert.issuer}", file=stream)

    if cert.sans:
        shown = ", ".join(cert.sans[:MAX_DISPLAY_SANS])
        extra = f" (+{len(cert.sans) - MAX_DISPLAY_SANS} more)" if len(cert.sans) > MAX_DISPLAY_SANS else ""
        print(f"     SANs ({len(cert.sans)}): {shown}{extra}", file=stream)

    sig = cert.signature_algorithm or "unknown"
    fp_short = cert.sha256_fingerprint[:47] + "..."
    print(f"     Key: {cert.key_label} | Signature: {sig} | SHA-256: {fp_short}", file=stream)

    if cert.not_before and cert.not_after:
        nb = cert.not_before.strftime("%Y-%m-%d")
        na = cert.not_after.strftime("%Y-%m-%d")
        if cert.days_remaining is None:
            rem = ""
        elif cert.days_remaining < 0:
            rem = style.wrap(f" (EXPIRED {abs(cert.days_remaining)}d ago)", style.RED, style.BOLD)
        elif cert.days_remaining < EXPIRY_WARNING_DAYS:
            rem = style.wrap(f" ({cert.days_remaining}d left - expiring soon)", style.YELLOW, style.BOLD)
        else:
            rem = f" ({cert.days_remaining}d left)"
        print(f"     Validity: {nb} -> {na}{rem}", file=stream)

    if cert.chain:
        chain_str = " -> ".join(f"{entry.subject} ({entry.key_label})" for entry in cert.chain)
        print(f"     Chain ({len(cert.chain)}): {chain_str}", file=stream)


def _collect_posture_notes(report: RunReport) -> list[str]:
    notes: list[str] = []
    for ep_rep in report.endpoints:
        name = ep_rep.endpoint.name
        krsa = ep_rep.posture["krsa"]
        if krsa.status == "accepted":
            cipher = krsa.cipher.name if krsa.cipher else "unknown cipher"
            notes.append(f"{name}: Static RSA (kRSA) accepted on TLS 1.2 ({cipher}, NO PFS)")
        for chk in ep_rep.checks.values():
            res = chk.result
            if res.cipher and not res.cipher.forward_secrecy:
                notes.append(
                    f"{name} ({chk.label}): negotiated non-PFS cipher {res.cipher.name}"
                )
            elif res.cipher and res.cipher.cipher_mode == "CBC":
                notes.append(f"{name} ({chk.label}): negotiated legacy CBC cipher {res.cipher.name}")
            if res.compression:
                notes.append(f"{name} ({chk.label}): TLS compression enabled ({res.compression})")
        for _, cert in _endpoint_certs(ep_rep):
            if cert.days_remaining is not None and cert.days_remaining < 0:
                notes.append(f"{name}: certificate is EXPIRED")
            elif cert.days_remaining is not None and cert.days_remaining < EXPIRY_WARNING_DAYS:
                notes.append(f"{name}: certificate expires in {cert.days_remaining} days")
    return list(dict.fromkeys(notes))


def render_report(
    report: RunReport,
    *,
    stream: TextIO = sys.stdout,
    use_color: bool = False,
) -> None:
    unicode_output = _can_encode_unicode(stream)
    style = _Style(use_color=use_color, unicode_output=unicode_output)

    markers = {"passed": "✅", "failed": "❌", "inconclusive": "⚠️"}
    state_tones = {
        "passed": (style.GREEN, style.BOLD),
        "failed": (style.RED, style.BOLD),
        "inconclusive": (style.YELLOW, style.BOLD),
    }

    total_checks = len(report.endpoints) * len(VERSIONS)
    print(style.wrap("TLS endpoint report", style.BOLD), file=stream)
    print(f"Configuration: {report.config_name}", file=stream)
    print(f"Endpoints: {len(report.endpoints)} | Checks per endpoint: TLS 1.2 and TLS 1.3 (+ Static RSA kRSA on TLS 1.2)", file=stream)
    print(
        f"Execution: {report.wall_ms / 1000:.2f}s wall "
        f"(DNS {report.dns_ms / 1000:.2f}s, probes {report.probes_wall_ms / 1000:.2f}s wall vs "
        f"{report.cumulative_ms / 1000:.2f}s cumulative, workers: {report.workers})",
        file=stream,
    )

    _render_overview(report, style, stream)

    print(f"\n{style.wrap('Details', style.BOLD, style.CYAN)}", file=stream)
    check_num = 0
    failures: list[str] = []

    for index, ep_rep in enumerate(report.endpoints, 1):
        ep = ep_rep.endpoint
        url = ep.url
        print(
            f"\n{style.wrap(f'[{index}/{len(report.endpoints)}] {ep.name}', style.BOLD)}",
            file=stream,
        )
        print(f"Endpoint: GET {url.scheme}://{url.netloc}{url.path or '/'}", file=stream)
        if ep_rep.addresses:
            print(f"Resolved addresses: {', '.join(ep_rep.addresses)}", file=stream)

        for v_key in VERSIONS:
            check_num += 1
            chk = ep_rep.checks[v_key]
            res = chk.result
            play = style.marker("▶️")
            prefix = f"{play} " if play else ""
            print(
                f"  {prefix}[{check_num}/{total_checks}] {chk.label} | expected: {chk.expected}",
                file=stream,
            )

            tls_text = f"{chk.label}: {res.tls}" + (f" ({res.version})" if res.version else "")
            connected = f" | connected: {res.address}" if res.address else ""
            http_text = "no response"
            if res.status is not None:
                http_text = f"{res.status} {HTTP_PHRASES.get(res.status, '')}".rstrip()

            badge_emoji = style.marker(markers[chk.state])
            badge_word = style.wrap(chk.state.upper(), *state_tones[chk.state])
            badge = f"{badge_emoji} {badge_word}" if badge_emoji else badge_word
            print(
                f"  {badge} | {tls_text} | HTTP {http_text}{connected} | {chk.explanation}",
                file=stream,
            )

            if res.issue:
                print(f"     Detail: {res.issue}", file=stream)
            if res.preview is not None:
                print(f"     Body: {res.preview}", file=stream)

            if chk.state != "passed":
                detail = f" ({res.issue})" if res.issue else ""
                failures.append(
                    f"{ep.name} [{chk.label}]: {chk.state.upper()} - {chk.explanation}{detail}"
                )

        _render_version_comparison(ep_rep, style, stream)

        any_http, hsts_val = _endpoint_hsts(ep_rep)
        if hsts_val:
            print(f"  {style.wrap('HSTS:', style.BOLD)} {hsts_val}", file=stream)
        elif any_http:
            print(
                f"  {style.wrap('HSTS:', style.BOLD)} {style.wrap('not present', style.DIM)}",
                file=stream,
            )

        # Certificate details
        for cert_label, cert in _endpoint_certs(ep_rep):
            _render_certificate_block(cert_label, cert, style, stream)

    if failures:
        print(f"\n{style.wrap('Failed / Inconclusive Checks', style.RED, style.BOLD)}", file=stream)
        for item in failures:
            print(f"  • {item}", file=stream)

    posture_notes = _collect_posture_notes(report)
    if posture_notes:
        print(f"\n{style.wrap('TLS Posture Notes (informational)', style.YELLOW, style.BOLD)}", file=stream)
        for note in posture_notes:
            print(f"  • {note}", file=stream)

    print(file=stream)
    summary_icon = style.marker("📊")
    summary_prefix = f"{summary_icon} " if summary_icon else ""
    counts_str = " | ".join(f"{report.counts[state]} {state}" for state in markers)
    print(f"{summary_prefix}Summary: {total_checks} checks | {counts_str}", file=stream)
    timer_icon = style.marker("⏱️")
    timer_prefix = f"{timer_icon} " if timer_icon else ""
    print(
        f"{timer_prefix}Elapsed: {report.wall_ms / 1000:.2f}s wall "
        f"(DNS {report.dns_ms / 1000:.2f}s, probes {report.probes_wall_ms / 1000:.2f}s wall / "
        f"{report.cumulative_ms / 1000:.2f}s cumulative, {report.workers} workers)",
        file=stream,
        flush=True,
    )


def emit(marker: str, message: str, *, stream: TextIO = sys.stdout) -> None:
    try:
        marker.encode(stream.encoding or "utf-8")
    except UnicodeEncodeError:
        marker = ""
    print(f"{marker} {message}" if marker else message, file=stream, flush=True)


# ---------------------------------------------------------------------------
# CLI entrypoint
# ---------------------------------------------------------------------------


def _positive_int(value: str) -> int:
    parsed = int(value)
    if parsed < 1:
        raise argparse.ArgumentTypeError("must be >= 1")
    return parsed


def _positive_float(value: str) -> float:
    parsed = float(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be > 0")
    return parsed


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "config",
        nargs="?",
        type=Path,
        default=None,
        help="JSON file with endpoint URLs and TLS expectations (default: endpoints.local.json)",
    )
    parser.add_argument(
        "-w",
        "--workers",
        type=_positive_int,
        default=None,
        help=f"maximum parallel probe workers (default: auto up to {DEFAULT_MAX_WORKERS})",
    )
    parser.add_argument(
        "-t",
        "--timeout",
        type=_positive_float,
        default=DEFAULT_TIMEOUT_SECONDS,
        help=f"per-connection timeout in seconds (default: {DEFAULT_TIMEOUT_SECONDS:g})",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        help="disable ANSI colors in terminal output",
    )
    parser.add_argument(
        "-q",
        "--quiet",
        action="store_true",
        help="suppress live progress output on stderr",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    config_path = args.config if args.config is not None else DEFAULT_CONFIG

    if not config_path.is_file():
        emit("❌", f"Setup failed: {config_path} was not found.", stream=sys.stderr)
        if args.config is None:
            print(
                "Copy endpoints.example.json to endpoints.local.json and add your deployed endpoints.",
                file=sys.stderr,
            )
        return 2

    try:
        endpoints = load_endpoints(config_path)
        version_contexts, posture_contexts = _build_ssl_contexts()
    except (OSError, ValueError) as exc:
        emit("❌", f"Setup failed: {ascii(str(exc))}", stream=sys.stderr)
        return 2

    total_tasks = len(endpoints) * (len(VERSIONS) + len(POSTURE_PROBES))
    workers = args.workers if args.workers is not None else min(DEFAULT_MAX_WORKERS, max(1, total_tasks))

    stderr_tty = sys.stderr.isatty()
    progress_cb: Callable[[int, int], None] | None = None
    if not args.quiet:
        if stderr_tty:
            def _tty_progress(done: int, total: int) -> None:
                print(
                    f"\rProbing {len(endpoints)} endpoint(s)... [{done}/{total}]",
                    end="",
                    file=sys.stderr,
                    flush=True,
                )

            progress_cb = _tty_progress
        else:
            print(
                f"Probing {len(endpoints)} endpoint(s) ({total_tasks} tasks, workers={workers})...",
                file=sys.stderr,
                flush=True,
            )

    report = execute_all(
        endpoints,
        version_contexts,
        posture_contexts,
        config_name=config_path.name,
        workers=workers,
        timeout=args.timeout,
        on_progress=progress_cb,
    )

    if not args.quiet and stderr_tty:
        print("\r" + " " * 60 + "\r", end="", file=sys.stderr, flush=True)

    use_color = (
        sys.stdout.isatty()
        and not args.no_color
        and "NO_COLOR" not in os.environ
    )
    render_report(report, stream=sys.stdout, use_color=use_color)
    return int(bool(report.counts["failed"] or report.counts["inconclusive"]))


if __name__ == "__main__":
    raise SystemExit(main())
