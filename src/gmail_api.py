"""Lecture des rapports FedEx via l'API Gmail (OAuth 2.0, scope lecture seule).

Identifiants (GitHub Secrets) :
  GMAIL_CLIENT_ID, GMAIL_CLIENT_SECRET  client OAuth "Application de bureau"
  GMAIL_REFRESH_TOKEN                   obtenu une fois avec scripts/obtenir_refresh_token.py
"""
from __future__ import annotations

import base64
import hashlib
import re
from email import message_from_bytes, policy
from email.message import EmailMessage
from pathlib import Path

from google.auth.transport.requests import AuthorizedSession, Request
from google.oauth2.credentials import Credentials

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
API = "https://gmail.googleapis.com/gmail/v1/users/me"


class GmailAuthError(Exception):
    pass


def session(client_id: str, client_secret: str, refresh_token: str) -> AuthorizedSession:
    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        client_id=client_id,
        client_secret=client_secret,
        token_uri="https://oauth2.googleapis.com/token",
        scopes=SCOPES,
    )
    try:
        creds.refresh(Request())
    except Exception as e:  # invalid_grant = token révoqué ou expiré
        raise GmailAuthError(
            f"Impossible de rafraîchir le token Gmail ({e}). "
            "Le refresh token a expiré ou a été révoqué : relancez scripts/obtenir_refresh_token.py "
            "et mettez à jour le secret GMAIL_REFRESH_TOKEN."
        ) from e
    return AuthorizedSession(creds)


def construire_requete(expediteur: str, jours: int) -> str:
    # filename:eml : mails transférés "en pièce jointe", qui contiennent eux-mêmes le PDF
    q = [f"newer_than:{jours}d", "has:attachment", "{filename:pdf filename:eml}"]
    if expediteur:
        q.append(f"from:{expediteur}")
    return " ".join(q)


def _b64(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def _expediteur_ok(expediteur: str, filtres: list[str]) -> bool:
    return not filtres or any(f in (expediteur or "").lower() for f in filtres)


def extraire_pdfs(msg: EmailMessage, motif: re.Pattern, filtres_eml: list[str]) -> list[tuple[str, bytes]]:
    """PDF du mail, y compris ceux des mails joints (.eml), à n'importe quelle profondeur.

    Les PDF joints directement au mail sont toujours pris (le mail lui-même est déjà filtré par
    la recherche Gmail). Ceux d'un mail joint ne sont pris que si son expéditeur passe filtres_eml.
    Les doublons (même contenu) sont ignorés.
    """
    trouves: list[tuple[str, bytes]] = []
    vus: set[str] = set()

    def visiter(m: EmailMessage, autorise: bool) -> None:
        nom = m.get_filename() or ""
        if m.get_content_type() == "message/rfc822":
            for interne in m.iter_parts():
                visiter(interne, _expediteur_ok(interne["From"], filtres_eml))
            return
        if m.is_multipart():
            for p in m.iter_parts():
                visiter(p, autorise)
            return
        if nom.lower().endswith(".eml"):  # mail joint envoyé comme simple fichier
            interne = message_from_bytes(m.get_payload(decode=True) or b"", policy=policy.default)
            visiter(interne, _expediteur_ok(interne["From"], filtres_eml))
            return
        if autorise and nom.lower().endswith(".pdf") and motif.search(nom):
            contenu = m.get_payload(decode=True) or b""
            empreinte = hashlib.sha256(contenu).hexdigest()
            if contenu and empreinte not in vus:
                vus.add(empreinte)
                trouves.append((nom, contenu))

    visiter(msg, True)
    return trouves


def telecharger_pdfs(s: AuthorizedSession, requete: str, motif: re.Pattern, dossier: Path,
                     deja_traites: set[str], filtres_eml: list[str] | None = None) -> list[tuple[str, Path]]:
    filtres = [f.strip().lower() for f in (filtres_eml or []) if f.strip()]
    ids, page = [], None
    while True:
        params = {"q": requete, "maxResults": 100}
        if page:
            params["pageToken"] = page
        r = s.get(f"{API}/messages", params=params)
        r.raise_for_status()
        data = r.json()
        ids += [m["id"] for m in data.get("messages", [])]
        page = data.get("nextPageToken")
        if not page:
            break

    resultats = []
    for mid in ids:
        if mid in deja_traites:
            continue
        # format=raw : le mail complet (MIME), mails joints compris, analysé par le module email
        r = s.get(f"{API}/messages/{mid}", params={"format": "raw"})
        r.raise_for_status()
        msg = message_from_bytes(_b64(r.json()["raw"]), policy=policy.default)
        for i, (nom, contenu) in enumerate(extraire_pdfs(msg, motif, filtres), start=1):
            chemin = dossier / f"{mid}_{i}_{re.sub(r'[^\w.-]', '_', nom)}"
            chemin.write_bytes(contenu)
            resultats.append((mid, chemin))
    return resultats
