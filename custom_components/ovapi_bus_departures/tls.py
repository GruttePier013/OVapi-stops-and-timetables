"""Certificate check for OVapi: full chain verification, with the host name check widened to the operator's domains.

Why: ``v0.ovapi.nl`` is not listed in any certificate since May 2024 (Certificate Transparency). Asked for
``v0.ovapi.nl``, the server presents its default certificate, which is issued for ``1313.nl`` (the same operator: the
``v0.ovapi.nl`` certificates of 2023-2024 had CN ``1313.nl`` as well); other OVapi hosts use ``*.ovapi.nl``
certificates. So the normal host name check always fails. The API only answers under the name ``v0``, so
connecting to another host name is no way out, and pinning one fingerprint breaks every 90 days (ZeroSSL renewals)
or when OVapi fails over to another server (``v0`` has a DNS TTL of about a minute).

This check keeps everything except the exact name: the chain must lead to a trusted CA, the signature must be
valid and the certificate must not be expired. On top of that at least one DNS name in the certificate must be one
of ``OVAPI_CERT_DOMAINS`` or a host below it. A trusted CA only issues such a certificate to whoever controls that
domain, so an attacker without control over the operator's domains cannot pass. The check runs inside the TLS
handshake, before any request (and so before any TPC code) is sent. When OVapi fixes its certificate, a correct
``v0.ovapi.nl`` certificate passes as well.

Standard library only, so ``scripts/capture_ovapi_fixture.py`` can use it without Home Assistant.
"""
from __future__ import annotations

import ssl
from collections.abc import Callable
from typing import Any

OVAPI_CERT_DOMAINS = ("ovapi.nl", "1313.nl")  # operator of OVapi; v0.ovapi.nl presents the 1313.nl certificate


def name_in_domain(name: str, domains: tuple[str, ...] = OVAPI_CERT_DOMAINS) -> bool:
    """True for one of ``domains`` itself, any name below it, and wildcards below it (``*.ovapi.nl``)."""
    name = name.strip().lower().rstrip(".")
    if name.startswith("*."):
        name = name[2:]
    return any(name == domain or name.endswith("." + domain) for domain in domains)


def dns_names(cert: dict[str, Any] | None) -> list[str]:
    """The DNS names (subjectAltName) of a certificate as returned by ``SSLObject.getpeercert()``."""
    return [value for kind, value in (cert or {}).get("subjectAltName", ()) if kind == "DNS"]


def apply_ovapi_check(
    context: ssl.SSLContext,
    on_names: Callable[[list[str]], None] | None = None,
    domains: tuple[str, ...] = OVAPI_CERT_DOMAINS,
) -> ssl.SSLContext:
    """Turn a verifying client context into one that accepts any certificate name under one of ``domains``.

    ``context`` must be a fresh context of your own (never Home Assistant's shared, cached one): it is changed
    in place and returned. ``on_names`` receives the certificate's DNS names after every accepted handshake.
    """

    def check(cert: dict[str, Any] | None) -> None:
        names = dns_names(cert)
        if not any(name_in_domain(name, domains) for name in names):
            raise ssl.SSLCertVerificationError(
                f"certificate is not issued for {' or '.join(domains)} (names: {', '.join(names) or '-'})"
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
