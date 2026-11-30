"""Zeichnet die technischen Pläne: Plattenplan, Installationsplan und Verputzplan je Raum.

Jeder Plan zeigt den Raumgrundriss und danach jede Wandfläche von innen (Abwicklung, Namen wie
in technik.py), alle im selben Massstab, der Reihe nach auf so viele A3-Blätter verteilt wie
nötig. Gezeichnet wird der Zustand nach dem Umbau: bleibende Wände dunkel, neue rot.

Was gerechnet wird (Raster, Mengen, Anschlusspunkte, Putzflächen), kommt aus technik.py;
hier steht nur, wie es aufs Blatt kommt.
"""

from __future__ import annotations

import textwrap
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.patches import Circle, Rectangle, RegularPolygon
from shapely.geometry import MultiPolygon, box

import geometrie
import technik
from blatt import (FUELLUNG, GRAU, KONTUR, LINIE, PT_DICK, PT_FEIN, PT_MITTEL, SYMBOL, TEXT, ZEICHENFLAECHE,
                   Blatt, Fenster, flaeche, linie, masskette, plankopf, schrift_setzen, titel)
from grundriss import objekt_zeichnen, oeffnung_zeichnen
from modell import Fehlerhaft, Plan, mass_text
from pdf import Erzeugt
from raumansichten import _gezeichnet, _umfassung, _zuschneiden
from technik import Punkt, Raumtechnik, Spiegel, Technik, Wandflaeche, m2

MASSSTAEBE = (20, 25, 50, 100, 200)
WUNSCH = {"fliesen": 20, "installation": 20, "verputz": 50}   # so gross wie möglich, mindestens so
TITEL = {"fliesen": "Plattenplan", "installation": "Installationsplan", "verputz": "Verputzplan"}
KURZ = {"fliesen": "F", "installation": "I", "verputz": "V"}
RAND_GRUNDRISS = (20.0, 24.0, 10.0, 8.0)   # mm links, unten, rechts, oben: Massketten, Titel
RAND_ANSICHT = (20.0, 24.0, 8.0, 6.0)
KLEINSTE_ANSICHT = 15.0                    # cm: schmalere Wandflächen stehen nur in der Tabelle

PLATTE_GANZ, PLATTE_SCHNITT, FUGE = "#F7F4EE", "#E4D8BF", "#8C8C8C"
DECKPUTZ, PLATTEN_GRAU = "#F3E8CC", "#DCE3E9"
plt.rcParams["hatch.linewidth"] = 0.35


# --- Zeichnungen auf Blätter verteilen ------------------------------------

@dataclass
class Zeichnung:
    """Eine massstäbliche Zeichnung: Inhalt x0…x0+breite, y0…y0+hoehe (cm), Rand in Papier-mm."""
    x0: float
    y0: float
    breite: float
    hoehe: float
    rand: tuple[float, float, float, float]
    zeichne: Callable[[Fenster], None]
    flaeche: str = ""   # Name der Wandfläche; leer: der Grundriss

    def mm(self, m: int) -> tuple[float, float]:
        l, u, r, o = self.rand
        return self.breite * 10 / m + l + r, self.hoehe * 10 / m + u + o


def massstab_waehlen(zeichnungen: list[Zeichnung], wunsch: int, raum: str) -> int:
    fw, fh = ZEICHENFLAECHE[2] - ZEICHENFLAECHE[0], ZEICHENFLAECHE[3] - ZEICHENFLAECHE[1]
    for m in (s for s in MASSSTAEBE if s >= wunsch):
        if all(z.mm(m)[0] <= fw and z.mm(m)[1] <= fh for z in zeichnungen):
            return m
    raise Fehlerhaft([f"Raum {raum}: passt auch 1:{MASSSTAEBE[-1]} nicht auf A3. Stimmen die Masse (cm)?"])


def verteilen(zeichnungen: list[Zeichnung], m: int) -> list[list[list[Zeichnung]]]:
    """Blätter → Zeilen → Zeichnungen: der Reihe nach, Zeile um Zeile, Blatt um Blatt."""
    fw, fh = ZEICHENFLAECHE[2] - ZEICHENFLAECHE[0], ZEICHENFLAECHE[3] - ZEICHENFLAECHE[1]
    zeilen: list[list[Zeichnung]] = [[]]
    breite = 0.0
    for z in zeichnungen:
        if zeilen[-1] and breite + z.mm(m)[0] > fw:
            zeilen.append([])
            breite = 0.0
        zeilen[-1].append(z)
        breite += z.mm(m)[0]
    blaetter: list[list[list[Zeichnung]]] = [[]]
    hoehe = 0.0
    for zeile in zeilen:
        zh = max(z.mm(m)[1] for z in zeile)
        if blaetter[-1] and hoehe + zh > fh:
            blaetter.append([])
            hoehe = 0.0
        blaetter[-1].append(zeile)
        hoehe += zh
    return blaetter


