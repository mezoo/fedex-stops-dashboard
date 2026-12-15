import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))
from parser import parse_pdf  # noqa: E402

EXEMPLE = Path(__file__).parent / "fixtures" / "exemple_2026-11-30.pdf"


def test_exemple():
    r = parse_pdf(str(EXEMPLE))
    assert r.jour == date(2026, 11, 30)
    assert r.site == "ROUEN"
    assert len(r.routes) == 24
    assert r.routes[0].route == "L570" and r.routes[0].stops == 79
    assert next(x for x in r.routes if x.route == "R574").stops is None
    assert r.total_stops == 417
    assert r.routes_actives == 14
    assert r.total_par_type("L") == 373
    assert r.total_par_type("R") == 44
    assert r.routes[1].type_libelle == "Ramassage"
    assert r.total_fichier == 367
    pl = r.par_livreur()
    assert len(pl) == 12 and pl["570"] == {"L": 79, "R": 17}
    assert pl["574"] == {"L": 50, "R": None}
    assert pl["576"] == {"L": None, "R": None}
    assert r.livreurs_actifs == 8


def test_lignes_perf():
    sys.path.insert(0, str(Path(__file__).parent.parent / "src"))
    from main import lignes_perf
    lignes = lignes_perf(parse_pdf(str(EXEMPLE)), {"570": "Karim"})
    assert lignes[0] == ["2026-11-30", "ROUEN", "570", "Karim", 79, 17, 96, 1]
    assert next(l for l in lignes if l[2] == "576")[-2:] == [0, 0]


class FauxOnglet:
    def __init__(self, lignes):
        self.lignes = lignes

    def get_all_values(self):
        return self.lignes

    def append_rows(self, rows, value_input_option=None):
        self.lignes += rows

    def col_values(self, n):
        return [l[n - 1] for l in self.lignes]

    def update(self, range_name, values):
        self.maj = (range_name, values)


def test_noms_livreurs():
    from main import ajouter_livreurs_inconnus, lire_noms, rafraichir_noms
    liv = FauxOnglet([["livreur_id", "nom", "commentaire"], ["570", "Karim", ""]])
    noms = lire_noms(liv)
    ajouter_livreurs_inconnus(liv, noms, ["570", "571", "571"])
    assert liv.lignes[-1] == ["571", "", "ajouté automatiquement"] and len(liv.lignes) == 3
    perf = FauxOnglet([["date", "site", "livreur_id"], ["d", "s", "570"], ["d", "s", "571"]])
    rafraichir_noms(perf, noms)
    assert perf.maj == ("D2:D3", [["Karim"], [""]])
