"""Certificate check for OVapi: full chain verification, with the host name check widened to ``ovapi.nl``.

Why: ``v0.ovapi.nl`` runs on the same server as ``de2.ovapi.nl`` and presents that host's certificate. Since
May 2024 no public certificate lists ``v0.ovapi.nl`` (Certificate Transparency), so the normal host name check
always fails. The API only answers under the name ``v0``, so connecting to ``de2.ovapi.nl`` instead is no way out
(HTTP 404), and pinning one host name or fingerprint breaks when OVapi fails over to another server (``v0`` has a
DNS TTL of about a minute) or renews its 90-day certificates.

This check keeps everything except the exact name: the chain must lead to a trusted CA, the signature must be
valid and the certificate must not be expired. On top of that at least one DNS name in the certificate must be
``ovapi.nl`` or end in ``.ovapi.nl``. A trusted CA only issues such a certificate to whoever controls that domain,
so an attacker without control over ovapi.nl cannot pass. The check runs inside the TLS handshake, before any
request (and so before any TPC code) is sent. When OVapi fixes its certificate, a correct ``v0.ovapi.nl``
certificate passes as well.

Standard library only, so ``scripts/capture_ovapi_fixture.py`` can use it without Home Assistant.
"""
from __future__ import annotations

import ssl
from collections.abc import Callable
from typing import Any

OVAPI_CERT_DOMAIN = "ovapi.nl"


def name_in_domain(name: str, domain: str = OVAPI_CERT_DOMAIN) -> bool:
    """True for ``domain`` itself, any name below it, and wildcards below it (``*.ovapi.nl``)."""
    name = name.strip().lower().rstrip(".")
    if name.startswith("*."):
        name = name[2:]
    return name == domain or name.endswith("." + domain)


def dns_names(cert: dict[str, Any] | None) -> list[str]:
    """The DNS names (subjectAltName) of a certificate as returned by ``SSLObject.getpeercert()``."""
    return [value for kind, value in (cert or {}).get("subjectAltName", ()) if kind == "DNS"]


def apply_ovapi_check(
    context: ssl.SSLContext,
    on_names: Callable[[list[str]], None] | None = None,
    domain: str = OVAPI_CERT_DOMAIN,
) -> ssl.SSLContext:
    """Turn a verifying client context into one that accepts any certificate name under ``domain``.

    ``context`` must be a fresh context of your own (never Home Assistant's shared, cached one): it is changed
    in place and returned. ``on_names`` receives the certificate's DNS names after every accepted handshake.
    """

    def check(cert: dict[str, Any] | None) -> None:
        names = dns_names(cert)
        if not any(name_in_domain(name, domain) for name in names):
            raise ssl.SSLCertVerificationError(
                f"certificate is not issued for {domain} or a host below it (names: {', '.join(names) or '-'})"
            )
        if on_names is not None:
            on_names(names)

    # Both connection types get the check: asyncio/aiohttp use SSLObject (wrap_bio), blocking sockets such as
    # urllib use SSLSocket (wrap_socket). The chain, signature and validity period are verified by the
    # handshake itself (CERT_REQUIRED); the name is checked right after it, before any data is sent.
    class _OvapiSSLObject(ssl.SSLObject):
        def do_handshake(self) -> None:
            super().do_handshake()
            check(self.getpeercert())

    class _OvapiSSLSocket(ssl.SSLSocket):
        def do_handshake(self, block: bool = False) -> None:
            super().do_handshake(block)
            check(self.getpeercert())

    context.verify_mode = ssl.CERT_REQUIRED
    context.check_hostname = False  # replaced by the domain check above; must come after CERT_REQUIRED is set
    context.sslobject_class = _OvapiSSLObject
    context.sslsocket_class = _OvapiSSLSocket
    return context