def _setzen(blatt: Blatt, zeilen: list[list[Zeichnung]], m: int) -> None:
    fx0, fy0, fx1, fy1 = ZEICHENFLAECHE
    k = m / 10
    hoehen = [max(z.mm(m)[1] for z in zeile) for zeile in zeilen]
    luft_v = (fy1 - fy0 - sum(hoehen)) / (len(zeilen) + 1)
    oben = fy1
    luft_h = 0.0
    for nr, (zeile, zh) in enumerate(zip(zeilen, hoehen)):
        oben -= luft_v
        frei = (fx1 - fx0 - sum(z.mm(m)[0] for z in zeile)) / (len(zeile) + 1)
        luft_h = min(luft_h, frei) if nr and nr == len(zeilen) - 1 else frei   # Restzeile: bündig mit der Zeile darüber
        x = fx0
        for z in zeile:
            b, h = z.mm(m)
            x += luft_h
            l, u, r, o = z.rand
            fenster = blatt.fenster(x, oben - h, (z.x0 - l * k, z.x0 + z.breite + r * k),
                                    (z.y0 - u * k, z.y0 + z.hoehe + o * k), m)
            z.zeichne(fenster)
            x += b
        oben -= zh


# --- Grundriss und Wandansicht: was alle drei Pläne zeigen ----------------

def _unterzeile(fenster: Fenster, y: float, text: str) -> None:
    """Kleiner Text unter dem Titel, ab x = 0 (Zeichnung) bzw. linker Kante, umgebrochen auf die Breite des
    Fensters (5.5 pt sind rund 1.1 mm je Zeichen), damit er nie über den Blattrand läuft."""
    x0, x1 = fenster.ax.get_xlim()
    k = fenster.massstab / 10
    breit = max(14, int(((x1 - max(x0, 0.0)) / k) / 1.1)) if x0 <= 0 else max(14, int(((x1 - x0) / k) / 1.1))
    fenster.ax.text(max(x0, 0.0) if x0 <= 0 else x0, y, "\n".join(textwrap.wrap(text, breit)), ha="left",
                    va="top", fontsize=5.5, color=GRAU, linespacing=1.3, zorder=9)


def _grundriss(fenster: Fenster, rt: Raumtechnik, darunter: Callable[[], None] | None = None) -> None:
    """Der Raum nach dem Umbau mit seinen Wänden, Öffnungen, der Einrichtung (blass) und den
    Namen der Wandflächen. `darunter` zeichnet, was unter Wänden und Einrichtung liegt (Platten)."""
    ax = fenster.ax
    g = technik.nachher(rt.geschoss)
    grenzen = _umfassung(rt.geschoss, rt.raum)
    if darunter:
        darunter()
    f = geometrie.wandflaechen(g)
    flaeche(ax, f.bestand, facecolor=FUELLUNG["bestand"], edgecolor=KONTUR["bestand"], linewidth=PT_MITTEL, zorder=3)
    flaeche(ax, f.neu, facecolor=FUELLUNG["neu"], edgecolor=KONTUR["neu"], linewidth=PT_MITTEL, zorder=4)
    for o in g.oeffnungen:
        if o.status != "abbruch":
            oeffnung_zeichnen(ax, o)
    vorher = _gezeichnet(ax)
    for a in rt.objekte:
        objekt_zeichnen(ax, a.objekt)
    for teil in _gezeichnet(ax) - vorher:
        teil.set_alpha(0.55)
    _zuschneiden(ax, set(), grenzen)
    for wf in rt.flaechen:
        if wf.laenge >= KLEINSTE_ANSICHT:
            ax.text(*wf.punkt(wf.laenge / 2, fenster.mm(3.4)), wf.name, ha="center", va="center", fontsize=6,
                    fontweight="bold", color=TEXT, zorder=8,
                    bbox=dict(boxstyle="circle,pad=0.18", facecolor="white", edgecolor=TEXT, linewidth=0.3))


def _grundriss_masse(fenster: Fenster, rt: Raumtechnik, ketten_x: list[list[float]], ketten_y: list[list[float]],
                     zusatz: str = "") -> None:
    x0, y0, _, _ = _umfassung(rt.geschoss, rt.raum)
    for achse, ketten, kante in (("x", ketten_x, y0), ("y", ketten_y, x0)):
        einzeln = []
        for punkte in ketten:   # eine Kette, die nichts unterteilt, nicht doppelt zeichnen
            eindeutig = sorted({round(p, 1) for p in punkte})
            if eindeutig not in einzeln:
                einzeln.append(eindeutig)
        for i, punkte in enumerate(einzeln):
            masskette(fenster, punkte, achse, kante - fenster.mm(5 + 6 * i), -1, kante)
    titel(fenster, x0, y0 - fenster.mm(16), f"Grundriss {rt.name}")
    if zusatz:
        _unterzeile(fenster, y0 - fenster.mm(21), zusatz)


