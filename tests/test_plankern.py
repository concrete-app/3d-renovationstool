"""Der gemeinsame Planskern der Skills kuechenplan, badplan, gesamtplan: Prüfung, Geometrie, Massstab und IFC.

Getestet wird, was niemand sieht, bis es auf der Baustelle falsch ist: eine
Fläche, ein Massstab, ein Umbaustatus im IFC. Wie der Plan aussieht, prüft man
mit den Augen (--vorschau).
"""

from __future__ import annotations

import copy
import itertools
import json
import sys
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parent.parent / "plugins" / "umbauteam" / "plankern"
sys.path.insert(0, str(SKILL / "scripts"))

import geometrie                                                # noqa: E402
import modell                                                   # noqa: E402
from modell import Fehlerhaft                                   # noqa: E402

FIRMA = {"name": "Test GmbH", "adresse": {"strasse": "Weg 1", "plz_ort": "8000 Zürich"}}


def beispiel() -> dict:
    return json.loads((SKILL / "beispiele" / "wohnung.json").read_text(encoding="utf-8"))


def pruefen(daten: dict) -> modell.Plan:
    return modell.pruefen(daten, FIRMA)


def maengel(daten: dict) -> str:
    with pytest.raises(Fehlerhaft) as e:
        pruefen(daten)
    return "\n".join(e.value.maengel)


def kasten(b: float, t: float, dicke: float = 20) -> dict:
    """Ein Raum mit lichten Massen b × t cm, Achsen um die halbe Dicke nach aussen."""
    h = dicke / 2
    ecken = [(-h, -h), (b + h, -h), (b + h, t + h), (-h, t + h)]
    return {
        "projekt": {"name": "Test", "adresse": "Weg 1", "plannummer": "T-1"},
        "geschosse": [{
            "id": "EG", "raumhoehe": 250,
            "waende": [{"id": f"W{i + 1}", "von": list(ecken[i]), "bis": list(ecken[(i + 1) % 4]),
                        "dicke": dicke, "status": "bestand"} for i in range(4)],
            "raeume": [{"name": "Raum", "punkt": [b / 2, t / 2]}],
        }],
    }


# --- Prüfung --------------------------------------------------------------

def test_beispiel_ist_gueltig():
    plan = pruefen(beispiel())
    assert len(plan.geschosse[0].waende) == 10


def test_oeffnung_ausserhalb_der_wand():
    d = beispiel()
    d["geschosse"][0]["oeffnungen"][0]["abstand"] = 1000  # F1 auf W1 (1050 lang), 240 breit
    assert "ragt über das Ende von W1" in maengel(d)


def test_doppelte_id():
    d = beispiel()
    d["geschosse"][0]["waende"][1]["id"] = "W1"
    assert "'W1' kommt doppelt vor" in maengel(d)


def test_ungueltiger_status():
    d = beispiel()
    d["geschosse"][0]["waende"][0]["status"] = "weg"
    assert "status muss eines von bestand, abbruch, neu" in maengel(d)


def test_neue_oeffnung_in_abbruchwand():
    d = beispiel()
    t3 = next(o for o in d["geschosse"][0]["oeffnungen"] if o["id"] == "T3")
    t3["status"] = "neu"
    assert "liegt aber in der Abbruchwand W6" in maengel(d)


def test_ueberlappende_oeffnungen():
    d = beispiel()
    d["geschosse"][0]["oeffnungen"][1]["abstand"] = 300  # F2 in F1 (120..360)
    assert "F1 und F2 überlappen" in maengel(d)


def test_unbekannte_wand():
    d = beispiel()
    d["geschosse"][0]["oeffnungen"][0]["wand"] = "W99"
    assert "'W99' gibt es in EG nicht" in maengel(d)


def test_fenster_braucht_bruestung():
    d = beispiel()
    del d["geschosse"][0]["oeffnungen"][0]["bruestung"]
    assert "bruestung fehlt" in maengel(d)


def test_alle_maengel_auf_einmal():
    d = beispiel()
    d["geschosse"][0]["waende"][0]["status"] = "weg"
    d["geschosse"][0]["waende"][1]["dicke"] = -5
    del d["projekt"]["plannummer"]
    text = maengel(d)
    assert "status" in text and "dicke" in text and "plannummer" in text


def test_platzhalter_nur_im_entwurf():
    d = beispiel()
    d["projekt"]["plannummer"] = "<Plan-Nr.>"
    assert "Platzhalter" in maengel(d)
    modell.pruefen(d, FIRMA, entwurf=True)
    with pytest.raises(Fehlerhaft, match="firma.json"):
        modell.pruefen(beispiel(), {"name": "<Firma>"})


# --- Geometrie ------------------------------------------------------------

def test_flaeche_aus_lichten_massen():
    plan = pruefen(kasten(400, 300))
    (raum,) = geometrie.raeume(plan.geschosse[0], "neu")
    assert raum.name == "Raum"
    assert raum.m2 == pytest.approx(12.00)
    assert raum.lichte_masse == pytest.approx((400, 300))
    assert raum.ist_rechteck


def test_abbruch_legt_raeume_zusammen():
    g = pruefen(beispiel()).geschosse[0]
    vorher = {r.name: r.m2 for r in geometrie.raeume(g, "bestand")}
    nachher = {r.name: r.m2 for r in geometrie.raeume(g, "neu")}
    assert "Wohnen" in vorher and "Küche" in vorher
    assert "Wohnen / Küche" in nachher
    # Die abgebrochene 12-cm-Wand kommt als Fläche dazu: 12 × 427.5 cm
    zusatz = 12 * 427.5 / 10_000
    assert nachher["Wohnen / Küche"] == pytest.approx(vorher["Wohnen"] + vorher["Küche"] + zusatz)


def test_neuer_raum_nur_nachher():
    g = pruefen(beispiel()).geschosse[0]
    assert "Reduit" not in {r.name for r in geometrie.raeume(g, "bestand")}
    assert "Reduit" in {r.name for r in geometrie.raeume(g, "neu")}


def test_beispiel_ohne_warnungen():
    assert geometrie.warnungen(pruefen(beispiel()).geschosse[0]) == []


def test_offene_ecke_gibt_warnung():
    d = kasten(400, 300)
    d["geschosse"][0]["waende"][0]["bis"][0] -= 30  # W1 endet 30 cm vor der Ecke
    hinweise = " ".join(geometrie.warnungen(pruefen(d).geschosse[0]))
    assert "W1 endet bei bis" in hinweise
    assert "in keiner geschlossenen Fläche" in hinweise


def test_durchbruch_ist_abbruch_zumauern_ist_neu():
    g = pruefen(beispiel()).geschosse[0]
    f = geometrie.wandflaechen(g)
    oe = {o.id: o for o in g.oeffnungen}
    durchbruch = geometrie.oeffnung_polygon(oe["F3"]).centroid   # neues Fenster in Bestand
    zumauern = geometrie.oeffnung_polygon(oe["T5"]).centroid     # alte Badtür
    assert f.abbruch.contains(durchbruch) and not f.bestand.contains(durchbruch)
    assert f.neu.contains(zumauern) and not f.bestand.contains(zumauern)
    assert oe["T3"].wirksamer_status == "abbruch"                # Tür in Abbruchwand


