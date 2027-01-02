# Beleuchtung Zeitsteuerung für Home Assistant

Zeitsteuerung für Lampen und Saisonbeleuchtung, dazu Licht über Bewegungsmelder. Getestet mit Home Assistant 2026.10.4.

<img src="docs/vorschau.png" alt="Register Bewegung mit drei Bewegungsmeldern (Beispieldaten)" width="360">

- **Lampen Zeit und Saison:** Zeiten für morgens und abends, nach Uhrzeit, Sonnenaufgang oder Sonnenuntergang, gemeinsam oder je Lichtkreis
- **Bewegung:** Licht bei Bewegung, abhängig von Lux und vier Tageszeiten
- Helligkeit und Lichtfarbe je Lampe
- Morgens dunkel lassen, wenn der Batteriespeicher zu leer ist
- Andere Zeiten an bestimmten Wochentagen, Zeitraum für die Saisonbeleuchtung, Sperre für Bewegungsmelder, weiches Dimmen (alles zunächst aus)

Benötigt Home Assistant 2026.10 oder neuer.

## Installation

### Über den Marketplace

1. **Einstellungen > Marketplace** öffnen und oben rechts **Über Link hinzufügen** wählen.
2. `https://github.com/Kai71191/Beleuchtung-Zeitsteuerung` einfügen und hinzufügen.
3. „Beleuchtung Zeitsteuerung“ installieren und Home Assistant neu starten.
4. **Einstellungen > Geräte & Dienste > Integration hinzufügen** öffnen und „Beleuchtung Zeitsteuerung“ auswählen.
5. Lichtkreise und optional den Ladestand-Sensor des Batteriespeichers wählen.

In Home Assistant 2026.10 heißt der Marketplace noch HACS.

Wer den Ordner schon von Hand kopiert hat, führt nur die Schritte 1 bis 3 aus. Die Einstellungen bleiben erhalten.

### Von Hand

Den Ordner `custom_components/aussenbeleuchtung` nach `/config/custom_components/` kopieren und Home Assistant neu starten, dann weiter mit Schritt 4.

### Vorhandene Automationen ablösen

Schalten bisher eigene Automationen oder die Hue-App dieselben Lampen, schalte sie vorher ab. Sonst steuern beide dieselben Lampen.

## Lichtkreise ändern

Direkt in der Ansicht, nur für Administratoren:

- **Lampen:** im Register „Lampen Zeit“ oder „Saison“ ganz unten „Lampen hinzufügen oder entfernen“.
- **Bewegungsmelder:** im Register „Bewegung“ ganz unten „Bewegungsmelder hinzufügen“. Ändern und Löschen: Melder antippen, dann „Sensoren, Lampen oder Sperre ändern“.

Entfernte Lampen behalten ihre Zeiten, falls sie später wieder dazukommen. Den Ladestand-Sensor wählst du unter Geräte & Dienste über das Zahnrad der Integration. Dort lassen sich auch Lampen umsortieren.

## Bedienung

Die Ansicht „Beleuchtung Zeitsteuerung“ erscheint in der Seitenleiste. Als Karte im Dashboard:

```yaml
type: custom:aussenbeleuchtung-card
bereich: alle   # oder aussen_bewegung, beide (Lampen Zeit und Saison), aussen (Lampen Zeit), saison, bewegung
```

Akku, Zeitraum, weiches Dimmen und die Dauer des Dauerlichts stehen im jeweiligen Register unter „Weitere Einstellungen“. Die Zeile ist zugeklappt und zeigt, was gerade eingeschaltet ist.

## So wird geschaltet

- Jeder Kreis steht auf „Gemeinsam“, „Eigene Zeiten“ oder „Aus“.
- Ein und Aus sind je eine Uhrzeit, der Sonnenaufgang oder der Sonnenuntergang, mit Versatz in Minuten.
- „Aus“ schaltet die Lampen sofort aus und stoppt die Zeitsteuerung.
- Von Hand geschaltet gilt bis zum nächsten Schaltpunkt dieses Kreises.
- Abends darf die Aus-Zeit nach Mitternacht liegen, wenn sie vor 12 Uhr mittags ist.
- Liegt Aus nicht nach Ein, entfällt das Fenster an dem Tag. Beispiel: 06:00 bis Sonnenaufgang im Sommer.
- Der Akku wird einmal beim morgendlichen Einschalten geprüft. Ist der Ladestand unbekannt, geht das Licht an.
- Verpasste Schaltungen (Neustart, Lampe nicht erreichbar) werden nachgeholt.

