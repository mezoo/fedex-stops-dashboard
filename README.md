# Stops FedEx → Dashboard

Chaque matin, GitHub Actions :

1. lit la boîte Gmail (API Gmail, OAuth en lecture seule) et récupère le PDF « Synthèse NB Stops Livraison » ;
2. extrait la date, le site et le nombre de stops par route ;
3. écrit le résultat dans un Google Sheet, qui alimente un dashboard Looker Studio.

```
Gmail ──API (OAuth)──▶ GitHub Actions (Python) ──gspread──▶ Google Sheets ──▶ Looker Studio
```

> ⚠️ **Le repo doit être privé** : `tests/fixtures/` contient un vrai rapport client.

---

## Mise en place (≈ 30 min, une seule fois)

### 1. Projet Google Cloud

1. Dans console.cloud.google.com, créez un projet, par exemple `stops-fedex`.
2. Activez deux API : **Gmail API** et **Google Sheets API**.

Le même projet sert pour la lecture Gmail (étape 2) et pour l'écriture dans Sheets (étape 3).

### 2. Accès Gmail en OAuth (lecture seule)

**a. Écran de consentement** (menu de gauche → **Google Auth Platform**)

Dans la console actuelle, ces réglages sont répartis sur trois pages de Google Auth Platform :

- **Branding** (ou assistant de démarrage *Commencer*) :
  - Nom de l'application : par exemple « Import stops FedEx ». Mettez l'adresse du client en contact.
  - Type d'utilisateur : **Externe**, car c'est un compte Gmail personnel.
- **Accès aux données** → *Ajouter ou supprimer des champs d'application* :
  - Filtrez sur `gmail.readonly` et cochez `https://www.googleapis.com/auth/gmail.readonly`.
  - S'il n'apparaît pas dans la liste, collez-le dans *Ajouter manuellement des champs d'application* → *Ajouter au tableau*.
  - Cliquez sur *Mettre à jour*, puis sur *Enregistrer*.
  - Si le scope reste introuvable, vérifiez que la **Gmail API** est bien activée (étape 1).
  - Cette déclaration n'est pas bloquante : le script de l'étape c demande lui-même ce scope au moment de l'autorisation.
