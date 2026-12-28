"""Diagnose zum Herunterladen. Ohne Gerätenamen."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import CONF_NAME
from .zentrale import StromEntry


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: StromEntry) -> dict[str, Any]:
    """Alles, was man zum Nachrechnen braucht."""
    raus: dict[str, Any] = {
        "zeit": dt_util.now().isoformat(), "allgemein": dict(entry.data),
        "geraete": {k: {a: b for a, b in s.data.items() if a != CONF_NAME} for k, s in entry.subentries.items()},
    }
    if (z := getattr(entry, "runtime_data", None)) is None:
        return raus | {"hinweis": "Die Integration ist gerade nicht geladen."}
    sensoren = [e for e in [*entry.data.values(), *z.geraete.values()] if isinstance(e, str) and "." in e]
    return raus | {
        "sensoren": {
            e: {"zustand": s.state, "einheit": s.attributes.get("unit_of_measurement")} if (s := hass.states.get(e)) else None for e in sensoren
        },
        "messwerte_da": z.da, "preis": z.preis, "je_tag": z.buch.je_tag(), "vorschau": len(z.preise), "blocklaenge_h": z.kommend()[1],
        "lohnt": z.lohnt(), "ladefenster": z.ladefenster(), "schonen": z.schonen, "buch": z.buch.speichern(),
    }
