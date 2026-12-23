# TODO

## Ziele

- Realen Nutzen eines Akkus zeigen: Verluste, Geldwert und Amortisation, unabhängig von Hersteller und Modell
- Solarertrag bleibt immer der Zählerwert, Originalstatistik wird nie verändert

## Als Nächstes

- Test in einer echten Instanz: einen vollen Monat von Hand nachrechnen, Werte mit dem Energie-Dashboard vergleichen
- Mit einem echten DC-gekoppelten Akku und einem Hybridgerät prüfen, bisher nur mit Testdaten getestet
- Nach dem Test: Version 0.1.0 mit Datum in beide Changelogs eintragen und als GitHub-Release veröffentlichen
- Auf GitHub Beschreibung und Topics setzen, damit die Marketplace-Prüfung besteht

## Ideen

- Akku auch neu zum Energie-Dashboard hinzufügen, nicht nur Zähler ersetzen
- Akkus vorschlagen, die im Energie-Dashboard je Richtung gemessen werden
- Wirkungsgrad mit demselben Zeitraum im Vorjahr vergleichen statt mit dem Durchschnitt
- Dynamische Tarife: gezieltes Laden aus dem Netz getrennt auswerten
- Neue Stunden mit den 5-Minuten-Werten des Recorders genauer in Solar und Netz aufteilen
- Unmögliche Sprünge eines Zählers erkennen, wie in `ha-period-compare`

## Offene Fragen

- Reicht der feste Wirkungsgrad des Wechselrichters bei DC-gekoppelten Akkus, oder soll er aus zwei Zählern berechnet werden?
- Ist der Hinweis „kostet gerade Geld“ im Winter hilfreich oder störend? Er lässt sich unter Reparaturen ignorieren.
