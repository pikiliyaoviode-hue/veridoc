"""
plagiat/api.py
Routes web du module plagiat : comptes, corpus, analyses, historique.
"""
import logging
import os
import re
import sqlite3
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile

from plagiat import db, securite
from plagiat.extraction import FORMATS, extraire_texte
from plagiat.reformulation import detecter
from plagiat.similarite import comparer

MAX_OCTETS = 10 * 1024 * 1024
COOKIE = "veridoc_session"
# Valeur calculee une fois : sert a garder le meme temps de reponse si l'e-mail n'existe pas
FAUX_HASH = securite.hacher("mot de passe factice")

router = APIRouter(prefix="/api/plagiat")


# ---------- securite des requetes ----------
def exiger_entete(request: Request):
    """Protection CSRF : un site tiers ne peut pas ajouter cet en-tete a une requete."""
    if request.method not in ("GET", "HEAD") and request.headers.get("x-requested-with") != "veridoc":
        raise HTTPException(403, "Requete refusee")


def utilisateur_courant(request: Request) -> dict:
    jeton = request.cookies.get(COOKIE, "")
    utilisateur = db.utilisateur_de_session(securite.empreinte_jeton(jeton)) if jeton else None
    if not utilisateur:
        raise HTTPException(401, "Connexion requise")
    return utilisateur


def exiger_role(*roles):
    def verifier(utilisateur: dict = Depends(utilisateur_courant)) -> dict:
        if utilisateur["role"] not in roles:
            raise HTTPException(403, "Droits insuffisants")
        return utilisateur
    return verifier


# ---------- compte ----------
@router.post("/connexion", dependencies=[Depends(exiger_entete)])
def connexion(response: Response, email: str = Form(...), mot_de_passe: str = Form(...)):
    u = db.utilisateur_par_email(email)
    bloque = u and u["bloque_jusqua"] and u["bloque_jusqua"] > db.maintenant().isoformat()
    ok = securite.verifier(mot_de_passe, u["mot_de_passe"] if u else FAUX_HASH)
    if bloque:
        raise HTTPException(429, "Trop d'echecs : reessayez dans quelques minutes")
    if not u or not u["actif"] or not ok:
        if u:
            db.noter_echec(u["id"])
        db.journaliser(u["id"] if u else None, "connexion_echec", None)
        raise HTTPException(401, "E-mail ou mot de passe incorrect")
    db.noter_succes(u["id"])
    jeton = securite.nouveau_jeton()
    db.creer_session(securite.empreinte_jeton(jeton), u["id"])
    response.set_cookie(COOKIE, jeton, httponly=True, samesite="strict", path="/",
                        secure=bool(os.environ.get("VERIDOC_HTTPS")),
                        max_age=int(db.DUREE_SESSION.total_seconds()))
    db.journaliser(u["id"], "connexion")
    return {"nom": u["nom"], "role": u["role"]}


@router.post("/deconnexion", dependencies=[Depends(exiger_entete)])
def deconnexion(request: Request, response: Response):
    jeton = request.cookies.get(COOKIE, "")
    if jeton:
        db.supprimer_session(securite.empreinte_jeton(jeton))
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@router.get("/moi")
def moi(u: dict = Depends(utilisateur_courant)):
    return {"nom": u["nom"], "email": u["email"], "role": u["role"]}


# ---------- utilisateurs (administrateur) ----------
admin = exiger_role("administrateur")


@router.get("/utilisateurs")
def lister_utilisateurs(_: dict = Depends(admin)):
    return db.lister_utilisateurs()


@router.post("/utilisateurs", dependencies=[Depends(exiger_entete)])
def creer_utilisateur(email: str = Form(...), nom: str = Form(...), role: str = Form(...),
                      mot_de_passe: str = Form(...), u: dict = Depends(admin)):
    if role not in db.ROLES:
        raise HTTPException(422, "Role inconnu")
    if not re.fullmatch(r"[^@\s]{1,64}@[^@\s]{1,120}", email) or not 1 <= len(nom.strip()) <= 80:
        raise HTTPException(422, "E-mail ou nom invalide")
    erreur = securite.verifier_robustesse(mot_de_passe)
    if erreur:
        raise HTTPException(422, erreur)
    try:
        nouvel_id = db.creer_utilisateur(email, nom, role, securite.hacher(mot_de_passe))
    except sqlite3.IntegrityError:
        raise HTTPException(409, "Cet e-mail existe deja")
    db.journaliser(u["id"], "creation_compte", f"{email} ({role})")
    return {"id": nouvel_id}


