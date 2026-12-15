"""À lancer UNE fois, sur un poste avec navigateur, pour obtenir le refresh token Gmail.

    pip install google-auth-oauthlib
    python scripts/obtenir_refresh_token.py chemin/vers/client_secret.json

Un navigateur s'ouvre : connectez-vous avec le compte Gmail qui reçoit les rapports
FedEx et acceptez l'accès en lecture seule. Le script affiche les trois valeurs à copier
dans les secrets GitHub. Ne commitez jamais le fichier client_secret.json.
"""
import json
import sys

from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]


def main() -> None:
    # Console Windows (cp1252) : ne jamais planter sur un caractère non affichable,
    # sinon le refresh token obtenu est perdu.
    sys.stdout.reconfigure(errors="replace")
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    flow = InstalledAppFlow.from_client_secrets_file(sys.argv[1], SCOPES)
    # prompt=consent + access_type=offline : garantit qu'un refresh token est renvoyé
    creds = flow.run_local_server(port=0, prompt="consent", access_type="offline")
    if not creds.refresh_token:
        sys.exit("Aucun refresh token reçu. Révoquez l'accès sur myaccount.google.com/permissions et relancez.")

    with open(sys.argv[1], encoding="utf-8") as f:
        client = json.load(f)
    client = client.get("installed") or client.get("web")
    print("\nA copier dans GitHub > Settings > Secrets and variables > Actions :\n")
    print(f"GMAIL_CLIENT_ID      = {client['client_id']}")
    print(f"GMAIL_CLIENT_SECRET  = {client['client_secret']}")
    print(f"GMAIL_REFRESH_TOKEN  = {creds.refresh_token}")


if __name__ == "__main__":
    main()
