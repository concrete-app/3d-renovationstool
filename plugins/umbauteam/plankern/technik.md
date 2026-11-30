# Technische Pläne: Plattenplan, Installationsplan, Verputzplan

Gilt für den Skill **technischeplaene**. Er nimmt einen normalen Umbauplan (`plan.json` aus
kuechenplan, badplan oder gesamtplan, oder eine Skizze/ein Plan, aus dem du erst `plan.json`
nach `regeln.md` schreibst) und macht daraus je Raum **drei technische Pläne**:

| Plan | Zeigt | Mengen |
|---|---|---|
| **Plattenplan** (`fliesen`) | Plattenraster auf Boden und Wandflächen: Format, Verband, Startpunkt, Randstücke, ganze und geschnittene Platten | m², Stück, Bestellmenge, Sockel (lfm), Ablagen, Leibungen |
| **Installationsplan** (`installation`) | Anschlusspunkte für Wasser, Abwasser, Elektro, Heizung, Lüftung: nummeriert, mit Achsabstand und Höhe, dazu Tabelle | Anzahl je Medium |
| **Verputzplan** (`verputz`) | Deckputz, Grundputz (Neuaufbau), Platten, Decke, Leibungen je Wandfläche | m² je Putzart |

Alles gilt für den Zustand **nach dem Umbau**: Abbruchwände und ihre Öffnungen gibt es nicht mehr,
zugemauerte Öffnungen sind Wand (Grundputz), abgebrochene Apparate sind weg. Preise gibt es nie.

## Ablauf

1. **Plan da?** Gibt es `plan.json` des Projekts (Status bestand/abbruch/neu, Objekte, Raumnamen), nimm
   ihn. Sonst zuerst `plan.json` nach `regeln.md` schreiben (Skizze, Situationsaufnahme, Fotos): ohne
   geprüfte Geometrie keine technischen Pläne. Nie ein Beispiel aus `beispiele/` zeichnen.
2. **Wandflächen nennen lassen:**
   `python <kern>/scripts/technikplan.py plan.json --nur-pruefen` (ohne Block `technik` geht das schon)
   gibt je Raum die Wandflächen aus: Name, Mass, Öffnungen, Apparate mit Achse. Nur diese Namen gelten.
3. **Angaben sammeln** (Situationsaufnahme S. 3 «Böden, Wände, Platten, Decke, Licht, Heizung»,
   Offerte, Gespräch): Plattenformat, Verband, Fuge, Plattenhöhe, Putzart, Steckdosen, Schalter, Licht.
   **Was fehlt, setzt du als Annahme** und trägst es in `technik.angenommen` ein (Vorschläge unten).
   Keine Rückfragen vor dem ersten Entwurf (`regeln.md`).
4. **Block `technik` in `plan.json` schreiben** (Aufbau unten).
5. **Erzeugen:**
   `uv run --python 3.12 --with shapely --with matplotlib python <kern>/scripts/technikplan.py plan.json ausgabe/ --entwurf --vorschau`
   bis keine MÄNGEL und WARNUNGEN mehr kommen (oder du jede bewusst der Person nennst).
6. **Jedes Vorschaubild ansehen** und mit dem Plan vergleichen (Wand für Wand: Format und Richtung der
   Platten, Startpunkt, Randstücke, ausgesparte Flächen, Lage und Höhe jedes Anschlusspunkts,
   Putzflächen), dann «NOCH ZU TUN» abarbeiten und melden (`regeln.md`, Schritt 8).

Ergebnis: `<plannummer>_technik.pdf` (A3, je Raum erst Plattenplan, dann Installationsplan, dann Verputzplan;
Plan-Nr. `-F1`, `-I1`, `-V1`) und `<plannummer>_technik.json` (alle Mengen, ohne Preise). Das ist genau eine
PDF aus `technikplan.py`; nie von Hand zeichnen. Nur einzelne Pläne: `--plaene fliesen,verputz`.

## Wandflächen

Eine Wandfläche ist eine Seite des Raums, von innen gesehen, `u` von links nach rechts (so wie man davorsteht),
Höhen ab fertigem Boden. Sie heisst nach der Blickrichtung wie auf dem Raumblatt: **A** schaut zur Planseite oben,
**B** nach rechts, **C** nach unten, **D** nach links. Hat ein Raum in einer Richtung mehrere Flächen (Nische,
Vorwand, Trennwand, L-Form), heissen sie von links nach rechts **A1, A2, …**; die Namen stehen in der Ausgabe
von `--nur-pruefen` und im Grundriss jedes Plans.

