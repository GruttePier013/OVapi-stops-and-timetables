from unittest.mock import PropertyMock, patch

import pytest

pytest_plugins = "pytest_homeassistant_custom_component"


@pytest.fixture(autouse=True)
def _auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture(autouse=True)
def _no_retry_delay(monkeypatch):
    """Geen echte wachttijd tussen OVapi-pogingen in tests."""
    from custom_components.ovapi_bus_departures import const  # noqa: PLC0415
    monkeypatch.setattr(const, "RETRY_DELAYS", (0, 0))


@pytest.fixture(autouse=True)
def _no_api_spacing(monkeypatch):
    """No waiting between automatic API calls in tests (the default is a few seconds)."""
    from custom_components.ovapi_bus_departures import const  # noqa: PLC0415
    monkeypatch.setattr(const, "DEFAULT_API_SPACING", 0.0)


@pytest.fixture(autouse=True)
def _no_auto_gap(monkeypatch):
    """The 60 s minimum between automatic refreshes would block most tests; one test covers it explicitly."""
    from custom_components.ovapi_bus_departures import coordinator  # noqa: PLC0415
    monkeypatch.setattr(coordinator, "AUTO_MIN_GAP", 0)


@pytest.fixture(autouse=True)
def _no_empty_refresh(monkeypatch):
    """Refresh-when-empty is off in tests (they move the clock past all departures); one test covers it."""
    from custom_components.ovapi_bus_departures import coordinator  # noqa: PLC0415
    monkeypatch.setattr(coordinator, "DAY_START_HOUR", 0)
    monkeypatch.setattr(coordinator, "DAY_END_HOUR", 0)


@pytest.fixture(autouse=True)
def _no_manual_gap(monkeypatch):
    """The 10 s minimum between manual refreshes would block tests that refresh repeatedly; one test covers it."""
    from custom_components.ovapi_bus_departures import coordinator  # noqa: PLC0415
    monkeypatch.setattr(coordinator, "MANUAL_MIN_GAP", 0)


@pytest.fixture(autouse=True)
def _no_jump_filter(monkeypatch):
    """Tests move persons from far away to the stop at once; the GPS jump filter has its own tests."""
    from custom_components.ovapi_bus_departures import proximity  # noqa: PLC0415
    monkeypatch.setattr(proximity, "JUMP_MIN_M", 10**9)


@pytest.fixture(autouse=True)
def _no_departure_refresh(monkeypatch):
    """The departure-aware refresh would add refreshes to tests that count them; it has its own tests."""
    from custom_components.ovapi_bus_departures import coordinator  # noqa: PLC0415
    monkeypatch.setattr(coordinator, "DEPARTURE_REFRESH_LEAD_S", 10**7)


@pytest.fixture(autouse=True)
def _no_schedule_spread(monkeypatch):
    """Scheduled refreshes start at the clock time in the tests; the spread has its own test."""
    from custom_components.ovapi_bus_departures import coordinator  # noqa: PLC0415
    monkeypatch.setattr(coordinator, "SCHEDULE_SPREAD_S", 0)


@pytest.fixture
def entity_registry_enabled_by_default():
    """Also add the entities that are off for a new stop."""
    with patch(
        "homeassistant.helpers.entity.Entity.entity_registry_enabled_default", new_callable=PropertyMock, return_value=True
    ):
        yield