- **Audience** → **Statut de publication : passez en « En production »** (bouton *Publier l'application*).
  > ⚠️ En mode « Test », le refresh token **expire au bout de 7 jours**. En production, il n'expire pas.
  > L'application n'étant pas vérifiée par Google, un écran « Google n'a pas validé cette application » s'affichera au moment de l'autorisation : cliquez sur *Paramètres avancés* → *Accéder à …*. Aucune vérification n'est nécessaire pour un usage interne.

**b. Client OAuth** (Identifiants → Créer → ID client OAuth)
- Type : **Application de bureau**.
- Téléchargez le JSON (`client_secret_xxx.json`). **Ne le commitez pas** : il est dans le `.gitignore`.

**c. Refresh token** : à faire une seule fois, sur un poste avec navigateur.

```bash
pip install google-auth-oauthlib
python scripts/obtenir_refresh_token.py client_secret_xxx.json
```

Connectez-vous avec **le compte Gmail qui reçoit les rapports FedEx**, puis acceptez l'accès en lecture seule. Le script affiche `GMAIL_CLIENT_ID`, `GMAIL_CLIENT_SECRET` et `GMAIL_REFRESH_TOKEN`.

Le token reste valable tant que le client ne retire pas l'accès (myaccount.google.com/permissions), qu'il n'est pas inutilisé pendant 6 mois et qu'aucun changement de sécurité ne le révoque. Un changement du mot de passe Gmail **peut** le révoquer. Dans ce cas, le workflow échoue avec un message explicite : il suffit de relancer le script et de mettre à jour le secret.

L'accès est en **lecture seule** : le script ne peut ni supprimer, ni envoyer, ni modifier de mails.

### 3. Compte de service Google (écriture dans Sheets)

1. Dans le même projet, allez dans IAM → Comptes de service → Créer, sans rôle particulier.
2. Dans l'onglet Clés du compte, ajoutez une clé au format **JSON** et téléchargez-la.
3. Créez un Google Sheet vide et **partagez-le en Éditeur** avec l'adresse du compte de service (`xxx@stops-fedex.iam.gserviceaccount.com`).
4. Notez l'**ID du Sheet** : c'est la partie entre `/d/` et `/edit` dans son URL.

Les onglets `perf_livreurs`, `livreurs`, `stops`, `resume_jour` et `_mails_traites` sont créés automatiquement au premier passage. Pour que le client puisse remplir les noms des livreurs, partagez aussi le Sheet avec lui.

### 4. Secrets et variables GitHub

Dans Settings → Secrets and variables → Actions :

| Type | Nom | Valeur |
|---|---|---|
| Secret | `GMAIL_CLIENT_ID` | affiché par le script de l'étape 2c |
| Secret | `GMAIL_CLIENT_SECRET` | affiché par le script de l'étape 2c |
| Secret | `GMAIL_REFRESH_TOKEN` | affiché par le script de l'étape 2c |
| Secret | `GOOGLE_SERVICE_ACCOUNT_JSON` | contenu complet du fichier JSON |
| Variable | `SHEET_ID` | ID du Google Sheet |
| Variable | `SENDER_FILTER` | expéditeur des mails à lire : adresse, domaine (`fedex.com`) ou liste Gmail `{a@x.com b@y.com}` (recommandé) |
| Variable | `EML_SENDER_FILTER` | optionnel : pour les rapports reçus **dans des mails joints** (`.eml`), expéditeurs acceptés de ces mails joints, séparés par des virgules (ex. `fedex.com,rapports@x.fr`). Vide = tous |
| Variable | `ATTACHMENT_PATTERN` | optionnel, regex du nom du PDF (défaut `Synth.*Stops`) |
| Variable | `MAX_AGE_DAYS` | optionnel, alerte si pas de rapport depuis N jours (défaut 4, 0 = off) |

### 5. Premier lancement

Allez dans Actions → *Stops FedEx - import quotidien* → **Run workflow**. Mettez `lookback_days` à 60 pour importer l'historique disponible dans la boîte.

Ensuite, le workflow tourne tout seul deux fois par jour (8h17 et 11h47 UTC). Le deuxième passage rattrape un mail arrivé en retard, et les mails déjà traités sont ignorés.

**Alertes** : en cas d'échec (format modifié, token Gmail révoqué, pas de rapport depuis N jours), GitHub envoie un mail. Pour le recevoir, réglez Settings → Notifications → Actions sur « Failed workflows only ».

---

## Ce qui est écrit dans le Sheet

Le numéro de route identifie le **livreur** : `L570` = ses livraisons, `R570` = ses ramassages, et le livreur porte l'ID `570`.

**`perf_livreurs`** : une ligne par livreur et par jour. **C'est la base du dashboard.**

`date | site | livreur_id | livreur_nom | stops_livraison | stops_ramassage | stops_total | a_travaille`

- `a_travaille` = 1 si le livreur a au moins un stop ce jour-là, 0 sinon (L et R vides). Il sert à calculer des moyennes **par jour travaillé**, sans compter les jours d'absence.
- Une case vide dans le PDF reste vide (pas 0) dans `stops_livraison` et `stops_ramassage`. `stops_total` compte les vides comme 0.

**`livreurs`** : la correspondance ID → nom, **à remplir par le client**.

`livreur_id | nom | commentaire`

Chaque nouvel ID rencontré y est ajouté automatiquement, avec un nom vide. Dès qu'un nom est renseigné ou corrigé, il est répercuté sur **tout l'historique** de `perf_livreurs` au passage suivant.

**`stops`** : le détail brut, une ligne par route et par jour.

`date | site | societe | route | type (L/R) | type_libelle | livreur_id | nb_stops | statut (ok/vide) | message_id`

**`resume_jour`** : une ligne par jour.

`date | site | total_stops | total_livraison | total_ramassage | livreurs_actifs | routes_actives | routes_total | total_fichier | ecart | maj_le`

Si un rapport du même jour est renvoyé (version corrigée), ses lignes **remplacent** les anciennes.

### Rapports dans des mails joints

Un mail peut contenir plusieurs mails en pièce jointe (`.eml`, « transférer en tant que pièce jointe »), chacun avec son rapport FedEx. Le script lit le mail complet et récupère :
- les PDF joints directement au mail ;
- les PDF des mails joints, à n'importe quelle profondeur, si l'expéditeur du mail joint passe `EML_SENDER_FILTER`.

Un même PDF présent deux fois n'est importé qu'une fois. Les rapports sont rangés par **date + site** : deux sites le même jour ne s'écrasent pas, et un rapport renvoyé pour le même jour et le même site remplace l'ancien.

### Particularités du PDF

- Il contient du **texte caché en blanc** (`##`, colonne N, « OUI », un total). Le parser l'ignore et ne lit que le texte visible.
- Le total caché est stocké dans `total_fichier` (et l'écart dans `resume_jour.ecart`), mais **il n'est pas fiable** : il vaut **367** sur le rapport du 30/11/2026 (somme visible 417) comme sur celui du 11/12/2026 (somme visible 461). C'est une valeur figée du modèle FedEx, donc aucun avertissement n'est affiché dans les logs. La somme visible fait foi.
- Les cases vides sont notées `statut = vide` et `nb_stops` reste vide (pas 0). Ça se change dans `lignes_donnees()` si le client préfère 0.

---

## Dashboard Looker Studio

### Sources de données

Dans lookerstudio.google.com, créez un rapport et ajoutez **Google Sheets** → votre Sheet, avec deux sources :
- **`perf_livreurs`** (principale) : vérifiez que `date` est de type *Date* et que `livreur_id` est de type *Texte* ;
- **`resume_jour`**, pour la vue d'ensemble.

Dans la source `perf_livreurs`, ajoutez ces **champs calculés** :

| Champ | Formule |
|---|---|
| `Livreur` | `IF(livreur_nom = "", CONCAT("Livreur ", livreur_id), CONCAT(livreur_nom, " (", livreur_id, ")"))` |
| `Jours travaillés` | `SUM(a_travaille)` |
| `Moyenne stops / jour travaillé` | `SUM(stops_total) / SUM(a_travaille)` |
| `Moyenne livraisons / jour travaillé` | `SUM(stops_livraison) / SUM(a_travaille)` |
| `Part ramassage` | `SUM(stops_ramassage) / SUM(stops_total)` (format %) |

### Page 1 : Performance des livreurs

- **Commande de période** en haut de la page (par défaut : 30 derniers jours), plus un filtre déroulant `Livreur`.
- **Tableau de classement** : dimension `Livreur` ; métriques `Jours travaillés`, `stops_total` (somme), `Moyenne stops / jour travaillé`, `stops_livraison`, `stops_ramassage`, `Part ramassage`. Tri par moyenne décroissante, barres ou heatmap sur la colonne moyenne.
- **Barres empilées horizontales** : `Livreur` × somme de `stops_livraison` et `stops_ramassage`.
- **Courbe** : `stops_total` par `date`, ventilée par `Livreur`. À lire en filtrant sur 1 à 3 livreurs, sinon c'est illisible.
- **Heatmap** : tableau croisé avec `Livreur` en lignes, `date` (jour) en colonnes, somme de `stops_total`, mise en forme conditionnelle. On y voit d'un coup d'œil les jours travaillés et les journées faibles.

> Comparez les **moyennes par jour travaillé**, pas les totaux : un livreur présent 10 jours n'est pas comparable à un livreur présent 20 jours sur les totaux.

### Page 2 : Vue d'ensemble (`resume_jour`)

- **Scorecards** : total stops, livraisons, ramassages, livreurs actifs, avec comparaison à la période précédente.
- **Courbe** : `total_livraison` et `total_ramassage` par `date`.

### Partage

Partagez le rapport au client **en lecture**. Il se met à jour tout seul : le cache est de 12 h par défaut, réglable via Ressource → Gérer les sources → Fraîcheur des données. Les noms se gèrent directement dans l'onglet `livreurs` du Sheet.

## Développement local

```bash
pip install -r requirements.txt
pytest -q tests                                          # test sur le PDF exemple
python src/parser.py tests/fixtures/exemple_2026-11-30.pdf
python src/main.py --file chemin/vers/rapport.pdf --dry-run   # sans écrire dans Sheets
```

Si le format du PDF évolue, ajoutez le nouveau fichier dans `tests/fixtures/`, écrivez son test, puis adaptez les regex dans `src/parser.py`.