## Wochentage

Unter „Gemeinsame Zeiten“ oder bei einem Kreis mit eigenen Zeiten „Andere Zeiten an bestimmten Tagen“ einschalten, Tage wählen (Vorgabe Sa und So) und deren Zeiten einstellen. An den übrigen Tagen gelten die normalen Zeiten.

- Soll es an diesen Tagen dunkel bleiben, dort Morgens und Abends ausschalten.
- Es zählt der Tag, an dem das Licht angeht. Freitagabend bis 01:00 läuft also nach den Zeiten für Freitag.
- Die Wochentage gelten für die Zeitpläne, nicht für die Bewegungsmelder.

## Zeitraum für die Saisonbeleuchtung

„Nur in diesem Zeitraum“ im Register Saison unter „Weitere Einstellungen“ einschalten und Von und Bis wählen (Vorgabe 1. November bis 31. Januar). Der letzte Tag zählt mit, der Zeitraum gilt jedes Jahr. Außerhalb schaltet der Zeitplan nichts ein, „Alle Lampen“ und Schalten von Hand gehen weiterhin.

## Weiches Dimmen

Einstellbar je Bereich (Lampen Zeit, Saison, Bewegung) unter „Weitere Einstellungen“, getrennt für Ein und Aus in Sekunden.

- Weich ändert sich nur die Helligkeit. Die Lichtfarbe wird sofort gesetzt.
- Manche Lampen dimmen beim weichen Ausschalten nur auf 1 % und bleiben an. Deshalb wird danach geprüft und, falls nötig, normal ausgeschaltet.
- Die Lampe muss weiche Übergänge unterstützen. Sonst schaltet sie direkt.
- Bei Lampen Zeit und Saison ist eine feste Helligkeit nötig. Mit „Wie zuletzt“ schaltet die Lampe direkt.
- Schalten von Hand und die Betriebsart „Aus“ wirken immer sofort.

## Bewegungsmelder

Hinzufügen: im Register „Bewegung“ ganz unten „Bewegungsmelder hinzufügen“. Zuerst den Bewegungssensor wählen, dann Name und Lampen. Lux, Batterie und Empfindlichkeit desselben Geräts werden automatisch eingetragen. Ist der Sensor in Home Assistant einem Bereich zugeordnet, werden die Lampen dieses Bereichs vorgeschlagen. Das geht auch unter Geräte & Dienste auf der Seite der Integration.

Eingestellt wird im Register „Bewegung“:

- Vier Zeitfenster (Früh, Mittag, Abend, Nacht), gemeinsam für alle oder eigene je Melder. Jedes gilt bis zum Beginn des nächsten.
- Je Zeitfenster: Licht an oder nicht, Leuchtdauer, Helligkeit und Lichtfarbe.
- Lux-Schwelle: Geprüft wird nur beim Einschalten. Ist der Wert unbekannt, gilt es als dunkel.
- Beim Melder steht, wann zuletzt eine Bewegung erkannt wurde, auch wenn dabei kein Licht anging.
- Ohne Lux-Sensor reagiert der Melder nur auf Bewegung.
- Die Leuchtdauer (Vorgabe 3 Minuten) läuft ab der erkannten Bewegung. Jede neue Erkennung startet sie neu.
- Ist die Leuchtdauer abgelaufen und wird noch Bewegung erkannt, bleibt das Licht an und geht erst mit dem Ende der Bewegung aus.
- 0 Minuten: Das Licht geht aus, sobald keine Bewegung mehr erkannt wird.
- „Leuchtende Lampen anpassen“: Lampen, die schon an sind, wechseln auf das Licht des Melders und danach zurück.

Jeder Melder ist eine Zeile mit Zustand oder letzter Bewegung und Lux. Eine Batterie unter 20 % wird dort rot angezeigt. Antippen öffnet alle Werte und Einstellungen.

**Dauerlicht:** Der Lampen-Knopf am Melder schaltet dessen Lampen mit dem Licht der aktuellen Tageszeit ein und lässt sie an. Bewegung, Lux und Sperre spielen dann keine Rolle.