@pytest.mark.parametrize("cm, text", [(380, "3.80"), (80, "80"), (327.5, "3.27⁵"),
                                      (1020, "10.20"), (12, "12"), (100, "1.00")])
def test_mass_text(cm, text):
    assert modell.mass_text(cm) == text


# --- Plan (PDF) -----------------------------------------------------------

def _mm_pro_meter(ax) -> float:
    a, b = ax.transData.transform([(0, 0), (100, 0)])
    return (b[0] - a[0]) / ax.figure.dpi * 25.4


def test_massstab_ist_exakt():
    import grundriss
    plan = pruefen(beispiel())
    blatt, fenster = grundriss.grundriss_blatt(plan, plan.geschosse[0], [])
    assert fenster.massstab == 50
    assert _mm_pro_meter(fenster.ax) == pytest.approx(20.0, abs=0.01)   # 1 m = 20 mm bei 1:50
    assert tuple(blatt.fig.get_size_inches() * 25.4) == pytest.approx((420, 297))


def test_schnitt_ist_massstaeblich():
    import ansichten
    plan = pruefen(beispiel())
    blatt, m = ansichten.schnitte_blatt(plan, ansichten.schnitte_bestimmen(plan))
    fenster = blatt.fig.axes[1:]                       # axes[0] ist das Papier
    assert len(fenster) == 2 and m == 50
    for ax in fenster:
        assert _mm_pro_meter(ax) == pytest.approx(20.0, abs=0.01)
        assert ax.get_aspect() in ("auto", 1.0)
        x0, x1 = ax.get_xlim()
        y0, y1 = ax.get_ylim()
        bb = ax.get_position()                         # waagrecht und senkrecht gleicher Massstab
        assert (x1 - x0) / (bb.width * 420) == pytest.approx((y1 - y0) / (bb.height * 297), rel=1e-6)


def test_massstab_wechselt_wenn_zu_gross():
    import grundriss
    d = kasten(2000, 1200)
    g = pruefen(d).geschosse[0]
    assert grundriss.massstab_waehlen(g, 50) == 100


def test_pdf_hat_alle_blaetter(tmp_path):
    import pdf
    from pypdf import PdfReader
    plan = pruefen(beispiel())
    ziel = tmp_path / "plan.pdf"
    erzeugt = pdf.pdf_erzeugen(plan, ziel)
    assert [e.kurz for e in erzeugt] == ["EG", "schnitte", "ansichten", "raum1", "raum2", "raum3",
                                         "3d_EG_225", "3d_EG_45"]
    seiten = PdfReader(ziel).pages
    assert len(seiten) == 8
    for seite in seiten:
        breite_mm = float(seite.mediabox.width) / 72 * 25.4
        hoehe_mm = float(seite.mediabox.height) / 72 * 25.4
        assert (breite_mm, hoehe_mm) == pytest.approx((420, 297), abs=0.5)
    text = " ".join(s.extract_text() for s in seiten)
    for erwartet in ("Grundriss Erdgeschoss", "Schnitt A–A", "Schnitt B–B", "Ansicht Süd",
                     "Ansicht Nord", "Vorher (Bestand)", "Nachher (Umbau)", "Blick von Südwest"):
        assert erwartet in text, erwartet


def test_nur_gewaehlte_blaetter(tmp_path):
    import pdf
    d = beispiel()
    d["blaetter"] = ["grundriss", "3d"]
    erzeugt = pdf.pdf_erzeugen(pruefen(d), tmp_path / "plan.pdf")
    assert [e.kurz for e in erzeugt] == ["EG", "3d_EG_225", "3d_EG_45"]
    d["blaetter"] = ["grundriss", "plaene"]
    assert "blaetter muss eine Liste" in maengel(d)


# --- Kundendokument ---------------------------------------------------------

def test_kundendokument_nur_vorher_nachher(tmp_path):
    """Im selben Lauf wie der Plansatz: nur 3D und Visualisierung, keine Planansicht, keine Fotodokumentation."""
    import pdf
    from PIL import Image
    from pypdf import PdfReader
    Image.new("RGB", (400, 300), "#8899AA").save(tmp_path / "kueche.jpg")
    Image.new("RGB", (600, 450), "#AABB99").save(tmp_path / "kueche_neu.png")
    d = beispiel()
    d["fotos"] = [{"datei": "kueche.jpg", "titel": "Küche heute"}]
    d["visualisierungen"] = [{"vorher": "kueche.jpg", "nachher": "kueche_neu.png", "titel": "Küche"}]
    plan = modell.pruefen(d, FIRMA, basis=tmp_path)
    erzeugt = pdf.pdf_erzeugen(plan, tmp_path / "plan.pdf", kunde=tmp_path / "kunde.pdf")
    assert [e.kurz for e in erzeugt if e.kunde] == ["3d_EG_225", "3d_EG_45", "visualisierung1"]
    assert len(PdfReader(tmp_path / "plan.pdf").pages) == len(erzeugt) == 10  # der Plansatz bleibt vollständig
    seiten = PdfReader(tmp_path / "kunde.pdf").pages
    assert len(seiten) == 3
    text = " ".join(s.extract_text() for s in seiten)
    for erwartet in ("Vorher (Bestand)", "Nachher (Umbau)", "Visualisierung Küche", "Vorher", "Nachher"):
        assert erwartet in text, erwartet
    for plan_inhalt in ("Grundriss Erdgeschoss", "Schnitt A–A", "Ansicht Süd", "Wandansicht", "Fotodokumentation"):
        assert plan_inhalt not in text, plan_inhalt


def test_kundendokument_im_gleichen_lauf(tmp_path, capsys):
    import umbauplan
    from pypdf import PdfReader
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(beispiel()), encoding="utf-8")
    aus = tmp_path / "aus"
    assert umbauplan.main([str(plan), str(aus), "--beispiel"]) == 0
    ausgabe = capsys.readouterr().out
    assert "Kundendokument: " in ausgabe and "B-001_kunde.pdf" in ausgabe
    assert "Der Person melden: Plansatz, Kundendokument" in ausgabe
    assert (aus / "B-001_umbau.pdf").is_file() and len(PdfReader(aus / "B-001_kunde.pdf").pages) == 2
    # ohne Vorher/nachher-Blatt gibt es keins; das alte darf nicht liegen bleiben (zeigte eine andere Variante)
    assert umbauplan.main([str(plan), str(aus), "--beispiel", "--blaetter", "grundriss"]) == 0
    ausgabe = capsys.readouterr().out
    assert "KEIN KUNDENDOKUMENT" in ausgabe and "Es gibt kein Kundendokument" in ausgabe
    assert not (aus / "B-001_kunde.pdf").exists() and (aus / "B-001_umbau.pdf").is_file()


# --- Schnitte und Ansichten -----------------------------------------------

