"""Save a real OVapi answer as a test fixture.

    python scripts/capture_ovapi_fixture.py 30000001 [30000002 ...]

Writes ``tests/fixtures/ovapi_<codes>.json``; ``tests/test_contract.py`` picks up every ``ovapi_*.json`` automatically.
Run it on a computer that can reach v0.ovapi.nl, then check the file for anything you do not want to publish.
"""
from __future__ import annotations

import importlib.util
import json
import ssl
import sys
import urllib.request
from pathlib import Path

URL = "https://v0.ovapi.nl/tpc/{}"
USER_AGENT = "ovapi_bus_departures-fixture-capture"


def _tls():
    """Load the integration's tls.py on its own (standard library only, no Home Assistant needed)."""
    path = Path(__file__).parent.parent / "custom_components" / "ovapi_bus_departures" / "tls.py"
    spec = importlib.util.spec_from_file_location("ovapi_tls", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main(codes: list[str]) -> None:
    if not codes or not all(code.isascii() and code.isdigit() for code in codes):
        sys.exit("Give one or more numeric TPC codes.")
    context = _tls().apply_ovapi_check(ssl.create_default_context())  # same check as the integration
    request = urllib.request.Request(URL.format(",".join(codes)), headers={"User-Agent": USER_AGENT})  # noqa: S310
    data = urllib.request.urlopen(request, timeout=20, context=context).read()  # noqa: S310
    payload = json.loads(data)
    target = Path(__file__).parent.parent / "tests" / "fixtures" / f"ovapi_{'_'.join(codes)}.json"
    target.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Saved {target}")


if __name__ == "__main__":
    main(sys.argv[1:])