def _ansicht(fenster: Fenster, rt: Raumtechnik, f: Wandflaeche) -> None:
    """Die Wandfläche von innen: Umriss, Boden, Vorwand, Öffnungen, davorstehende Einrichtung."""
    ax = fenster.ax
    laenge, hoehe = f.laenge, f.hoehe
    flaeche(ax, box(0, 0, laenge, hoehe), facecolor="white", edgecolor="none", zorder=2)
    flaeche(ax, box(0, 0, laenge, hoehe), facecolor="none", edgecolor=TEXT, linewidth=PT_MITTEL, zorder=7)
    linie(ax, (-fenster.mm(2.5), 0), (laenge + fenster.mm(2.5), 0), color=TEXT, linewidth=PT_DICK * 1.5, zorder=7)
    if f.vorwand:
        linie(ax, (0, f.vorwand), (laenge, f.vorwand), color=GRAU, linewidth=PT_MITTEL, linestyle=(0, (4, 2)), zorder=7)
        ax.text(fenster.mm(1), f.vorwand + fenster.mm(0.7),
                f"Vorwand OK {mass_text(f.vorwand)}, darüber {mass_text(f.ruecksprung)} zurück",
                ha="left", va="bottom", fontsize=4.5, color=GRAU, zorder=7)
    for o in f.oeffnungen:
        farbe = SYMBOL[o.status]
        flaeche(ax, o.rechteck, facecolor="white", edgecolor=farbe, linewidth=PT_MITTEL, zorder=6)
        if o.typ == "fenster" and o.u1 - o.u0 > 12 and o.z1 - o.z0 > 12:
            flaeche(ax, box(o.u0 + 5, o.z0 + 5, o.u1 - 5, o.z1 - 5), facecolor="none", edgecolor=farbe,
                    linewidth=PT_FEIN, zorder=6)
        elif o.typ == "tuer":
            for u in (o.u0, o.u1):
                linie(ax, (u, o.z0), ((o.u0 + o.u1) / 2, o.z1), color=farbe, linewidth=0.25, zorder=6)
        ax.text((o.u0 + o.u1) / 2, (o.z0 + o.z1) / 2, o.id, ha="center", va="center", fontsize=5.5,
                color=farbe, zorder=6)
    for a in rt.objekte:
        if a.flaeche is not f:
            continue
        b = a.objekt
        ax.add_patch(Rectangle((a.u - b.breite / 2, b.z_unten), b.breite, b.z_oben - b.z_unten, fill=False,
                               edgecolor=GRAU, linewidth=PT_FEIN, linestyle=(0, (3, 2)), zorder=7))
        if b.z_oben - b.z_unten > 12:
            ax.text(a.u, b.z_oben - fenster.mm(0.8), b.bezeichnung or technik.OBJEKTNAMEN.get(b.typ, ""),
                    ha="center", va="top", fontsize=4.5, color=GRAU, zorder=7)


def _ansicht_masse(fenster: Fenster, f: Wandflaeche, kette_u: list[float], kette_z: list[float],
                   zusatz: str = "") -> None:
    for achse, kette, ganz in (("x", kette_u, f.laenge), ("y", kette_z, f.hoehe)):
        masskette(fenster, kette, achse, -fenster.mm(5), -1, 0)
        if len({round(p, 1) for p in kette if 0.5 <= p <= ganz - 0.5}) > 0:   # unterteilt: Gesamtmass dazu
            masskette(fenster, [0, ganz], achse, -fenster.mm(11), -1, 0)
    titel(fenster, 0, -fenster.mm(16), f"Wand {f.name}")
    if zusatz:
        _unterzeile(fenster, -fenster.mm(21), zusatz)


# --- Plattenplan ----------------------------------------------------------

def _platten(ax, s: Spiegel) -> None:
    flaeche(ax, MultiPolygon(s.ganze_teile), facecolor=PLATTE_GANZ, edgecolor=FUGE, linewidth=0.3, zorder=2.5)
    flaeche(ax, MultiPolygon([p for t in s.schnitt_teile for p in technik._polygone(t)]),
            facecolor=PLATTE_SCHNITT, edgecolor=FUGE, linewidth=0.3, zorder=2.5)