- Eine halbhohe Wand (`hoehe` kleiner als die Raumhöhe) ist eine **Vorwand** (Fläche davor bis zur Höhe, darüber die
  Wand dahinter) oder eine Trennwand (Fläche nur bis zur Höhe). Ihre Oberseite heisst **Ablage** und wird mitgeplättelt.
- Flächen unter 15 cm Breite (Stirnseiten) haben keine eigene Zeichnung; ihre Mengen stehen in der Tabelle.

## Block `technik` in plan.json

```json
"technik": {
  "raeume": [
    {
      "raum": "Bad",
      "boden": { "platte": [60, 60], "fuge": 0.3, "verband": "kreuz", "start": "mitte",
                 "bezeichnung": "Feinsteinzeug", "sockel": 6 },
      "wand":  { "platte": [60, 30], "fuge": 0.2, "verband": "halb", "start": ["mitte", "unten"],
                 "von": 0, "bis": 210, "leibung": 15,
                 "flaechen": { "D": { "bis": 250 }, "C": false } },
      "installationen": [
        { "typ": "schalter_steckdose", "wand": "A", "abstand": 180 },
        { "typ": "deckenleuchte", "position": [160, 155] }
      ],
      "verputz": { "wand": "Abrieb 1 mm", "decke": "Weissputz", "grundputz": "neu", "leibung": 15 }
    }
  ],
  "angenommen": ["Plattenformate und Verputz nach Standard, nicht bestätigt"]
}
```

Jeder Raum bekommt nur die Pläne, für die er `boden`/`wand`, `installationen`/`anschluesse` oder `verputz` hat.
`raum` ist der Name wie unter `raeume` (nach dem Umbau); gibt es ihn mehrmals, `"geschoss": "OG"` dazu.

### boden und wand (Platten)

| Feld | Standard | Inhalt |
|---|---|---|
| `platte` | Pflicht | `[Breite, Höhe]` in **cm**, so wie die Platte liegt (60 × 30 liegend: `[60, 30]`; stehend `[30, 60]`) |
| `fuge` | 0.3 Boden, 0.2 Wand | in cm (3 mm = 0.3) |
| `verband` | `kreuz` | `kreuz` (Kreuzfuge), `halb` (Halbverband), `drittel` (Drittelverband) |
| `start` | `mitte` | wo eine ganze Platte beginnt: `links`, `mitte`, `rechts` (waagrecht), `unten`, `mitte`, `oben` (senkrecht); beides als `["links", "unten"]`. **mitte** wählt Fuge oder Platte in der Mitte so, dass die Randstücke gross und gleich sind |
| `reserve` | 10 | Prozent Zuschlag für die Bestellmenge |
| `bezeichnung` | – | Text auf dem Plan («Feinsteinzeug matt») |
| `winkel` | 0 | nur Boden: Raster gedreht (45 = diagonal) |
| `aussparen` | `["badewanne", "dusche"]` | nur Boden: Objekte, unter denen keine Platten liegen (`[]`: auch unter der Dusche plätteln, z. B. bodenebene Dusche) |
| `sockel` | 0 | nur Boden: Höhe des Plattensockels in cm, Laufmeter an Wänden ohne Wandplatten, ohne Türen und feste Möbel |
| `von`, `bis` | 0, Wandhöhe | nur Wand: Höhe ab Boden, in der geplättelt wird (Bad meist bis 210 oder Decke; Küchenrückwand 93 bis 146) |
| `flaechen` | alle | je Wandfläche `false` (nicht plätteln) oder `{ "von", "bis", "start" }` als Abweichung |
| `leibung` | 0 | nur Wand: Tiefe geplättelter Fensterleibungen in cm (beide Seiten und Bank) |
| `ablage` | true | nur Wand: Oberseiten halbhoher Wände mitplätteln |

Das Skript rechnet das Raster **exakt** (kein Schätzwert): jede Platte, die die Fläche berührt, ist ein Stück,
ganz oder geschnitten; Reststücke werden nicht weiterverwendet (sichere Bestellmenge). Auf dem Plan: Randstücke
als Masskette, Startpunkt und Achse rot. Schmalster Anschnitt unter 4 cm gibt eine Warnung (Start ändern oder
der Person sagen). Plattenstärke, Gefälle, Randfugen und Schnittverlust sind nicht gerechnet.

### installationen und anschluesse (Installationsplan)

