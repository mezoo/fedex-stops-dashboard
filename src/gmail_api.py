"""Lecture des rapports FedEx via l'API Gmail (OAuth 2.0, scope lecture seule).

Identifiants (GitHub Secrets) :
  GMAIL_CLIENT_ID, GMAIL_CLIENT_SECRET  client OAuth "Application de bureau"
  GMAIL_REFRESH_TOKEN                   obtenu une fois avec scripts/obtenir_refresh_token.py
"""
from __future__ import annotations

import base64
import re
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
    q = [f"newer_than:{jours}d", "has:attachment", "filename:pdf"]
    if expediteur:
        q.append(f"from:{expediteur}")
    return " ".join(q)


def _parcourir_parties(payload: dict):
    yield payload
    for p in payload.get("parts", []) or []:
        yield from _parcourir_parties(p)


def _b64(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def telecharger_pdfs(s: AuthorizedSession, requete: str, motif: re.Pattern, dossier: Path,
                     deja_traites: set[str]) -> list[tuple[str, Path]]:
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
        r = s.get(f"{API}/messages/{mid}", params={"format": "full"})
        r.raise_for_status()
        for part in _parcourir_parties(r.json().get("payload", {})):
            nom = part.get("filename") or ""
            if not (nom.lower().endswith(".pdf") and motif.search(nom)):
                continue
            body = part.get("body", {})
            if body.get("data"):
                contenu = _b64(body["data"])
            elif body.get("attachmentId"):
                ra = s.get(f"{API}/messages/{mid}/attachments/{body['attachmentId']}")
                ra.raise_for_status()
                contenu = _b64(ra.json()["data"])
            else:
                continue
            chemin = dossier / f"{mid}_{re.sub(r'[^\w.-]', '_', nom)}"
            chemin.write_bytes(contenu)
            resultats.append((mid, chemin))
    return resultats
