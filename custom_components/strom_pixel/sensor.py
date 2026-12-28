"""Summen, Monat, Grundlast und Ladeplan."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass as Klasse, SensorEntity, SensorEntityDescription, SensorStateClass as Art
from homeassistant.const import PERCENTAGE, UnitOfEnergy, UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import const as c
from .entity import StromEntity
from .zentrale import StromEntry, Zentrale


@dataclass(frozen=True, kw_only=True)
class Beschreibung(SensorEntityDescription):
    """Woher der Wert kommt."""

    wert: Callable[[Zentrale, str], Any]
    mehr: Callable[[Zentrale], dict[str, Any]] | None = None
    messwert: bool = False
    akku: bool = False


def _geld(key: str, wert: Callable[[Zentrale, str], Any], **mehr: Any) -> Beschreibung:
    # Der Monat fängt immer wieder bei 0 an, als fortlaufende Summe wäre er in der Statistik falsch
    art = None if key.startswith("monat") else Art.TOTAL
    return Beschreibung(key=key, wert=wert, device_class=Klasse.MONETARY, state_class=art, suggested_display_precision=2, **mehr)


def _kwh(key: str, wert: Callable[[Zentrale, str], Any], **mehr: Any) -> Beschreibung:
    return Beschreibung(
        key=key, wert=wert, device_class=Klasse.ENERGY, state_class=Art.TOTAL, native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=2, **mehr,
    )


def _watt(key: str, wert: Callable[[Zentrale, str], Any], **mehr: Any) -> Beschreibung:
    return Beschreibung(
        key=key, wert=wert, device_class=Klasse.POWER, state_class=Art.MEASUREMENT, native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=0, **mehr,
    )


def _laufend(z: Zentrale) -> dict[str, Any]:
    m = z.buch.laufend(dt_util.now().day)
    if m:
        m["geraete"] = z.mit_namen(m["geraete"])
        m["mit_grundgebuehr"] = round(m["eur"] + float(z.d.get(c.CONF_GRUND) or 0) * m["tage"] / 30.4375, 2)
    return m


def _letzter(z: Zentrale) -> dict[str, Any]:
    raus = {}
    for name, m in zip(("letzter", "davor"), reversed(z.buch.monate), strict=False):
        raus[name] = m | {
            "geraete": z.mit_namen(m["geraete"]), "mit_grundgebuehr": round(m["eur"] + float(z.d.get(c.CONF_GRUND) or 0) * m["tage"] / 30.4375, 2)
        }
    return raus


def _anteil(z: Zentrale) -> float | None:
    return round(min(1.0, z.werte.direkt / z.werte.haus) * 100, 1) if z.werte and z.werte.haus > 0 else None


HAUS = [
    _watt("verbrauch", lambda z, _: round(z.werte.haus, 1), messwert=True, icon="mdi:home-lightning-bolt"),
    Beschreibung(
        key="netzanteil", wert=lambda z, _: _anteil(z), messwert=True, native_unit_of_measurement=PERCENTAGE, state_class=Art.MEASUREMENT,
        suggested_display_precision=0, icon="mdi:transmission-tower",
    ),
    _kwh("verbrauch_gesamt", lambda z, _: round(z.buch.haus, 4), icon="mdi:home-lightning-bolt-outline"),
    _kwh("netz_energie", lambda z, _: round(z.buch.netz, 4), icon="mdi:transmission-tower-import"),
    _geld("netz_kosten", lambda z, _: round(z.buch.netz_eur, 4), icon="mdi:cash"),
    _geld(
        "ungemessen_kosten", lambda z, _: round(max(0.0, z.buch.netz_eur - sum(g.eur for g in z.buch.geraete.values())), 4),
        icon="mdi:help-circle-outline",
    ),
    _geld("monat_kosten", lambda z, _: _laufend(z).get("eur"), mehr=lambda z: _laufend(z) | _letzter(z), icon="mdi:calendar-month"),
    _watt(
        "grundlast", lambda z, _: (z.buch.grundlast() or {}).get("haus"), icon="mdi:weather-night",
        mehr=lambda z: {"geraete": z.mit_namen(z.buch.grundlast() or {}), "naechte": len(z.buch.naechte)},
    ),
    _watt("akku_netzladung", lambda z, _: round(z.werte.in_akku, 1), messwert=True, akku=True, icon="mdi:battery-charging"),
    _kwh("akku_netzladung_energie", lambda z, _: round(z.buch.akku, 4), akku=True, icon="mdi:battery-charging"),
    _geld("akku_netzladung_kosten", lambda z, _: round(z.buch.akku_eur, 4), akku=True, icon="mdi:battery-charging"),
]
GERAETE = [
    _kwh("netz_energie", lambda z, k: round(z.buch.geraete[k].netz, 4), icon="mdi:transmission-tower-import"),
    _geld("kosten", lambda z, k: round(z.buch.geraete[k].eur, 4), icon="mdi:cash"),
    _geld("monat_kosten", lambda z, k: (z.buch.laufend(dt_util.now().day).get("geraete") or {}).get(k), icon="mdi:calendar-month"),
]
LOHNT = Beschreibung(
    key="akku_laden_lohnt", wert=lambda z, _: z.lohnt(), mehr=lambda z: z.ladefenster(), device_class=Klasse.ENUM, options=c.LOHNT, icon="mdi:battery-clock"
)


async def async_setup_entry(hass: HomeAssistant, entry: StromEntry, hinzu: AddConfigEntryEntitiesCallback) -> None:
    """Haus und Geräte."""
    z = entry.runtime_data
    mit_akku = bool(z.d.get(c.CONF_LADEN))
    neu = [Sensor(z, b) for b in HAUS if mit_akku or not b.akku]
    if z.akku():
        neu.append(Sensor(z, LOHNT))
    hinzu(neu)
    for k in z.geraete:
        hinzu([Sensor(z, b, k) for b in GERAETE], config_subentry_id=k)


class Sensor(StromEntity, SensorEntity):
    """Einer für alle."""

    entity_description: Beschreibung

    def __init__(self, z: Zentrale, b: Beschreibung, k: str | None = None) -> None:
        """Beschreibung merken."""
        super().__init__(z, "sensor", b.key, k)
        self.entity_description = b
        if b.device_class is Klasse.MONETARY:
            self._attr_native_unit_of_measurement = z.hass.config.currency

    @property
    def available(self) -> bool:
        """Summen gelten immer, Augenblickswerte nur mit Messung."""
        return self.z.da or not self.entity_description.messwert

    @property
    def native_value(self) -> Any:
        """Der Wert."""
        return self.entity_description.wert(self.z, self.k or "")

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Einzelheiten."""
        return self.entity_description.mehr(self.z) if self.entity_description.mehr else None
