# Akku-Ersparnis für Home Assistant

[English](README.md) · **Deutsch**

Ein Heimspeicher verliert bei jedem Laden Energie, und gespeicherter Solarstrom hätte auch eingespeist werden können. Was bringt der Akku also wirklich? Akku-Ersparnis berechnet das aus vorhandenen Zählern, Stunde für Stunde und auch rückwirkend.

![Fertige Ansicht: Ersparnis, Energie je Monat, Autarkie und Amortisation](docs/images/dashboard.de.png)

## Funktionen

- **Was der Akku wirklich bringt:** geladen, abgegeben, Verlust, Wirkungsgrad und Ersparnis. Gesamt, heute sowie für diesen und letzten Monat oder dieses und letztes Jahr.
- **Rückwirkend** ab der ersten gemeinsamen Stunde der Zähler. Ist ein Zähler neu, kann ein Leistungssensor die Zeit davor liefern.
- **Jeder Zähler ist geeignet:** Gesamtzähler, Tageszähler, Leistung in W oder eine Leistung, die ihr Vorzeichen wechselt.
- **AC-gekoppelt, DC-gekoppelt und Hybridgeräte,** auch mehrere Akkus gleichzeitig.
- **Solar oder Netz:** Die Netzzähler zeigen für jede Stunde, ob der Akku aus Überschuss oder aus dem Netz geladen wurde.
- **Preise aus dem Energie-Dashboard,** auch frühere Preise aus den aufgezeichneten Kosten. Oder eine eigene Preisliste mit Datum.
- **Amortisation** für die ganze Anlage, nur Solar und nur den Akku: Käufe, Verkäufe, Förderungen, Reparaturen und eine saisonale Prognose des Datums.
- **Mit und ohne Akku:** Autarkie, Eigenverbrauch und Ersparnis.
- **Statistiken für das Energie-Dashboard.** Sie können dort die Zähler des Akkus ersetzen, und das lässt sich rückgängig machen.
- **Fertige Ansicht** aus nativen Karten für ein Dashboard nach Wahl.
- **Was wäre wenn:** Eine Aktion rechnet das letzte Jahr mit anderer Kapazität oder anderen Preisen nach.
- **Hinweise unter Reparaturen,** wenn Werte unplausibel sind, der Wirkungsgrad fällt oder der Akku mehr kostet als spart.
- Einrichtung vollständig über die Oberfläche, mit Beispielrechnung. Deutsch und Englisch.

![Einrichtung, Beispielrechnung und eine Buchung](docs/images/setup.de.png)

## Voraussetzungen

- Home Assistant 2026.12 oder neuer
- Sensoren für Laden und Entladen mit Langzeitstatistik, als Energie oder als Leistung
- Empfohlen: Solar, Netzbezug und Einspeisung im Energie-Dashboard, mit Preisen

<!-- ha-marketplace:exclude-start -->
## Installation

