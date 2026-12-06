"""Provides diagnostics for google calendar."""

from collections import Counter
from typing import Any

from gcal_sync.const import EVENT_SYNC

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .colours import events_in_scan_window
from .store import GoogleConfigEntry, SplitCalendar

TO_REDACT = {
    "id",
    "ical_uuid",
    "summary",
    "description",
    "location",
    "attendees",
    "recurring_event_id",
}


def redact_store(data: dict[str, Any]) -> dict[str, Any]:
    """Redact personal information from calendar events in the store."""
    local_store: dict[str, Any] = data.get(EVENT_SYNC, {})
    return {
        f"calendar#{id_num}": {
            "events": [
                async_redact_data(item, TO_REDACT)
                for item in calendar_data.get("items", {}).values()
            ],
            "sync_token_version": calendar_data.get("sync_token_version"),
        }
        for id_num, calendar_data in enumerate(local_store.values(), start=1)
    }


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, config_entry: GoogleConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    payload: dict[str, Any] = {
        "now": dt_util.now().isoformat(),
        "timezone": str(dt_util.get_default_time_zone()),
        "system_timezone": str(dt_util.naive_now().astimezone().tzinfo),
    }

    store = config_entry.runtime_data.store
    if data := await store.async_load():
        payload["store"] = redact_store(data)
    if split_calendars := config_entry.runtime_data.split_calendars:
        numbers = store_numbers(data or {})
        payload["colour_splits"] = [
            colour_split_diagnostics(split_calendar, numbers.get(calendar_id))
            for calendar_id, split_calendar in split_calendars.items()
        ]
    return payload


def store_numbers(data: dict[str, Any]) -> dict[str, str]:
    """Return the `calendar#N` name redact_store gives each calendar id."""
    return {
        calendar_id: f"calendar#{id_num}"
        for id_num, calendar_id in enumerate(data.get(EVENT_SYNC, {}), start=1)
    }


def colour_split_diagnostics(
    split_calendar: SplitCalendar, store_number: str | None
) -> dict[str, Any]:
    """Return how a split calendar's events are bucketed, without label names."""
    split = split_calendar.split
    result: dict[str, Any] = {
        "store": store_number,
        "calendar_color": split.calendar_background_color,
        "default_label": split.default_label.id if split.default_label else None,
        "labels": [
            {
                "id": label.id,
                "background_color": label.background_color,
                "colour": label.colour.name if label.colour else None,
                "named": label.name is not None,
            }
            for label in split.labels.values()
        ],
        "events": None,
    }
    if (timeline := split_calendar.coordinator.data_or_none) is not None:
        buckets: Counter[str] = Counter()
        reasons: Counter[str] = Counter()
        for event in events_in_scan_window(timeline, dt_util.now()):
            bucket, reason = split.classify(event)
            buckets[bucket] += 1
            reasons[reason] += 1
        result["events"] = {
            "buckets": dict(sorted(buckets.items())),
            "reasons": dict(sorted(reasons.items())),
        }
    return result
