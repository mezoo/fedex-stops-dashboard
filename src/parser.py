"""Extraction du tableau "Synthèse NB Stops Livraison" (PDF FedEx exporté d'Excel).

Le PDF contient du texte caché en blanc (##, colonne N, "OUI", un total).
On ignore les caractères blancs pour ne lire que ce qui est visible,
et on lit à part le total caché pour contrôle.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

import pdfplumber

MOIS = {
    "JANVIER": 1, "FEVRIER": 2, "FÉVRIER": 2, "MARS": 3, "AVRIL": 4, "MAI": 5,
    "JUIN": 6, "JUILLET": 7, "AOUT": 8, "AOÛT": 8, "SEPTEMBRE": 9,
    "OCTOBRE": 10, "NOVEMBRE": 11, "DECEMBRE": 12, "DÉCEMBRE": 12,
}

LIGNE_ROUTE = re.compile(r"^(?P<societe>[A-Z0-9][\w\-]*)\s+(?P<route>[A-Z]\d{3})(?:\s+(?P<stops>\d+))?$")
LIGNE_JOUR = re.compile(r"Jour\s+(\d{1,2})\s+([A-ZÉÛ]+)\s+(\d{4})")
LIGNE_SITE = re.compile(r"SITE FedEx\s+([A-ZÀ-Ü\- ]+?)(?:\s+\S+@\S+)?$", re.M)


TYPES = {"L": "Livraison", "R": "Ramassage"}


class ParseError(Exception):
    pass


@dataclass
class Route:
    societe: str
    route: str
    stops: int | None  # None = case vide dans le fichier

    @property
    def type(self) -> str:
        return self.route[0]  # L ou R

    @property
    def type_libelle(self) -> str:
        return TYPES.get(self.type, self.type)

    @property
    def livreur_id(self) -> str:
        return self.route[1:]  # identifiant du livreur : 570 pour L570 et R570


@dataclass
class Rapport:
    jour: date
    site: str
    routes: list[Route] = field(default_factory=list)
    total_fichier: int | None = None  # total caché présent dans le PDF

    @property
    def total_stops(self) -> int:
        return sum(r.stops or 0 for r in self.routes)

    def par_livreur(self) -> dict[str, dict[str, int | None]]:
        """{livreur_id: {"L": stops livraison, "R": stops ramassage}}, dans l'ordre du fichier."""
        res: dict[str, dict[str, int | None]] = {}
        for r in self.routes:
            res.setdefault(r.livreur_id, {"L": None, "R": None})[r.type] = r.stops
        return res

    @property
    def livreurs_actifs(self) -> int:
        return sum(1 for v in self.par_livreur().values() if (v["L"] or 0) + (v["R"] or 0) > 0)

    def total_par_type(self, t: str) -> int:
        return sum(r.stops or 0 for r in self.routes if r.type == t)

    @property
    def routes_actives(self) -> int:
        return sum(1 for r in self.routes if r.stops)


def _est_blanc(obj) -> bool:
    couleur = obj.get("non_stroking_color")
    if couleur is None:
        return False
    if isinstance(couleur, (int, float)):
        couleur = (couleur,)
    return all(isinstance(c, (int, float)) and c >= 0.99 for c in couleur)


def parse_pdf(chemin: str) -> Rapport:
    with pdfplumber.open(chemin) as pdf:
        if not pdf.pages:
            raise ParseError("PDF vide")
        page = pdf.pages[0]
        texte_complet = page.extract_text() or ""
        visible = page.filter(lambda o: o.get("object_type") != "char" or not _est_blanc(o))
        texte = visible.extract_text() or ""

    m = LIGNE_JOUR.search(texte)
    if not m:
        raise ParseError("Date introuvable (ligne 'Jour JJ MOIS AAAA')")
    mois = MOIS.get(m.group(2).upper())
    if not mois:
        raise ParseError(f"Mois non reconnu : {m.group(2)}")
    jour = date(int(m.group(3)), mois, int(m.group(1)))

    site_m = LIGNE_SITE.search(texte)
    site = site_m.group(1).strip() if site_m else ""

    routes = []
    for ligne in texte.splitlines():
        rm = LIGNE_ROUTE.match(ligne.strip())
        if rm:
            stops = rm.group("stops")
            routes.append(Route(rm.group("societe"), rm.group("route"), int(stops) if stops else None))
    if not routes:
        raise ParseError("Aucune ligne de route trouvée : le format a peut-être changé")

    # Total caché : ligne "Raison Sociale AC3T OUI 367" dans le texte complet
    total = None
    tm = re.search(r"Raison Sociale\s+\S+\s+\S+\s+(\d+)", texte_complet)
    if tm:
        total = int(tm.group(1))

    return Rapport(jour=jour, site=site, routes=routes, total_fichier=total)


if __name__ == "__main__":
    import sys

    r = parse_pdf(sys.argv[1])
    print(f"{r.jour} | site={r.site} | {len(r.routes)} routes | "
          f"total visible={r.total_stops} | total fichier={r.total_fichier}")
    for x in r.routes:
        print(f"  {x.societe:6} {x.route:5} {'' if x.stops is None else x.stops}")