def _start(fenster: Fenster, s: Spiegel) -> None:
    """Startpunkt des Rasters; bei Start in der Mitte dazu die Achse (strichpunktiert)."""
    ax, (sx, sy), r = fenster.ax, s.startpunkt, fenster.mm(1.6)
    x0, y0, x1, y1 = s.region.bounds
    kw = dict(color=FUELLUNG["neu"], linewidth=PT_FEIN, zorder=8)
    if not s.art.winkel:
        if s.art.start[0] == "mitte":
            linie(ax, (sx, y0), (sx, y1), linestyle=(0, (8, 2, 1, 2)), **kw)
        if s.art.start[1] == "mitte":
            linie(ax, (x0, sy), (x1, sy), linestyle=(0, (8, 2, 1, 2)), **kw)
    ax.add_patch(Circle((sx, sy), r, facecolor="white", edgecolor=FUELLUNG["neu"], linewidth=PT_MITTEL, zorder=8))
    linie(ax, (sx - r, sy), (sx + r, sy), **kw)
    linie(ax, (sx, sy - r), (sx, sy + r), **kw)


def _rand_kette(a0: float, a1: float, erstes: float, letztes: float) -> list[float]:
    """Masskette: Randstück, Feld der ganzen Platten, Randstück."""
    return [a0, a0 + erstes, a1 - letztes, a1]


def _spiegel_text(s: Spiegel) -> str:
    return f"{m2(s.cm2):.2f} m², {s.ganze} ganze + {s.geschnittene} geschnittene Platten"


def _fliesen(rt: Raumtechnik) -> list[Zeichnung]:
    gx0, gy0, gx1, gy1 = _umfassung(rt.geschoss, rt.raum)
    lx0, ly0, lx1, ly1 = rt.raum.flaeche.bounds

    def grundriss(fenster: Fenster) -> None:
        s = rt.boden.spiegel if rt.boden else None
        _grundriss(fenster, rt, (lambda: _platten(fenster.ax, s)) if s else None)
        ketten_x, ketten_y, text = [[lx0, lx1]], [[ly0, ly1]], "ohne Bodenplatten"
        if s:
            _start(fenster, s)
            text = "Boden: " + _spiegel_text(s)
            if not s.art.winkel:
                ketten_x.insert(0, _rand_kette(lx0, lx1, s.rand[0], s.rand[1]))
                ketten_y.insert(0, _rand_kette(ly0, ly1, s.rand[2], s.rand[3]))
        _grundriss_masse(fenster, rt, ketten_x, ketten_y, text)

    zeichnungen = [Zeichnung(gx0, gy0, gx1 - gx0, gy1 - gy0, RAND_GRUNDRISS, grundriss)]
    for f in rt.flaechen:
        s = rt.wand.spiegel.get(f.name) if rt.wand else None
        if f.laenge < KLEINSTE_ANSICHT or s is None:
            continue

        def ansicht(fenster: Fenster, f=f, s=s) -> None:
            _ansicht(fenster, rt, f)
            _platten(fenster.ax, s)
            _start(fenster, s)
            _, z0, _, z1 = s.rahmen
            _ansicht_masse(fenster, f, _rand_kette(0, f.laenge, s.rand[0], s.rand[1]),
                           [0, *_rand_kette(z0, z1, s.rand[2], s.rand[3]), f.hoehe], _spiegel_text(s))

        zeichnungen.append(Zeichnung(0, 0, f.laenge, rt.geschoss.raumhoehe, RAND_ANSICHT, ansicht, f.name))
    return zeichnungen


def _rand_text(s: Spiegel) -> str:
    l, r, u, o = (mass_text(v) for v in s.rand)
    return f"{l} / {r} · {u} / {o}"


def _fliesen_tabelle(rt: Raumtechnik, namen: list[str]):
    spalten = (("Fläche", 0, "left"), ("Mass", 22, "left"), ("m²", 62, "right"), ("ganz", 73, "right"),
               ("geschn.", 86, "right"), ("Rand l / r · u / o", 90, "left"))
    zeilen = []
    if "" in namen and rt.boden:
        s = rt.boden.spiegel
        b, t = rt.raum.lichte_masse
        zeilen.append(["Boden", f"{mass_text(b)} × {mass_text(t)}", f"{m2(s.cm2):.2f}", str(s.ganze),
                       str(s.geschnittene), _rand_text(s) if not s.art.winkel else "–"])
    if rt.wand:
        for f in rt.flaechen:
            s = rt.wand.spiegel.get(f.name)
            if s is None or (f.name not in namen and f.laenge >= KLEINSTE_ANSICHT):
                continue   # schmale Flächen ohne eigene Ansicht stehen auf jedem Blatt
            _, z0, _, z1 = s.rahmen
            zeilen.append([f"Wand {f.name}", f"{mass_text(f.laenge)} × {mass_text(z1 - z0)}", f"{m2(s.cm2):.2f}",
                           str(s.ganze), str(s.geschnittene), _rand_text(s)])
        for a, s in rt.wand.ablagen:
            zeilen.append([f"Ablage {a.wand}", f"{mass_text(a.laenge)} × {mass_text(a.tiefe)}", f"{m2(s.cm2):.2f}",
                           str(s.ganze), str(s.geschnittene), f"OK {mass_text(a.hoehe)}"])
    return spalten, zeilen


