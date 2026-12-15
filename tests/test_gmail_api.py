"""Test de la lecture Gmail avec une fausse session (aucun appel réseau)."""
import base64
import re
import sys
from email.message import EmailMessage
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))
from gmail_api import construire_requete, telecharger_pdfs  # noqa: E402

PDF = (Path(__file__).parent / "fixtures" / "exemple_2026-11-30.pdf").read_bytes()
PDF2 = PDF + b"\n% autre rapport"  # contenu différent, pour distinguer deux rapports
MOTIF = re.compile(r"Synth.*Stops", re.I)
NOM = "Synthèse NB Stops Livraison.pdf"


def mail(expediteur, pdfs=(), emls=(), emls_fichier=()):
    """pdfs : [(nom, octets)] ; emls : mails joints (message/rfc822) ;
    emls_fichier : mails joints envoyés comme simple fichier .eml (application/octet-stream)."""
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = expediteur, "client@gmail.com", "Rapports"
    m.set_content("voir PJ")
    for nom, octets in pdfs:
        m.add_attachment(octets, maintype="application", subtype="pdf", filename=nom)
    for e in emls:
        m.add_attachment(e)
    for e in emls_fichier:
        m.add_attachment(e.as_bytes(), maintype="application", subtype="octet-stream", filename="rapport.eml")
    return m


def raw(m):
    return base64.urlsafe_b64encode(m.as_bytes()).decode().rstrip("=")


class Rep:
    def __init__(self, data):
        self._d = data

    def raise_for_status(self):
        pass

    def json(self):
        return self._d


class FausseSession:
    def __init__(self, mails):
        self.mails = mails

    def get(self, url, params=None):
        if url.endswith("/messages"):
            return Rep({"messages": [{"id": i} for i in self.mails] + [{"id": "deja"}]})
        mid = url.rsplit("/", 1)[-1]
        if mid in self.mails and params == {"format": "raw"}:
            return Rep({"raw": raw(self.mails[mid])})
        raise AssertionError(f"appel inattendu : {url} {params}")


def test_requete():
    assert construire_requete("rapports@fedex.com", 7) == \
        "newer_than:7d has:attachment {filename:pdf filename:eml} from:rapports@fedex.com"


def test_pdf_joint_directement(tmp_path):
    s = FausseSession({
        "m1": mail("rapports@fedex.com", pdfs=[(NOM, PDF)]),
        "m2": mail("rapports@fedex.com", pdfs=[("Facture.pdf", PDF)]),  # autre PDF, ignoré
    })
    res = telecharger_pdfs(s, "q", MOTIF, tmp_path, {"deja"})
    assert [mid for mid, _ in res] == ["m1"]
    assert res[0][1].read_bytes() == PDF


def test_mails_joints(tmp_path):
    rouen = mail("Rapports <noreply@fedex.com>", pdfs=[(NOM, PDF)])
    caen = mail("noreply@reports.fedex.com", pdfs=[(NOM, PDF2)])
    doublon = mail("noreply@fedex.com", pdfs=[(NOM, PDF)])           # même PDF que rouen
    intrus = mail("pub@autre.com", pdfs=[(NOM, b"%PDF intrus")])     # refusé par le filtre
    imbrique = mail("transfert@client.fr", emls=[caen])             # mail joint dans un mail joint
    s = FausseSession({"m1": mail("chef@client.fr", emls=[rouen, doublon, intrus], emls_fichier=[imbrique])})

    res = telecharger_pdfs(s, "q", MOTIF, tmp_path, {"deja"}, ["fedex.com"])
    assert sorted(p.read_bytes() for _, p in res) == sorted([PDF, PDF2])
    assert {mid for mid, _ in res} == {"m1"}
    assert len({p.name for _, p in res}) == 2  # noms de fichiers distincts malgré le même nom de PDF


def test_mails_joints_sans_filtre(tmp_path):
    s = FausseSession({"m1": mail("chef@client.fr", emls=[mail("pub@autre.com", pdfs=[(NOM, PDF)])])})
    assert len(telecharger_pdfs(s, "q", MOTIF, tmp_path, {"deja"}, [""])) == 1
