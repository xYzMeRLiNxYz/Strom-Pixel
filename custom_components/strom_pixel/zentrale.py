"""Hört auf die Messwerte und führt das Buch."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
import logging
from math import isfinite
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, State, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.event import async_call_later, async_track_state_change_event, async_track_time_change, async_track_time_interval
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
import voluptuous as vol

from . import const as c
from .rechnen import LUECKE, Akku, Buch, Geraet, Plan, Werte, aufheben, guenstigste, ladeplan, stunden_je_block
from .vorschau import in_euro, vom_sensor, von_tibber

_LOGGER = logging.getLogger(__name__)
W = {"W": 1, "kW": 1000, "MW": 1e6, "mW": 0.001}
KWH = {"kWh": 1, "Wh": 0.001, "MWh": 1000}
NACHT_AB, NACHT_BIS = 2, 5

type StromEntry = ConfigEntry[Zentrale]


def ablage(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    """Wo das Buch liegt."""
    return Store(hass, 1, f"{c.DOMAIN}.{entry_id}", private=True)


def zahl(s: State | None, einheiten: dict[str, float]) -> float | None:
    """Zustand als Zahl, None wenn gerade nichts da ist."""
    try:
        wert = float(s.state)  # type: ignore[union-attr]
    except (AttributeError, ValueError):
        return None
    return wert * einheiten.get(s.attributes.get("unit_of_measurement"), 1) if isfinite(wert) else None  # type: ignore[union-attr]


class Zentrale:
    """Eine je Einrichtung."""

    def __init__(self, hass: HomeAssistant, entry: StromEntry) -> None:
        """Sensoren aus den Formularen."""
        self.hass, self.entry = hass, entry
        self._ablage = ablage(hass, entry.entry_id)
        self.d = dict(entry.data)
        self.geraete = {k: s.data[c.CONF_ENERGIE] for k, s in entry.subentries.items()}
        self.namen = {k: s.title for k, s in entry.subentries.items()}
        self.buch = Buch()
        self.werte: Werte | None = None
        self._fehlt_seit: float | None = None
        self.preis: float | None = None
        self.preise: list[tuple[float, float]] = []
        self.plan: Plan | None = None
        self.schonen = False
        self._hoerer: list[Callable[[], None]] = []
        self._gewarnt = False

    # ---- Leben

    async def laden(self) -> None:
        """Buch aufschlagen."""
        self.buch = Buch.laden(await self._ablage.async_load())
        for k in set(self.buch.geraete) - set(self.geraete):
            del self.buch.geraete[k]
        for k in self.geraete:
            self.buch.geraete.setdefault(k, Geraet())
        self._preis_lesen()
        self.werte = self._lesen()
        self._weiter()
        self._datum()

    async def sichern(self) -> None:
        """Sofort ablegen."""
        await self._ablage.async_save(self.buch.speichern())

    @callback
    def starten(self) -> None:
        """Zuhören."""
        ab = self.entry.async_on_unload
        messwerte = [self.d[k] for k in (c.CONF_NETZ, c.CONF_RAUS, c.CONF_SOLAR, c.CONF_LADEN, c.CONF_ENTLADEN, c.CONF_PREIS) if self.d.get(k)]
        ab(async_track_state_change_event(self.hass, messwerte, self._neu))
        ab(async_track_time_interval(self.hass, self._minute, timedelta(minutes=1)))
        ab(async_track_time_change(self.hass, self._fuenf, minute=range(0, 60, 5), second=30))
        ab(async_track_time_change(self.hass, self._nacht, hour=[NACHT_AB, NACHT_BIS], minute=0, second=45))
        ab(async_track_time_change(self.hass, self._viertelstunde, minute=[0, 15, 30, 45], second=10))
        ab(async_at_started(self.hass, self._gestartet))

    @callback
    def _gestartet(self, hass: HomeAssistant) -> None:
        # Tibber braucht nach dem Start einen Moment
        self.entry.async_on_unload(async_call_later(hass, 5, self._viertelstunde))

    # ---- Messwerte

    def _watt(self, feld: str) -> float | None:
        return zahl(self.hass.states.get(e), W) if (e := self.d.get(feld)) else 0.0

    def _lesen(self) -> Werte | None:
        """Alles auf einmal. Fehlt ein eingetragener Wert, gilt das Ganze nicht."""
        w = [self._watt(k) for k in (c.CONF_NETZ, c.CONF_RAUS, c.CONF_SOLAR, c.CONF_LADEN, c.CONF_ENTLADEN)]
        if any(x is None for x in w):
            return None
        netz, raus, solar, laden, entladen = w  # type: ignore[misc]
        # Ein Zähler mit Vorzeichen reicht auch: negativ heißt dann Einspeisung oder Entladen
        if not self.d.get(c.CONF_RAUS):
            raus = max(-netz, 0.0)
        if not self.d.get(c.CONF_ENTLADEN):
            entladen = max(-laden, 0.0)
        return Werte(*(max(x, 0.0) for x in (netz, raus, solar, laden, entladen)))

    def _preis_lesen(self) -> None:
        s = self.hass.states.get(self.d[c.CONF_PREIS])
        if (p := zahl(s, {})) is not None:
            self.preis = in_euro(p, s.attributes.get("unit_of_measurement"))  # type: ignore[union-attr]

    @callback
    def _weiter(self) -> None:
        """Bis jetzt zum bisherigen Preis und mit den bisherigen Werten zählen."""
        jetzt = dt_util.utcnow().timestamp()
        # Kurze Aussetzer überbrückt der letzte Wert, danach wird nichts mehr geraten
        gueltig = self.werte if self._fehlt_seit is None or jetzt - self._fehlt_seit <= LUECKE else None
        self.buch.weiter(jetzt, gueltig if self.preis is not None else None, self.preis or 0.0)

    @callback
    def _neu(self, ereignis: Event[EventStateChangedData]) -> None:
        self._weiter()
        if ereignis.data["entity_id"] == self.d[c.CONF_PREIS]:
            self._preis_lesen()
        if neu := self._lesen():
            self.werte, self._fehlt_seit = neu, None
        elif self._fehlt_seit is None:
            self._fehlt_seit = dt_util.utcnow().timestamp()

    # ---- Zeit

    @callback
    def _minute(self, _: datetime) -> None:
        self._weiter()
        self._datum()
        self._bescheid()

    @callback
    def verteilen(self) -> None:
        """Netzstrom auf die Geräte umlegen."""
        self._weiter()
        self.buch.verteilen({k: zahl(self.hass.states.get(e), KWH) for k, e in self.geraete.items()})

    async def _fuenf(self, _: datetime) -> None:
        self.verteilen()
        await self.sichern()
        self._bescheid()

    @callback
    def _datum(self) -> None:
        jetzt = dt_util.now()
        self.buch.tageswechsel(jetzt.strftime("%Y-%m-%d"))
        if self.buch.monat is None or self.buch.monat.monat != jetzt.strftime("%Y-%m"):
            self.verteilen()  # damit der alte Monat vollständig ist
            letzter = jetzt.replace(day=1) - timedelta(days=1)
            self.buch.monatswechsel(jetzt.strftime("%Y-%m"), jetzt.day, letzter.day)

    async def _nacht(self, wann: datetime) -> None:
        self.verteilen()
        if dt_util.as_local(wann).hour == NACHT_AB:
            self.buch.nacht_beginnt()
        else:
            self.buch.nacht_endet()
        await self.sichern()
        self._bescheid()

    # ---- Preise der nächsten Stunden

    async def _viertelstunde(self, _: datetime) -> None:
        self._weiter()
        try:
            if self.d.get(c.CONF_TIBBER):
                neu = await von_tibber(self.hass)
            else:
                neu = vom_sensor(self.hass.states.get(e)) if (e := self.d.get(c.CONF_VORSCHAU)) else []
        except (HomeAssistantError, vol.Invalid) as err:
            neu = self.preise  # die alten gelten noch, bis sie abgelaufen sind
            if not self._gewarnt:
                _LOGGER.warning("Die Preisvorschau ist gerade nicht erreichbar: %s", err or type(err).__name__)
                self._gewarnt = True
        else:
            self._gewarnt = False
        self.preise = neu
        await self._planen()
        self._bescheid()

    def kommend(self) -> tuple[list[tuple[float, float]], float]:
        """Preise ab dem laufenden Block und seine Länge in Stunden."""
        h, jetzt = stunden_je_block(self.preise), dt_util.utcnow().timestamp()
        return [x for x in self.preise if x[0] > jetzt - h * 3600], h

    def akku(self) -> Akku | None:
        """Nur, wenn Ladestand und Kapazität bekannt sind."""
        if not (self.d.get(c.CONF_SOC) and self.d.get(c.CONF_KAPAZITAET)):
            return None
        a = {k: float(self.d.get(k, v)) for k, v in c.AKKU.items()}
        return Akku(float(self.d[c.CONF_KAPAZITAET]), a[c.CONF_RESERVE], a[c.CONF_WIRKUNG] / 100, a[c.CONF_LADELEISTUNG] / 1000)

    async def _planen(self) -> None:
        a, soc, (liste, h) = self.akku(), zahl(self.hass.states.get(self.d.get(c.CONF_SOC) or "x.x"), {}), self.kommend()
        if a is None or soc is None or not liste:
            self.plan, self.schonen = None, False
            return
        p, tag = [x[1] for x in liste], self.buch.je_tag() or 5.0
        self.plan = await self.hass.async_add_executor_job(ladeplan, p, h, a, soc, tag)
        self.schonen = aufheben(p, h, a, soc, tag, self.schonen)

    def ladefenster(self) -> dict[str, Any]:
        """Für die Anzeige."""
        liste, h = self.kommend()
        if self.plan is None or self.plan.start + self.plan.dauer > len(liste):
            return {}
        von = dt_util.as_local(dt_util.utc_from_timestamp(liste[self.plan.start][0]))
        p = self.plan
        return {
            "von": von.isoformat(), "bis": (von + timedelta(hours=p.dauer * h)).isoformat(), "kwh": round(p.kwh, 1), "preis": round(p.preis, 4),
            "lohnt_unter": round(p.preis + p.gewinn / p.kwh, 4), "gewinn": round(p.gewinn, 2),
        }

    def lohnt(self) -> str:
        """Laden aus dem Netz?"""
        if self.plan is None:
            return "unbekannt"
        ab = float(self.d.get(c.CONF_MINDEST, c.AKKU[c.CONF_MINDEST])) / 100
        return "ja" if self.plan.gewinn >= max(ab, 0.001) else "kaum" if self.plan.gewinn > -0.05 else "nein"

    # ---- Aktionen

    def guenstigste_zeit(self, minuten: float, kwh: float | None, von: datetime | None, bis: datetime | None) -> dict[str, Any]:
        """Für Automationen."""
        jetzt = dt_util.utcnow().timestamp()
        a = max(jetzt, dt_util.as_utc(von).timestamp() if von else jetzt)
        e = dt_util.as_utc(bis).timestamp() if bis else float("inf")
        r = guenstigste(self.preise, stunden_je_block(self.preise), minuten / 60, a, e)
        if r is None:
            return {"gefunden": False}
        start = dt_util.as_local(dt_util.utc_from_timestamp(r[0]))
        raus = {
            "gefunden": True, "start": start.isoformat(), "ende": (start + timedelta(minutes=minuten)).isoformat(), "preis": round(r[1], 4),
            "teuerster_preis": round(r[2], 4),
        }
        return raus | ({"kosten": round(r[1] * kwh, 3), "ersparnis": round((r[2] - r[1]) * kwh, 3)} if kwh is not None else {})

    async def uebernehmen(self, summen: dict[str, float], geraete: dict[str, dict[str, float]], zum_monat: bool) -> None:
        """Alte Zählerstände weiterführen, etwa aus eigenen Vorlagen."""
        nach_name = {n.casefold(): k for k, n in self.namen.items()}
        if fremd := [n for n in geraete if n.casefold() not in nach_name]:
            raise ServiceValidationError(f"Diese Geräte gibt es nicht: {', '.join(fremd)}")
        self.verteilen()
        b = self.buch
        vor_kwh, vor_eur, vor_akku = b.netz + b.akku, b.netz_eur + b.akku_eur, b.akku_eur
        vor_haus = b.haus
        for name, feld in (("haus_kwh", "haus"), ("netz_kwh", "netz"), ("netz_eur", "netz_eur"), ("akku_kwh", "akku"), ("akku_eur", "akku_eur")):
            if name in summen:
                setattr(b, feld, summen[name])
        b.stand = (b.haus, b.netz, b.netz_eur)
        b.tage = {k: v + b.haus - vor_haus for k, v in b.tage.items()}
        b.nacht = None
        if b.monat and not zum_monat:
            b.monat.kwh += b.netz + b.akku - vor_kwh
            b.monat.eur += b.netz_eur + b.akku_eur - vor_eur
            b.monat.akku += b.akku_eur - vor_akku
        for n, w in geraete.items():
            k = nach_name[n.casefold()]
            g = b.geraete[k]
            if b.monat and not zum_monat:
                b.monat.geraete[k] = b.monat.geraete.get(k, 0.0) + w["eur"] - g.eur
            g.netz, g.eur = w["netz"], w["eur"]
        await self.sichern()
        self._bescheid()

    # ---- Zuhören

    @callback
    def zuhoeren(self, wer: Callable[[], None]) -> Callable[[], None]:
        """Bei Änderungen Bescheid bekommen."""
        self._hoerer.append(wer)
        return lambda: self._hoerer.remove(wer)

    @callback
    def _bescheid(self) -> None:
        for wer in list(self._hoerer):
            wer()

    @property
    def da(self) -> bool:
        """Kommen Messwerte?"""
        return self.werte is not None and self.preis is not None and (
            self._fehlt_seit is None or dt_util.utcnow().timestamp() - self._fehlt_seit <= LUECKE
        )

    def mit_namen(self, d: dict[str, float]) -> dict[str, float]:
        """Kennungen durch Gerätenamen ersetzen, Größtes zuerst."""
        return dict(sorted(((self.namen.get(k, k), v) for k, v in d.items() if k != "haus"), key=lambda x: -x[1]))