def _fliesen_notizen(rt: Raumtechnik) -> list[str]:
    notizen = []
    if rt.boden:
        b = rt.boden
        notizen.append(f"Bodenplatten {b.art.text}: {m2(b.spiegel.cm2):.2f} m², {b.spiegel.stueck} Stück, "
                       f"bestellen {b.bestellen} (+{b.art.reserve:g} %).")
        if b.ausgespart:
            notizen.append("Ohne Bodenplatten unter: "
                           + ", ".join(technik.OBJEKTNAMEN.get(x.typ, x.typ) for x in b.ausgespart) + ".")
        if b.sockel:
            notizen.append(f"Plattensockel {b.sockel:g} cm: {b.sockel_cm / 100:.2f} m.")
    if rt.wand:
        w = rt.wand
        dazu = [f"Ablagen {m2(sum(s.cm2 for _, s in w.ablagen)):.2f} m²"] if w.ablagen else []
        dazu += [f"Leibungen {m2(w.leibung_cm2):.2f} m²"] if w.leibung_cm2 else []
        notizen.append(f"Wandplatten {w.art.text}: {m2(w.cm2):.2f} m²"
                       + (f" (mit {', '.join(dazu)})" if dazu else "")
                       + f", {w.stueck} Stück, bestellen {w.bestellen} (+{w.art.reserve:g} %).")
    notizen.append("Raster ab fertiger Wandfläche; Randfugen, Plattenstärke und Gefälle nicht eingerechnet. "
                   "Jede geschnittene Platte zählt als ein Stück. Vor dem Verlegen am Bau einmessen.")
    return notizen


# --- Installationsplan ----------------------------------------------------

def _punkt(fenster: Fenster, x: float, y: float, p: Punkt, medien: dict) -> None:
    """Nummer im Kreis (Wand), Quadrat (Boden) oder auf der Spitze stehenden Quadrat (Decke);
    Farbe nach Medium, gefüllt = neu."""
    ax, r = fenster.ax, fenster.mm(1.5)
    farbe = medien[p.medium]["farbe"]
    kw = dict(facecolor=farbe if p.status == "neu" else "white", edgecolor=farbe, linewidth=0.6, zorder=9)
    if p.lage == "wand":
        ax.add_patch(Circle((x, y), r, **kw))
    else:
        ax.add_patch(RegularPolygon((x, y), 4, radius=r * 1.25, orientation=0.7854 if p.lage == "boden" else 0, **kw))
    ax.text(x, y, str(p.nr), ha="center", va="center_baseline", fontsize=4.2, fontweight="bold",
            color="white" if p.status == "neu" else farbe, zorder=10)


def _installation(rt: Raumtechnik, medien: dict) -> list[Zeichnung]:
    gx0, gy0, gx1, gy1 = _umfassung(rt.geschoss, rt.raum)
    lx0, ly0, lx1, ly1 = rt.raum.flaeche.bounds

    def grundriss(fenster: Fenster) -> None:
        _grundriss(fenster, rt)
        schritt, gesetzt = fenster.mm(3.3), []
        for p in rt.punkte:
            x, y = p.position
            if p.lage == "wand":   # vor der Wand in den Raum gerückt, bis der Platz frei ist
                f, vor = rt.flaeche(p.flaeche), fenster.mm(2.2)
                x, y = f.punkt(p.u, vor)
                while any(abs(x - a) < schritt * 0.95 and abs(y - b) < schritt * 0.95 for a, b in gesetzt):
                    vor += schritt
                    x, y = f.punkt(p.u, vor)
            gesetzt.append((x, y))
            _punkt(fenster, x, y, p, medien)
        _grundriss_masse(fenster, rt, [[lx0, lx1]], [[ly0, ly1]], f"{len(rt.punkte)} Anschlusspunkte")

    zeichnungen = [Zeichnung(gx0, gy0, gx1 - gx0, gy1 - gy0, RAND_GRUNDRISS, grundriss)]
    for f in rt.flaechen:
        punkte = [p for p in rt.punkte if p.lage == "wand" and p.flaeche == f.name]
        if f.laenge < KLEINSTE_ANSICHT or not punkte:
            continue

        def ansicht(fenster: Fenster, f=f, punkte=punkte) -> None:
            _ansicht(fenster, rt, f)
            for p in punkte:
                _punkt(fenster, p.u, p.hoehe, p, medien)
            _ansicht_masse(fenster, f, [0, *(p.u for p in punkte), f.laenge],
                           [0, *(p.hoehe for p in punkte), f.hoehe], f"{len(punkte)} Anschlusspunkte")

        zeichnungen.append(Zeichnung(0, 0, f.laenge, rt.geschoss.raumhoehe, RAND_ANSICHT, ansicht, f.name))
    return zeichnungen


