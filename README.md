# VeriDoc — Verification d'authenticite des documents officiels

Projet realise dans le cadre d'un hackathon — theme : securisation des
services publics.

## Le probleme

La fraude documentaire (faux diplomes, fausses attestations, faux
certificats administratifs) est un probleme reel et couteux pour les
administrations et les employeurs, qui n'ont generalement aucun moyen
rapide de verifier l'authenticite d'un document presente.

## La solution technique

VeriDoc combine deux mecanismes complementaires :

### 1. Registre officiel d'empreintes cryptographiques
Quand une administration emet un document, son empreinte SHA-256
exacte est enregistree dans un registre. Si le fichier soumis
correspond bit pour bit a l'original enregistre, l'authenticite est
confirmee a 100% instantanement.

### 2. Analyse forensique de l'image (si le document n'est pas retrouve tel quel)
Trois techniques classiques de forensique numerique, implementees et
combinees :

- **Error Level Analysis (ELA)** — recompresse l'image et mesure les
  ecarts de niveau d'erreur. Les zones modifiees apres la derniere
  compression ressortent visuellement sur une carte de chaleur.
- **Analyse des metadonnees EXIF** — detecte les traces de logiciels
  de retouche (Photoshop, GIMP, Canva...).
- **Similarite structurelle (SSIM)** — compare des zones fixes du
  document (sceau officiel, en-tete institutionnel) au gabarit
  officiel connu. Un sceau copie-colle ou grossierement modifie
  degrade fortement ce score.

Ces signaux sont fusionnes en un score d'authenticite (0-100)
entierement explique, avec le detail de chaque signal detecte.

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

## Demo pour le jury

1. Onglet **Emettre (Administration)** — creer un document officiel
   avec un nom, une institution et un diplome. Telecharger l'image
   generee.
2. Onglet **Verifier** — soumettre cette meme image avec son numero :
   score de 100/100, authenticite confirmee par le registre.
3. Modifier le nom sur l'image et la soumettre a nouveau : les donnees
   signees du QR code affichent le vrai nom, different du texte modifie.
4. Soumettre une image avec un numero invente : le systeme indique
   qu'aucune correspondance n'existe dans le registre officiel.

## Structure du projet

```
veridoc/
├── backend/
│   ├── main.py                      # API FastAPI
│   ├── database.py                  # SQLite : registre + verifications
│   ├── engine/
│   │   ├── document_generator.py    # Emission de documents (cote admin)
│   │   ├── forensics.py             # ELA, EXIF, similarite structurelle
│   │   └── risk_engine.py           # Fusion registre + forensique
│   └── generated/                   # Documents emis (images PNG)
├── frontend/
│   └── index.html                   # Interface web (emission + verification)
└── requirements.txt
```

## Limites assumees (a mentionner devant le jury)

- L'ELA est plus fiable sur des images ayant deja subi au moins une
  compression JPEG ; son signal est plus faible sur un PNG natif
  jamais recompresse.
- Le registre est simule localement (SQLite) — un deploiement reel
  necessiterait une infrastructure partagee entre administrations,
  avec signature cryptographique de l'autorite emettrice.
- La comparaison de zones fixes (sceau, en-tete) suppose un gabarit
  connu par type de document — chaque nouvelle administration doit
  enregistrer son propre gabarit de reference.

## Perspectives d'amelioration

- Comparaison automatique (OCR) entre le texte et les donnees signees
- Extension a d'autres types de documents (actes de naissance,
  attestations CNSS/ANPE, permis de conduire)
- API publique pour integration dans les systemes RH et universitaires
