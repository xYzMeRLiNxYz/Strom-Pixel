"""Strom Pixel: was der Strom wirklich kostet, je Gerät, mit Solar, Akku und wechselnden Preisen."""

from __future__ import annotations

import voluptuous as vol

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, service
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN
from .zentrale import StromEntry, Zentrale, ablage

PLATFORMS = [Platform.BINARY_SENSOR, Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
_ZAHL = vol.All(vol.Coerce(float), vol.Range(min=0))
SUMMEN = ("haus_kwh", "netz_kwh", "netz_eur", "akku_kwh", "akku_eur")


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Aktionen anmelden."""

    def zentrale() -> Zentrale:
        for entry in hass.config_entries.async_loaded_entries(DOMAIN):
            return entry.runtime_data
        raise ServiceValidationError("Strom Pixel ist nicht eingerichtet oder nicht geladen")

    async def guenstigste(call: ServiceCall) -> ServiceResponse:
        d = call.data
        return zentrale().guenstigste_zeit(d["dauer_minuten"], d.get("kwh"), d.get("fruehestens"), d.get("spaetestens"))

    async def uebernehmen(call: ServiceCall) -> None:
        d = dict(call.data)
        await zentrale().uebernehmen({k: d[k] for k in SUMMEN if k in d}, d.get("geraete", {}), d["zum_monat"])

    hass.services.async_register(DOMAIN, "guenstigste_zeit", guenstigste, vol.Schema({
        vol.Required("dauer_minuten"): vol.All(vol.Coerce(float), vol.Range(1, 1440)),
        vol.Optional("kwh"): _ZAHL, vol.Optional("fruehestens"): cv.datetime, vol.Optional("spaetestens"): cv.datetime,
    }), supports_response=SupportsResponse.ONLY)
    service.async_register_admin_service(hass, DOMAIN, "stand_uebernehmen", uebernehmen, vol.Schema({
        **{vol.Optional(k): _ZAHL for k in SUMMEN},
        vol.Optional("geraete"): {cv.string: vol.Schema({vol.Optional("netz", default=0): _ZAHL, vol.Optional("eur", default=0): _ZAHL})},
        vol.Optional("zum_monat", default=False): cv.boolean,
    }))
    return True


async def async_setup_entry(hass: HomeAssistant, entry: StromEntry) -> bool:
    """Einrichten."""
    z = Zentrale(hass, entry)
    await z.laden()
    entry.runtime_data = z
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    z.starten()
    entry.async_on_unload(entry.add_update_listener(_neu_laden))
    return True


async def _neu_laden(hass: HomeAssistant, entry: StromEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: StromEntry) -> bool:
    """Abmelden."""
    if ok := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        await entry.runtime_data.sichern()
    return ok


async def async_remove_entry(hass: HomeAssistant, entry: StromEntry) -> None:
    """Beim Löschen auch die Summen entfernen."""
    await ablage(hass, entry.entry_id).async_remove()
