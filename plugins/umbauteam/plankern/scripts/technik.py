"""Technische Pläne rechnen: Wandflächen eines Raums, Plattenspiegel, Anschlusspunkte, Verputz.

Liest den Block "technik" aus plan.json (Aufbau: technik.md) und rechnet daraus, was
technikblaetter.py zeichnet und was in der Mengenliste steht. Hier wird nicht gezeichnet.

Alles gilt für den Zustand NACH dem Umbau: Abbruchwände und ihre Öffnungen gibt es nicht
mehr, zugemauerte Öffnungen sind Wand, Apparate mit Status abbruch sind weg.

Eine Wandfläche ist eine Kante der lichten Raumfläche, von innen gesehen: u läuft von links
nach rechts (so wie man davorsteht), z ab fertigem Boden nach oben, beides in cm. Sie heisst
nach der Blickrichtung wie auf dem Raumblatt: A schaut zur Planseite oben, B nach rechts,
C nach unten, D nach links. Hat ein Raum in einer Richtung mehrere Flächen (Nische, Vorwand,
L-Form), heissen sie von links nach rechts A1, A2, …
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field

from shapely import affinity
from shapely.geometry import LineString, Point, Polygon, box
from shapely.geometry.polygon import orient
from shapely.prepared import prep

import geometrie
from modell import SKILL, Fehlerhaft, Geschoss, Objekt, Plan, _Pruefer, mass_text

PLAENE = ("fliesen", "installation", "verputz")
RICHTUNGEN = {"A": (0.0, 1.0), "B": (1.0, 0.0), "C": (0.0, -1.0), "D": (-1.0, 0.0)}  # Blickrichtung
VERBAENDE = {"kreuz": 1, "halb": 2, "drittel": 3}   # Reihen bis sich der Versatz wiederholt
START_U, START_V = ("links", "mitte", "rechts"), ("unten", "mitte", "oben")
GRUNDPUTZ = ("neu", "alle", "keiner")
LAGEN = ("wand", "boden", "decke")
AUSSPAREN = ("badewanne", "dusche")   # Standard: darunter liegen keine Bodenplatten
FEST_AM_BODEN = ("kueche", "unterschrank", "hochschrank", "schrank", "waschturm", "badewanne", "dusche")
MAX_PLATTEN = 60_000                  # mehr ist ein Einheitenfehler (mm statt cm)
KLEINER_ANSCHNITT = 4.0               # cm: schmalere Randstücke brechen und sehen schlecht aus
OBJEKTNAMEN = {"wc": "WC", "lavabo": "Lavabo", "dusche": "Dusche", "badewanne": "Wanne",
               "waschturm": "WM/TU", "kueche": "Küche", "unterschrank": "US", "hochschrank": "HS",
               "oberschrank": "OS", "schrank": "Schrank"}
EINBAUNAMEN = {"spuele": "Spüle", "kochfeld": "Kochfeld", "backofen": "Backofen", "steamer": "Steamer",
               "geschirrspueler": "Geschirrspüler", "kuehlschrank": "Kühlschrank",
               "dampfabzug": "Dampfabzug", "muldenlueftung": "Kochfeld mit Abzug"}


def katalog_laden() -> dict:
    """Richtmasse der Anschlüsse (anschluesse.json): Medien, Punktarten, Anschlüsse je Apparat."""
    return json.loads((SKILL / "anschluesse.json").read_text(encoding="utf-8"))


def m2(cm2: float) -> float:
    return round(cm2 / 10_000, 2)


# --- Wandflächen ----------------------------------------------------------

@dataclass
class Ausschnitt:
    """Eine Öffnung in einer Wandfläche, in (u, z)."""
    id: str
    typ: str
    status: str
    u0: float
    u1: float
    z0: float
    z1: float

    @property
    def rechteck(self) -> Polygon:
        return box(self.u0, self.z0, self.u1, self.z1)


@dataclass
class Wandflaeche:
    name: str
    richtung: str                      # A–D
    links: tuple[float, float]         # im Grundriss, links wie man davorsteht
    rechts: tuple[float, float]
    hoehe: float                       # ab Boden: Raumhöhe, bei einer halbhohen Wand deren Höhe
    vorwand: float = 0.0               # Höhe einer Vorwand; darüber liegt die Wand um `ruecksprung` zurück
    ruecksprung: float = 0.0
    status: str = "bestand"            # der Wand dahinter (in der Mitte der Fläche)
    oeffnungen: list[Ausschnitt] = field(default_factory=list)
    neu: object = geometrie.LEER       # (u, z): neue Wand und Zumauerungen (Untergrund für Grundputz)

    @property
    def laenge(self) -> float:
        return math.dist(self.links, self.rechts)

    @property
    def entlang(self) -> tuple[float, float]:
        l = self.laenge
        return ((self.rechts[0] - self.links[0]) / l, (self.rechts[1] - self.links[1]) / l)

    @property
    def normale(self) -> tuple[float, float]:
        """Vom Raum zur Wand."""
        ex, ey = self.entlang
        return (-ey, ex)

    def u(self, x: float, y: float) -> float:
        ex, ey = self.entlang
        return (x - self.links[0]) * ex + (y - self.links[1]) * ey

    def vor_der_wand(self, x: float, y: float) -> float:
        """Abstand eines Punkts von der Wandfläche, positiv im Raum."""
        nx, ny = self.normale
        return -((x - self.links[0]) * nx + (y - self.links[1]) * ny)

    def punkt(self, u: float, vor: float = 0.0) -> tuple[float, float]:
        ex, ey = self.entlang
        nx, ny = self.normale
        return (self.links[0] + ex * u - nx * vor, self.links[1] + ey * u - ny * vor)

    @property
    def kante(self) -> LineString:
        return LineString([self.links, self.rechts])

    @property
    def wand(self):
        """Die Fläche ohne Öffnungen, in (u, z)."""
        return box(0, 0, self.laenge, self.hoehe).difference(
            geometrie.vereinigen(o.rechteck for o in self.oeffnungen))


def _strecken(geom) -> list[LineString]:
    if geom.is_empty:
        return []
    return [geom] if isinstance(geom, LineString) else [g for g in getattr(geom, "geoms", [])
                                                          if isinstance(g, LineString)]


def nachher(g: Geschoss) -> Geschoss:
    """Das Geschoss nach dem Umbau: ohne Abbruchwände und ihre Öffnungen, ohne abgebrochene Einrichtung.
    Zugemauerte Öffnungen bleiben (Status abbruch in bleibender Wand), damit die Füllung als neu gilt."""
    return Geschoss(id=g.id, name=g.name, kote=g.kote, raumhoehe=g.raumhoehe, deckenstaerke=g.deckenstaerke,
                    waende=[w for w in g.waende if w.status != "abbruch"],
                    oeffnungen=[o for o in g.oeffnungen if o.wand.status != "abbruch"],
                    raeume=[r for r in g.raeume if r.zustand != "bestand"],
                    objekte=[b for b in g.objekte if b.status != "abbruch"])


def wandflaechen(g: Geschoss, raum: geometrie.Raumflaeche) -> list[Wandflaeche]:
    """Alle Wandflächen eines Raums nach dem Umbau, benannt und von links nach rechts geordnet."""
    n = nachher(g)
    hoch = geometrie.vereinigen(geometrie.wand_polygon(w) for w in n.waende if w.hoehe >= g.raumhoehe - 1)
    niedrig = [w for w in n.waende if w.hoehe < g.raumhoehe - 1]
    niedrig_alle = geometrie.vereinigen(geometrie.wand_polygon(w) for w in niedrig)
    bestand = geometrie.vereinigen(geometrie.wand_polygon(w) for w in n.waende if w.status == "bestand")
    ecken = list(orient(raum.flaeche.simplify(0.05), 1.0).exterior.coords)[:-1]
    flaechen = []
    for p, q in zip(ecken, ecken[1:] + ecken[:1]):   # gegen den Uhrzeigersinn: Raum links, Wand rechts
        if math.dist(p, q) < 1:
            continue
        f = Wandflaeche(name="", richtung="", links=q, rechts=p, hoehe=g.raumhoehe)
        nx, ny = f.normale
        f.richtung = max(RICHTUNGEN, key=lambda k: nx * RICHTUNGEN[k][0] + ny * RICHTUNGEN[k][1])
        mitte = f.punkt(f.laenge / 2)

        def dahinter(d: float) -> Point:
            return Point(mitte[0] + nx * d, mitte[1] + ny * d)

        if not hoch.contains(dahinter(0.5)):
            vor = [w for w in niedrig if geometrie.wand_polygon(w).contains(dahinter(0.5))]
            if vor:   # halbhohe Wand: Vorwand vor einer hohen Wand, oder frei stehend bzw. Seite der Vorwand
                teile = _strecken(niedrig_alle.intersection(LineString([mitte, dahinter(200).coords[0]])))
                tiefe = max((Point(mitte).distance(Point(c)) for t in teile if Point(mitte).distance(t) < 1
                             for c in t.coords), default=0.0)
                if hoch.contains(dahinter(tiefe + 0.5)):
                    f.vorwand, f.ruecksprung = min(w.hoehe for w in vor), tiefe
                else:
                    f.hoehe = min(w.hoehe for w in vor)
        f.status = "bestand" if bestand.contains(dahinter(0.5)) else "neu"

        neu = []
        for w in n.waende:
            if w.status != "neu":
                continue
            rest = geometrie.wand_polygon(w).difference(bestand).buffer(0.5)
            for s in _strecken(rest.intersection(f.kante)):
                ua, ub = sorted(f.u(*c) for c in (s.coords[0], s.coords[-1]))
                if ub - ua > 0.5:
                    neu.append(box(max(ua, 0), 0, min(ub, f.laenge), min(w.hoehe, f.hoehe)))
        ex, ey = f.entlang
        for o in n.oeffnungen:
            w = o.wand
            if abs(w.richtung[0] * ex + w.richtung[1] * ey) < 0.99:
                continue
            if geometrie.oeffnung_polygon(o, zugabe=0).distance(f.kante) > f.ruecksprung + 1:
                continue
            ua, ub = sorted((f.u(*w.punkt(o.abstand)), f.u(*w.punkt(o.abstand + o.breite))))
            ua, ub = max(ua, 0.0), min(ub, f.laenge)
            z0, z1 = o.bruestung, min(o.bruestung + o.hoehe, f.hoehe)
            if ub - ua < 1 or z1 - z0 < 1:
                continue
            if o.wird_zugemauert:
                neu.append(box(ua, z0, ub, z1))
            elif o.status != "abbruch":
                f.oeffnungen.append(Ausschnitt(o.id, o.typ, o.status, ua, ub, z0, z1))
        f.oeffnungen.sort(key=lambda a: a.u0)
        f.neu = geometrie.vereinigen(neu)
        flaechen.append(f)

    ergebnis = []
    for buchstabe, (bx, by) in RICHTUNGEN.items():
        gruppe = [f for f in flaechen if f.richtung == buchstabe]
        rechts = (by, -bx)   # nach rechts, wenn man in Blickrichtung schaut
        gruppe.sort(key=lambda f: (round(f.links[0] * rechts[0] + f.links[1] * rechts[1], 1),
                                   -round(f.links[0] * bx + f.links[1] * by, 1)))
        for i, f in enumerate(gruppe, 1):
            f.name = buchstabe if len(gruppe) == 1 else f"{buchstabe}{i}"
            ergebnis.append(f)
    return ergebnis


@dataclass
class Ablage:
    """Oberseite einer halbhohen Wand (Vorwand, Trennwand)."""
    wand: str
    laenge: float
    tiefe: float
    hoehe: float

    @property
    def cm2(self) -> float:
        return self.laenge * self.tiefe


def ablagen(g: Geschoss, raum: geometrie.Raumflaeche) -> list[Ablage]:
    n = nachher(g)
    hoch = geometrie.vereinigen(geometrie.wand_polygon(w) for w in n.waende if w.hoehe >= g.raumhoehe - 1)
    ergebnis = []
    for w in n.waende:
        if w.hoehe >= g.raumhoehe - 1:
            continue
        oben = geometrie.wand_polygon(w).difference(hoch)
        if oben.is_empty or oben.distance(raum.flaeche) > 1 or oben.area < 25:
            continue
        ergebnis.append(Ablage(wand=w.id, laenge=oben.area / w.dicke, tiefe=w.dicke, hoehe=w.hoehe))
    return ergebnis


@dataclass
class Anliegend:
    """Ein Objekt im Raum und die Wandfläche, an der seine Rückseite steht (None: frei im Raum)."""
    objekt: Objekt
    flaeche: Wandflaeche | None
    u: float   # Achse des Objekts auf der Wandfläche


def anliegend(b: Objekt, flaechen: list[Wandflaeche]) -> Anliegend:
    a = math.radians(b.rotation)
    hinten = (math.sin(a), -math.cos(a))
    rx, ry = b.position[0] + hinten[0] * b.tiefe / 2, b.position[1] + hinten[1] * b.tiefe / 2
    beste, abstand = None, 15.0   # cm: weiter weg steht das Objekt frei
    for f in flaechen:
        if f.normale[0] * hinten[0] + f.normale[1] * hinten[1] < 0.9:
            continue
        d = abs(f.vor_der_wand(rx, ry))
        if d <= abstand and -1 <= f.u(rx, ry) <= f.laenge + 1:
            beste, abstand = f, d
    return Anliegend(b, beste, beste.u(rx, ry) if beste else 0.0)


# --- Platten --------------------------------------------------------------

@dataclass
class Plattenart:
    breite: float          # wie verlegt: waagrecht (Boden: in x) …
    hoehe: float           # … und senkrecht (Boden: in y)
    fuge: float
    verband: str
    start: tuple[str, str]
    bezeichnung: str
    reserve: float         # Prozent Zuschlag für die Bestellmenge
    winkel: float = 0.0    # nur Boden: Raster gedreht (45 = diagonal)

    @property
    def text(self) -> str:
        verband = {"kreuz": "Kreuzfuge", "halb": "Halbverband", "drittel": "Drittelverband"}[self.verband]
        diagonal = f", {self.winkel:g}° gedreht" if self.winkel else ""
        return (f"{self.breite:g} × {self.hoehe:g} cm, Fuge {self.fuge * 10:g} mm, {verband}{diagonal}"
                + (f", {self.bezeichnung}" if self.bezeichnung else ""))


def randstuecke(o: float, a0: float, a1: float, platte: float, fuge: float) -> tuple[float, float]:
    """Breite des ersten und letzten Stücks zwischen a0 und a1, wenn bei o eine Platte beginnt."""
    modul = platte + fuge
    erstes = platte - (a0 - o) % modul     # Rest der Platte, die a0 überdeckt
    if erstes < 0.05:                      # a0 liegt in der Fuge: es folgt eine ganze Platte
        erstes = platte
    letztes = min((a1 - o) % modul, platte)
    if letztes < 0.05:
        letztes = platte
    return min(erstes, a1 - a0), min(letztes, a1 - a0)


def ursprung(start: str, a0: float, a1: float, platte: float, fuge: float) -> float:
    """Wo eine Platte beginnt. links/unten: ganze Platte bei a0; rechts/oben: ganze Platte bei a1;
    mitte: Fuge oder Platte in der Mitte, je nachdem, was die grösseren (gleichen) Randstücke gibt."""
    if start in ("links", "unten"):
        return a0
    if start in ("rechts", "oben"):
        return a1 - platte
    mitte = (a0 + a1) / 2
    fuge_mittig, platte_mittig = mitte + fuge / 2, mitte - platte / 2
    return max((fuge_mittig, platte_mittig), key=lambda o: round(randstuecke(o, a0, a1, platte, fuge)[0], 2))


@dataclass
class Spiegel:
    """Ein verlegtes Plattenraster auf einer Fläche."""
    art: Plattenart
    region: object                 # was belegt wird
    ganze_teile: list[Polygon] = field(default_factory=list)
    schnitt_teile: list[Polygon] = field(default_factory=list)
    rand: tuple[float, float, float, float] = (0, 0, 0, 0)   # links, rechts, unten, oben (Grundreihe)
    kleinstes: float = 0.0         # schmalstes geschnittenes Stück
    startpunkt: tuple[float, float] = (0, 0)
    rahmen: tuple[float, float, float, float] = (0, 0, 0, 0)

    @property
    def ganze(self) -> int:
        return len(self.ganze_teile)

    @property
    def geschnittene(self) -> int:
        return len(self.schnitt_teile)

    @property
    def stueck(self) -> int:
        return self.ganze + self.geschnittene

    @property
    def cm2(self) -> float:
        return self.region.area


def _polygone(geom) -> list[Polygon]:
    if isinstance(geom, Polygon):
        return [] if geom.is_empty else [geom]
    return [p for g in getattr(geom, "geoms", []) for p in _polygone(g)]


def spiegel(region, art: Plattenart, rahmen: tuple[float, float, float, float] | None = None) -> Spiegel:
    """Legt das Raster über `region`. `rahmen` (x0, y0, x1, y1) ist die Fläche, auf die sich der Start
    bezieht (der ganze Raum, auch wenn eine Wanne ausgespart ist); Standard: die Grenzen der Region.
    Jede Platte, die die Region berührt, zählt als ein Stück: ganz oder geschnitten (Reststücke werden
    nicht weiterverwendet, das gibt die sichere Menge)."""
    x0, y0, x1, y1 = rahmen or region.bounds
    mitte = ((x0 + x1) / 2, (y0 + y1) / 2)
    gedreht = affinity.rotate(region, -art.winkel, origin=mitte) if art.winkel else region
    if art.winkel:
        x0, y0, x1, y1 = affinity.rotate(box(x0, y0, x1, y1), -art.winkel, origin=mitte).bounds
    b, h = art.breite, art.hoehe
    mu, mv = b + art.fuge, h + art.fuge
    ou = ursprung(art.start[0], x0, x1, b, art.fuge)
    ov = ursprung(art.start[1], y0, y1, h, art.fuge)
    if ((x1 - x0) / mu + 2) * ((y1 - y0) / mv + 2) > MAX_PLATTEN:
        raise Fehlerhaft([f"Platten {b:g} × {h:g} cm auf {(x1 - x0) / 100:.1f} × {(y1 - y0) / 100:.1f} m: "
                          f"mehr als {MAX_PLATTEN} Stück. Plattenmass in cm angeben (30 × 60, nicht 300 × 600)."])
    s = Spiegel(art=art, region=region, rahmen=(x0, y0, x1, y1))
    s.rand = (*randstuecke(ou, x0, x1, b, art.fuge), *randstuecke(ov, y0, y1, h, art.fuge))
    s.startpunkt = tuple({"links": a0, "unten": a0, "rechts": a1, "oben": a1}.get(wo, (a0 + a1) / 2)
                         for wo, a0, a1 in ((art.start[0], x0, x1), (art.start[1], y0, y1)))
    if art.winkel:
        s.startpunkt = affinity.rotate(Point(s.startpunkt), art.winkel, origin=mitte).coords[0]
    schnell = prep(gedreht)
    gx0, gy0, gx1, gy1 = gedreht.bounds
    reihen = VERBAENDE[art.verband]
    kleinstes = []
    for j in range(math.floor((gy0 - ov) / mv), math.ceil((gy1 - ov) / mv) + 1):
        versatz = (j % reihen) * mu / reihen
        for i in range(math.floor((gx0 - ou - versatz) / mu), math.ceil((gx1 - ou - versatz) / mu) + 1):
            platte = box(ou + versatz + i * mu, ov + j * mv, ou + versatz + i * mu + b, ov + j * mv + h)
            if not schnell.intersects(platte):
                continue
            teil = gedreht.intersection(platte)
            tx0, ty0, tx1, ty1 = teil.bounds if not teil.is_empty else (0, 0, 0, 0)
            if teil.area < 0.25 or min(tx1 - tx0, ty1 - ty0) < 0.1:
                continue
            ganz = teil.area >= b * h * 0.999
            if not ganz:
                kleinstes.append(min(tx1 - tx0, ty1 - ty0))
            if art.winkel:
                teil = affinity.rotate(teil, art.winkel, origin=mitte)
            (s.ganze_teile if ganz else s.schnitt_teile).extend(_polygone(teil)[:1] if ganz else [teil])
    s.kleinstes = min(kleinstes, default=0.0)
    return s


def bestellmenge(stueck: int, reserve: float) -> int:
    return math.ceil(stueck * (1 + reserve / 100) - 1e-9)


@dataclass
class Bodenbelag:
    art: Plattenart
    spiegel: Spiegel
    ausgespart: list[Objekt]
    sockel: float            # Höhe des Plattensockels in cm (0: keiner)
    sockel_cm: float = 0.0   # Laufmeter-Summe in cm

    @property
    def bestellen(self) -> int:
        return bestellmenge(self.spiegel.stueck, self.art.reserve)


@dataclass
class Wandbelag:
    art: Plattenart
    spiegel: dict[str, Spiegel]                        # Name der Wandfläche → Raster in (u, z)
    ablagen: list[tuple[Ablage, Spiegel]] = field(default_factory=list)
    leibung: float = 0.0                               # Tiefe geplättelter Fensterleibungen in cm
    leibung_cm2: float = 0.0

    @property
    def cm2(self) -> float:
        return (sum(s.cm2 for s in self.spiegel.values()) + sum(s.cm2 for _, s in self.ablagen)
                + self.leibung_cm2)

    @property
    def stueck(self) -> int:
        leibung = math.ceil(self.leibung_cm2 / (self.art.breite * self.art.hoehe) - 1e-9)
        return sum(s.stueck for s in self.spiegel.values()) + sum(s.stueck for _, s in self.ablagen) + leibung

    @property
    def bestellen(self) -> int:
        return bestellmenge(self.stueck, self.art.reserve)


# --- Anschlusspunkte ------------------------------------------------------

@dataclass
class Punkt:
    nr: int
    typ: str
    medium: str
    name: str                     # «Lavabo Kaltwasser», «Steckdose»
    lage: str                     # wand | boden | decke
    position: tuple[float, float]  # im Grundriss
    status: str
    zusatz: str = ""
    flaeche: str = ""             # Name der Wandfläche (lage wand)
    u: float = 0.0                # Achse ab links
    hoehe: float = 0.0            # ab fertigem Boden
    automatisch: bool = False     # aus dem Apparat abgeleitet (Richtmass aus anschluesse.json)


# --- Verputz --------------------------------------------------------------

@dataclass
class Verputzflaeche:
    flaeche: Wandflaeche
    deckputz: object    # (u, z)
    grundputz: object
    platten: object


@dataclass
class Verputz:
    wand: str           # Art des Deckputzes an den Wänden («Abrieb 1 mm»); leer: keiner
    decke: str
    grundputz: str      # neu | alle | keiner
    leibung: float
    flaechen: list[Verputzflaeche] = field(default_factory=list)
    decke_cm2: float = 0.0
    leibung_cm2: float = 0.0

    @property
    def deckputz_cm2(self) -> float:
        return sum(v.deckputz.area for v in self.flaechen)

    @property
    def grundputz_cm2(self) -> float:
        return sum(v.grundputz.area for v in self.flaechen)


# --- Ein Raum, alle Räume -------------------------------------------------

@dataclass
class Raumtechnik:
    geschoss: Geschoss
    raum: geometrie.Raumflaeche
    flaechen: list[Wandflaeche]
    ablagen: list[Ablage]
    objekte: list[Anliegend]
    boden: Bodenbelag | None = None
    wand: Wandbelag | None = None
    punkte: list[Punkt] = field(default_factory=list)
    verputz: Verputz | None = None

    @property
    def name(self) -> str:
        return self.raum.name or "Raum"

    def flaeche(self, name: str) -> Wandflaeche | None:
        return next((f for f in self.flaechen if f.name == name), None)

    def plaene(self) -> list[str]:
        return [p for p, da in (("fliesen", self.boden or self.wand), ("installation", self.punkte),
                                ("verputz", self.verputz)) if da]


@dataclass
class Technik:
    raeume: list[Raumtechnik]
    angenommen: list[str]
    warnungen: list[str]
    katalog: dict


def _plattenart(pr: _Pruefer, d: dict, pfad: str, boden: bool) -> Plattenart | None:
    platte = d.get("platte")
    if (not isinstance(platte, list) or len(platte) != 2
            or not all(isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 for v in platte)):
        pr.maengel.append(f"{pfad}.platte muss [Breite, Höhe] in cm sein, so wie die Platte liegt, ist {platte!r}")
        return None
    fuge = pr.zahl(d, "fuge", pfad, standard=0.3 if boden else 0.2, positiv=False)
    if fuge > 2:
        pr.maengel.append(f"{pfad}.fuge ist in cm (3 mm = 0.3), ist {fuge:g}")
    standard = ("mitte", "mitte") if boden else ("mitte", "unten")
    roh = d.get("start", "mitte")
    start = None
    if isinstance(roh, str):
        if roh == "mitte":
            start = standard
        elif roh in START_U:
            start = (roh, standard[1])
        elif roh in START_V:
            start = (standard[0], roh)
    elif isinstance(roh, list) and len(roh) == 2 and roh[0] in START_U and roh[1] in START_V:
        start = (roh[0], roh[1])
    if start is None:
        pr.maengel.append(f"{pfad}.start muss mitte, links, rechts, unten, oben oder [waagrecht, senkrecht] "
                          f"sein, z. B. [\"links\", \"unten\"]; ist {roh!r}")
        start = standard
    reserve = pr.zahl(d, "reserve", pfad, standard=10, positiv=False)
    if reserve > 50:
        pr.maengel.append(f"{pfad}.reserve ist in Prozent (Standard 10), ist {reserve:g}")
    return Plattenart(
        breite=float(platte[0]), hoehe=float(platte[1]), fuge=fuge,
        verband=pr.auswahl(d, "verband", pfad, tuple(VERBAENDE), standard="kreuz"), start=start,
        bezeichnung=pr.text(d, "bezeichnung", pfad, pflicht=False), reserve=reserve,
        winkel=pr.zahl(d, "winkel", pfad, standard=0, minimum=None, positiv=False) if boden else 0.0)


def _boden(pr: _Pruefer, d: dict, pfad: str, rt: Raumtechnik, warnungen: list[str]) -> Bodenbelag | None:
    art = _plattenart(pr, d, pfad, boden=True)
    aussparen = pr.liste(d, "aussparen", pfad) if "aussparen" in d else list(AUSSPAREN)
    sockel = pr.zahl(d, "sockel", pfad, standard=0, positiv=False)
    if art is None:
        return None
    ausgespart = [a.objekt for a in rt.objekte if a.objekt.typ in aussparen]
    region = rt.raum.flaeche.difference(geometrie.vereinigen(geometrie.objekt_polygon(b) for b in ausgespart))
    belag = Bodenbelag(art=art, spiegel=spiegel(region, art, rt.raum.flaeche.bounds), ausgespart=ausgespart,
                       sockel=sockel)
    _anschnitt_warnen(belag.spiegel, f"{rt.name} Boden", warnungen)
    return belag


def _anschnitt_warnen(s: Spiegel, wo: str, warnungen: list[str]) -> None:
    if s.schnitt_teile and s.kleinstes < KLEINER_ANSCHNITT and min(s.art.breite, s.art.hoehe) > 2 * KLEINER_ANSCHNITT:
        warnungen.append(f"{wo}: schmalster Anschnitt nur {s.kleinstes:.1f} cm. Start ändern "
                         f"(start: mitte, links, rechts, unten, oben) oder so lassen und der Person sagen.")


def _wand(pr: _Pruefer, d: dict, pfad: str, rt: Raumtechnik, warnungen: list[str]) -> Wandbelag | None:
    art = _plattenart(pr, d, pfad, boden=False)
    von = pr.zahl(d, "von", pfad, standard=0, positiv=False)
    bis = pr.zahl(d, "bis", pfad) if d.get("bis") is not None else None
    leibung = pr.zahl(d, "leibung", pfad, standard=0, positiv=False)
    je_flaeche = d.get("flaechen", {})
    if not isinstance(je_flaeche, dict):
        pr.maengel.append(f"{pfad}.flaechen muss ein Objekt sein: Name der Wandfläche → false oder "
                          f"{{\"von\": …, \"bis\": …, \"start\": …}}")
        je_flaeche = {}
    namen = [f.name for f in rt.flaechen]
    for name in je_flaeche:
        if name not in namen:
            pr.maengel.append(f"{pfad}.flaechen: Wandfläche {name!r} gibt es in {rt.name} nicht "
                              f"(vorhanden: {', '.join(namen)})")
    if art is None:
        return None
    belag = Wandbelag(art=art, spiegel={}, leibung=leibung)
    for f in rt.flaechen:
        eigen = je_flaeche.get(f.name, {})
        if eigen is False:
            continue
        if not isinstance(eigen, dict):
            pr.maengel.append(f"{pfad}.flaechen.{f.name} muss false oder ein Objekt sein, ist {eigen!r}")
            continue
        fp = f"{pfad}.flaechen.{f.name}"
        f_von = pr.zahl(eigen, "von", fp, standard=von, positiv=False)
        f_bis = min(pr.zahl(eigen, "bis", fp) if eigen.get("bis") is not None else (bis or f.hoehe), f.hoehe)
        if f_bis - f_von < 1:
            continue
        f_art = art
        if "start" in eigen:
            f_art = _plattenart(pr, {**d, "start": eigen["start"]}, fp, boden=False) or art
        region = box(0, f_von, f.laenge, f_bis).difference(
            geometrie.vereinigen(o.rechteck for o in f.oeffnungen))
        if region.area < 1:
            continue
        s = spiegel(region, f_art, (0, f_von, f.laenge, f_bis))
        belag.spiegel[f.name] = s
        _anschnitt_warnen(s, f"{rt.name} Wand {f.name}", warnungen)
        if leibung:   # Fensterleibungen im Plattenbereich: beide Seiten und die Bank
            for o in (o for o in f.oeffnungen if o.typ == "fenster"):
                hoch = max(0.0, min(o.z1, f_bis) - max(o.z0, f_von))
                if hoch > 0:
                    belag.leibung_cm2 += (2 * hoch + (o.u1 - o.u0 if o.z0 >= f_von else 0)) * leibung
    if d.get("ablage", True) and von < 1:
        for a in rt.ablagen:
            if bis is None or a.hoehe <= bis:
                ab_art = Plattenart(art.breite, art.hoehe, art.fuge, "kreuz", ("links", "unten"),
                                    art.bezeichnung, art.reserve)
                belag.ablagen.append((a, spiegel(box(0, 0, a.laenge, a.tiefe), ab_art)))
    if not belag.spiegel:
        warnungen.append(f"{rt.name}: Wandplatten angegeben, aber keine Wandfläche wird belegt (von/bis prüfen)")
    return belag


def _punkte(pr: _Pruefer, e: dict, pfad: str, rt: Raumtechnik, katalog: dict, warnungen: list[str]) -> list[Punkt]:
    arten, medien = katalog.get("punkte", {}), katalog.get("medien", {})
    punkte: list[Punkt] = []

    def neu(typ: str, wo: str, **kw) -> Punkt | None:
        art = arten.get(typ)
        if art is None or art.get("medium") not in medien:
            pr.maengel.append(f"{wo}: Punktart {typ!r} gibt es nicht (anschluesse.json: {', '.join(arten)})")
            return None
        return Punkt(nr=0, typ=typ, medium=art["medium"], name=art.get("name", typ),
                     lage=art.get("lage", "wand"), position=(0, 0), status="neu", **kw)

    # 1. Aus den Apparaten, die neu kommen (Richtmasse)
    auto = e.get("anschluesse", True)
    if not (isinstance(auto, bool) or (isinstance(auto, list) and all(isinstance(a, str) for a in auto))):
        pr.maengel.append(f"{pfad}.anschluesse muss true, false oder eine Liste von Apparaten sein "
                          f"(z. B. [\"wc\", \"lavabo\"]), ist {auto!r}")
        auto = False
    for a in rt.objekte:
        b = a.objekt
        if b.status != "neu" or not auto:
            continue
        for schluessel in (b.typ, *b.einbau):
            if isinstance(auto, list) and schluessel not in auto:
                continue
            apparat = OBJEKTNAMEN.get(schluessel) or EINBAUNAMEN.get(schluessel, schluessel)
            for v in katalog.get("apparate", {}).get(schluessel, []):
                wo = f"anschluesse.json apparate.{schluessel}"
                p = neu(v.get("typ"), wo, automatisch=True, zusatz=v.get("zusatz", ""))
                if p is None:
                    continue
                p.name = f"{apparat} {p.name}" if apparat not in p.name else p.name
                dx = v.get("dx", 0) + v.get("dx_anteil", 0) * b.breite
                p.lage = v.get("lage", p.lage)
                if p.lage == "wand" and a.flaeche is not None:
                    p.flaeche, p.hoehe = a.flaeche.name, float(v.get("hoehe", arten[p.typ].get("hoehe", 0)))
                    p.u = min(max(a.u + dx, 0.0), a.flaeche.laenge)
                    p.position = a.flaeche.punkt(p.u)
                else:   # steht frei (Insel) oder Anschluss im Boden: unter dem Apparat
                    if p.lage == "wand":
                        p.lage, p.zusatz = "boden", (p.zusatz + ", aus Boden").strip(", ")
                    w = math.radians(b.rotation)
                    p.position = (b.position[0] - dx * math.cos(w), b.position[1] - dx * math.sin(w))
                punkte.append(p)

    # 2. Von Hand angegeben
    for i, d in enumerate(pr.liste(e, "installationen", pfad)):
        dp = f"{pfad}.installationen[{i}]"
        if not isinstance(d, dict):
            pr.maengel.append(f"{dp} muss ein Objekt sein")
            continue
        p = neu(d.get("typ"), f"{dp}.typ")
        if p is None:
            continue
        p.status = pr.auswahl(d, "status", dp, ("neu", "bestand"), standard="neu")
        p.zusatz = pr.text(d, "bezeichnung", dp, pflicht=False)
        p.lage = pr.auswahl(d, "lage", dp, LAGEN, standard=p.lage)
        if p.lage == "wand":
            f = rt.flaeche(d.get("wand"))
            if f is None:
                pr.maengel.append(f"{dp}.wand {d.get('wand')!r} gibt es in {rt.name} nicht "
                                  f"(vorhanden: {', '.join(x.name for x in rt.flaechen)})")
                continue
            abstand = pr.zahl(d, "abstand", dp, positiv=False)
            ab = pr.auswahl(d, "ab", dp, ("links", "rechts"), standard="links")
            p.hoehe = pr.zahl(d, "hoehe", dp, standard=arten[p.typ].get("hoehe"), positiv=False)
            p.flaeche, p.u = f.name, abstand if ab == "links" else f.laenge - abstand
            if not 0 <= p.u <= f.laenge:
                pr.maengel.append(f"{dp}.abstand {abstand:g} liegt ausserhalb der Wandfläche {f.name} "
                                  f"({mass_text(f.laenge)} lang)")
            if p.hoehe > f.hoehe:
                pr.maengel.append(f"{dp}.hoehe {p.hoehe:g} liegt über der Wandfläche {f.name} ({f.hoehe:g} hoch)")
            p.position = f.punkt(min(max(p.u, 0), f.laenge))
        else:
            p.position = pr.punkt(d, "position", dp)
            if not rt.raum.flaeche.buffer(1).contains(Point(p.position)):
                pr.maengel.append(f"{dp}.position {list(p.position)} liegt nicht im Raum {rt.name}")
        punkte.append(p)

    reihenfolge = {f.name: i for i, f in enumerate(rt.flaechen)}
    punkte.sort(key=lambda p: (LAGEN.index(p.lage), reihenfolge.get(p.flaeche, 0), round(p.u), p.hoehe))
    for nr, p in enumerate(punkte, 1):
        p.nr = nr
    for i, p in enumerate(punkte):
        if p.lage != "wand":
            continue
        f = rt.flaeche(p.flaeche)
        for o in (f.oeffnungen if f else []):
            if o.u0 < p.u < o.u1 and o.z0 < p.hoehe < o.z1:
                warnungen.append(f"{rt.name}: Punkt {p.nr} ({p.name}) liegt in der Öffnung {o.id} "
                                 f"an Wand {f.name}. Abstand oder Höhe prüfen.")
        for q in punkte[i + 1:]:
            if q.lage == "wand" and q.flaeche == p.flaeche and math.dist((p.u, p.hoehe), (q.u, q.hoehe)) < 5:
                warnungen.append(f"{rt.name}: Punkte {p.nr} ({p.name}) und {q.nr} ({q.name}) liegen an "
                                 f"Wand {p.flaeche} übereinander. Einen versetzen.")
    return punkte


def _verputz(pr: _Pruefer, d: dict, pfad: str, rt: Raumtechnik) -> Verputz:
    def art(key: str) -> str:
        wert = d.get(key)
        if wert in (None, False):
            return ""
        if not isinstance(wert, str) or not wert.strip():
            pr.maengel.append(f"{pfad}.{key} muss Text sein (z. B. \"Abrieb 1 mm\") oder false, ist {wert!r}")
            return ""
        return wert.strip()

    v = Verputz(wand=art("wand"), decke=art("decke"),
                grundputz=pr.auswahl(d, "grundputz", pfad, GRUNDPUTZ, standard="neu"),
                leibung=pr.zahl(d, "leibung", pfad, standard=0, positiv=False))
    ohne = pr.liste(d, "ohne", pfad)
    namen = [f.name for f in rt.flaechen]
    for name in ohne:
        if name not in namen:
            pr.maengel.append(f"{pfad}.ohne: Wandfläche {name!r} gibt es in {rt.name} nicht "
                              f"(vorhanden: {', '.join(namen)})")
    if not (v.wand or v.decke or v.grundputz != "keiner"):
        pr.maengel.append(f"{pfad}: weder wand noch decke noch grundputz angegeben")
    for f in rt.flaechen:
        if f.name in ohne:
            continue
        wand = f.wand
        platten = rt.wand.spiegel[f.name].region if rt.wand and f.name in rt.wand.spiegel else geometrie.LEER
        deckputz = wand.difference(platten) if v.wand else geometrie.LEER
        grund = {"neu": f.neu.intersection(wand), "alle": wand, "keiner": geometrie.LEER}[v.grundputz]
        v.flaechen.append(Verputzflaeche(f, deckputz, grund, platten))
        if v.leibung and v.wand:   # Fensterleibungen: beide Seiten und der Sturz, soweit nicht geplättelt
            for o in (o for o in f.oeffnungen if o.typ == "fenster"):
                if not (rt.wand and rt.wand.leibung and platten.intersects(o.rechteck.buffer(1))):
                    v.leibung_cm2 += (2 * (o.z1 - o.z0) + (o.u1 - o.u0)) * v.leibung
    if v.decke:
        v.decke_cm2 = rt.raum.flaeche.area
    return v


def auswerten(plan: Plan, daten: dict, katalog: dict | None = None) -> Technik:
    """Prüft den Block technik und rechnet alles. Wirft Fehlerhaft mit allen Mängeln auf einmal."""
    roh = daten.get("technik")
    if not isinstance(roh, dict):
        raise Fehlerhaft(["technik fehlt in plan.json: Block mit raeume[] ergänzen (Aufbau: technik.md)"])
    katalog = katalog_laden() if katalog is None else katalog
    pr = _Pruefer()
    warnungen: list[str] = []
    angenommen = roh.get("angenommen", [])
    if not isinstance(angenommen, list) or not all(isinstance(a, str) for a in angenommen):
        pr.maengel.append("technik.angenommen muss eine Liste von Texten sein")
        angenommen = []
    alle = [(g, r) for g in plan.geschosse for r in geometrie.raeume(g, "neu")]
    vorhanden = ", ".join(sorted({f"{r.name} ({g.id})" for g, r in alle if r.name}))
    raeume = []
    eintraege = pr.liste(roh, "raeume", "technik", pflicht=True)
    if not eintraege and "raeume" in roh:
        pr.maengel.append("technik.raeume ist leer")
    for i, e in enumerate(eintraege):
        pfad = f"technik.raeume[{i}]"
        if not isinstance(e, dict):
            pr.maengel.append(f"{pfad} muss ein Objekt sein")
            continue
        name, gid = pr.text(e, "raum", pfad), e.get("geschoss")
        treffer = [(g, r) for g, r in alle if (name == r.name or name in r.namen) and gid in (None, g.id)]
        if len(treffer) != 1:
            pr.maengel.append(f"{pfad}.raum {name!r} gibt es nach dem Umbau nicht (vorhanden: {vorhanden})"
                              if not treffer else
                              f"{pfad}.raum {name!r} gibt es mehrmals: \"geschoss\" dazu angeben")
            continue
        g, r = treffer[0]
        flaechen = wandflaechen(g, r)
        objekte = [anliegend(b, flaechen) for b in nachher(g).objekte
                   if r.flaeche.contains(geometrie.objekt_polygon(b).centroid)]
        rt = Raumtechnik(geschoss=g, raum=r, flaechen=flaechen, ablagen=ablagen(g, r), objekte=objekte)
        for key in ("boden", "wand", "verputz"):
            if key in e and not isinstance(e[key], dict):
                pr.maengel.append(f"{pfad}.{key} muss ein Objekt sein")
                e = {k: v for k, v in e.items() if k != key}
        try:
            if "boden" in e:
                rt.boden = _boden(pr, e["boden"], f"{pfad}.boden", rt, warnungen)
            if "wand" in e:
                rt.wand = _wand(pr, e["wand"], f"{pfad}.wand", rt, warnungen)
        except Fehlerhaft as f:
            pr.maengel += f.maengel
        if rt.boden and rt.boden.sockel:   # Sockel an jeder Wandfläche ohne Wandplatten ab Boden,
            for f in rt.flaechen:          # ohne Türen und ohne das, was dort fest am Boden steht
                s = rt.wand.spiegel.get(f.name) if rt.wand else None
                if s is None or s.rahmen[1] >= 1:
                    verstellt = geometrie.vereinigen(
                        [box(o.u0, 0, o.u1, 1) for o in f.oeffnungen if o.z0 < 1]
                        + [box(a.u - a.objekt.breite / 2, 0, a.u + a.objekt.breite / 2, 1) for a in rt.objekte
                           if a.flaeche is f and a.objekt.typ in FEST_AM_BODEN and a.objekt.z_unten < 1])
                    rt.boden.sockel_cm += box(0, 0, f.laenge, 1).difference(verstellt).area
        if "installationen" in e or "anschluesse" in e:
            rt.punkte = _punkte(pr, e, pfad, rt, katalog, warnungen)
        if "verputz" in e:
            rt.verputz = _verputz(pr, e["verputz"], f"{pfad}.verputz", rt)
        if not rt.plaene() and not pr.maengel:
            warnungen.append(f"{rt.name}: nichts zu zeichnen (boden, wand, installationen, anschluesse oder "
                             f"verputz angeben)")
        raeume.append(rt)
    if pr.maengel:
        raise Fehlerhaft(pr.maengel)
    return Technik(raeume=raeume, angenommen=angenommen, warnungen=warnungen, katalog=katalog)


# --- Mengenliste ----------------------------------------------------------

def _spiegel_mengen(s: Spiegel) -> dict:
    return {"m2": m2(s.cm2), "ganze": s.ganze, "geschnittene": s.geschnittene, "stueck": s.stueck,
            "randstuecke_cm": {k: round(v, 1) for k, v in zip(("links", "rechts", "unten", "oben"), s.rand)}}


def _platte(art: Plattenart) -> dict:
    return {"platte_cm": [art.breite, art.hoehe], "fuge_cm": art.fuge, "verband": art.verband,
            "start": list(art.start), "bezeichnung": art.bezeichnung, "reserve_prozent": art.reserve}


def mengen(plan: Plan, t: Technik) -> dict:
    """Die Mengen aller technischen Pläne, ohne Preise: Grundlage für die Offerte."""
    raeume = []
    for rt in t.raeume:
        eintrag: dict = {
            "raum": rt.name, "geschoss": rt.geschoss.id, "bodenflaeche_m2": round(rt.raum.m2, 2),
            "wandflaechen": [{"name": f.name, "laenge_cm": round(f.laenge, 1), "hoehe_cm": f.hoehe,
                              "netto_m2": m2(f.wand.area), "wand": f.status,
                              "oeffnungen": [o.id for o in f.oeffnungen]} for f in rt.flaechen]}
        if rt.boden:
            b = rt.boden
            eintrag["bodenplatten"] = {**_platte(b.art), **_spiegel_mengen(b.spiegel), "bestellen_stueck": b.bestellen,
                                       "ausgespart": [x.typ for x in b.ausgespart]}
            if b.sockel:
                eintrag["bodenplatten"]["sockel"] = {"hoehe_cm": b.sockel, "laufmeter": round(b.sockel_cm / 100, 2)}
        if rt.wand:
            w = rt.wand
            eintrag["wandplatten"] = {
                **_platte(w.art), "m2": m2(w.cm2), "stueck": w.stueck, "bestellen_stueck": w.bestellen,
                "flaechen": [{"name": name, **_spiegel_mengen(s)} for name, s in w.spiegel.items()],
                "ablagen": [{"wand": a.wand, "laenge_cm": round(a.laenge, 1), "tiefe_cm": a.tiefe,
                             "m2": m2(s.cm2), "stueck": s.stueck} for a, s in w.ablagen],
                "leibungen_m2": m2(w.leibung_cm2)}
        if rt.punkte:
            eintrag["anschluesse"] = [
                {"nr": p.nr, "medium": p.medium, "name": p.name, "lage": p.lage, "status": p.status,
                 **({"wand": p.flaeche, "ab_links_cm": round(p.u, 1), "hoehe_cm": p.hoehe} if p.lage == "wand"
                    else {"position_cm": [round(p.position[0], 1), round(p.position[1], 1)]}),
                 "bemerkung": p.zusatz, "richtmass": p.automatisch} for p in rt.punkte]
        if rt.verputz:
            v = rt.verputz
            eintrag["verputz"] = {
                "wand": v.wand, "decke": v.decke, "grundputz": v.grundputz,
                "deckputz_wand_m2": m2(v.deckputz_cm2), "grundputz_m2": m2(v.grundputz_cm2),
                "decke_m2": m2(v.decke_cm2), "leibungen_m2": m2(v.leibung_cm2),
                "flaechen": [{"name": x.flaeche.name, "deckputz_m2": m2(x.deckputz.area),
                              "grundputz_m2": m2(x.grundputz.area), "platten_m2": m2(x.platten.area)}
                             for x in v.flaechen]}
        raeume.append(eintrag)
    return {"plannummer": plan.projekt.plannummer, "projekt": plan.projekt.name,
            "hinweis": "Mengen aus dem Plan, netto (Öffnungen abgezogen), ohne Preise. Jede Platte, die "
                       "geschnitten wird, zählt als ganzes Stück. Vor Bestellung und Ausführung am Bau prüfen.",
            "angenommen": [*plan.angenommen, *t.angenommen], "raeume": raeume}