def test_schnitte_automatisch_nicht_in_einer_wand():
    import ansichten
    plan = pruefen(beispiel())
    schnitte = ansichten.schnitte_bestimmen(plan)
    assert [(s.name, s.achse) for s in schnitte] == [("A", "x"), ("B", "y")]
    for s in schnitte:
        e = ansichten.Ebene(s.achse, s.lage, s.blick)
        for w in plan.geschosse[0].waende:
            if ansichten.parallel(w, e):
                assert geometrie.wand_polygon(w).distance(e.linie()) >= 10, (s.name, w.id)


def test_schnitte_aus_plan_json():
    import ansichten
    d = beispiel()
    d["schnitte"] = [{"name": "C", "achse": "y", "lage": 440, "blick": "minus"}]
    plan = pruefen(d)
    assert [(s.name, s.lage, s.blick) for s in ansichten.schnitte_bestimmen(plan)] == [("C", 440, "minus")]
    d["schnitte"] = [{"name": "C", "achse": "z", "lage": 1}]
    assert "schnitte[0].achse" in maengel(d)


def test_schnitt_zeigt_umbau_farben():
    """Durchbruch (F3) und Abbruchwand (W6) gelb, zugemauerte Tür (T5) rot, wie im Grundriss."""
    import ansichten
    from shapely.geometry import Point
    plan = pruefen(beispiel())
    f, decken, glas = ansichten.schnittflaechen(plan, ansichten.Ebene("x", 200, "plus"))
    assert f.abbruch.contains(Point(1050, 150))   # neues Fenster F3 in W2: Wand kommt weg
    assert f.abbruch.contains(Point(600, 100))    # Abbruchwand W6
    assert f.bestand.contains(Point(1050, 40))    # Brüstung unter F3 bleibt
    assert len(decken) == 2                        # Boden und Decke
    f, _, _ = ansichten.schnittflaechen(plan, ansichten.Ebene("y", 440, "plus"))
    assert f.neu.contains(Point(-450, 100))       # T5 in W5 wird zugemauert (u = −y)


def test_oeffnung_text():
    import grundriss
    oeffnungen = {o.id: o for o in pruefen(beispiel()).geschosse[0].oeffnungen}
    assert grundriss.oeffnung_text(oeffnungen["F2"]) == "F2  1.20 × 1.40, BRH 90"
    assert grundriss.oeffnung_text(oeffnungen["F2"], zweizeilig=True) == "F2  1.20 × 1.40\nBRH 90"
    assert grundriss.oeffnung_text(oeffnungen["T1"]) == "T1  1.00 × 2.10"


def _bad(b: float, t: float) -> dict:
    d = kasten(b, t, dicke=15)
    d["geschosse"][0]["oeffnungen"] = [
        {"id": "F1", "wand": "W3", "typ": "fenster", "abstand": (b - 55) / 2, "breite": 70, "hoehe": 90,
         "bruestung": 110, "status": "bestand"},
        {"id": "T1", "wand": "W1", "typ": "tuer", "abstand": b - 70, "breite": 70, "hoehe": 200,
         "status": "neu", "anschlag": "ende", "seite": "links"}]
    d["geschosse"][0]["objekte"] = [
        {"typ": "wc", "position": [35, t - 30], "breite": 40, "tiefe": 60, "rotation": 180,
         "status": "bestand"}]
    return d


def test_oeffnungen_im_grundriss_beschriftet():
    """Kleines Bad (2.10 × 2.60): jede Öffnung trägt ihre Masse, innen und ohne Wand oder WC zu
    überdecken, in der Statusfarbe."""
    import grundriss
    from blatt import SYMBOL
    plan = pruefen(_bad(210, 260))
    g = plan.geschosse[0]
    _, fenster = grundriss.grundriss_blatt(plan, g, [])
    texte = {t.get_text(): t for t in fenster.ax.texts}
    assert "T1  70 × 2.00" in texte
    assert texte.keys() & {"F1  70 × 90, BRH 1.10", "F1  70 × 90\nBRH 1.10"}
    innen = geometrie.aussenumriss(g)
    hindernisse = [geometrie.wand_polygon(w) for w in g.waende] + [geometrie.objekt_polygon(b) for b in g.objekte]
    for text, t in texte.items():
        if text.startswith(("F1", "T1")):
            flaeche = grundriss._textbox(fenster.ax, t)
            assert flaeche.within(innen)
            assert not any(flaeche.intersects(h) for h in hindernisse), text
    assert texte["T1  70 × 2.00"].get_color() == SYMBOL["neu"]


def test_oeffnung_ohne_platz_kommt_in_die_liste():
    import grundriss
    plan = pruefen(_bad(90, 80))
    g = plan.geschosse[0]
    g.objekte = []
    blatt, fenster = grundriss.grundriss_blatt(plan, g, [])
    assert "F1" in [t.get_text() for t in fenster.ax.texts]
    assert "F1  70 × 90, BRH 1.10" in [t.get_text() for t in blatt.papier.texts]


def test_schnitt_bemasst_geschnittene_oeffnungen():
    """B–B durch F1 (Fenster) und T1 (Tür): senkrechte Ketten Brüstung, Fensterhöhe, Türhöhe."""
    import ansichten
    from blatt import Blatt
    plan = pruefen(_bad(210, 260))
    e = ansichten.Ebene("y", 136, "plus")
    fenster = Blatt().fenster(0, 0, (-400, 100), (-50, 300), 50)
    ansichten.oeffnungen_bemassen(fenster, plan, e)
    assert sorted(t.get_text() for t in fenster.ax.texts) == ["1.10", "2.00", "90"]


@pytest.mark.parametrize("nordwinkel, erste", [(0, "Ansicht Süd"), (90, "Ansicht Ost"),
                                               (None, "Ansicht Planseite unten")])
def test_ansicht_himmelsrichtung(nordwinkel, erste):
    import ansichten
    d = beispiel()
    d["projekt"]["nordwinkel"] = nordwinkel
    namen = [n for n, _ in ansichten.fassaden(pruefen(d))]
    assert namen[0] == erste and len(namen) == 4


# --- 3D -------------------------------------------------------------------

def test_3d_hinten_vor_vorne():
    import axonometrie
    from shapely.geometry import box
    kamera = axonometrie.Kamera(225)                   # von Südwest: Nordost liegt hinten
    vorne = axonometrie.Koerper(box(0, 0, 100, 100), 0, 250)
    hinten = axonometrie.Koerper(box(500, 500, 600, 600), 0, 250)
    neben = axonometrie.Koerper(box(110, 0, 210, 100), 0, 250)   # östlich von «vorne»: weiter hinten
    reihenfolge = axonometrie.sortieren([vorne, neben, hinten], kamera)
    assert reihenfolge.index(hinten) < reihenfolge.index(neben) < reihenfolge.index(vorne)


def test_3d_vorher_gelb_nachher_rot():
    import axonometrie
    g = pruefen(beispiel()).geschosse[0]

    def farben(zustand):
        _, koerper, namen = axonometrie.szene(g, zustand)
        return {f.farbe for k in koerper for f in k.flaechen}, {n for n, _ in namen}

    vorher, raeume_vorher = farben("bestand")
    nachher, raeume_nachher = farben("neu")
    assert axonometrie.FARBE["abbruch"] in vorher and axonometrie.FARBE["neu"] not in vorher
    assert axonometrie.FARBE["neu"] in nachher and axonometrie.FARBE["abbruch"] not in nachher
    assert "Küche" in raeume_vorher and "Wohnen / Küche" in raeume_nachher


