"""Akku für teure Stunden aufheben?"""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import StromEntity
from .zentrale import StromEntry


async def async_setup_entry(hass: HomeAssistant, entry: StromEntry, hinzu: AddConfigEntryEntitiesCallback) -> None:
    """Nur mit Akku."""
    if entry.runtime_data.akku():
        hinzu([Aufheben(entry.runtime_data, "binary_sensor", "akku_aufheben")])


class Aufheben(StromEntity, BinarySensorEntity):
    """An: Jetzt lieber Netzstrom nehmen, der Akku wird später mehr wert."""

    _attr_icon = "mdi:battery-lock"

    @property
    def is_on(self) -> bool:
        """Aufheben?"""
        return self.z.schonen
