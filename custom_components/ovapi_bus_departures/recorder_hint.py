"""A hint under Repairs: how to keep many stops out of the history database.

An integration cannot leave its own entities out of the recorder; only the user can, in ``configuration.yaml``.
"""
from __future__ import annotations

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir

from .const import DOMAIN, ENTITY_ID_PREFIX

ISSUE_RECORDER = "recorder"
RECORDER_STOPS = 6  # with fewer stops it is not worth a notice
RECORDER_YAML = f'recorder:\n  exclude:\n    entity_globs:\n      - "*.{ENTITY_ID_PREFIX}_*"'
RECORDER_URL = "https://github.com/GruttePier013/OVapi-stops-and-timetables/blob/main/docs/DOCUMENTATION.md#history-recorder"


@callback
def async_check_recorder(hass: HomeAssistant, entry_id: str, stops: int) -> None:
    """Show the hint from RECORDER_STOPS stops on, as long as the recorder keeps the sensors; it can be ignored."""
    recorder = hass.data.get("recorder_instance")
    entities = [e for e in er.async_entries_for_config_entry(er.async_get(hass), entry_id) if not e.disabled]
    keeps = getattr(recorder, "entity_filter", None)
    # a renamed entity is not covered by the text of the hint, so it is no reason to show it
    ours = [e.entity_id for e in entities if e.entity_id.startswith(f"sensor.{ENTITY_ID_PREFIX}_")]
    if recorder is None or stops < RECORDER_STOPS or not any(keeps is None or keeps(entity_id) for entity_id in ours):
        ir.async_delete_issue(hass, DOMAIN, ISSUE_RECORDER)
        return
    ir.async_create_issue(
        hass,
        DOMAIN,
        ISSUE_RECORDER,
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        learn_more_url=RECORDER_URL,
        translation_key=ISSUE_RECORDER,
        translation_placeholders={"stops": str(stops), "entities": str(len(entities)), "yaml": f"```yaml\n{RECORDER_YAML}\n```"},
    )
