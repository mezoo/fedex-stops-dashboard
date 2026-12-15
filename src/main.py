"""Pipeline quotidien : Gmail (API OAuth) -> PDF -> Google Sheets.

Variables d'environnement (GitHub Secrets / Variables) :
  GMAIL_CLIENT_ID       client OAuth Google ("Application de bureau")
  GMAIL_CLIENT_SECRET   secret de ce client OAuth
  GMAIL_REFRESH_TOKEN   obtenu une fois avec scripts/obtenir_refresh_token.py
  SENDER_FILTER         expéditeur des mails FedEx (optionnel mais recommandé)
  EML_SENDER_FILTER     pour les mails joints (.eml) : expéditeurs acceptés, séparés par des
                        virgules, ex. "fedex.com,rapports@x.fr" (optionnel, vide = tous)
  ATTACHMENT_PATTERN    regex sur le nom de la pièce jointe (défaut: Synth.*Stops)
  SHEET_ID              identifiant du Google Sheet
  GOOGLE_SERVICE_ACCOUNT_JSON  contenu JSON de la clé du compte de service
  LOOKBACK_DAYS         nb de jours de mails à relire (défaut 7)
  MAX_AGE_DAYS          échec si la dernière donnée a plus de N jours (défaut 4, 0 = désactivé)

Usage local :
  python src/main.py --file tests/fixtures/exemple.pdf --dry-run
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from parser import ParseError, Rapport, parse_pdf  # noqa: E402

ONGLET_DONNEES = "stops"
ONGLET_RESUME = "resume_jour"
ONGLET_TRAITES = "_mails_traites"
ONGLET_PERF = "perf_livreurs"
ONGLET_LIVREURS = "livreurs"

ENTETE_DONNEES = ["date", "site", "societe", "route", "type", "type_libelle", "livreur_id", "nb_stops", "statut", "message_id"]
ENTETE_RESUME = ["date", "site", "total_stops", "total_livraison", "total_ramassage", "livreurs_actifs", "routes_actives", "routes_total", "total_fichier", "ecart", "maj_le"]
ENTETE_TRAITES = ["message_id", "fichier", "date_rapport", "traite_le"]
ENTETE_PERF = ["date", "site", "livreur_id", "livreur_nom", "stops_livraison", "stops_ramassage", "stops_total", "a_travaille"]
ENTETE_LIVREURS = ["livreur_id", "nom", "commentaire"]


def env(nom: str, defaut: str | None = None, requis: bool = True) -> str:
    v = os.environ.get(nom, defaut)
    if requis and not v:
        sys.exit(f"Variable d'environnement manquante : {nom}")
    return v or ""


# ---------- Gmail (API OAuth) ----------

def recuperer_pdfs(dossier: Path, deja_traites: set[str]) -> list[tuple[str, Path]]:
    from gmail_api import construire_requete, session, telecharger_pdfs

    s = session(env("GMAIL_CLIENT_ID"), env("GMAIL_CLIENT_SECRET"), env("GMAIL_REFRESH_TOKEN"))
    motif = re.compile(env("ATTACHMENT_PATTERN", r"Synth.*Stops", requis=False), re.I)
    jours = int(env("LOOKBACK_DAYS", "7", requis=False))
    requete = construire_requete(env("SENDER_FILTER", requis=False), jours)
    filtres_eml = env("EML_SENDER_FILTER", requis=False).split(",")
    print(f"Recherche Gmail : {requete}")
    resultats = telecharger_pdfs(s, requete, motif, dossier, deja_traites, filtres_eml)
    print(f"{len(resultats)} nouveau(x) PDF trouvé(s)")
    return resultats


# ---------- Google Sheets ----------

def ouvrir_sheet():
    import gspread

    infos = json.loads(env("GOOGLE_SERVICE_ACCOUNT_JSON"))
    gc = gspread.service_account_from_dict(infos)
    sh = gc.open_by_key(env("SHEET_ID"))
    onglets = {}
    for nom, entete in [(ONGLET_DONNEES, ENTETE_DONNEES), (ONGLET_RESUME, ENTETE_RESUME), (ONGLET_TRAITES, ENTETE_TRAITES),
                         (ONGLET_PERF, ENTETE_PERF), (ONGLET_LIVREURS, ENTETE_LIVREURS)]:
        try:
            ws = sh.worksheet(nom)
        except gspread.WorksheetNotFound:
            ws = sh.add_worksheet(nom, rows=1000, cols=len(entete))
            ws.append_row(entete)
        onglets[nom] = ws
    return onglets


def lignes_donnees(r: Rapport, mid: str) -> list[list]:
    return [
        [r.jour.isoformat(), r.site, x.societe, x.route, x.type, x.type_libelle, x.livreur_id,
         "" if x.stops is None else x.stops, "vide" if x.stops is None else "ok", mid]
        for x in r.routes
    ]


def lignes_perf(r: Rapport, noms: dict[str, str]) -> list[list]:
    """Une ligne par livreur et par jour. a_travaille = 1 s'il a au moins un stop."""
    lignes = []
    for lid, v in r.par_livreur().items():
        l, rr = v["L"], v["R"]
        total = (l or 0) + (rr or 0)
        lignes.append([r.jour.isoformat(), r.site, lid, noms.get(lid, ""),
                       "" if l is None else l, "" if rr is None else rr, total, 1 if total > 0 else 0])
    return lignes


def lire_noms(ws_livreurs) -> dict[str, str]:
    return {str(row[0]).strip(): str(row[1]).strip()
            for row in ws_livreurs.get_all_values()[1:] if row and str(row[0]).strip()}