def _installation_tabelle(rt: Raumtechnik, namen: list[str]):
    spalten = (("Nr.", 4, "right"), ("", 6, "left"), ("Anschluss", 13, "left"), ("Wand", 54, "left"),
               ("ab links", 76, "right"), ("Höhe", 88, "right"), ("Bemerkung", 91, "left"))
    zeilen = []
    for p in rt.punkte:
        if p.lage == "wand":
            if p.flaeche not in namen:
                continue
            ort, ab, hoch = p.flaeche, mass_text(p.u), mass_text(p.hoehe) + ("*" if p.automatisch else "")
        elif "" in namen:
            ort, ab, hoch = p.lage.capitalize(), "–", "–"
        else:
            continue
        zeilen.append([str(p.nr), p.medium, p.name + (" (Bestand)" if p.status == "bestand" else ""),
                       ort, ab, hoch, textwrap.shorten(p.zusatz, 44, placeholder=" …")])
    return spalten, zeilen


# --- Verputzplan ----------------------------------------------------------

def _verputz(rt: Raumtechnik) -> list[Zeichnung]:
    v = rt.verputz
    gx0, gy0, gx1, gy1 = _umfassung(rt.geschoss, rt.raum)
    lx0, ly0, lx1, ly1 = rt.raum.flaeche.bounds

    def grundriss(fenster: Fenster) -> None:
        def decke() -> None:
            if v.decke:
                flaeche(fenster.ax, rt.raum.flaeche, facecolor=DECKPUTZ, edgecolor="none", zorder=1.5)
        _grundriss(fenster, rt, decke)
        _grundriss_masse(fenster, rt, [[lx0, lx1]], [[ly0, ly1]],
                         f"Decke: {v.decke}, {m2(v.decke_cm2):.2f} m²" if v.decke else "Decke ohne Verputz")

    zeichnungen = [Zeichnung(gx0, gy0, gx1 - gx0, gy1 - gy0, RAND_GRUNDRISS, grundriss)]
    for vf in v.flaechen:
        f = vf.flaeche
        if f.laenge < KLEINSTE_ANSICHT:
            continue

        def ansicht(fenster: Fenster, f=f, vf=vf) -> None:
            ax = fenster.ax
            _ansicht(fenster, rt, f)
            flaeche(ax, vf.platten, facecolor=PLATTEN_GRAU, edgecolor=FUGE, linewidth=PT_FEIN, zorder=2.5)
            flaeche(ax, vf.deckputz, facecolor=DECKPUTZ, edgecolor=FUGE, linewidth=PT_FEIN, zorder=2.5)
            flaeche(ax, vf.grundputz, facecolor="none", edgecolor=FUELLUNG["neu"], hatch="////", linewidth=0,
                    zorder=2.7)
            for geom, text in ((vf.deckputz, "Deckputz"), (vf.platten, "Platten")):
                if geom.area > 2500:
                    pt = max(technik._polygone(geom), key=lambda p: p.area).representative_point()
                    ax.text(pt.x, pt.y, f"{text} {m2(geom.area):.2f} m²", ha="center", va="center", fontsize=5,
                            color=TEXT, zorder=8, bbox=dict(boxstyle="square,pad=0.2", facecolor="white",
                                                           edgecolor="none", alpha=0.8))
            hoehen = [z for geom in (vf.platten,) if not geom.is_empty for z in (geom.bounds[1], geom.bounds[3])]
            _ansicht_masse(fenster, f, [0, *(u for o in f.oeffnungen for u in (o.u0, o.u1)), f.laenge],
                           [0, *hoehen, f.hoehe],
                           f"Deckputz {m2(vf.deckputz.area):.2f} m², Grundputz {m2(vf.grundputz.area):.2f} m²")

        zeichnungen.append(Zeichnung(0, 0, f.laenge, rt.geschoss.raumhoehe, RAND_ANSICHT, ansicht, f.name))
    return zeichnungen


def _verputz_tabelle(rt: Raumtechnik, namen: list[str]):
    spalten = (("Fläche", 0, "left"), ("Mass", 22, "left"), ("Deckputz m²", 78, "right"),
               ("Grundputz m²", 97, "right"), ("Platten m²", 114, "right"))
    zeilen = []
    v = rt.verputz
    for vf in v.flaechen:
        f = vf.flaeche
        if f.name in namen or f.laenge < KLEINSTE_ANSICHT:
            zeilen.append([f"Wand {f.name}", f"{mass_text(f.laenge)} × {mass_text(f.hoehe)}",
                           f"{m2(vf.deckputz.area):.2f}", f"{m2(vf.grundputz.area):.2f}", f"{m2(vf.platten.area):.2f}"])
    zeilen.append(["Wände total", "", f"{m2(v.deckputz_cm2):.2f}", f"{m2(v.grundputz_cm2):.2f}",
                   f"{m2(sum(x.platten.area for x in v.flaechen)):.2f}"])
    if v.leibung_cm2:
        zeilen.append(["Leibungen", f"Tiefe {mass_text(v.leibung)}", f"{m2(v.leibung_cm2):.2f}", "", ""])
    if v.decke:
        b, t = rt.raum.lichte_masse
        zeilen.append(["Decke", f"{mass_text(b)} × {mass_text(t)}" if rt.raum.ist_rechteck else "",
                       f"{m2(v.decke_cm2):.2f}", "", ""])
    return spalten, zeilen


