#!/usr/bin/env python3
"""Erzeugt aus plan.json mit dem Block "technik" die technischen Pläne (eine PDF) und die Mengenliste.

    python technikplan.py plan.json ausgabe/ [--plaene fliesen,installation,verputz]
                          [--entwurf] [--vorschau] [--nur-pruefen] [--beispiel]

Die PDF enthält je Raum den Plattenplan (Boden und Wände mit Plattenraster), den
Installationsplan (Anschlusspunkte mit Achs- und Höhenmassen) und den Verputzplan (Putzflächen),
dazu <plannummer>_technik.json mit allen Mengen, ohne Preise. Aufbau von "technik": technik.md.

--nur-pruefen zeichnet nichts und nennt die Wandflächen jedes Raums (A, B, C, D …): so heissen
sie in "technik". Braucht shapely und matplotlib:

    uv run --python 3.12 --with shapely --with matplotlib python technikplan.py plan.json ausgabe/

Mängel (Exit-Code 1) nennen das Feld; Warnungen stoppen nichts, sollten aber angeschaut werden.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import geometrie                                                 # noqa: E402
import technik                                                   # noqa: E402
from modell import Fehlerhaft, laden, mass_text, pruefen         # noqa: E402
from technik import PLAENE, m2                                   # noqa: E402
from umbauplan import dateiname, ist_beispiel                    # noqa: E402


@dataclass
class Ergebnis:
    pdf: Path
    mengen: Path
    blaetter: list = field(default_factory=list)
    vorschauen: list[Path] = field(default_factory=list)


def erzeugen(plan, t: technik.Technik, ausgabe: Path, plaene: tuple[str, ...] = PLAENE,
             entwurf: bool = False, vorschau: bool = False) -> Ergebnis:
    """Schreibt die PDF, die Mengenliste und auf Wunsch die Vorschau-PNGs."""
    from technikblaetter import technik_pdf            # erst hier: matplotlib ist langsam zu laden

    ausgabe.mkdir(parents=True, exist_ok=True)
    stamm = dateiname(plan.projekt.plannummer)
    pdf = ausgabe / f"{stamm}_technik.pdf"
    png = ausgabe / f"{stamm}_technik.png" if vorschau else None
    blaetter = technik_pdf(plan, t, pdf, plaene, entwurf=entwurf, vorschau=png)
    liste = ausgabe / f"{stamm}_technik.json"
    liste.write_text(json.dumps(technik.mengen(plan, t), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    vorschauen = [png.with_name(f"{png.stem}_{b.kurz}.png") for b in blaetter] if png else []
    return Ergebnis(pdf=pdf, mengen=liste, blaetter=blaetter, vorschauen=vorschauen)


def bericht(t: technik.Technik) -> None:
    """Was gerechnet wurde, Raum für Raum: Wandflächen mit Namen, Platten, Anschlüsse, Verputz."""
    for rt in t.raeume:
        print(f"\n{rt.name} ({rt.geschoss.id}), {rt.raum.m2:.2f} m², Raumhöhe {mass_text(rt.geschoss.raumhoehe)}")
        print("  Wandflächen (von innen, links nach rechts; so heissen sie in technik):")
        for f in rt.flaechen:
            teile = [f"{mass_text(f.laenge)} × {mass_text(f.hoehe)}", f"Wand {f.status}"]
            if f.vorwand:
                teile.append(f"Vorwand bis {mass_text(f.vorwand)}")
            teile += [f"{o.id} bei {mass_text(o.u0)} bis {mass_text(o.u1)}" for o in f.oeffnungen]
            teile += [f"{technik.OBJEKTNAMEN.get(a.objekt.typ, a.objekt.typ)} Achse {mass_text(a.u)}"
                      for a in rt.objekte if a.flaeche is f]
            print(f"    {f.name:<3} {', '.join(teile)}")
        if rt.boden:
            b, s = rt.boden, rt.boden.spiegel
            print(f"  Bodenplatten {b.art.text}:")
            print(f"    {m2(s.cm2):.2f} m², {s.ganze} ganze + {s.geschnittene} geschnittene = {s.stueck} Stück, "
                  f"bestellen {b.bestellen} (+{b.art.reserve:g} %)")
            if not b.art.winkel:
                print("    Randstücke links / rechts · unten / oben: "
                      + " / ".join(mass_text(v) for v in s.rand[:2]) + " · "
                      + " / ".join(mass_text(v) for v in s.rand[2:]))
            if b.sockel:
                print(f"    Plattensockel {b.sockel:g} cm: {b.sockel_cm / 100:.2f} m")
        if rt.wand:
            w = rt.wand
            print(f"  Wandplatten {w.art.text}:")
            for name, s in w.spiegel.items():
                print(f"    {name:<3} {m2(s.cm2):6.2f} m², {s.ganze} ganze + {s.geschnittene} geschnittene, "
                      f"Randstücke {' / '.join(mass_text(v) for v in s.rand[:2])} · "
                      f"{' / '.join(mass_text(v) for v in s.rand[2:])}")
            for a, s in w.ablagen:
                print(f"    Ablage {a.wand}: {mass_text(a.laenge)} × {mass_text(a.tiefe)}, {m2(s.cm2):.2f} m²")
            if w.leibung_cm2:
                print(f"    Fensterleibungen: {m2(w.leibung_cm2):.2f} m²")
            print(f"    zusammen {m2(w.cm2):.2f} m², {w.stueck} Stück, bestellen {w.bestellen} (+{w.art.reserve:g} %)")
        if rt.punkte:
            print(f"  Anschlusspunkte: {len(rt.punkte)}")
            for p in rt.punkte:
                ort = (f"Wand {p.flaeche}, ab links {mass_text(p.u)}, Höhe {mass_text(p.hoehe)}"
                       + (" (Richtmass)" if p.automatisch else "") if p.lage == "wand" else p.lage.capitalize())
                print(f"    {p.nr:>2} {p.medium} {p.name}: {ort}" + (f", {p.zusatz}" if p.zusatz else ""))
        if rt.verputz:
            v = rt.verputz
            print(f"  Verputz: Deckputz Wand {m2(v.deckputz_cm2):.2f} m²" + (f" ({v.wand})" if v.wand else "")
                  + f", Grundputz {m2(v.grundputz_cm2):.2f} m² ({v.grundputz})"
                  + (f", Decke {m2(v.decke_cm2):.2f} m² ({v.decke})" if v.decke else "")
                  + (f", Leibungen {m2(v.leibung_cm2):.2f} m²" if v.leibung_cm2 else ""))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("eingabe", type=Path)
    ap.add_argument("ausgabe", type=Path, nargs="?", default=Path("ausgabe"))
    ap.add_argument("--entwurf", action="store_true", help="Platzhalter erlauben, Plan als Entwurf kennzeichnen")
    ap.add_argument("--vorschau", action="store_true", help="zusätzlich PNG pro Blatt")
    ap.add_argument("--plaene", help=f"nur diese Pläne, mit Komma: {','.join(PLAENE)}")
    ap.add_argument("--nur-pruefen", action="store_true", help="nur prüfen und Wandflächen nennen, nichts erzeugen")
    ap.add_argument("--beispiel", action="store_true", help="einen Plan aus beispiele/ zeichnen (nur zum Testen)")
    args = ap.parse_args(argv)

    plaene = tuple(p.strip() for p in args.plaene.split(",") if p.strip()) if args.plaene else PLAENE
    try:
        if any(p not in PLAENE for p in plaene):
            raise Fehlerhaft([f"--plaene muss aus {', '.join(PLAENE)} sein, ist {args.plaene!r}"])
        daten = laden(args.eingabe)
        plan = pruefen(daten, entwurf=args.entwurf, basis=args.eingabe.resolve().parent)
        if ist_beispiel(plan) and not args.beispiel:
            raise Fehlerhaft([f"Das ist ein Beispielplan aus beispiele/ ({plan.projekt.name!r}), nicht das Projekt "
                              "der Person. Nimm plan.json ihres Projekts und ergänze dort den Block technik."])
        ohne_technik = args.nur_pruefen and "technik" not in daten
        if ohne_technik:   # noch kein Block technik: nur die Namen der Wandflächen aller Räume nennen
            alle = [(g.id, r.name) for g in plan.geschosse for r in geometrie.raeume(g, "neu") if r.name]
            daten = {**daten, "technik": {"raeume": [{"raum": name, "geschoss": gid} for gid, name in alle
                                                      if alle.count((gid, name)) == 1]}}
        t = technik.auswerten(plan, daten)
    except Fehlerhaft as e:
        print(f"MÄNGEL ({len(e.maengel)}), nichts erzeugt:")
        for mangel in e.maengel:
            print(f"  - {mangel}")
        return 1

    warnungen = [h for g in plan.geschosse for h in geometrie.warnungen(g)] + ([] if ohne_technik else t.warnungen)
    print(f"Projekt: {plan.projekt.name} ({plan.projekt.plannummer})")
    bericht(t)
    angenommen = [*plan.angenommen, *t.angenommen]
    if angenommen:
        print("\nAngenommen (nicht gemessen, steht auch auf dem Plan):")
        for a in angenommen:
            print(f"  - {a}")
    if warnungen:
        print(f"\nWARNUNGEN ({len(warnungen)}):")
        for w in warnungen:
            print(f"  - {w}")
    if args.nur_pruefen:
        return 0

    try:
        erg = erzeugen(plan, t, args.ausgabe, plaene, entwurf=args.entwurf, vorschau=args.vorschau)
    except Fehlerhaft as e:
        print("\nMÄNGEL beim Zeichnen:")
        for mangel in e.maengel:
            print(f"  - {mangel}")
        return 1

    print(f"\nErzeugt: {erg.pdf} ({len(erg.blaetter)} Blätter)")
    for i, b in enumerate(erg.blaetter, 1):
        print(f"  {i:2}. {b.inhalt}, {b.massstab}")
    print(f"  {erg.mengen} (Mengenliste für die Offerte, ohne Preise)")
    if erg.vorschauen:
        print("Vorschau:")
        for v in erg.vorschauen:
            print(f"  {v}")
    if args.entwurf:
        print("\nENTWURF: nicht als fertig weitergeben.")
    noch_zu_tun(t, erg, warnungen, angenommen, args.entwurf)
    return 0


def noch_zu_tun(t: technik.Technik, erg: Ergebnis, warnungen: list[str], angenommen: list[str],
                entwurf: bool) -> None:
    """Was nach dem Lauf noch zu tun ist, bevor der Person geantwortet wird."""
    punkte = []
    if warnungen:
        punkte.append(f"{len(warnungen)} Warnung(en) oben beheben (plan.json) und neu erzeugen; bleibt eine "
                      "stehen, sie der Person nennen.")
    if angenommen and not entwurf:
        punkte.append("Der Plan enthält Annahmen: mit --entwurf neu erzeugen, damit «ENTWURF» darauf steht.")
    if erg.vorschauen:
        punkte.append("Jedes Vorschaubild ansehen: Stimmen Plattenformat und Richtung, Start, Plattenhöhe, "
                      "ausgesparte Flächen, die Lage jedes Anschlusspunkts und die Putzflächen?")
        punkte += [f"    {v}" for v in erg.vorschauen]
    else:
        punkte.append("Mit --vorschau neu erzeugen und die Vorschaubilder ansehen.")
    if any(p.automatisch for rt in t.raeume for p in rt.punkte):
        punkte.append("Der Person sagen: Anschlusshöhen mit * sind Richtmasse (anschluesse.json); Datenblatt und "
                      "Fachperson gehen vor.")
    if angenommen:
        punkte.append(f"Der Person alle {len(angenommen)} Annahmen nennen (Liste «Angenommen» oben).")
    punkte.append(f"Der Person melden: PDF und Mengenliste als Datei, Liste der {len(erg.blaetter)} Blätter, "
                  "Mengen je Raum (aus dieser Ausgabe, nicht selbst gerechnet), und dass die Masse vor "
                  "Bestellung und Ausführung am Bau geprüft werden müssen. Keine Preise.")
    print("\nNOCH ZU TUN, bevor du antwortest (Pflicht, nichts auslassen):")
    nr = 0
    for p in punkte:
        if p.startswith("    "):
            print(p)
        else:
            nr += 1
            print(f"  {nr}. {p}")


if __name__ == "__main__":
    sys.exit(main())