def test_3d_wandstuecke_ueberschneiden_sich_nicht():
    import axonometrie
    g = pruefen(beispiel()).geschosse[0]
    for zustand in ("bestand", "neu"):
        _, koerper, _ = axonometrie.szene(g, zustand)
        for a, b in itertools.combinations(koerper, 2):
            z_ueber = min(a.z1, b.z1) - max(a.z0, b.z0)
            if z_ueber > 0.01:
                assert a.grund.intersection(b.grund).area < 0.01


# --- Fotos ----------------------------------------------------------------

def test_fotodokumentation(tmp_path):
    import pdf
    from PIL import Image
    from pypdf import PdfReader
    Image.new("RGB", (400, 300), "#8899AA").save(tmp_path / "kueche.jpg")
    d = beispiel()
    d["fotos"] = [{"datei": "kueche.jpg", "titel": "Küche heute"}]
    d["blaetter"] = ["fotos"]
    plan = modell.pruefen(d, FIRMA, basis=tmp_path)
    erzeugt = pdf.pdf_erzeugen(plan, tmp_path / "plan.pdf")
    assert [e.kurz for e in erzeugt] == ["fotos1"]
    text = PdfReader(tmp_path / "plan.pdf").pages[0].extract_text()
    assert "Fotodokumentation" in text and "Küche heute" in text


def test_foto_fehlt_oder_heic(tmp_path):
    d = beispiel()
    d["fotos"] = [{"datei": "gibtsnicht.jpg"}, {"datei": "handy.heic"}]
    with pytest.raises(Fehlerhaft) as e:
        modell.pruefen(d, FIRMA, basis=tmp_path)
    text = "\n".join(e.value.maengel)
    assert "gibtsnicht.jpg gibt es nicht" in text and "HEIC" in text



def test_visualisierung_vorher_nachher(tmp_path):
    import pdf
    from PIL import Image
    from pypdf import PdfReader
    Image.new("RGB", (400, 300), "#8899AA").save(tmp_path / "kueche.jpg")
    Image.new("RGB", (600, 450), "#AABB99").save(tmp_path / "kueche_neu.png")
    d = beispiel()
    d["fotos"] = [{"datei": "kueche.jpg", "titel": "Küche heute"}]
    d["visualisierungen"] = [{"vorher": "kueche.jpg", "nachher": "kueche_neu.png",
                              "titel": "Küche", "wuensche": "Fronten salbeigrün, Eiche"}]
    d["blaetter"] = ["fotos", "visualisierung"]
    plan = modell.pruefen(d, FIRMA, basis=tmp_path)
    erzeugt = pdf.pdf_erzeugen(plan, tmp_path / "plan.pdf")
    assert [e.kurz for e in erzeugt] == ["fotos1", "visualisierung1"]
    text = PdfReader(tmp_path / "plan.pdf").pages[-1].extract_text()
    assert "Visualisierung Küche" in text and "salbeigrün" in text and "nicht massstäblich" in text


def test_visualisierung_fehlt_oder_heic(tmp_path):
    d = beispiel()
    d["visualisierungen"] = [{"vorher": "handy.heic", "nachher": "gibtsnicht.png"}]
    with pytest.raises(Fehlerhaft) as e:
        modell.pruefen(d, FIRMA, basis=tmp_path)
    text = "\n".join(e.value.maengel)
    assert "visualisierungen[0].vorher 'handy.heic'" in text and "HEIC" in text
    assert "visualisierungen[0].nachher" in text and "gibtsnicht.png gibt es nicht" in text


# --- Badbeispiel und Selbsttest -------------------------------------------

def test_bad_beispiel_gueltig_ohne_warnungen():
    d = json.loads((SKILL / "beispiele" / "bad.json").read_text(encoding="utf-8"))
    plan = pruefen(d)
    assert [w for g in plan.geschosse for w in geometrie.warnungen(g)] == []
    bad = {r.name: r for r in geometrie.raeume(plan.geschosse[0], "neu")}["Bad"]
    assert bad.m2 > {r.name: r for r in geometrie.raeume(plan.geschosse[0], "bestand")}["Bad"].m2


# --- Raumblätter (Wandansichten A–D) --------------------------------------

def test_raumansichten_nur_umbauraeume(tmp_path):
    import pdf
    import raumansichten
    from pypdf import PdfReader
    d = json.loads((SKILL / "beispiele" / "bad.json").read_text(encoding="utf-8"))
    plan = pruefen(d)
    assert [r.name for _, r in raumansichten.umbauraeume(plan)] == ["Bad"]  # Zimmer, Korridor: nur Wände
    d["blaetter"] = ["raumansichten"]
    erzeugt = pdf.pdf_erzeugen(pruefen(d), tmp_path / "plan.pdf")
    assert [e.kurz for e in erzeugt] == ["raum1"]
    text = PdfReader(tmp_path / "plan.pdf").pages[0].extract_text()
    for erwartet in ("Grundriss Bad", "Ansicht A", "Ansicht B", "Ansicht C", "Ansicht D",
                     "Bad – Wandansichten A–D", "B-002-R1"):
        assert erwartet in text, erwartet


def test_raumansichten_blickrichtung_und_umfassung():
    import raumansichten
    plan = pruefen(json.loads((SKILL / "beispiele" / "bad.json").read_text(encoding="utf-8")))
    g, bad = raumansichten.umbauraeume(plan)[0]
    # Aussenwände 30 (links, unten), Innenwand 12 oben, neue Wand 10 rechts
    x0, y0, x1, y1 = bad.flaeche.bounds
    assert raumansichten._umfassung(g, bad) == pytest.approx((x0 - 30, y0 - 30, x1 + 10, y1 + 12))
    richtung = {b: (e.achse, e.blick) for b, e in raumansichten.ebenen(bad)}
    # A schaut nach oben (+y), B nach rechts (+x), C nach unten, D nach links
    for b, (x, y) in {"A": (0, 1), "B": (1, 0), "C": (0, -1), "D": (-1, 0)}.items():
        e = dict(raumansichten.ebenen(bad))[b]
        cx, cy = bad.beschriftungspunkt
        assert e.tiefe(cx + 50 * x, cy + 50 * y) > e.tiefe(cx, cy), (b, richtung[b])


def test_raumansichten_uebersteuern():
    import raumansichten
    d = json.loads((SKILL / "beispiele" / "bad.json").read_text(encoding="utf-8"))
    d["raumansichten"] = ["Zimmer", "Bad"]
    assert [r.name for _, r in raumansichten.umbauraeume(pruefen(d))] == ["Zimmer", "Bad"]
    d["raumansichten"] = []
    assert raumansichten.umbauraeume(pruefen(d)) == []
    d["raumansichten"] = ["Gibtsnicht"]
    with pytest.raises(modell.Fehlerhaft, match="Raum 'Gibtsnicht' gibt es nach dem Umbau nicht"):
        raumansichten.umbauraeume(pruefen(d))
    d["raumansichten"] = "Bad"
    assert "raumansichten muss eine Liste" in maengel(d)


