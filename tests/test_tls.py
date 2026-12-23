"""1.1.1: OVapi over a verified connection; the host name check is widened to the operator's domains (see tls.py)."""
import asyncio
import json
import socket
import ssl
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import aiohttp
import pytest
import trustme
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import issue_registry as ir
from homeassistant.util.ssl import SSL_ALPN_HTTP11, client_context

from custom_components.ovapi_bus_departures import _make_tls_handler
from custom_components.ovapi_bus_departures.api import TLS_FAILED, TLS_OK, DutchBusApi
from custom_components.ovapi_bus_departures.const import DOMAIN
from custom_components.ovapi_bus_departures.defaults import get_protection
from custom_components.ovapi_bus_departures.diagnostics import async_get_config_entry_diagnostics
from custom_components.ovapi_bus_departures.tls import apply_ovapi_check, dns_names, name_in_domain

from .test_integration import URL, entry, passes, settings_input, setup

CODE = "99900421"


# ---------------------------------------------------------------------- name rule
@pytest.mark.parametrize(
    ("name", "ok"),
    [
        ("ovapi.nl", True),
        ("v0.ovapi.nl", True),
        ("de2.ovapi.nl", True),
        ("DE2.OVAPI.NL.", True),
        ("*.ovapi.nl", True),
        ("a.b.ovapi.nl", True),
        ("1313.nl", True),
        ("www.1313.nl", True),
        ("iepenbierferfier.nl", False),
        ("x1313.nl", False),
        ("notovapi.nl", False),
        ("ovapi.nl.evil.example", False),
        ("evil.example", False),
        ("*.nl", False),
        ("", False),
    ],
)
def test_name_in_domain(name, ok):
    assert name_in_domain(name) is ok


def test_dns_names_ignores_other_entries():
    cert = {"subjectAltName": (("DNS", "de2.ovapi.nl"), ("IP Address", "136.243.70.142"), ("DNS", "x.ovapi.nl"))}
    assert dns_names(cert) == ["de2.ovapi.nl", "x.ovapi.nl"]
    assert dns_names(None) == [] and dns_names({}) == []