def _verputz_notizen(rt: Raumtechnik) -> list[str]:
    v = rt.verputz
    grund = {"neu": "auf neuen Wänden und Zumauerungen", "alle": "auf allen Wandflächen", "keiner": ""}[v.grundputz]
    notizen = [f"Deckputz Wand: {v.wand}, {m2(v.deckputz_cm2 + v.leibung_cm2):.2f} m²." if v.wand
               else "Wände ohne Deckputz."]
    if v.decke:
        notizen.append(f"Decke: {v.decke}, {m2(v.decke_cm2):.2f} m².")
    if grund:
        notizen.append(f"Grundputz {grund}, auch unter Platten: {m2(v.grundputz_cm2):.2f} m².")
    notizen.append("Flächen netto: Öffnungen abgezogen, Flächen hinter Apparaten und Möbeln nicht. "
                   "Zustand des Untergrunds am Bau prüfen.")
    return notizen


# --- Legende, Tabelle, Blatt ----------------------------------------------

def _legende(blatt: Blatt, eintraege: list[tuple[str, str, str]], notizen: list[str], angenommen: list[str]) -> None:
    """eintraege: (Art, Farbe, Text) mit Art flaeche | schraffur | punkt. Darunter Notizen und Annahmen."""
    ax = blatt.papier
    x, y = 25.0, 50.0
    ax.text(x, y + 7, "Legende", ha="left", va="bottom", fontsize=7, fontweight="bold", color=TEXT)
    for art, farbe, text in eintraege:
        if art in ("punkt", "start"):
            start = art == "start"
            ax.add_patch(Circle((x + 2, y + 2), 1.7, facecolor="white" if start else farbe, edgecolor=farbe,
                                linewidth=0.5))
            if start:
                linie(ax, (x + 0.3, y + 2), (x + 3.7, y + 2), color=farbe, linewidth=PT_FEIN)
                linie(ax, (x + 2, y + 0.3), (x + 2, y + 3.7), color=farbe, linewidth=PT_FEIN)
            breite = 4.0
        else:
            ax.add_patch(Rectangle((x, y), 8, 4, facecolor="none" if art == "schraffur" else farbe,
                                   edgecolor=farbe if art == "schraffur" else TEXT, linewidth=PT_FEIN,
                                   hatch="////" if art == "schraffur" else None))
            breite = 8.0
        ax.text(x + breite + 1.5, y + 2, text, ha="left", va="center", fontsize=6.5, color=TEXT)
        x += breite + 1.5 + len(text) * 1.12 + 4
    zeilen = [z for n in notizen for z in textwrap.wrap(n, 74)]
    if angenommen:
        zeilen.append("Angenommen, nicht gemessen:")
        platz = max(1, 12 - len(zeilen))   # 12 Zeilen haben über dem Rahmen Platz
        if len(angenommen) > platz:
            platz -= 1
        zeilen += [textwrap.shorten(f"– {a}", 74, placeholder=" …") for a in angenommen[:platz]]
        if len(angenommen) > platz:
            zeilen.append(f"– und {len(angenommen) - platz} weitere (siehe Rückmeldung)")
    ax.text(25.0, y - 3.5, "\n".join(zeilen[:12]), ha="left", va="top", fontsize=5.5, color=GRAU, linespacing=1.4)


def _tabelle(blatt: Blatt, spalten, zeilen: list[list[str]], x: float = 98.0, y: float = 46.5,
             platz: float = 34.0) -> None:
    """Rechts neben den Notizen, bis zum Plankopf (x 98 bis 228 mm). Viele Zeilen: kleinere Schrift."""
    if not zeilen:
        return
    ax = blatt.papier
    if len(zeilen) > 20:
        zeilen = zeilen[:19] + [["", "", f"und {len(zeilen) - 19} weitere: siehe Mengenliste (JSON)"]
                                + [""] * (len(spalten) - 3)]
    schritt = min(2.8, platz / (len(zeilen) + 1))
    pt = max(3.4, 5.5 * schritt / 2.8)
    for titel_, dx, ha in spalten:
        ax.text(x + dx, y, titel_, ha=ha, va="top", fontsize=pt, fontweight="bold", color=TEXT)
    linie(ax, (x, y - schritt + 0.35), (228.0, y - schritt + 0.35), color=LINIE, linewidth=0.25)
    for i, zeile in enumerate(zeilen, 1):
        for (_, dx, ha), wert in zip(spalten, zeile):
            ax.text(x + dx, y - i * schritt, wert, ha=ha, va="top", fontsize=pt, color=TEXT)