def test_ausgabe_endet_mit_noch_zu_tun(tmp_path, capsys):
    import umbauplan
    from PIL import Image
    Image.new("RGB", (40, 30), "white").save(tmp_path / "bad.jpg")
    d = json.loads((SKILL / "beispiele" / "bad.json").read_text(encoding="utf-8"))
    d["fotos"] = [{"datei": "bad.jpg"}]
    d["blaetter"] = ["grundriss", "fotos"]
    (tmp_path / "plan.json").write_text(json.dumps(d), encoding="utf-8")
    assert umbauplan.main([str(tmp_path / "plan.json"), str(tmp_path / "aus"), "--vorschau", "--beispiel"]) == 0
    rest = capsys.readouterr().out.split("NOCH ZU TUN")[1]
    assert "B-002_vorschau_OG.png" in rest and "keine Visualisierung" in rest
    assert "3 Annahmen" in rest and "Fachperson" in rest
    assert "mit --entwurf neu erzeugen" in rest  # bad.json hat Annahmen
    assert "kein Kundendokument" in rest  # blaetter ohne 3d und ohne Visualisierung
    assert rest.strip().splitlines()[-1].lstrip().startswith("6. Der Person melden"), rest


def test_selbsttest_gesamtlauf(tmp_path, capsys):
    pytest.importorskip("ifcopenshell")
    pytest.importorskip("pypdf")
    import selbsttest
    assert selbsttest.main([str(tmp_path)]) == 0
    ausgabe = capsys.readouterr().out
    assert "FEHLT" not in ausgabe and "PDF hat 7 Seiten" in ausgabe
    assert (tmp_path / "B-002_umbau.pdf").is_file() and (tmp_path / "B-002.ifc").is_file()
    assert (tmp_path / "B-002_kunde.pdf").is_file() and "Kundendokument ohne Planansichten" in ausgabe

# --- IFC ------------------------------------------------------------------

@pytest.fixture(scope="module")
def ifc(tmp_path_factory):
    ifcopenshell = pytest.importorskip("ifcopenshell")
    import ifc_export
    ziel = tmp_path_factory.mktemp("ifc") / "plan.ifc"
    ifc_export.ifc_erzeugen(pruefen(beispiel()), ziel)
    return ifcopenshell.open(str(ziel))


def test_ifc_enthaelt_alle_bauteile(ifc):
    zahl = {k: len(ifc.by_type(k)) for k in ("IfcWall", "IfcDoor", "IfcWindow",
                                              "IfcOpeningElement", "IfcSpace", "IfcSlab")}
    # 10 Wände + 1 Zumauerung (T5), 7 Türen, 5 Fenster, 12 Öffnungen, 5 Räume nachher
    assert zahl == {"IfcWall": 11, "IfcDoor": 7, "IfcWindow": 5, "IfcOpeningElement": 12,
                    "IfcSpace": 5, "IfcSlab": 1}


def test_ifc_umbaustatus(ifc):
    from ifcopenshell.util.element import get_pset
    wand = {w.Name: get_pset(w, "Pset_WallCommon", "Status") for w in ifc.by_type("IfcWall")}
    tuer = {t.Name: get_pset(t, "Pset_DoorCommon", "Status") for t in ifc.by_type("IfcDoor")}
    assert wand["W1"] == "EXISTING" and wand["W6"] == "DEMOLISH" and wand["W9"] == "NEW"
    assert wand["T5-Zumauerung"] == "NEW"
    assert tuer["T3"] == "DEMOLISH"   # erfasst als Bestand, liegt aber in der Abbruchwand
    assert tuer["T6"] == "NEW" and tuer["T1"] == "EXISTING"


def test_ifc_raumflaechen(ifc):
    from ifcopenshell.util.element import get_pset
    flaechen = {r.Name: get_pset(r, "Qto_SpaceBaseQuantities", "NetFloorArea") for r in ifc.by_type("IfcSpace")}
    g = pruefen(beispiel()).geschosse[0]
    for r in geometrie.raeume(g, "neu"):
        assert flaechen[r.name] == pytest.approx(r.m2, abs=0.01)


def test_ifc_waende_decken_plan_ohne_ueberschneidung(ifc):
    """Jede IFC-Wand ist ein eigener Körper: zusammen genau die Wandfläche des Plans,
    keine Lücke an den Ecken, keine doppelte Fläche an Stössen."""
    import ifcopenshell.geom
    import numpy as np
    from shapely.geometry import box
    from shapely.ops import unary_union
    s = ifcopenshell.geom.settings()
    s.set(s.USE_WORLD_COORDS, True)
    s.set(s.DISABLE_OPENING_SUBTRACTIONS, True)
    flaechen = {}
    for w in ifc.by_type("IfcWall"):
        if w.Name.endswith("Zumauerung"):
            continue
        v = np.array(ifcopenshell.geom.create_shape(s, w).geometry.verts).reshape(-1, 3) * 100
        flaechen[w.Name] = box(*v[:, 0:2].min(0), *v[:, 0:2].max(0))
    for a, b in itertools.combinations(flaechen, 2):
        assert flaechen[a].intersection(flaechen[b]).area < 0.01, f"{a} und {b} überschneiden sich"
    g = pruefen(beispiel()).geschosse[0]
    soll = unary_union([geometrie.wand_polygon(w) for w in g.waende])
    assert soll.symmetric_difference(unary_union(list(flaechen.values()))).area < 0.01


def test_ifc_einheit_meter(ifc):
    import ifcopenshell.util.unit
    assert ifcopenshell.util.unit.calculate_unit_scale(ifc) == 1.0


def test_beispiel_bleibt_unveraendert():
    d = beispiel()
    vorher = copy.deepcopy(d)
    pruefen(d)
    assert d == vorher


# --- Küche: Elemente aus dem Bauteilkatalog, Stückliste --------------------

def kueche() -> dict:
    return json.loads((SKILL / "beispiele" / "kueche.json").read_text(encoding="utf-8"))


def test_bauteilkatalog_ohne_preise():
    text = (SKILL / "bauteile-kueche.json").read_text(encoding="utf-8").lower()
    for wort in ("preis", "ebit", "marge", "lieferant", "bestellnummer"):
        assert wort not in text


def test_kueche_artikel_setzt_masse():
    plan = pruefen(kueche())
    objekte = {b.artikel: b for b in plan.geschosse[0].objekte if b.artikel}
    us = objekte["KU-US-060"]
    assert (us.typ, us.breite, us.tiefe, us.hoehe, us.montagehoehe) == ("unterschrank", 60, 60, 89, 0)
    assert us.z_oben == 89 + modell.ARBEITSPLATTE
    os_ = objekte["KU-OS-080"]
    assert (os_.typ, os_.montagehoehe, os_.z_oben) == ("oberschrank", 146, 209)
    assert objekte["KU-HK-060"].einbau == ("kuehlschrank",)
    assert objekte["KU-HK-060"].z_oben == objekte["KU-OS-080"].z_oben  # Oberkanten bündig