[![Home Assistant öffnen und das Repository im Marketplace anzeigen.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=butchooka&repository=ha-battery-savings&category=integration)

1. Den Knopf oben anklicken. Oder **Marketplace** > **Über Link hinzufügen** öffnen und `https://github.com/butchooka/ha-battery-savings` eingeben.
2. **Installieren** wählen.

**Manuell:** Den Ordner `custom_components/battery_savings` in den Ordner `custom_components` der eigenen Konfiguration kopieren und Home Assistant neu starten.
<!-- ha-marketplace:exclude-end -->

## Konfiguration

[![Home Assistant öffnen und die Einrichtung starten.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=battery_savings)

**Einstellungen** > **Geräte & Dienste** > **Integration hinzufügen** öffnen und **Akku-Ersparnis** wählen. Vor dem Anlegen zeigt die Einrichtung eine Beispielrechnung. Sehen die Werte falsch aus, dort **Angaben ändern** wählen.

### Die richtigen Zähler wählen

Viele Akkus melden zwei verschiedene Werte:

| Messpunkt | Enthält |
| --- | --- |
| **Anschluss:** Steckdose oder AC-Eingang und AC-Ausgang | Alle Verluste, auch die des Wechselrichters und des Geräts selbst |
| **Batterie:** in die Zellen und aus den Zellen | Nur die Verluste der Zellen |

**Für die Ersparnis zählt der Anschluss.** Batteriewerte funktionieren auch, das Ergebnis ist dann aber zu gut. Misst dasselbe Gerät auch am Anschluss, schlägt die Einrichtung diese Werte vor. Bei einem schon eingerichteten Akku erscheint ein Hinweis unter **Einstellungen** > **System** > **Reparaturen**.

### Akku

| Option | Bedeutung |
| --- | --- |
| Anschluss des Akkus | AC-gekoppelt, DC-gekoppelt zwischen Modulen und Wechselrichter oder Hybridgerät |
| Messung | Getrennt für Laden und Entladen, oder eine Leistung mit Vorzeichen |
| Laden, Entladen | Energie oder Leistung, die Einheit spielt keine Rolle |
| Früherer Zähler | Optional, füllt die Zeit vor der ersten Stunde des Zählers darüber |
| Messpunkt | Siehe oben, nur bei AC-gekoppelten Akkus |
| Wirkungsgrad des Wechselrichters | Nur bei DC-gekoppelten und Hybridgeräten, standardmäßig 96 % |
| Solarzähler misst hinter dem Akku | Nur bei DC-gekoppelten und Hybridgeräten, damit nichts doppelt zählt |
| Nutzbare Kapazität | Optional, für Vollzyklen und Ladezustand |
| Ladezustand | Optional. Was noch gespeichert ist, zählt dann nicht als Verlust |

Weitere Akkus und alle Buchungen werden auf der Seite der Integration hinzugefügt.

### Buchungen

Jede Zahlung ist eine Buchung: Kauf, Verkauf, Förderung, Wartung, Reparatur oder Entsorgung. Ein Tausch besteht aus dem Verkauf des alten und dem Kauf des neuen Teils. Die bisherige Ersparnis bleibt erhalten. Mit der Größe in kWp oder kWh kennt die Prognose einen Ausbau. Auch Geld, das vor Beginn der Daten gespart wurde, lässt sich eintragen.

### Optionen

Über das Zahnrad des Eintrags:

- **Zähler, Preise und Sensoren:** andere Quellen, eine eigene Preisliste und die Auswahl der Sensoren
- **Ansicht zu einem Dashboard hinzufügen:** hängt die oben gezeigte Ansicht an. Vorhandene Ansichten bleiben unverändert.
- **Zähler im Energie-Dashboard ersetzen:** siehe unten

### Entitäts-IDs

Sie folgen in jeder Sprache demselben Schema. Für einen Akku namens *Garage* und eine Anlage namens *House*:

| Beispiel | Wert |
| --- | --- |
| `sensor.garage_savings_total` | Ersparnis seit Beginn der Daten |
| `sensor.garage_savings_month_to_date` | Dieser Monat bis jetzt |
| `sensor.garage_loss_last_month` | Verlust des letzten Monats in kWh |
| `sensor.garage_efficiency_total` | Wirkungsgrad, mit einer Tabelle aller Monate als Attribut |
| `sensor.house_self_sufficiency_year_to_date` | Autarkie dieses Jahres |
| `sensor.house_self_sufficiency_without_year_to_date` | Dasselbe ohne Akku |
| `sensor.house_battery_payback` | Voraussichtliches Datum der Amortisation |

### So wird die Ersparnis berechnet

Für jede Stunde:

`ins Haus × Strompreis + ins Netz × Vergütung − aus Solar × Vergütung − aus dem Netz × Strompreis`

Ein Beispiel ohne Laden aus dem Netz: 45 kWh wurden geladen und 30 kWh ins Haus abgegeben, bei 0,30 und 0,08 je kWh. Der Verlust beträgt 15 kWh, der Wirkungsgrad 67 % und die Ersparnis 30 × 0,30 − 45 × 0,08 = 5,40.

**Solar oder Netz:** Haben die Module in einer Stunde mindestens so viel geliefert, wie geladen wurde, zählt die Ladung als Solarüberschuss. Netzbezug in derselben Stunde kommt dann von einer Wolke oder einem Wasserkocher, nicht vom Akku. In allen anderen Stunden zeigen die Netzzähler, wie viel aus dem Netz geladen wurde.

Solarstrom zu speichern lohnt sich, solange der Wirkungsgrad höher ist als Vergütung ÷ Strompreis. Diesen Wert gibt es als Sensor.

### Energie-Dashboard

- Der Solarertrag bleibt immer der Originalzähler. Die Energie aus dem Akku ist darin bereits enthalten, beides also nicht addieren.
- Die Integration schreibt eigene Statistiken, zum Beispiel `battery_savings:garage_charged`. Die Originalstatistik wird nie verändert.
- Mit **Zähler im Energie-Dashboard ersetzen** zeigt der Akku dort die Werte am Anschluss, auch für die Vergangenheit. Die bisherigen Zähler werden gemerkt, dasselbe Menü setzt sie wieder ein. Das geschieht auch, wenn der Akku oder die Integration entfernt wird.
- „Batterie gesamt“ ist im Energie-Dashboard Entladen minus Laden. Der Wert ist immer negativ, weil er dem Verlust entspricht. Das ist keine negative Ersparnis.

### Was wäre wenn

Die Aktion `battery_savings.simulate` liefert die Ersparnis des letzten Jahres mit anderen Werten:

```yaml
action: battery_savings.simulate
data:
  config_entry_id: 01KEXAMPLE0000000000000000
  capacity: 10
  buy_price: 0.35
response_variable: result
```

Andere Preise werden exakt berechnet. Bei anderer Kapazität kommt der Unterschied zweier idealer Akkus zum gemessenen Ergebnis hinzu, das ist also eine Schätzung. Mit `sale_value` steht in der Antwort auch, was nach einem Verkauf des Akkus heute übrig bliebe.

### Prognose der Amortisation

Die Prognose verwendet die Ersparnis der letzten zwölf Monate, Monat für Monat. Ein im Frühjahr gekaufter Akku sieht dadurch nicht zu gut aus. Monate vor dem Kauf werden aus dem Solarertrag dieses Monats geschätzt. Ist das nicht möglich, gibt es kein Datum, und das Attribut `reason` nennt den Grund.

## Bekannte Einschränkungen

- Die Rechnung nimmt an, dass gespeicherter Solarüberschuss sonst eingespeist und vergütet worden wäre.
- Gerechnet wird mit Stundenwerten, kürzere Wechsel sind nicht sichtbar. Wer den Akku bei viel Sonne absichtlich aus dem Netz lädt, sieht das deshalb als Solarüberschuss.
- Ohne Zähler für Solar, Netzbezug und Einspeisung nimmt die Rechnung an, dass aus Überschuss geladen und ins Haus entladen wird. Werte für die ganze Anlage gibt es dann nicht.
- Bei DC-gekoppelten und Hybridgeräten ist der Wirkungsgrad des Wechselrichters eine feste Zahl.
- Die laufende Stunde ist nicht enthalten. Korrigierte Statistik erscheint nach der nächsten Nacht oder nach dem Neuladen des Eintrags.
- Zu Dashboards aus YAML-Dateien und zu automatisch erzeugten Dashboards lässt sich keine Ansicht hinzufügen.

## Lizenz

[MIT](LICENSE)
