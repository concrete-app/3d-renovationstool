#!/usr/bin/env python3
"""Erzeugt aus plan.json in einem Lauf den Plansatz (PDF), das Kundendokument (PDF) und das IFC-Modell.

    python umbauplan.py plan.json ausgabe/ [--blaetter grundriss,schnitte,...]
                        [--entwurf] [--vorschau] [--nur-pruefen] [--beispiel]

Der Plansatz (<plannummer>_umbau.pdf) enthält Grundrisse, Schnitte, Ansichten, 3D vorher/nachher,
Visualisierungen und Fotos (was davon, steht in plan.json unter "blaetter" oder in --blaetter).
Das Kundendokument (<plannummer>_kunde.pdf) ist für die Bauherrschaft: nur vorher/nachher
(3D und Visualisierungen), keine Planansichten. Es enthält dieselben Blätter wie der Plansatz.

Braucht shapely, matplotlib und Pillow, für das IFC zusätzlich ifcopenshell
(fehlt es, entsteht nur die PDF). Ohne Installation:

    uv run --python 3.12 --with ifcopenshell --with shapely --with matplotlib \\
        python umbauplan.py plan.json ausgabe/

Mängel (Exit-Code 1) nennen das Feld; Warnungen stoppen nichts, sollten aber
angeschaut werden. --entwurf erlaubt Platzhalter wie <PLZ Ort> und schreibt
«ENTWURF» auf den Plan. --vorschau legt pro Blatt ein PNG daneben, damit
man die Pläne ansehen kann, ohne die PDF zu öffnen. Pläne aus beispiele/ (Projektname
«Beispiel…») zeichnet das Skript nur mit --beispiel: Sie sind nie das Projekt der Person.
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import geometrie                                   # noqa: E402
from modell import BLAETTER, Fehlerhaft, laden, mass_text, pruefen  # noqa: E402


def dateiname(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", text).strip("-") or "plan"


@dataclass
class Ergebnis:
    pdf: Path
    kunde: Path | None                             # Kundendokument; None: kein Vorher/nachher-Blatt
    ifc: Path | None                               # None: ifcopenshell fehlt
    blaetter: list = field(default_factory=list)   # pdf.Erzeugt je Blatt
    vorschauen: list[Path] = field(default_factory=list)
    stueckliste: Path | None = None                # nur mit Küchenelementen
    ohne_artikel: list[str] = field(default_factory=list)


def erzeugen(plan, ausgabe: Path, entwurf: bool = False, vorschau: bool = False) -> Ergebnis:
    """Schreibt Plansatz, Kundendokument, IFC (wenn ifcopenshell da ist) und auf Wunsch die Vorschau-PNGs."""
    from pdf import pdf_erzeugen                   # erst hier: matplotlib ist langsam zu laden
    try:
        from ifc_export import ifc_erzeugen
    except ImportError:                            # z. B. ChatGPT-Sandbox ohne ifcopenshell
        ifc_erzeugen = None

    ausgabe.mkdir(parents=True, exist_ok=True)
    stamm = dateiname(plan.projekt.plannummer)
    pdf = ausgabe / f"{stamm}_umbau.pdf"
    png = ausgabe / f"{stamm}_vorschau.png" if vorschau else None
    kunde = ausgabe / f"{stamm}_kunde.pdf"
    blaetter = pdf_erzeugen(plan, pdf, entwurf=entwurf, vorschau=png, kunde=kunde)
    ifc = None
    if ifc_erzeugen:
        ifc = ausgabe / f"{stamm}.ifc"
        ifc_erzeugen(plan, ifc)
    vorschauen = [png.with_name(f"{png.stem}_{b.kurz}.png") for b in blaetter] if png else []
    import stueckliste
    liste = ausgabe / f"{stamm}_stueckliste.json"
    daten = stueckliste.schreiben(plan, liste)
    return Ergebnis(pdf=pdf, kunde=kunde if any(b.kunde for b in blaetter) else None, ifc=ifc,
                    blaetter=blaetter, vorschauen=vorschauen,
                    stueckliste=liste if daten else None, ohne_artikel=(daten or {}).get("ohne_artikel", []))


def ist_beispiel(plan) -> bool:
    return plan.projekt.name.strip().lower().startswith("beispiel")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("eingabe", type=Path)
    ap.add_argument("ausgabe", type=Path, nargs="?", default=Path("ausgabe"))
    ap.add_argument("--entwurf", action="store_true", help="Platzhalter erlauben, Plan als Entwurf kennzeichnen")
    ap.add_argument("--vorschau", action="store_true", help="zusätzlich PNG pro Blatt")
    ap.add_argument("--blaetter", help=f"nur diese Blätter, mit Komma: {','.join(BLAETTER)}")
    ap.add_argument("--nur-pruefen", action="store_true", help="nur prüfen, nichts erzeugen")
    ap.add_argument("--beispiel", action="store_true", help="einen Plan aus beispiele/ zeichnen (nur zum Testen)")
    args = ap.parse_args(argv)

    try:
        daten = laden(args.eingabe)
        if args.blaetter:
            daten["blaetter"] = [b.strip() for b in args.blaetter.split(",") if b.strip()]
        plan = pruefen(daten, entwurf=args.entwurf, basis=args.eingabe.resolve().parent)
    except Fehlerhaft as e:
        print(f"MÄNGEL ({len(e.maengel)}), nichts erzeugt:")
        for mangel in e.maengel:
            print(f"  - {mangel}")
        return 1

    if ist_beispiel(plan) and not args.beispiel:
        print("MÄNGEL (1), nichts erzeugt:")
        print(f"  - Das ist ein Beispielplan aus beispiele/ ({plan.projekt.name!r}), nicht das Projekt der "
              "Person. Schreibe plan.json aus ihrer Skizze und ihren Massen. Sind die Masse nicht lesbar, "
              "frage nach den fehlenden Massen; zeichne nie stattdessen ein Beispiel.")
        return 1

    warnungen = [h for g in plan.geschosse for h in geometrie.warnungen(g)]
    warnungen += [h for g in plan.geschosse
                  for h in geometrie.beschriftung_warnungen(g, plan.projekt.massstab)]

    print(f"Projekt: {plan.projekt.name} ({plan.projekt.plannummer})")
    for g in plan.geschosse:
        print(f"\n{g.name} ({g.id}): {len(g.waende)} Wände, {len(g.oeffnungen)} Öffnungen")
        for zustand, titel in (("bestand", "Räume vorher"), ("neu", "Räume nachher")):
            raeume = geometrie.raeume(g, zustand)
            summe = sum(r.m2 for r in raeume)
            print(f"  {titel}: {len(raeume)}, zusammen {summe:.2f} m²")
            for r in raeume:
                masse = ""
                if r.ist_rechteck:
                    bx, by = r.lichte_masse
                    masse = f"  ({mass_text(bx)} × {mass_text(by)})"
                print(f"    {r.name or '(ohne Namen)':<24} {r.m2:7.2f} m²{masse}")
    if plan.angenommen:
        print("\nAngenommen (nicht gemessen, steht auch auf dem Plan):")
        for a in plan.angenommen:
            print(f"  - {a}")
    if warnungen:
        print(f"\nWARNUNGEN ({len(warnungen)}):")
        for w in warnungen:
            print(f"  - {w}")

    if args.nur_pruefen:
        return 0

    try:
        erg = erzeugen(plan, args.ausgabe, entwurf=args.entwurf, vorschau=args.vorschau)
    except Fehlerhaft as e:
        print("\nMÄNGEL beim Zeichnen:")
        for mangel in e.maengel:
            print(f"  - {mangel}")
        return 1

    print(f"\nPlansatz: {erg.pdf} ({len(erg.blaetter)} Blätter)")
    wunsch = f"1:{plan.projekt.massstab}"
    for i, b in enumerate(erg.blaetter, 1):
        hinweis = f" ({wunsch} passte nicht auf A3)" if b.massstab.startswith("1:") and b.massstab != wunsch else ""
        print(f"  {i:2}. {b.inhalt}, {b.massstab}{hinweis}")
    if erg.kunde:
        print(f"Kundendokument: {erg.kunde} (nur vorher/nachher, ohne Planansichten)")
        for i, b in enumerate((b for b in erg.blaetter if b.kunde), 1):
            print(f"  {i:2}. {b.inhalt}")
    else:
        print("KEIN KUNDENDOKUMENT: Der Plansatz hat kein Vorher/nachher-Blatt (3d, visualisierung).")
    if erg.ifc:
        print(f"IFC: {erg.ifc}")
    else:
        print("KEIN IFC: ifcopenshell fehlt (pip install ifcopenshell). Die PDF sind vollständig.")
    if erg.stueckliste:
        print(f"Stückliste: {erg.stueckliste} (für die Offerte, ohne Preise)")
    if erg.vorschauen:
        print("Vorschau:")
        for v in erg.vorschauen:
            print(f"  {v}")
    if args.entwurf:
        print("\nENTWURF: nicht als fertig weitergeben.")
    noch_zu_tun(plan, erg, warnungen, args.entwurf)
    return 0


def noch_zu_tun(plan, erg: Ergebnis, warnungen: list[str], entwurf: bool = False) -> None:
    """Was nach dem Lauf noch zu tun ist, bevor der Person geantwortet wird. Steht am Ende der
    Ausgabe, damit es nicht überlesen wird."""
    punkte = []
    if warnungen:
        punkte.append(f"{len(warnungen)} Warnung(en) oben beheben (Koordinaten oder Bezeichnungen in plan.json) "
                      "und neu erzeugen.")
    if plan.angenommen and not entwurf:
        punkte.append("Der Plan enthält Annahmen: mit --entwurf neu erzeugen, damit «ENTWURF» darauf steht.")
    if erg.vorschauen:
        punkte.append("Jedes Vorschaubild ansehen und mit der Skizze vergleichen (Türen, Aufschlag, "
                      "Fenster, Masse, Abbruch gelb / Neu rot):")
        punkte += [f"    {v}" for v in erg.vorschauen]
    else:
        punkte.append("Mit --vorschau neu erzeugen und die Vorschaubilder ansehen.")
    fotos = {f.datei.name for f in plan.fotos}
    if fotos and not plan.visualisierungen:
        punkte.append(f"Es gibt {len(fotos)} Foto(s), aber keine Visualisierung: pro Foto ein Bild nach dem "
                      "Umbau erzeugen, unter visualisierungen eintragen, neu erzeugen (visualisierung.md). "
                      "Geht das nicht, der Person sagen, dass die Visualisierung fehlt.")
    if erg.ohne_artikel:
        punkte.append(f"{len(erg.ohne_artikel)} Küchenelement(e) ohne artikel (fehlen in der Stückliste): "
                      + "; ".join(erg.ohne_artikel) + ". Passenden Artikel aus bauteile-kueche.json eintragen "
                      "oder der Person sagen, dass sie fehlen.")
    if plan.angenommen:
        punkte.append(f"Der Person alle {len(plan.angenommen)} Annahmen nennen (Liste «Angenommen» oben).")
    dateien = ["Plansatz"] + (["Kundendokument (nur vorher/nachher, für die Bauherrschaft)"] if erg.kunde else [])
    dateien += (["IFC"] if erg.ifc else []) + (["Stückliste"] if erg.stueckliste else [])
    if not erg.kunde:
        punkte.append("Es gibt kein Kundendokument: ohne --blaetter (oder mit 3d) neu erzeugen, sonst der Person "
                      "sagen, dass es fehlt.")
    punkte.append("Der Person melden: " + ", ".join(dateien) + " als Datei, Liste der "
                  f"{len(erg.blaetter)} Blätter, Räume mit Fläche (aus dieser Ausgabe), und dass eine "
                  "Fachperson die Masse vor der Ausführung prüfen muss.")
    print("\nNOCH ZU TUN, bevor du antwortest (Pflicht, nichts auslassen):")
    nr = 0
    for p in punkte:
        if p.startswith("    "):  # Bildpfad zum vorigen Punkt
            print(p)
        else:
            nr += 1
            print(f"  {nr}. {p}")


if __name__ == "__main__":
    sys.exit(main())