def test_kueche_maengel():
    d = kueche()
    d["geschosse"][0]["objekte"].append({"artikel": "KU-XX-999", "position": [100, 100], "status": "neu"})
    assert "gibt es im Bauteilkatalog nicht" in maengel(d)
    d = kueche()
    d["geschosse"][0]["objekte"].append({"artikel": "KU-US-060", "breite": 55, "position": [100, 100]})
    assert "passt nicht zu Artikel" in maengel(d)
    d = kueche()
    d["geschosse"][0]["objekte"].append({"artikel": "KU-GE-040", "position": [100, 100]})
    assert "kein Element" in maengel(d)
    d = kueche()
    d["geschosse"][0]["objekte"].append({"typ": "unterschrank", "breite": 60, "position": [100, 100],
                                         "einbau": ["fritteuse"]})
    assert "einbau 'fritteuse'" in maengel(d)


def test_kueche_stueckliste():
    import stueckliste
    liste = stueckliste.stueckliste(pruefen(kueche()))
    menge = {(z["artikel"], z["status"]): z["menge"] for z in liste["positionen"]}
    assert menge[("KU-US-060", "neu")] == 2
    assert menge[("KU-OS-060", "neu")] == 3
    assert menge[("KU-GE-040", "neu")] == 1          # Kochfeld aus einbau
    assert menge[("KU-GE-010", "neu")] == 1          # Kühlschrank im Hochschrank
    # Arbeitsplatte: Unterschränke 60 + 60 + 60 + 80 + 60 cm; Sockel zusätzlich 2 Hochschränke à 60
    assert menge[("KU-AP-010", "neu")] == 3.2
    assert menge[("KU-SO-010", "neu")] == 4.4
    assert all(z["raum"] == "Küche" for z in liste["positionen"])
    assert liste["ohne_artikel"] == []
    assert "preis" not in json.dumps(liste).lower()


def test_kueche_plansatz(tmp_path):
    pytest.importorskip("matplotlib")
    import umbauplan
    (tmp_path / "plan.json").write_text(json.dumps(kueche()), encoding="utf-8")
    assert umbauplan.main([str(tmp_path / "plan.json"), str(tmp_path / "aus"), "--entwurf", "--beispiel"]) == 0
    assert (tmp_path / "aus" / "K-001_stueckliste.json").is_file()
    assert (tmp_path / "aus" / "K-001_umbau.pdf").is_file()
    assert (tmp_path / "aus" / "K-001_kunde.pdf").is_file()


# --- Skills: kuechenplan, badplan, gesamtplan --------------------------------

SKILLS = SKILL.parent / "skills"


@pytest.mark.parametrize("name", ["kuechenplan", "badplan", "gesamtplan", "technischeplaene"])
def test_skill_verweist_auf_vorhandene_dateien(name):
    import re
    text = (SKILLS / name / "SKILL.md").read_text(encoding="utf-8")
    assert text.startswith(f"---\nname: {name}\n")
    for datei in set(re.findall(r"<kern>/([\w./-]+\.(?:md|json|py))", text)):
        assert (SKILL / datei).is_file(), f"{name}: {datei} fehlt"


# --- Schutz vor Ersatzlösungen --------------------------------------------

def test_beispielplan_wird_ohne_schalter_abgelehnt(tmp_path, capsys):
    import umbauplan
    plan = tmp_path / "plan.json"
    plan.write_text((SKILL / "beispiele" / "bad.json").read_text(encoding="utf-8"), encoding="utf-8")
    assert umbauplan.main([str(plan), str(tmp_path / "aus")]) == 1
    assert "Beispielplan aus beispiele/" in capsys.readouterr().out
    assert not (tmp_path / "aus").exists()
    d = json.loads(plan.read_text(encoding="utf-8"))
    d["projekt"]["name"] = "Bad Hegglin, Wanne wird Dusche"
    plan.write_text(json.dumps(d), encoding="utf-8")
    assert umbauplan.main([str(plan), str(tmp_path / "aus"), "--blaetter", "grundriss"]) == 0