- **`anschluesse`** (Standard `true`): für jedes Objekt mit Status `neu` setzt das Skript die üblichen Anschlüsse
  aus `anschluesse.json` (WC: Abwasser und Wasser, Lavabo: Warm, Kalt, Abwasser, Dusche: Mischer und Ablauf, Spüle,
  Geschirrspüler, Kochfeld, Backofen, Kühlschrank, Dampfabzug, Waschturm). Lage: an der Wand, an der das Objekt steht,
  in der Achse des Objekts. `false` oder eine Liste wie `["wc", "lavabo"]` schränkt ein. Diese Höhen sind
  **Richtmasse** (auf dem Plan und in der Tabelle mit `*`); massgebend sind das Datenblatt des Apparats und die Angaben
  von Sanitär, Elektriker und Küchenbauer. Firmenstandards ändert man in `anschluesse.json`.
- **`installationen`**: Punkte, die nicht aus einem Apparat folgen (Steckdosen, Schalter, Licht, Thermostat, Abluft,
  Heizkörper). Je Punkt:
  `typ` (Pflicht), `wand` (Name der Wandfläche), `abstand` (cm ab links, mit `"ab": "rechts"` ab rechts),
  `hoehe` (cm ab Boden, sonst Standard der Punktart), `bezeichnung`, `status` (`neu` oder `bestand`);
  Punkte in Boden und Decke statt `wand`/`abstand`: `position: [x, y]` und `lage`.
- **Punktarten** (`anschluesse.json`, `punkte`): `kaltwasser`, `warmwasser`, `abwasser`, `bodenablauf`, `steckdose`,
  `schalter`, `schalter_steckdose`, `lichtanschluss` (Wand), `deckenleuchte`, `spiegelschrank`, `herdanschluss`,
  `thermostat`, `multimedia`, `heizkoerper`, `abluft`, `abluft_decke`. Eine neue Art gehört zuerst in die Datei.
- Farbe nach Medium (KW blau, WW rot, AW braun, EL grün, HZ violett, LU türkis); Kreis = Wand, Quadrat = Boden,
  Raute = Decke, gefüllt = neu. Der Plan zeigt **Anschlusspunkte**, keine Leitungsführung, keine Dimensionen,
  keine Sicherungen: das entscheidet die Fachperson.

### verputz (Verputzplan)

| Feld | Standard | Inhalt |
|---|---|---|
| `wand` | – | Deckputz der Wände als Text («Abrieb 1 mm», «Weissputz»); `false`/weglassen: keiner |
| `decke` | – | Deckputz der Decke als Text, Fläche = Raumfläche |
| `grundputz` | `neu` | `neu`: Grundputz nur auf neuen Wänden und Zumauerungen; `alle`: auf allen Wandflächen; `keiner` |
| `leibung` | 0 | Tiefe der Fensterleibungen in cm, soweit nicht geplättelt |
| `ohne` | – | Wandflächen ohne Putz (Liste von Namen) |

Deckputz = Wandfläche abzüglich Öffnungen und Platten (eigene Zeichnung, Farbe beige); Grundputz schraffiert.
Flächen netto, hinter Apparaten und Möbeln nicht abgezogen.

## Annahmen (Vorschläge, immer in `technik.angenommen` eintragen)

| Fehlt | Annahme |
|---|---|
| Bodenplatten Bad | 60 × 60, Fuge 3 mm, Kreuzfuge, Start mitte |
| Wandplatten Bad | 60 × 30 liegend, Fuge 2 mm, Halbverband, bis 2.10, an der Dusche bis Decke |
| Küchenrückwand | Platten oder Glas bis Oberschrank-Unterkante: von 93 (Arbeitsplatte) bis 146 |
| Steckdosen Küche | Arbeitsfläche 115 cm ab Boden, Abstand wie Skizze, sonst keine erfinden |
| Putz | Deckputz nur, wenn die Aufnahme ihn nennt; sonst weglassen oder «Abrieb 1 mm» als Annahme |
| Bodenebene Dusche | `aussparen: []`, Annahme «Dusche bodeneben» |

Was in keiner Angabe steht und sich nicht sinnvoll annehmen lässt (z. B. Lage der Steckdosen im Wohnzimmer),
lässt du weg und sagst es in der Antwort.

## Prüfen und melden

- Mengen nur aus der Skriptausgabe oder `<plannummer>_technik.json` nennen, nie selbst rechnen.
- Melden: PDF und Mengenliste als Datei, Blätter, Mengen je Raum (Platten m² und Bestellstück, Anschlusspunkte,
  Putz m²), Annahmen, Richtmasse bei den Anschlüssen, Warnungen, «Masse vor Bestellung und Ausführung am Bau prüfen».
- Keine Statik, keine Elektro- oder Sanitärplanung, keine Preise.