WAENDE = [("flaeche", FUELLUNG["bestand"], "Wand Bestand"), ("flaeche", FUELLUNG["neu"], "Wand neu")]


def raum_blaetter(plan: Plan, t: Technik, rt: Raumtechnik, art: str, entwurf: bool, nummer: int = 1):
    """Die Blätter eines Plans für einen Raum: (Blatt, Massstab, Blatt-Nr. im Raum, Anzahl).
    `nummer`: laufende Nummer des ersten Blatts in der Plan-Nr. (B-002-F1, -F2, …)."""
    medien = t.katalog["medien"]
    if art == "fliesen":
        zeichnungen, tabelle, notizen = _fliesen(rt), _fliesen_tabelle, _fliesen_notizen(rt)
        eintraege = [*WAENDE, ("flaeche", PLATTE_GANZ, "Platte ganz"), ("flaeche", PLATTE_SCHNITT, "geschnitten"),
                     ("start", FUELLUNG["neu"], "Start, Achse")]
    elif art == "installation":
        zeichnungen, tabelle = _installation(rt, medien), _installation_tabelle
        notizen = ["Kreis: an der Wand, Quadrat: im Boden, Raute: an der Decke. Gefüllt: neu. Höhen ab fertigem "
                   "Boden, «ab links» ab der linken Ecke der Wandfläche (so wie man davorsteht).",
                   "* Richtmass aus dem Apparat: massgebend sind das Datenblatt und die Angaben von Sanitär, "
                   "Elektriker und Küchenbauer. Leitungsführung und Dimensionen bestimmt die Fachperson."]
        gebraucht = {p.medium for p in rt.punkte}
        eintraege = [("punkt", m["farbe"], m["name"]) for k, m in medien.items() if k in gebraucht]
    else:
        zeichnungen, tabelle, notizen = _verputz(rt), _verputz_tabelle, _verputz_notizen(rt)
        eintraege = [*WAENDE, ("flaeche", DECKPUTZ, "Deckputz"), ("schraffur", FUELLUNG["neu"], "Grundputz"),
                     ("flaeche", PLATTEN_GRAU, "Platten")]
    m = massstab_waehlen(zeichnungen, WUNSCH[art], rt.name)
    seiten = verteilen(zeichnungen, m)
    for n, zeilen in enumerate(seiten, 1):
        blatt = Blatt()
        _setzen(blatt, zeilen, m)
        teil = f" ({n}/{len(seiten)})" if len(seiten) > 1 else ""
        plankopf(blatt, plan, f"{rt.name} – {TITEL[art]}{teil}",
                 f"{plan.projekt.plannummer}-{KURZ[art]}{nummer + n - 1}", f"1:{m}", entwurf)
        _legende(blatt, eintraege, notizen, [*plan.angenommen, *t.angenommen])
        _tabelle(blatt, *tabelle(rt, [z.flaeche for zeile in zeilen for z in zeile]))
        yield blatt, m, n, len(seiten)


def technik_pdf(plan: Plan, t: Technik, ziel: Path, plaene: tuple[str, ...] = technik.PLAENE,
                entwurf: bool = False, vorschau: Path | None = None) -> list[Erzeugt]:
    """Alle Blätter in eine PDF: erst alle Plattenpläne, dann Installation, dann Verputz."""
    schrift_setzen(plan)
    erzeugt = []
    with PdfPages(ziel, metadata={"Title": f"{plan.projekt.name} – Technische Pläne",
                                  "Author": plan.firma.get("name", ""),
                                  "Subject": plan.projekt.plannummer}) as pdf:
        for art in (a for a in technik.PLAENE if a in plaene):
            nummer = 1
            for rt in t.raeume:
                if art not in rt.plaene():
                    continue
                for blatt, m, n, anzahl in raum_blaetter(plan, t, rt, art, entwurf, nummer):
                    teil = f" ({n}/{anzahl})" if anzahl > 1 else ""
                    info = Erzeugt(f"{art}{nummer}", f"{TITEL[art]} {rt.name}{teil}", f"1:{m}")
                    pdf.savefig(blatt.fig)
                    if vorschau is not None:
                        blatt.fig.savefig(vorschau.with_name(f"{vorschau.stem}_{info.kurz}.png"), dpi=110)
                    plt.close(blatt.fig)
                    erzeugt.append(info)
                    nummer += 1
    return erzeugt
