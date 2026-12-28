"""Gemeinsames aller Entitäten."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.util import slugify

from .const import DOMAIN, NAME
from .zentrale import Zentrale


class StromEntity(Entity):
    """Hängt am Haus (k ist None) oder an einem Gerät."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, z: Zentrale, plattform: str, schluessel: str, k: str | None = None) -> None:
        """Name und Kennung."""
        self.z, self.k = z, k
        name = z.namen[k] if k else None
        self.entity_id = f"{plattform}.strom_{slugify(name) + '_' if name else ''}{schluessel}"
        self._attr_translation_key = schluessel
        self._attr_unique_id = f"{k or z.entry.entry_id}_{schluessel}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, k or z.entry.entry_id)}, name=f"Strom {name}" if name else NAME, manufacturer=NAME, model="Gerät" if k else "Haus",
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_added_to_hass(self) -> None:
        """Zuhören."""
        await super().async_added_to_hass()
        self.async_on_remove(self.z.zuhoeren(self.async_write_ha_state))