@router.post("/utilisateurs/{utilisateur_id}/actif", dependencies=[Depends(exiger_entete)])
def activer(utilisateur_id: int, actif: bool = Form(...), u: dict = Depends(admin)):
    cible = next((x for x in db.lister_utilisateurs() if x["id"] == utilisateur_id), None)
    if not cible:
        raise HTTPException(404, "Utilisateur introuvable")
    if not actif and cible["role"] == "administrateur" and db.nb_administrateurs_actifs() <= 1:
        raise HTTPException(409, "Impossible de desactiver le dernier administrateur")
    db.changer_actif(utilisateur_id, actif)
    db.journaliser(u["id"], "activation" if actif else "desactivation", cible["email"])
    return {"ok": True}


# ---------- fichiers ----------
def _lire(fichier: UploadFile) -> tuple[str, str]:
    """Valide un fichier recu et retourne (nom sur, texte)."""
    nom = Path((fichier.filename or "").replace("\\", "/")).name
    nom = re.sub(r"[^\w\-. ()]", "_", nom)[-100:]
    if Path(nom).suffix.lower() not in FORMATS:
        raise HTTPException(400, "Formats acceptes : PDF, DOCX, TXT")
    contenu = fichier.file.read(MAX_OCTETS + 1)
    if len(contenu) > MAX_OCTETS:
        raise HTTPException(413, "Fichier trop volumineux (10 Mo maximum)")
    with tempfile.TemporaryDirectory() as dossier:
        chemin = Path(dossier) / ("document" + Path(nom).suffix.lower())
        chemin.write_bytes(contenu)
        try:
            return nom, extraire_texte(chemin)
        except Exception:
            raise HTTPException(400, "Impossible de lire du texte dans ce fichier (abime ou scanne ?)")


# ---------- corpus ----------
@router.get("/corpus")
def lister_corpus(archives: bool = False, u: dict = Depends(utilisateur_courant)):
    return db.lister_references(avec_archives=archives and u["role"] == "administrateur")


@router.post("/corpus", dependencies=[Depends(exiger_entete)])
def ajouter_au_corpus(fichier: UploadFile = File(...),
                      u: dict = Depends(exiger_role("administrateur", "enseignant"))):
    nom, texte = _lire(fichier)
    doc_id = db.ajouter_reference(nom, texte, u["id"])
    db.journaliser(u["id"], "ajout_corpus", nom)
    return {"id": doc_id, "nom": nom}


@router.post("/corpus/{doc_id}/archive", dependencies=[Depends(exiger_entete)])
def archiver(doc_id: int, archive: bool = Form(...), u: dict = Depends(admin)):
    if not db.archiver_reference(doc_id, archive):
        raise HTTPException(404, "Document introuvable")
    db.journaliser(u["id"], "archivage_corpus" if archive else "restauration_corpus", str(doc_id))
    return {"ok": True}


# ---------- analyses ----------
@router.post("/analyser", dependencies=[Depends(exiger_entete)])
def analyser(fichier: UploadFile = File(...),
             u: dict = Depends(exiger_role("administrateur", "enseignant"))):
    nom, texte = _lire(fichier)
    sources = db.textes_references()
    if not sources:
        raise HTTPException(400, "Le corpus est vide : ajoutez d'abord des documents de reference")
    # Si le modele est indisponible, la copie mot a mot reste affichee
    try:
        reformulations = detecter(texte, sources)
    except Exception:
        logging.exception("Detection de phrases proches impossible")
        reformulations = None
    resultat = {**comparer(texte, sources), "reformulations": reformulations, "nb_sources": len(sources)}
    resultat["id"] = db.enregistrer_analyse(u["id"], nom, resultat)
    resultat["nom_fichier"] = nom
    db.journaliser(u["id"], "analyse", f"{nom} : {resultat['pourcentage_total']} %")
    return resultat


@router.get("/analyses")
def historique(u: dict = Depends(utilisateur_courant)):
    tout = u["role"] in ("administrateur", "responsable")
    return db.lister_analyses(None if tout else u["id"])


@router.get("/analyses/{analyse_id}")
def lire_analyse(analyse_id: int, u: dict = Depends(utilisateur_courant)):
    a = db.lire_analyse(analyse_id)
    tout = u["role"] in ("administrateur", "responsable")
    if not a or (not tout and a["utilisateur_id"] != u["id"]):
        raise HTTPException(404, "Analyse introuvable")
    return {**a["resultat"], "id": a["id"], "nom_fichier": a["nom_fichier"]}
