"""Formulare: erst die Messwerte, dann der Akku, danach je Gerät eins."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, ConfigSubentryFlow, SubentryFlowResult
from homeassistant.core import callback
from homeassistant.helpers import selector as sel

from . import const as c


def _sensor(klasse: str | None = None, *bereiche: str) -> sel.EntitySelector:
    f = sel.EntityFilterSelectorConfig(domain=list(bereiche) or ["sensor"])
    if klasse:
        f["device_class"] = klasse
    return sel.EntitySelector(sel.EntitySelectorConfig(filter=f))


def _zahl(von: float, bis: float, einheit: str) -> sel.NumberSelector:
    return sel.NumberSelector(sel.NumberSelectorConfig(min=von, max=bis, step="any", mode=sel.NumberSelectorMode.BOX, unit_of_measurement=einheit))


MESSWERTE = vol.Schema({
    vol.Required(c.CONF_PREIS): _sensor(None, "sensor", "input_number", "number"),
    vol.Required(c.CONF_NETZ): _sensor("power"),
    vol.Optional(c.CONF_RAUS): _sensor("power"),
    vol.Optional(c.CONF_SOLAR): _sensor("power"),
    vol.Optional(c.CONF_LADEN): _sensor("power"),
    vol.Optional(c.CONF_ENTLADEN): _sensor("power"),
    vol.Optional(c.CONF_GRUND): _zahl(0, 1000, "€/Monat"),
    vol.Required(c.CONF_TIBBER, default=False): sel.BooleanSelector(),
    vol.Optional(c.CONF_VORSCHAU): _sensor(),
})
AKKU = vol.Schema({
    vol.Optional(c.CONF_SOC): _sensor("battery"),
    vol.Optional(c.CONF_KAPAZITAET): _zahl(0.1, 1000, "kWh"),
    vol.Required(c.CONF_RESERVE, default=c.AKKU[c.CONF_RESERVE]): _zahl(0, 95, "%"),
    vol.Required(c.CONF_WIRKUNG, default=c.AKKU[c.CONF_WIRKUNG]): _zahl(10, 100, "%"),
    vol.Required(c.CONF_LADELEISTUNG, default=c.AKKU[c.CONF_LADELEISTUNG]): _zahl(50, 100000, "W"),
    vol.Required(c.CONF_MINDEST, default=c.AKKU[c.CONF_MINDEST]): _zahl(0, 1000, "ct"),
})
GERAET = vol.Schema({vol.Required(c.CONF_NAME): str, vol.Required(c.CONF_ENERGIE): _sensor("energy")})


class StromFlow(ConfigFlow, domain=c.DOMAIN):
    """Zwei Schritte."""

    def __init__(self) -> None:
        """Zwischenstand."""
        self._d: dict[str, Any] = {}

    def _erster(self, schritt: str, eingabe: dict[str, Any] | None, vor: dict[str, Any]) -> ConfigFlowResult | None:
        fehler = {}
        if eingabe is not None:
            if eingabe[c.CONF_TIBBER] and eingabe.get(c.CONF_VORSCHAU):
                fehler[c.CONF_VORSCHAU] = "nur_eins"
            if eingabe.get(c.CONF_ENTLADEN) and not eingabe.get(c.CONF_LADEN):
                fehler[c.CONF_LADEN] = "laden_fehlt"
            if not fehler:
                self._d = eingabe
                return None
        return self.async_show_form(step_id=schritt, data_schema=self.add_suggested_values_to_schema(MESSWERTE, eingabe or vor), errors=fehler)

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Messwerte."""
        if r := self._erster("user", user_input, {}):
            return r
        return await self.async_step_akku() if self._d.get(c.CONF_LADEN) else self._ende({})

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ändern."""
        if r := self._erster("reconfigure", user_input, dict(self._get_reconfigure_entry().data)):
            return r
        return await self.async_step_akku() if self._d.get(c.CONF_LADEN) else self._ende({})

    async def async_step_akku(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Speicher."""
        fehler = {}
        if user_input is not None:
            if bool(user_input.get(c.CONF_SOC)) == bool(user_input.get(c.CONF_KAPAZITAET)):
                return self._ende(user_input)
            fehler[c.CONF_KAPAZITAET if user_input.get(c.CONF_SOC) else c.CONF_SOC] = "beides"
        vor = user_input or (dict(self._get_reconfigure_entry().data) if self.source == "reconfigure" else {})
        return self.async_show_form(step_id="akku", data_schema=self.add_suggested_values_to_schema(AKKU, vor), errors=fehler)

    def _ende(self, akku: dict[str, Any]) -> ConfigFlowResult:
        if self.source == "reconfigure":
            return self.async_update_and_abort(self._get_reconfigure_entry(), data=self._d | akku)
        return self.async_create_entry(title=c.NAME, data=self._d | akku)

    @classmethod
    @callback
    def async_get_supported_subentry_types(cls, config_entry: ConfigEntry) -> dict[str, type[ConfigSubentryFlow]]:
        """Geräte."""
        return {c.GERAET: GeraetSub}


class GeraetSub(ConfigSubentryFlow):
    """Ein Gerät mit eigenem Zähler."""

    def _fehler(self, d: dict[str, Any], eigen: str | None) -> dict[str, str]:
        d[c.CONF_NAME] = d[c.CONF_NAME].strip()
        if not d[c.CONF_NAME]:
            return {c.CONF_NAME: "name"}
        andere = {k: s for k, s in self._get_entry().subentries.items() if k != eigen}
        if d[c.CONF_NAME].casefold() in {s.title.casefold() for s in andere.values()}:
            return {c.CONF_NAME: "gibt_es"}
        return {c.CONF_ENERGIE: "zaehler_doppelt"} if d[c.CONF_ENERGIE] in {s.data[c.CONF_ENERGIE] for s in andere.values()} else {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Neu."""
        fehler: dict[str, str] = {}
        if user_input is not None and not (fehler := self._fehler(user_input, None)):
            return self.async_create_entry(title=user_input[c.CONF_NAME], data=user_input)
        return self.async_show_form(step_id="user", data_schema=self.add_suggested_values_to_schema(GERAET, user_input), errors=fehler)

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Ändern."""
        entry, sub, fehler = self._get_entry(), self._get_reconfigure_subentry(), {}
        if user_input is not None and not (fehler := self._fehler(user_input, sub.subentry_id)):
            if user_input[c.CONF_ENERGIE] != sub.data[c.CONF_ENERGIE] and (z := getattr(entry, "runtime_data", None)):
                z.buch.geraete[sub.subentry_id].zaehler = None  # neuer Zähler, der alte Stand passt nicht mehr
            return self.async_update_and_abort(entry, sub, title=user_input[c.CONF_NAME], data=user_input)
        vor = user_input or dict(sub.data) | {c.CONF_NAME: sub.title}
        return self.async_show_form(step_id="reconfigure", data_schema=self.add_suggested_values_to_schema(GERAET, vor), errors=fehler)
