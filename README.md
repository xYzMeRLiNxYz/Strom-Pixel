# Strom Pixel 1.0.0

Rechnet aus, was der Strom wirklich kostet: fürs ganze Haus und für jedes Gerät, mit Solar, Akku und wechselnden Preisen.
Läuft komplett lokal und braucht keine Zusatzpakete. Es wird nur gerechnet, nie etwas geschaltet.

## Einbauen
1. Im Marketplace (früher HACS) `https://github.com/xYzMeRLiNxYz/Strom-Pixel` als eigenes Repository hinzufügen, Kategorie Integration, und herunterladen.
   Von Hand geht es auch: Ordner `strom_pixel` nach `/config/custom_components/` kopieren.
2. Home Assistant neu starten.
3. Einstellungen → Geräte & Dienste → Integration hinzufügen → „Strom Pixel“.
4. Je Gerät mit eigenem Zähler „Gerät hinzufügen“.

## Was herauskommt
- **Haus:** Verbrauch, Netzanteil, Netzstrom und Kosten, Kosten im Monat (mit den letzten beiden Monaten), Kosten ohne eigene Messung, Grundlast.
- **Je Gerät:** Netzstrom, Kosten, Kosten im Monat.
- **Akku:** Was aus dem Netz geladen wurde und was es gekostet hat. Mit Preisvorschau auch, ob sich Laden lohnt und wann, und ob du den Akku gerade besser aufhebst.

## Gut zu wissen
- **Kosten je Gerät:** Jedes Gerät bekommt den Netzanteil, den das ganze Haus in den fünf Minuten hatte. Strom von der Sonne oder aus dem Akku kostet nichts.
- **Akku:** Netzstrom, der in den Akku geht, steht extra. Sonst wäre er doppelt drin, beim Laden und beim Gerät.
- **Ausfälle:** Fehlen Messwerte, gilt bis zu 30 Minuten der letzte Wert. Danach wird nichts erfunden, die Zeit fehlt dann in den Summen.
- **Grundlast:** Verbrauch zwischen 2 und 5 Uhr, die Mitte der letzten sieben Nächte.
- **Laden lohnt sich:** Vergleicht für jeden Beginn „voll laden“ mit „nichts tun“, samt Verlusten. Sonne ist dabei nicht eingeplant. Im Sommer also mit Vorsicht genießen.
- **Vorschau:** Tibber, oder ein Sensor mit Preisliste in den Attributen (`raw_today`, `data`, `prices` und ähnliche).

## Aktionen
- `strom_pixel.guenstigste_zeit`: bester Beginn für ein Gerät, liefert `gefunden`, `start`, `ende`, `preis`, `teuerster_preis` und mit Verbrauch auch `kosten` und `ersparnis`.
- `strom_pixel.stand_uebernehmen`: alte Summen weiterführen, zum Beispiel aus eigenen Vorlagen.

## Fehlersuche
Bei der Integration unter ⋮ „Diagnose herunterladen“. Drin stehen Einstellungen, Messwerte und das ganze Buch, aber keine Gerätenamen.

## Lizenz
MIT, siehe `LICENSE`.
