"""Test de la lecture Gmail avec une fausse session (aucun appel réseau)."""
import base64
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))
from gmail_api import construire_requete, telecharger_pdfs  # noqa: E402

PDF = (Path(__file__).parent / "fixtures" / "exemple_2026-11-30.pdf").read_bytes()
B64 = base64.urlsafe_b64encode(PDF).decode().rstrip("=")


class Rep:
    def __init__(self, data):
        self._d = data

    def raise_for_status(self):
        pass

    def json(self):
        return self._d


class FausseSession:
    def get(self, url, params=None):
        if url.endswith("/messages"):
            return Rep({"messages": [{"id": "m1"}, {"id": "m2"}, {"id": "deja"}]})
        if url.endswith("/attachments/att1"):
            return Rep({"data": B64})
        if url.endswith("/messages/m1"):
            return Rep({"payload": {"parts": [
                {"filename": "", "body": {}},
                {"filename": "Synthèse_NB_Stops_Livraison.pdf", "body": {"attachmentId": "att1"}},
            ]}})
        if url.endswith("/messages/m2"):  # autre PDF, ne doit pas être pris
            return Rep({"payload": {"parts": [{"filename": "Facture.pdf", "body": {"attachmentId": "x"}}]}})
        raise AssertionError(f"appel inattendu : {url}")


def test_requete():
    assert construire_requete("rapports@fedex.com", 7) == \
        "newer_than:7d has:attachment filename:pdf from:rapports@fedex.com"


def test_telechargement(tmp_path):
    res = telecharger_pdfs(FausseSession(), "q", re.compile(r"Synth.*Stops", re.I), tmp_path, {"deja"})
    assert [mid for mid, _ in res] == ["m1"]
    assert res[0][1].read_bytes() == PDF
