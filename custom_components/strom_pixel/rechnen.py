"""Alles Rechnen, ohne Home Assistant. Leistung in W, Energie in kWh, Preise in Euro je kWh."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from math import ceil
from statistics import median
from typing import Any

LUECKE = 1800  # so lange darf eine Messung fehlen, dann zählt die Zeit nicht mehr mit
NAECHTE = 7
MONATE = 24


@dataclass(frozen=True)
class Werte:
    """Eine Momentaufnahme."""

    netz: float
    raus: float = 0.0
    solar: float = 0.0
    laden: float = 0.0
    entladen: float = 0.0

    @property
    def in_akku(self) -> float:
        """Netzstrom, der gerade in den Akku geht: was nicht von der Sonne kommt."""
        return min(self.netz, max(self.laden - self.solar, 0.0))

    @property
    def direkt(self) -> float:
        """Netzstrom, der gleich verbraucht wird."""
        return self.netz - self.in_akku

    @property
    def haus(self) -> float:
        """Verbrauch im Haus. Speist der Akku selbst ein, zählt dieser Teil nicht als Verbrauch."""
        von_sonne = max(self.solar - self.laden, 0.0)
        aus_akku_raus = max(self.raus - von_sonne, 0.0)
        return self.direkt + max(self.entladen - aus_akku_raus, 0.0) + max(von_sonne - self.raus, 0.0)


@dataclass
class Geraet:
    """Ein Gerät mit eigenem Zähler."""

    zaehler: float | None = None
    netz: float = 0.0
    eur: float = 0.0


@dataclass
class Monat:
    """Zählerstände am Monatsanfang."""

    monat: str
    tag: int = 1
    kwh: float = 0.0
    eur: float = 0.0
    akku: float = 0.0
    geraete: dict[str, float] = field(default_factory=dict)


@dataclass
class Buch:
    """Alle Summen seit Beginn."""

    zeit: float = 0.0
    haus: float = 0.0
    netz: float = 0.0
    netz_eur: float = 0.0
    akku: float = 0.0
    akku_eur: float = 0.0
    entladen: float = 0.0
    geraete: dict[str, Geraet] = field(default_factory=dict)
    stand: tuple[float, float, float] = (0.0, 0.0, 0.0)  # haus, netz, netz_eur bei der letzten Verteilung
    monat: Monat | None = None
    monate: list[dict[str, Any]] = field(default_factory=list)
    tage: dict[str, float] = field(default_factory=dict)
    nacht: dict[str, Any] | None = None
    naechte: list[dict[str, float]] = field(default_factory=list)

    # ---- Zählen

    def weiter(self, jetzt: float, w: Werte | None, preis: float) -> None:
        """Bis jetzt galt w. Bei einer zu langen Lücke wird nichts erfunden."""
        s = jetzt - self.zeit
        if self.zeit and w and 0 < s <= LUECKE:
            h = s / 3_600_000
            self.haus += w.haus * h
            self.netz += w.direkt * h
            self.netz_eur += w.direkt * h * preis
            self.akku += w.in_akku * h
            self.akku_eur += w.in_akku * h * preis
            self.entladen += w.entladen * h
        self.zeit = max(self.zeit, jetzt)

    def verteilen(self, zaehler: dict[str, float | None]) -> None:
        """Den Netzstrom seit dem letzten Mal auf die Geräte umlegen. Jedes bekommt den Anteil, den das ganze Haus hatte."""
        haus, netz, eur = (a - b for a, b in zip((self.haus, self.netz, self.netz_eur), self.stand, strict=True))
        anteil, mix = (min(1.0, netz / haus), eur / haus) if haus > 1e-9 else (0.0, 0.0)
        for k, z in zaehler.items():
            g = self.geraete.setdefault(k, Geraet())
            if z is None:
                continue
            if g.zaehler is not None and z > g.zaehler:
                g.netz += (z - g.zaehler) * anteil
                g.eur += (z - g.zaehler) * mix
            g.zaehler = z
        self.stand = (self.haus, self.netz, self.netz_eur)

    # ---- Monat und Tag

    def tageswechsel(self, tag: str) -> None:
        """tag: JJJJ-MM-TT. Merkt sich den Zählerstand zu Beginn jedes Tages."""
        self.tage.setdefault(tag, self.haus)
        for alt in sorted(self.tage)[:-10]:
            del self.tage[alt]

    def je_tag(self) -> float | None:
        """Mittlerer Verbrauch der letzten drei ganzen Tage."""
        t = [self.tage[k] for k in sorted(self.tage)][-4:]
        return (t[-1] - t[0]) / (len(t) - 1) if len(t) > 1 and t[-1] > t[0] else None

    def laufend(self, tag: int) -> dict[str, Any]:
        """Der angefangene Monat."""
        m = self.monat
        if m is None:
            return {}
        return {
            "monat": m.monat, "tage": max(1, tag - m.tag + 1), "kwh": round(self.netz + self.akku - m.kwh, 2),
            "eur": round(self.netz_eur + self.akku_eur - m.eur, 3), "akku": round(self.akku_eur - m.akku, 3),
            "geraete": {k: round(g.eur - m.geraete.get(k, 0.0), 3) for k, g in self.geraete.items()},
        }

    def monatswechsel(self, monat: str, tag: int, tage_vorher: int) -> bool:
        """Beim ersten Aufruf im neuen Monat den alten abschließen."""
        if self.monat and self.monat.monat == monat:
            return False
        if self.monat:
            self.monate = [*self.monate, self.laufend(tage_vorher)][-MONATE:]
        self.monat = Monat(monat, tag, self.netz + self.akku, self.netz_eur + self.akku_eur, self.akku_eur, {k: g.eur for k, g in self.geraete.items()})
        return True

    # ---- Grundlast

    def nacht_beginnt(self) -> None:
        """2 Uhr."""
        self.nacht = {"zeit": self.zeit, "haus": self.haus, "geraete": {k: g.zaehler for k, g in self.geraete.items()}}

    def nacht_endet(self) -> None:
        """5 Uhr. Zählt nur, wenn die ganze Nacht gemessen wurde."""
        n, self.nacht = self.nacht, None
        if not n or not 2.5 < (h := (self.zeit - n["zeit"]) / 3600) < 3.5:
            return
        w = {"haus": round((self.haus - n["haus"]) * 1000 / h, 1)}
        for k, g in self.geraete.items():
            if g.zaehler is not None and (a := n["geraete"].get(k)) is not None and (x := round((g.zaehler - a) * 1000 / h, 1)) >= 1:
                w[k] = x
        self.naechte = [*self.naechte, w][-NAECHTE:]

    def grundlast(self) -> dict[str, float] | None:
        """Mitte der letzten sieben Nächte, je Gerät und für den Rest."""
        if not self.naechte:
            return None
        namen = {k for n in self.naechte for k in n}
        w = {k: round(median(n.get(k, 0.0) for n in self.naechte), 1) for k in namen}
        return w | {"rest": round(max(0.0, median(2 * n["haus"] - sum(n.values()) for n in self.naechte)), 1)}

    # ---- Ablage

    def speichern(self) -> dict[str, Any]:
        """Als einfache Daten."""
        return asdict(self)

    @classmethod
    def laden(cls, d: dict[str, Any] | None) -> Buch:
        """Und zurück."""
        if not d:
            return cls()
        d = dict(d)
        d["geraete"] = {k: Geraet(**g) for k, g in d.get("geraete", {}).items()}
        d["stand"] = tuple(d.get("stand", (0.0, 0.0, 0.0)))
        d["monat"] = Monat(**d["monat"]) if d.get("monat") else None
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


# ---- Preise der nächsten Stunden ---------------------------------------------------------------


@dataclass(frozen=True)
class Akku:
    """Was der Speicher kann."""

    kapazitaet: float  # nutzbar von 0 bis 100 %
    reserve: float = 5  # Prozent, die drin bleiben
    wirkung: float = 0.8  # Anteil der geladenen Energie, der wieder herauskommt
    leistung: float = 1.5  # kW beim Laden aus dem Netz

    def drin(self, soc: float) -> float:
        """Entnehmbare Energie."""
        return max(0.0, soc - self.reserve) / 100 * self.kapazitaet


@dataclass(frozen=True)
class Plan:
    """Das beste Ladefenster. gewinn kann negativ sein."""

    start: int
    dauer: int
    kwh: float
    preis: float
    gewinn: float


def stunden_je_block(liste: list[tuple[float, float]]) -> float:
    """Viertelstunden oder Stunden, aus den Abständen."""
    abstaende = [b[0] - a[0] for a, b in zip(liste, liste[1:], strict=False) if b[0] > a[0]]
    return median(abstaende) / 3600 if abstaende else 1.0


def _durchgang(p: list[float], start: int | None, a: Akku, soc: float, haus: float, h: float) -> tuple[float, float, float, int]:
    """Kosten bis zum Ende der Liste. Was dann noch im Akku ist, zählt zum Durchschnittspreis."""
    voll = a.drin(100)
    drin, kosten, geladen, bezahlt, n = min(a.drin(soc), voll), 0.0, 0.0, 0.0, 0
    for i, x in enumerate(p):
        if start is not None and i == start + n and drin < voll - 0.02:
            lade = min(a.leistung * h, (voll - drin) / a.wirkung)
            drin += lade * a.wirkung
            kosten += (haus + lade) * x
            geladen, bezahlt, n = geladen + lade, bezahlt + lade * x, n + 1
        else:
            raus = min(drin, haus)
            drin -= raus
            kosten += (haus - raus) * x
    return kosten - drin * sum(p) / len(p), geladen, bezahlt, n


def ladeplan(p: list[float], h: float, a: Akku, soc: float, haus_je_tag: float) -> Plan | None:
    """Lohnt es sich, aus dem Netz zu laden? Probiert jeden halbstündlichen Beginn und vergleicht mit Nichtstun."""
    mindest = ceil(6 / h)
    if len(p) < mindest:
        return None
    haus, best = haus_je_tag * h / 24, None
    ohne = _durchgang(p, None, a, soc, haus, h)[0]
    for i in range(0, len(p) - mindest + 1, max(1, round(0.5 / h))):
        kosten, geladen, bezahlt, n = _durchgang(p, i, a, soc, haus, h)
        if geladen >= 0.3 and (best is None or ohne - kosten > best.gewinn):
            best = Plan(i, n, geladen, bezahlt / geladen, ohne - kosten)
    return best


def aufheben(p: list[float], h: float, a: Akku, soc: float, haus_je_tag: float, schon: bool) -> bool:
    """Akku jetzt schonen, weil später teurere Stunden kommen, für die er reicht?"""
    drin, haus = a.drin(soc), haus_je_tag * h / 24
    if haus <= 0 or len(p) < ceil(2 / h) or drin < 0.1 or soc > 90:
        return False
    reicht = ceil(drin / haus)
    if reicht >= len(p):
        return False
    return p[0] < sorted(p, reverse=True)[reicht - 1] - (0 if schon else 0.01)


def guenstigste(liste: list[tuple[float, float]], h: float, dauer: float, von: float, bis: float) -> tuple[float, float, float] | None:
    """Bester Beginn für ein Gerät, das dauer Stunden läuft: (Beginn, mittlerer Preis, mittlerer Preis beim teuersten Beginn)."""
    block, best, teuer = h * 3600, None, None
    n = ceil(dauer / h - 1e-9)
    gewicht = [1.0] * (n - 1) + [dauer / h - (n - 1)]
    for i in range(len(liste) - n + 1):
        t = liste[i][0]
        # liegt „von“ mitten im Block, geht es am nächsten los; Lücken in der Liste zählen nicht
        if t < von or t + dauer * 3600 > bis or liste[i + n - 1][0] - t > (n - 1) * block + 1:
            continue
        x = sum(g * liste[i + j][1] for j, g in enumerate(gewicht)) / sum(gewicht)
        best = (t, x) if best is None or x < best[1] - 1e-12 else best
        teuer = x if teuer is None else max(teuer, x)
    return (*best, teuer) if best and teuer is not None else None
