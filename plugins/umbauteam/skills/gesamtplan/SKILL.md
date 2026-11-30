---
name: gesamtplan
description: Macht bei Gesamtrenovationen von Wohnungen und Einfamilienhäusern aus Handskizzen, Masstexten, Fotos oder alten Plänen einen massstäblichen Plansatz als PDF für alle Räume und Geschosse (Grundrisse, Schnitte, Fassadenansichten, Wandansichten A–D für Küche und Bad, 3D vorher/nachher, Visualisierung aus Fotos, Fotodokumentation; Bestand schwarz, Abbruch gelb, Neu rot), im selben Lauf ein Kundendokument als PDF (nur vorher/nachher, ohne Planansichten), ein IFC-Modell und bei neuer Küche eine Stückliste. Verwenden, wenn jemand eine ganze Wohnung oder ein Haus umbauen will, Wände versetzt, Räume zusammenlegt oder einen Umbauplan für mehrere Räume braucht.
---

# Gesamtplan: Skizze → Plansatz für die ganze Wohnung, Kundendokument, IFC und Stückliste

Für **Gesamtrenovationen**: alle Räume, auch die, die bleiben.

## Zuerst lesen

`<kern>` ist der gemeinsame Ordner **plankern**: `<skill>/plankern`, wenn es ihn gibt
(claude.ai), sonst `<skill>/../../plankern` (Plugin). `<skill>` ist der Ordner dieser SKILL.md.

0. **Situationsaufnahme** (Formular das-umbau-team.ch) vorhanden? Sie ist die Hauptquelle:
   `<kern>/situationsaufnahme.md` lesen und das Formular vollständig einlesen.
1. `<kern>/regeln.md`: Pflichtliste, Grundregeln, Ablauf, Skriptaufruf. Gilt vollständig.
2. Für jede Küche `<kern>/kueche.md` (Elemente aus `<kern>/bauteile-kueche.json`), für jedes
   Bad und WC `<kern>/bad.md`.
3. `<kern>/datenmodell.md`: Aufbau von `plan.json`, mehrere Geschosse. Beispiel:
   `<kern>/beispiele/wohnung.json`.
4. Bei Fotos: `<kern>/visualisierung.md`.

## Kurz

- **Ein Lauf von `<kern>/scripts/umbauplan.py` schreibt alles** für das Projekt der Person:
  den **Plansatz** `<plannummer>_umbau.pdf` (alle Blätter), das **Kundendokument**
  `<plannummer>_kunde.pdf` (nur 3D und Visualisierung vorher/nachher, keine Planansichten,
  für die Bauherrschaft) und das IFC, bei neuer Küche die Stückliste. Keine eigene PDF, kein Kundendokument von Hand,
  keine angehängten Seiten oder Links. Was nicht klappt: Tabelle «Wenn etwas nicht klappt» in
  `<kern>/regeln.md` befolgen.
- **Beispiele (`<kern>/beispiele/`) nie als Projekt zeichnen.** Skizze als PDF/Scan:
  `python <kern>/scripts/seiten.py datei.pdf`, dann jede Seite ansehen.
- **Erst zeichnen, dann fragen:** fehlende Masse als Annahme setzen (`<kern>/situationsaufnahme.md`),
  jede in `angenommen`; Rückfragen (höchstens 5) erst mit dem fertigen Plan.
- Bestand vollständig erfassen: alle Wände, Öffnungen und Räume, nicht nur Küche und Bad.
- Wände, die wegkommen, `abbruch`; neue Wände `neu`; zusammengelegte Räume mit eigenem
  Raumpunkt `zustand: "neu"`. Ob eine Wand tragend ist, entscheidet eine Fachperson.
- Erzeugen mit
  `uv run --python 3.12 --with ifcopenshell --with shapely --with matplotlib python <kern>/scripts/umbauplan.py plan.json ausgabe/ --entwurf --vorschau`
  (ohne `--entwurf` nur ohne Annahmen),
  bis keine MÄNGEL und WARNUNGEN mehr kommen; dann «NOCH ZU TUN» abarbeiten.
- Melden: Plansatz, Kundendokument, IFC (und Stückliste, wenn es eine neue Küche gibt) als
  Datei (mit einem Satz, wofür welche PDF ist), Blätter, Räume mit Fläche, Annahmen, «Masse vor
  Ausführung durch Fachperson prüfen». Keine Preise.