def test_seiten_macht_png_pro_seite(tmp_path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages
    import seiten
    pdf = tmp_path / "aufnahme.pdf"
    with PdfPages(pdf) as pp:
        for i in range(3):
            fig = plt.figure(figsize=(4, 3))
            fig.text(0.5, 0.5, f"Seite {i + 1}")
            pp.savefig(fig)
            plt.close(fig)
    try:
        pfade = seiten.seiten(pdf, tmp_path / "png", dpi=72)
    except RuntimeError:
        pytest.skip("kein PDF-Renderer installiert")
    assert len(pfade) == 3 and all(p.suffix == ".png" and p.stat().st_size > 0 for p in pfade)


def test_beschriftung_zu_breit_oder_ueberlappend():
    d = json.loads((SKILL / "beispiele" / "bad.json").read_text(encoding="utf-8"))
    g = pruefen(d).geschosse[0]
    assert geometrie.beschriftung_warnungen(g, 50) == []  # Beispiel ist sauber
    objekte = d["geschosse"][0]["objekte"]
    objekte.append({"typ": "lavabo", "position": [222.5, 150], "breite": 60, "tiefe": 45, "rotation": 90,
                    "status": "neu", "bezeichnung": "Waschtisch mit Spiegel"})
    objekte.append({"typ": "andere", "position": [100, 200], "breite": 25, "tiefe": 20, "rotation": 90,
                    "status": "neu", "bezeichnung": "Vorwand"})
    text = " ".join(geometrie.beschriftung_warnungen(pruefen(d).geschosse[0], 50))
    assert "«Waschtisch mit Spiegel» (lavabo) ist im Grundriss breiter als das Objekt" in text
    assert "«Vorwand» (andere)" in text and "als Wand mit Status neu" in text


# --- Technische Pläne: Platten, Installation, Verputz ---------------------

def bad() -> dict:
    return json.loads((SKILL / "beispiele" / "bad.json").read_text(encoding="utf-8"))


def technik_von(d: dict):
    import technik
    plan = pruefen(d)
    return plan, technik.auswerten(plan, d)


def test_technik_randstuecke_und_start():
    import technik
    # 2.90 m mit 60er Platten, Fuge 3 mm
    o = technik.ursprung("mitte", 0, 290, 60, 0.3)
    erstes, letztes = technik.randstuecke(o, 0, 290, 60, 0.3)
    assert erstes == pytest.approx(letztes, abs=0.01) == pytest.approx(54.4, abs=0.1)
    o = technik.ursprung("links", 0, 290, 60, 0.3)
    assert technik.randstuecke(o, 0, 290, 60, 0.3) == pytest.approx((60, 48.8), abs=0.1)
    o = technik.ursprung("rechts", 0, 290, 60, 0.3)
    assert technik.randstuecke(o, 0, 290, 60, 0.3) == pytest.approx((48.8, 60), abs=0.1)
    # geht genau auf: ganze Platten bis zum Rand
    assert technik.randstuecke(0, 0, 240.9, 60, 0.3) == pytest.approx((60, 60), abs=0.01)


@pytest.mark.parametrize("verband,start,winkel", [("kreuz", ("mitte", "mitte"), 0), ("halb", ("links", "unten"), 0),
                                                  ("drittel", ("rechts", "mitte"), 0), ("kreuz", ("mitte", "mitte"), 45)])
def test_technik_raster_deckt_die_flaeche_genau(verband, start, winkel):
    """Ganze und geschnittene Platten zusammen sind genau die Fläche (kein Loch, keine Überlappung);
    mit Fuge bleibt nur die Fuge frei."""
    import technik
    from shapely.geometry import box
    region = box(0, 0, 290, 279).difference(box(0, 0, 120, 90))   # Raum mit ausgesparter Dusche
    s = technik.spiegel(region, technik.Plattenart(60, 30, 0, verband, start, "", 10, winkel))
    assert sum(p.area for p in s.ganze_teile) + sum(p.area for p in s.schnitt_teile) == pytest.approx(
        region.area, abs=1.0)
    assert s.stueck == s.ganze + s.geschnittene > 0
    s = technik.spiegel(region, technik.Plattenart(60, 30, 0.3, verband, start, "", 10, winkel))
    belegt = sum(p.area for p in s.ganze_teile) + sum(p.area for p in s.schnitt_teile)
    assert 0.97 * region.area < belegt < region.area and s.cm2 == region.area   # Menge zählt die Verlegefläche


def test_technik_ganze_platten_ohne_zuschnitt():
    import technik
    from shapely.geometry import box
    s = technik.spiegel(box(0, 0, 120, 120), technik.Plattenart(60, 60, 0, "kreuz", ("links", "unten"), "", 10))
    assert (s.ganze, s.geschnittene, s.kleinstes) == (4, 0, 0.0)
    assert technik.bestellmenge(24, 10) == 27 and technik.bestellmenge(10, 10) == 11 and technik.bestellmenge(100, 0) == 100


def test_technik_wandflaechen_bad():
    _, t = technik_von(bad())
    bad_ = t.raeume[0]
    assert [f.name for f in bad_.flaechen] == ["A", "B", "C", "D"]
    laengen = {f.name: round(f.laenge) for f in bad_.flaechen}
    assert laengen["A"] == laengen["C"] == 290 and laengen["B"] == laengen["D"] == 279
    assert bad_.flaeche("B").status == "neu" and bad_.flaeche("D").status == "bestand"   # neue Wand W7 rechts
    assert [o.id for o in bad_.flaeche("A").oeffnungen] == ["T2"]       # neue Tür; T1 (zugemauert) ist keine Öffnung mehr
    assert [o.id for o in bad_.flaeche("C").oeffnungen] == ["F1"]
    a = bad_.flaeche("A")
    assert (round(a.oeffnungen[0].u0), round(a.oeffnungen[0].u1)) == (195, 275)
    # Abbruchwand W6 gibt es nach dem Umbau nicht mehr: keine Fläche A2, kein Raum «Zimmer» in der Wand
    assert not any(f.name.endswith("2") for f in bad_.flaechen)


def test_technik_vorwand_und_ablage():
    import technik
    d = kasten(300, 250)
    d["geschosse"][0]["waende"].append({"id": "V1", "von": [100, 240], "bis": [190, 240], "dicke": 20,
                                         "hoehe": 120, "status": "neu"})
    d["technik"] = {"raeume": [{"raum": "Raum", "wand": {"platte": [30, 60]}}]}
    plan, t = technik_von(d)
    rt = t.raeume[0]
    vorwand = [f for f in rt.flaechen if f.vorwand]
    assert [(f.name, f.vorwand, f.ruecksprung, f.status) for f in vorwand] == [("A2", 120, 20, "neu")]
    assert [(round(a.laenge), a.tiefe, a.hoehe) for a in rt.ablagen] == [(110, 20, 120)]
    # die Ablage wird mitgeplättelt: Wandplatten enthalten sie
    assert [a.wand for a, _ in rt.wand.ablagen] == ["V1"]


def test_technik_bodenplatten_ohne_dusche():
    d = bad()
    _, t = technik_von(d)
    rt = t.raeume[0]
    assert rt.boden.spiegel.cm2 / 10_000 == pytest.approx(rt.raum.m2 - 1.2 * 0.9, abs=0.01)   # Dusche 120 × 90
    assert [b.typ for b in rt.boden.ausgespart] == ["dusche"]                                # Wanne ist abgebrochen
    d["technik"]["raeume"][0]["boden"]["aussparen"] = []
    _, t = technik_von(d)
    assert t.raeume[0].boden.spiegel.cm2 / 10_000 == pytest.approx(t.raeume[0].raum.m2, abs=0.01)


def test_technik_anschluesse_aus_apparaten_und_von_hand():
    _, t = technik_von(bad())
    punkte = t.raeume[0].punkte
    assert len(punkte) == 11
    assert [p.nr for p in punkte] == list(range(1, 12))
    assert [p.lage for p in punkte][-2:] == ["boden", "decke"]            # erst Wand, dann Boden, dann Decke
    assert not any("WC" in p.name for p in punkte)                       # das WC bleibt: keine neuen Anschlüsse
    medien = sorted(p.medium for p in punkte)
    assert medien.count("KW") == 2 and medien.count("WW") == 2 and medien.count("AW") == 2
    assert medien.count("EL") == 4 and medien.count("LU") == 1
    ww = next(p for p in punkte if p.name == "Lavabo Warmwasser")
    assert (ww.flaeche, ww.hoehe, ww.automatisch) == ("B", 55, True)
    ablauf = next(p for p in punkte if p.typ == "bodenablauf")
    assert ablauf.lage == "boden" and ablauf.position == pytest.approx((60, 80), abs=1)   # unter der neuen Dusche
    steckdose = next(p for p in punkte if p.typ == "steckdose")
    assert (steckdose.flaeche, steckdose.hoehe, steckdose.automatisch) == ("B", 110, False)


def test_technik_anschluesse_ausschalten():
    d = bad()
    d["technik"]["raeume"][0]["anschluesse"] = False
    assert len(technik_von(d)[1].raeume[0].punkte) == 5                      # nur die fünf von Hand
    d["technik"]["raeume"][0]["anschluesse"] = ["lavabo"]
    assert len(technik_von(d)[1].raeume[0].punkte) == 8


def test_technik_verputz_grundputz():
    d = bad()
    rt = technik_von(d)[1].raeume[0]
    # Grundputz auf der neuen Wand W7 (B, 2.79 × 2.50) und der zugemauerten Tür T1 (70 × 2.00)
    assert rt.verputz.grundputz_cm2 / 10_000 == pytest.approx(2.79 * 2.5 + 0.7 * 2.0, abs=0.01)
    assert rt.verputz.decke_cm2 == pytest.approx(rt.raum.flaeche.area)
    d["technik"]["raeume"][0]["verputz"]["grundputz"] = "alle"
    alle = technik_von(d)[1].raeume[0].verputz
    assert alle.grundputz_cm2 > rt.verputz.grundputz_cm2
    d["technik"]["raeume"][0]["verputz"]["grundputz"] = "keiner"
    assert technik_von(d)[1].raeume[0].verputz.grundputz_cm2 == 0


def test_technik_maengel():
    import technik
    d = bad()
    r = d["technik"]["raeume"][0]
    r["installationen"][0]["wand"] = "Z"
    r["installationen"][1]["typ"] = "gibtsnicht"
    r["boden"]["platte"] = [600, "x"]
    r["wand"]["start"] = "irgendwo"
    r["wand"]["fuge"] = 3
    r["wand"]["flaechen"] = {"Q": False}
    r["verputz"]["grundputz"] = "bisschen"
    d["technik"]["raeume"].append({"raum": "Kammer", "verputz": {"wand": "Abrieb"}})
    plan = pruefen(d)
    with pytest.raises(Fehlerhaft) as e:
        technik.auswerten(plan, d)
    text = "\n".join(e.value.maengel)
    for erwartet in ("wand 'Z' gibt es in Bad nicht (vorhanden: A, B, C, D)",
                     "Punktart 'gibtsnicht' gibt es nicht", "platte muss [Breite, Höhe] in cm sein",
                     "start muss mitte, links, rechts", "fuge ist in cm", "Wandfläche 'Q' gibt es in Bad nicht",
                     "grundputz muss eines von neu, alle, keiner", "raum 'Kammer' gibt es nach dem Umbau nicht"):
        assert erwartet in text, erwartet
    with pytest.raises(Fehlerhaft, match="technik fehlt"):
        technik.auswerten(plan, {})


def test_technik_plattenformat_in_mm_wird_abgelehnt():
    import technik
    d = bad()
    d["technik"]["raeume"][0]["boden"]["platte"] = [6000, 6000]   # mm statt cm
    plan = pruefen(d)
    assert technik.auswerten(plan, d).raeume[0].boden.spiegel.ganze == 0   # eine riesige Platte, kein Rechenfehler
    d["technik"]["raeume"][0]["boden"]["platte"] = [0.6, 0.6]      # m statt cm
    with pytest.raises(Fehlerhaft, match="mehr als"):
        technik.auswerten(pruefen(d), d)


def test_technik_beispiele_ohne_warnungen():
    assert technik_von(bad())[1].warnungen == []
    k = json.loads((SKILL / "beispiele" / "kueche.json").read_text(encoding="utf-8"))
    t = technik_von(k)[1]
    assert t.warnungen == []
    rt = t.raeume[0]
    assert rt.boden.sockel_cm / 100 == pytest.approx(10.3, abs=0.1)   # Wand A und der Türbereich sind verstellt
    assert [p.typ for p in rt.punkte if p.medium == "WW"] == ["warmwasser"]   # Spüle
    assert set(rt.wand.spiegel) == {"A"}                               # B, C, D sind abgewählt


def test_technik_mengenliste_ohne_preise():
    import technik
    plan, t = technik_von(bad())
    m = technik.mengen(plan, t)
    def schluessel(x):
        return {k for k, v in x.items()} | {k for v in x.values() for k in (schluessel(v) if isinstance(v, dict) else
                                            set().union(*(schluessel(i) for i in v if isinstance(i, dict)))
                                            if isinstance(v, list) and v else set())}
    assert not [k for k in schluessel(m) if "preis" in k or "chf" in k]       # Mengen, nie Preise
    bad_ = m["raeume"][0]
    assert bad_["raum"] == "Bad" and bad_["bodenplatten"]["bestellen_stueck"] == technik.bestellmenge(
        bad_["bodenplatten"]["stueck"], 10)
    assert len(bad_["anschluesse"]) == 11 and bad_["verputz"]["decke_m2"] == pytest.approx(8.09, abs=0.01)
    assert bad_["wandplatten"]["m2"] == pytest.approx(sum(f["m2"] for f in bad_["wandplatten"]["flaechen"]), abs=0.05)
    assert any("Beispielwerte" in a for a in m["angenommen"])


def test_technik_anschlusskatalog_stimmig():
    katalog = (SKILL / "anschluesse.json").read_text(encoding="utf-8")
    assert "preis" not in katalog.lower()
    k = json.loads(katalog)
    assert {p["medium"] for p in k["punkte"].values()} <= set(k["medien"])
    for apparat, eintraege in k["apparate"].items():
        assert apparat in modell.OBJEKTTYPEN or apparat in modell.EINBAUTEN, apparat
        assert {v["typ"] for v in eintraege} <= set(k["punkte"]), apparat


def test_technikplan_pdf_und_mengenliste(tmp_path, capsys):
    import technikplan
    from pypdf import PdfReader
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(bad()), encoding="utf-8")
    assert technikplan.main([str(plan), str(tmp_path / "aus")]) == 1       # Beispiel ohne --beispiel
    assert "Beispielplan aus beispiele/" in capsys.readouterr().out
    assert technikplan.main([str(plan), str(tmp_path / "aus"), "--beispiel", "--entwurf", "--vorschau"]) == 0
    ausgabe = capsys.readouterr().out
    pdf = tmp_path / "aus" / "B-002_technik.pdf"
    seiten = PdfReader(pdf).pages
    text = " ".join(s.extract_text() or "" for s in seiten)
    for erwartet in ("Bad – Plattenplan", "Bad – Installationsplan", "Bad – Verputzplan", "B-002-F1", "B-002-I1",
                     "B-002-V1", "ENTWURF", "Wand A", "Richtmass", "Deckputz"):
        assert erwartet in text, erwartet
    assert all(abs(float(s.mediabox.width) - 1190.55) < 1 for s in seiten)  # A3 quer
    assert (tmp_path / "aus" / "B-002_technik.json").is_file()
    assert "NOCH ZU TUN" in ausgabe and "Richtmasse" in ausgabe and "Keine Preise" in ausgabe
    assert len(list((tmp_path / "aus").glob("B-002_technik_*.png"))) == len(seiten)
    # nur einzelne Pläne
    assert technikplan.main([str(plan), str(tmp_path / "v"), "--beispiel", "--entwurf", "--plaene", "verputz"]) == 0
    assert "Verputzplan Bad" in capsys.readouterr().out
    nur = PdfReader(tmp_path / "v" / "B-002_technik.pdf").pages
    nur_text = " ".join(s.extract_text() or "" for s in nur)
    assert len(nur) == 1 and "Bad – Verputzplan" in nur_text and "Plattenplan" not in nur_text
    assert technikplan.main([str(plan), str(tmp_path / "x"), "--beispiel", "--plaene", "tapete"]) == 1


def test_technikplan_nur_pruefen_nennt_die_wandflaechen(tmp_path, capsys):
    import technikplan
    k = json.loads((SKILL / "beispiele" / "kueche.json").read_text(encoding="utf-8"))
    del k["technik"]
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(k), encoding="utf-8")
    assert technikplan.main([str(plan), "--nur-pruefen", "--beispiel"]) == 0
    ausgabe = capsys.readouterr().out
    assert "Wandflächen" in ausgabe and "A   4.50 × 2.50" in ausgabe and "T1 bei 3.15 bis 4.05" in ausgabe
    assert not (tmp_path / "ausgabe").exists()
    plan.write_text(json.dumps(bad() | {"technik": {"raeume": []}}), encoding="utf-8")
    assert technikplan.main([str(plan), "--nur-pruefen", "--beispiel"]) == 1
    assert "technik.raeume ist leer" in capsys.readouterr().out
