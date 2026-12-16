# VeriDoc — Integrite des documents officiels et academiques

Deux modules :

1. **Authenticite** : emettre et verifier des diplomes (QR code signe).
2. **Plagiat** : aider les enseignants-chercheurs a reperer les textes copies.

Projet realise dans le cadre d'un hackathon — theme : securisation des
services publics.

## Le probleme

La fraude documentaire (faux diplomes, fausses attestations, faux
certificats administratifs) est un probleme reel et couteux pour les
administrations et les employeurs, qui n'ont generalement aucun moyen
rapide de verifier l'authenticite d'un document presente.

## Module 1 — Authenticite des documents

1. **Registre d'empreintes SHA-256** : un fichier identique a l'original
   emis est confirme a 100/100.
2. **Signature Ed25519 dans le QR code** : numero, titulaire,
   institution, filiere et annee sont signes par l'emetteur. Sur un scan
   ou une copie modifiee, VeriDoc affiche les donnees signees, a comparer
   avec le texte du document.
3. **Analyse forensique** (indices complementaires, pas des preuves) :
   ELA, metadonnees EXIF, similarite structurelle (SSIM) du sceau et de
   l'en-tete.

## Module 2 — Detection de plagiat

Page http://localhost:8600/plagiat (connexion par compte).

Premier lancement : creer le compte administrateur (depuis `backend`) :

```powershell
python -m plagiat.creer_admin
```

Roles : **administrateur** (comptes, archivage du corpus), **enseignant**
(analyse, ajout au corpus, ses propres analyses), **responsable**
(consultation de toutes les analyses). Mots de passe haches (scrypt),
sessions en cookie HttpOnly, blocage apres 5 echecs, journal d'activite.
En HTTPS, definir `VERIDOC_HTTPS=1`.

Pour la recherche externe, Wikimedia demande un contact dans le
`User-Agent` : `$env:VERIDOC_CONTACT="votre.email@exemple.tg"`.
Test en direct d'une phrase : `python -m plagiat.externe "phrase copiee"`.


- Formats : PDF, DOCX, TXT
- **Copie exacte** : suites d'au moins 5 mots identiques (casse, accents
  et ponctuation ignores), surlignees avec leur pourcentage
- **Rapport** : taux colore (vert moins de 15 %, orange 15 a 30 %, rouge
  au-dela), une alerte par passage copie avec sa source (bouton
  « Voir la source »), statut **A verifier / Faux positif / Confirme**
  avec annotation, taux recalcule apres validation, export **PDF**
- **Tableau de bord** : nombre d'analyses, taux moyen, repartition
  vert/orange/rouge, analyses par jour, alertes a verifier et documents
  a risque (administrateur et responsable : tout ; enseignant : ses analyses)
- **Sources externes** (case a cocher, desactivee par defaut) : Wikipedia
  (francais ou anglais selon le texte) et arXiv, en arriere-plan avec
  indicateur de progression. Une trentaine de passages de 12 mots
  maximum sont envoyes entre guillemets ; seuls ces extraits quittent le
  serveur. Reponses gardees 7 jours en cache. Regles des services
  respectees : arXiv une requete toutes les 3 secondes, Wikimedia en serie
  avec `maxlag`. arXiv ne fournit que titre et resume.
- **Phrases tres proches** : embeddings multilingues calcules en local,
  seuil 0,80
- Corpus et analyses enregistres dans `backend/plagiat.db` (non publie) ; historique consultable

## Installation

```bash
cd veridoc
python -m venv venv
venv\Scripts\activate          # Windows

pip install -r requirements.txt
```

## Lancement

Definissez la cle administrateur (obligatoire pour emettre), puis lancez :

```powershell
cd backend
$env:VERIDOC_ADMIN_KEY="choisissez-une-longue-cle"
python main.py
```

Sous Linux : `VERIDOC_ADMIN_KEY="..." python main.py`

