"""Preise der nächsten Stunden, von Tibber oder aus den Attributen eines Sensors."""

from __future__ import annotations

from datetime import datetime, timedelta
from itertools import chain
from typing import Any

from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

LISTEN = ("raw_today", "raw_tomorrow", "today", "tomorrow", "data", "prices", "forecast")
BEGINN = ("start", "start_time", "startsAt", "from", "datetime", "hour")
WERT = ("value", "price", "total", "price_per_kwh", "price_ct_per_kwh", "electricity_price")


def in_euro(wert: float, einheit: str | None) -> float:
    """Cent und Preise je MWh umrechnen."""
    e = (einheit or "").lower()
    if e.startswith(("ct", "cent", "¢")):
        wert /= 100
    return wert / 1000 if "mwh" in e else wert


def _zeit(x: Any) -> datetime | None:
    z = x if isinstance(x, datetime) else dt_util.parse_datetime(str(x))
    if z is None:
        return None
    return z if z.tzinfo else z.replace(tzinfo=dt_util.get_default_time_zone())


def aus_eintraegen(eintraege: Any, einheit: str | None) -> list[tuple[float, float]]:
    """Listen aus Beginn und Preis, wie sie Tibber, Nordpool, EPEX und ähnliche liefern."""
    raus: dict[float, float] = {}
    for x in eintraege or []:
        if not isinstance(x, dict):
            continue
        z = _zeit(next((x[k] for k in BEGINN if k in x), None))
        k = next((k for k in WERT if x.get(k) is not None), None)
        if z is None or k is None:
            continue
        try:
            wert = float(x[k])
        except (TypeError, ValueError):
            continue
        raus[z.timestamp()] = in_euro(wert, "ct" if k == "price_ct_per_kwh" else einheit)
    return sorted(raus.items())


async def von_tibber(hass: HomeAssistant) -> list[tuple[float, float]]:
    """Über die Aktion der Tibber-Integration."""
    if not hass.services.has_service("tibber", "get_prices"):
        raise HomeAssistantError("Tibber ist nicht eingerichtet")
    heute = dt_util.start_of_local_day()
    r = await hass.services.async_call(
        "tibber", "get_prices", {"start": heute.isoformat(), "end": (heute + timedelta(days=2)).isoformat()}, blocking=True, return_response=True
    )
    return aus_eintraegen(next(iter((r or {}).get("prices", {}).values()), []), None)


def vom_sensor(s: State | None) -> list[tuple[float, float]]:
    """Aus den Attributen."""
    if s is None:
        return []
    listen = (v for k in LISTEN if isinstance(v := s.attributes.get(k), list))
    return aus_eintraegen(chain.from_iterable(listen), s.attributes.get("unit_of_measurement"))