- Beim Ausschalten kehren die Lampen zum Zustand davor zurück. Will der Zeitplan sie gerade an haben, bleiben sie an. Wird noch Bewegung erkannt, läuft die Leuchtdauer normal weiter.
- Es endet nach 3 Stunden von selbst. Die Dauer ist im Register „Bewegung“ unter „Weitere Einstellungen“ einstellbar und gilt für alle Melder, bei 0 bleibt es an, bis es ausgeschaltet wird. Ein Neustart verlängert die Zeit nicht.
- Den Melder oder die Bewegungssteuerung auszuschalten beendet es ebenfalls.
- Als Entität für Taster: `switch.<melder>_dauerlicht`.

Weitere Sensoren und Sperre (beides optional, beim Melder unter „Sensoren, Lampen oder Sperre ändern“):

- **Weitere Bewegungssensoren:** Meldet einer davon Bewegung, geht das Licht an. Es bleibt an, solange noch einer Bewegung meldet. Lux und Batterie kommen weiterhin vom ersten Melder.
- **Sperre:** Solange die gewählte Entität an ist, schaltet der Melder kein Licht ein. Licht, das schon an ist, geht nach der Leuchtdauer normal aus. Im Register „Bewegung“ lässt sich die Sperre umkehren, zum Beispiel „Sperren bei: Abwesend“.

Zusammen mit dem Zeitplan:

- Solange der Zeitplan eine Lampe an haben will, schaltet kein Melder sie aus. Das gilt auch, wenn sie auf einer der beiden Seiten in einer Gruppe steckt (Home Assistant-Gruppen, Hue-Räume und andere, die ihre Mitglieder nennen).
- Hast du sie in dieser Zeit selbst ausgeschaltet, geht sie nach einer Bewegung wieder aus.
- Endet der Zeitplan während einer Bewegung, bleibt das Licht an, bis Leuchtdauer und Bewegung vorbei sind.
- „Aus“ in der Ansicht schaltet sofort aus. Die nächste Bewegung schaltet wieder ein, solange der Melder aktiv ist.

## Alle Lampen

Jeder Bereich hat einen Hauptschalter „Alle Lampen“. Er steht auf An, sobald mindestens eine Lampe leuchtet; Antippen schaltet dann alle aus.

- Er wirkt wie Schalten von Hand: Der Zeitplan läuft weiter, am nächsten Schaltpunkt übernimmt er wieder.
- Er schaltet auch Kreise, die auf „Aus“ stehen.
- Als Entität (z. B. für Taster): `switch.lampen_zeit_alle_lampen` und `switch.saisonbeleuchtung_alle_lampen`. Wer vor Version 1.5.1 eingerichtet hat, behält `switch.aussenbeleuchtung_alle_lampen`.

## Helligkeit und Lichtfarbe

Lichtkreis antippen, Abschnitt „Licht beim Einschalten“. Er erscheint nur bei Lampen (`light.*`), die sich dimmen lassen, und zeigt nur, was die Lampe kann.

- Helligkeit: „Wie zuletzt“ oder ein fester Wert in Prozent.
- Lichtfarbe: „Wie zuletzt“, Weißton in Kelvin oder eine Farbe.
- Die Einstellung gilt morgens und abends sowie beim Einschalten von Hand in dieser Ansicht.
- Leuchtet die Lampe gerade, wird eine Änderung sofort sichtbar.

## Update

Über den Marketplace aktualisieren oder den Ordner `aussenbeleuchtung` durch den neuen ersetzen. Danach Home Assistant neu starten. Zeiten und Zuordnungen bleiben erhalten.

Bis Version 1.4.1 hieß die Integration „Außenbeleuchtung“. Ordner, Kartentyp und Entitäten heißen weiterhin `aussenbeleuchtung`, damit nichts verloren geht. Den Ordner bitte nicht umbenennen.

## Entitäten je Bereich

Alle Lampen, Betriebsart (`auto`/`off`), nächste Schaltung und, falls ein Ladestand-Sensor gewählt ist, Akku-Bedingung und Mindest-Ladestand.

Bewegungsmelder: Betriebsart für alle sowie „Licht bei Bewegung“ und „Dauerlicht“ je Melder.

## Schreibvorgänge

Einstellungen liegen in einer kleinen Datei unter `.storage` und werden nur bei Änderungen gesichert. Letzte Bewegung und Schaltzustände werden höchstens alle 5 Minuten und beim Beenden von Home Assistant geschrieben. Lux- und Akku-Werte speichert die Integration nicht.

## Tests

```
pip install pytest-homeassistant-custom-component
pytest
```