La cle de signature `backend/cle_privee.pem` est creee au premier
document emis. Ne la publiez jamais et sauvegardez-la : sans elle, les
diplomes deja emis ne sont plus verifiables.

Ouvrez **http://localhost:8600** dans votre navigateur.

Au premier usage de la detection de phrases proches, un modele
d'environ 250 Mo est telecharge. Pour le conserver :

```powershell
$env:FASTEMBED_CACHE_PATH="$HOME\veridoc-modeles"
```

## Demo pour le jury (5 minutes)

**A. Authenticite**

1. Onglet **Emettre** : saisir la cle, creer un diplome, le telecharger.
2. Onglet **Verifier** : soumettre ce fichier : **100/100**.
3. Changer le nom avec Paint, enregistrer sous un autre fichier,
   resoumettre : VeriDoc affiche le **vrai nom signe**.
4. Resoumettre ce fichier avec le numero `DIP-0000-ZZ` : **0/100**,
   numero incoherent avec le QR code.

**B. Plagiat**

1. Creer `source.txt` et l'ajouter au corpus :

   > Un réseau informatique est un ensemble d'équipements reliés entre
   > eux pour échanger des informations. Le pare-feu filtre le trafic
   > entrant et sortant du réseau.

2. Se connecter en enseignant, creer `travail.txt` et l'analyser :

   > Un réseau informatique est un ensemble d'équipements reliés entre
   > eux pour échanger des informations. Le pare-feu filtre le trafic qui
   > entre et qui sort du réseau. Cette dernière phrase est entièrement
   > personnelle et ne vient d'aucune source.

3. Montrer le rapport : la premiere phrase surlignee avec sa source.
4. Marquer l'alerte **Faux positif** avec une annotation : le taux baisse.
5. Cliquer sur **Exporter en PDF**.

## Structure du projet

```
veridoc/
├── backend/
│   ├── main.py                      # API FastAPI
│   ├── database.py                  # SQLite : registre + verifications
│   ├── essai_modele.py              # Test du modele de similarite
│   ├── engine/
│   │   ├── document_generator.py    # Emission des diplomes
│   │   ├── signature.py             # Signature Ed25519 et QR code
│   │   ├── forensics.py             # ELA, EXIF, SSIM
│   │   └── risk_engine.py           # Verification complete
│   └── plagiat/
│       ├── extraction.py            # Lecture PDF, DOCX, TXT
│       ├── similarite.py            # Copie exacte
│       ├── rapport.py               # Rapport, taux ajuste, export PDF
│       ├── externe.py               # Wikipedia et arXiv, cache, arriere-plan
│       ├── reformulation.py         # Phrases tres proches
│       ├── db.py, securite.py       # Base SQLite, comptes, sessions
│       └── api.py                   # Routes web
├── frontend/
│   ├── index.html                   # Authenticite
│   └── plagiat.html                 # Plagiat
└── requirements.txt
```

## Limites assumees (a mentionner devant le jury)

- La comparaison entre donnees signees et texte du diplome est visuelle
  (pas d'OCR).
- L'ELA et le SSIM ne detectent pas toutes les retouches (un nom modifie
  peut passer) ; la signature est la protection principale.
- Le gabarit de reference correspond a une seule institution.
- Registre local (SQLite) et une seule cle administrateur.
- Plagiat : la recherche externe couvre Wikipedia et arXiv (resumes seulement), pas le web general ni HAL ; pas de lecture des PDF scannes, pas encore d'ODT. Le taux externe n'est pas inclus dans le taux interne. Seul le texte des documents est conserve, non chiffre.
- La reformulation profonde n'est pas detectee de facon fiable : aux
  essais, une phrase de sens contraire obtenait un score superieur a de
  vraies reformulations.
- Un score de similarite n'est pas une preuve : l'enseignant decide.

## Perspectives d'amelioration

- OCR pour comparer automatiquement le texte et les donnees signees
- Un meilleur modele de detection de reformulation, evalue sur un jeu de test
- Comparaison de code source (travaux d'informatique)
- Comptes par administration et registre partage