def ajouter_livreurs_inconnus(ws_livreurs, noms: dict[str, str], ids: list[str]) -> None:
    """Ajoute les nouveaux identifiants à l'onglet livreurs, pour que le client renseigne le nom."""
    nouveaux = [i for i in dict.fromkeys(ids) if i not in noms]
    if nouveaux:
        ws_livreurs.append_rows([[i, "", "ajouté automatiquement"] for i in nouveaux], value_input_option="USER_ENTERED")
        for i in nouveaux:
            noms[i] = ""
        print(f"  {len(nouveaux)} nouveau(x) livreur(s) à nommer : {', '.join(nouveaux)}")


def rafraichir_noms(ws_perf, noms: dict[str, str]) -> None:
    """Réécrit la colonne livreur_nom de tout l'historique (si un nom est ajouté ou corrigé)."""
    ids = ws_perf.col_values(3)[1:]
    if ids:
        col = ENTETE_PERF.index("livreur_nom") + 1
        ws_perf.update(range_name=f"{_lettre(col)}2:{_lettre(col)}{len(ids) + 1}",
                       values=[[noms.get(str(i).strip(), "")] for i in ids])


def _lettre(n: int) -> str:
    return chr(ord("A") + n - 1)


def ligne_resume(r: Rapport) -> list:
    ecart = "" if r.total_fichier is None else r.total_stops - r.total_fichier
    return [r.jour.isoformat(), r.site, r.total_stops, r.total_par_type("L"), r.total_par_type("R"), r.livreurs_actifs, r.routes_actives, len(r.routes),
            "" if r.total_fichier is None else r.total_fichier, ecart,
            datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")]


def remplacer_jour(ws, jour: str, site: str, nouvelles: list[list]) -> None:
    """Supprime les lignes existantes de ce jour et de ce site (fichier corrigé renvoyé) puis ajoute.

    Clé date + site : un mail peut contenir les rapports de plusieurs sites pour le même jour.
    """
    dates, sites = ws.col_values(1), ws.col_values(2)
    a_supprimer = [i + 1 for i, v in enumerate(dates)
                   if i > 0 and v == jour and (sites[i] if i < len(sites) else "") == site]
    for idx in reversed(a_supprimer):
        ws.delete_rows(idx)
    if nouvelles:
        ws.append_rows(nouvelles, value_input_option="USER_ENTERED")


def verifier_fraicheur(ws_resume) -> None:
    max_age = int(env("MAX_AGE_DAYS", "4", requis=False))
    if max_age <= 0:
        return
    dates = [v for v in ws_resume.col_values(1)[1:] if v]
    if not dates:
        return
    derniere = max(date.fromisoformat(d) for d in dates)
    age = (date.today() - derniere).days
    if age > max_age:
        sys.exit(f"ALERTE : dernier rapport du {derniere} ({age} jours). Aucun nouveau fichier reçu ?")


# ---------- Orchestration ----------

def afficher(r: Rapport) -> None:
    print(f"  {r.livreurs_actifs} livreur(s) actif(s) sur {len(r.par_livreur())}")
    print(f"  {r.jour} {r.site} : {len(r.routes)} routes, {r.routes_actives} actives, "
          f"total {r.total_stops} = {r.total_par_type('L')} livraisons + {r.total_par_type('R')} ramassages "
          f"(fichier : {r.total_fichier})")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", help="traiter un PDF local au lieu de Gmail")
    ap.add_argument("--dry-run", action="store_true", help="ne rien écrire dans Google Sheets")
    args = ap.parse_args()

    onglets = None if args.dry_run else ouvrir_sheet()
    deja = set(onglets[ONGLET_TRAITES].col_values(1)[1:]) if onglets else set()

    with tempfile.TemporaryDirectory() as tmp:
        if args.file:
            fichiers = [(f"local:{Path(args.file).name}", Path(args.file))]
        else:
            fichiers = recuperer_pdfs(Path(tmp), deja)

        erreurs = 0
        rapports = []
        for mid, chemin in fichiers:
            try:
                r = parse_pdf(str(chemin))
            except ParseError as e:
                print(f"ERREUR sur {chemin.name} : {e}")
                erreurs += 1
                continue
            afficher(r)
            rapports.append((mid, chemin, r))

        # Ordre chronologique : si deux fichiers du même jour, le plus récent gagne
        rapports.sort(key=lambda t: t[2].jour)
        if onglets:
            noms = lire_noms(onglets[ONGLET_LIVREURS])
            for mid, chemin, r in rapports:
                jour = r.jour.isoformat()
                ajouter_livreurs_inconnus(onglets[ONGLET_LIVREURS], noms, list(r.par_livreur()))
                remplacer_jour(onglets[ONGLET_DONNEES], jour, r.site, lignes_donnees(r, mid))
                remplacer_jour(onglets[ONGLET_PERF], jour, r.site, lignes_perf(r, noms))
                remplacer_jour(onglets[ONGLET_RESUME], jour, r.site, [ligne_resume(r)])
                onglets[ONGLET_TRAITES].append_row(
                    [mid, chemin.name, jour, datetime.now(timezone.utc).isoformat(timespec="seconds")])
            rafraichir_noms(onglets[ONGLET_PERF], noms)
            verifier_fraicheur(onglets[ONGLET_RESUME])

    if erreurs:
        sys.exit(f"{erreurs} fichier(s) n'ont pas pu être lus : format modifié ?")
    print("Terminé.")


if __name__ == "__main__":
    main()