# ---------------------------------------------------------------------- real TLS handshakes against a local server
# What v0.ovapi.nl really presents (checked live on 2026-12-01): the operator's default certificate
LIVE_V0_NAMES = [
    "1313.nl", "iepenbierferfier.frl", "iepenbierferfier.nl",
    "www.1313.nl", "www.iepenbierferfier.frl", "www.iepenbierferfier.nl",
]
CASES = [
    ("live: v0 serves the 1313.nl certificate", LIVE_V0_NAMES, True, True),
    ("other OVapi host certificate (de2)", ["de2.ovapi.nl"], True, True),
    ("fixed by OVapi: v0 in the certificate", ["v0.ovapi.nl"], True, True),
    ("main site certificate", ["ovapi.nl", "www.ovapi.nl"], True, True),
    ("shared certificate, as in 2023-2024 (CN 1313.nl)", ["1313.nl", "v0.ovapi.nl"], True, True),
    ("certificate for another domain", ["evil.example"], True, False),
    ("look-alike domain", ["notovapi.nl"], True, False),
    ("other domain on the same server only", ["iepenbierferfier.nl"], True, False),
    ("right name, untrusted CA", ["de2.ovapi.nl"], False, False),
]


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - name required by BaseHTTPRequestHandler
        body = json.dumps({"host": self.headers.get("Host")}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class _QuietServer(ThreadingHTTPServer):
    daemon_threads = False  # server_close() joins the request threads: nothing lingers after the test

    def handle_error(self, request, client_address):
        pass  # a handshake the client refuses is expected in half of the cases


@pytest.fixture
def tls_server(socket_enabled):
    """Start an HTTPS server on 127.0.0.1 with a certificate for ``names``; returns (port, trusted CA file).

    The server runs in its own thread (not on Home Assistant's event loop): a handshake the client refuses is an
    expected error on the server side and must not show up as an error of the test's event loop.
    """
    trusted_ca = trustme.CA()
    servers, files = [], []

    def start(names, signed_by_trusted):
        ca = trusted_ca if signed_by_trusted else trustme.CA()
        server_ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        ca.issue_cert(*names).configure_cert(server_ctx)
        server = _QuietServer(("127.0.0.1", 0), _Handler)
        server.socket = server_ctx.wrap_socket(server.socket, server_side=True)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        servers.append((server, thread))
        cafile = trusted_ca.cert_pem.tempfile()
        files.append(cafile)
        return server.server_address[1], cafile.__enter__()

    yield start
    for server, thread in servers:
        server.shutdown()
        thread.join()
        server.server_close()
    for f in files:
        f.__exit__(None, None, None)


@pytest.mark.parametrize(("label", "names", "trusted", "accepted"), CASES, ids=[c[0] for c in CASES])
async def test_aiohttp_handshake(tls_server, label, names, trusted, accepted):
    port, cafile = tls_server(names, trusted)
    seen: list[list[str]] = []
    ctx = apply_ovapi_check(ssl.create_default_context(cafile=cafile), seen.append)
    async with aiohttp.ClientSession() as session:
        if accepted:
            async with session.get(f"https://127.0.0.1:{port}/tpc/1", ssl=ctx, headers={"Host": "v0.ovapi.nl"}) as r:
                assert (await r.json()) == {"host": "v0.ovapi.nl"}
            assert seen == [names]
        else:
            with pytest.raises(aiohttp.ClientSSLError):
                async with session.get(f"https://127.0.0.1:{port}/tpc/1", ssl=ctx):
                    pass
            assert seen == []


@pytest.mark.parametrize(("label", "names", "trusted", "accepted"), CASES, ids=[c[0] for c in CASES])
async def test_blocking_socket_handshake(tls_server, label, names, trusted, accepted):
    """The same rule for blocking sockets (urllib in scripts/capture_ovapi_fixture.py uses wrap_socket)."""
    port, cafile = tls_server(names, trusted)
    ctx = apply_ovapi_check(ssl.create_default_context(cafile=cafile))

    def connect():
        with socket.create_connection(("127.0.0.1", port), timeout=5) as raw, ctx.wrap_socket(raw) as s:
            return dns_names(s.getpeercert())

    if accepted:
        assert await asyncio.get_running_loop().run_in_executor(None, connect) == names
    else:
        with pytest.raises(ssl.SSLCertVerificationError):
            await asyncio.get_running_loop().run_in_executor(None, connect)


# ---------------------------------------------------------------------- integration
async def test_ovapi_context_is_built_once_and_verifies(hass):
    api = DutchBusApi(hass)
    first, second = await asyncio.gather(api._async_ovapi_ssl(), api._async_ovapi_ssl())
    assert first is second
    assert first.verify_mode == ssl.CERT_REQUIRED and first.check_hostname is False
    assert first.sslobject_class is not ssl.SSLObject and first.sslsocket_class is not ssl.SSLSocket
    shared = client_context(alpn_protocols=SSL_ALPN_HTTP11)
    assert first is not shared and shared.check_hostname is True  # Home Assistant's shared context is untouched


async def test_requests_use_the_ovapi_context_and_no_redirects(hass, aioclient_mock):
    aioclient_mock.get(URL.format(CODE), json=passes(CODE))
    api = DutchBusApi(hass)
    api.configure(spacing=0, max_errors=10)
    sent = {}
    original = api.session.get

    def spy(url, **kwargs):
        sent.update(kwargs)
        return original(url, **kwargs)

    api.session.get = spy
    await api.async_fetch_tpc(CODE)
    assert sent["ssl"] is await api._async_ovapi_ssl() and sent["allow_redirects"] is False
    assert api.tls_state == TLS_OK


async def test_certificate_error_sets_failed_logs_once_and_recovers(hass, caplog):
    api = DutchBusApi(hass)
    api.configure(spacing=0, max_errors=10)
    states: list[str] = []
    api.on_tls_change = states.append
    fail = True

    async def fake(path, timeout):
        if fail:
            raise ssl.SSLCertVerificationError("certificate is not issued for ovapi.nl")
        return {CODE: {}}

    api._ovapi_request = fake
    for _ in range(3):
        with pytest.raises(ssl.SSLError):
            await api.async_fetch_tpc(CODE)
    assert api.tls_state == TLS_FAILED and states == [TLS_FAILED] and "ovapi.nl" in api.tls_error
    assert caplog.text.count("OVapi certificate not accepted") == 1  # no warning on every refresh
    fail = False
    await api.async_fetch_tpc(CODE)
    assert api.tls_state == TLS_OK and states == [TLS_FAILED, TLS_OK] and not api.tls_error


async def test_tls_repair_issue(hass):
    handler = _make_tls_handler(hass)
    registry = ir.async_get(hass)
    handler(TLS_FAILED)
    assert registry.async_get_issue(DOMAIN, "ovapi_tls_failed")
    handler(TLS_OK)
    assert not registry.async_get_issue(DOMAIN, "ovapi_tls_failed")


async def test_upgrade_from_110_removes_old_issue_and_option(hass, aioclient_mock):
    aioclient_mock.get(URL.format(CODE), json=passes(CODE))
    ir.async_create_issue(
        hass, DOMAIN, "ovapi_insecure", is_fixable=False, severity=ir.IssueSeverity.WARNING, translation_key="x"
    )
    e = entry([{"tpc_codes": [CODE], "name": "K"}], allow_insecure_ovapi=True)
    await setup(hass, e)
    assert not ir.async_get(hass).async_get_issue(DOMAIN, "ovapi_insecure")
    assert "allow_insecure_ovapi" not in get_protection(e.options)

    r = await hass.config_entries.options.async_init(e.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "settings"})
    assert not any("insecure" in str(k) for k in r["data_schema"].schema)
    r = await hass.config_entries.options.async_configure(r["flow_id"], settings_input())
    assert r["type"] is FlowResultType.ABORT and r["reason"] == "settings_saved"
    await hass.async_block_till_done()
    assert "allow_insecure_ovapi" not in e.options


async def test_diagnostics_show_the_verification(hass, aioclient_mock):
    aioclient_mock.get(URL.format(CODE), json=passes(CODE))
    e = entry([{"tpc_codes": [CODE], "name": "K"}])
    await setup(hass, e)
    e.runtime_data.api.cert_names = ["de2.ovapi.nl"]
    tls = (await async_get_config_entry_diagnostics(hass, e))["api"]["tls"]
    assert tls["state"] == TLS_OK and tls["certificate_names"] == ["de2.ovapi.nl"]
    assert "ovapi.nl" in tls["verification"] and "insecure_fallback_allowed" not in tls
