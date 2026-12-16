"""
plagiat/api.py
Routes web du module plagiat : comptes, corpus, analyses, historique.
"""
import logging
import os
import re
import sqlite3
import tempfile
from datetime import timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile

from plagiat import db, externe, rapport, securite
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
def _separer_source(cle: str) -> tuple[int | None, str]:
    """'memoire.pdf (n12)' -> (12, 'memoire.pdf')."""
    m = re.fullmatch(r"(.*) \(n(\d+)\)", cle)
    return (int(m.group(2)), m.group(1)) if m else (None, cle)


def _sources_des_alertes(resultat: dict, sources: dict) -> list:
    """Pour chaque passage copie, les documents de reference qui le contiennent."""
    liste = []
    for seg in resultat["segments"]:
        if not seg["copie"]:
            continue
        liste.append([
            {"id": _separer_source(d["source"])[0], "nom": _separer_source(d["source"])[1],
             "pourcentage": d["pourcentage"]}
            for d in comparer(seg["texte"], sources)["sources"]])
    return liste


def _acces(analyse_id: int, u: dict) -> tuple[dict, bool]:
    """Retourne (analyse, modifiable) ou refuse l'acces."""
    a = db.lire_analyse(analyse_id)
    voit_tout = u["role"] in ("administrateur", "responsable")
    if not a or (not voit_tout and a["utilisateur_id"] != u["id"]):
        raise HTTPException(404, "Analyse introuvable")
    return a, u["role"] == "administrateur" or a["utilisateur_id"] == u["id"] and u["role"] == "enseignant"


def _rapport(analyse_id: int, u: dict) -> dict:
    a, modifiable = _acces(analyse_id, u)
    r = rapport.construire(a, db.statuts_alertes(analyse_id), modifiable)
    r["externe"] = db.externe_lire(analyse_id)
    return r


@router.post("/analyser", dependencies=[Depends(exiger_entete)])
def analyser(fichier: UploadFile = File(...), chercher_sur_internet: bool = Form(False),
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
    resultat["alertes_sources"] = _sources_des_alertes(resultat, sources)
    analyse_id = db.enregistrer_analyse(u["id"], nom, resultat)
    db.journaliser(u["id"], "analyse", f"{nom} : {resultat['pourcentage_total']} %")
    if chercher_sur_internet:
        # Seuls de courts extraits (12 mots) quittent le serveur, jamais le document entier
        externe.lancer(analyse_id, texte, [seg["texte"] for seg in resultat["segments"] if seg["copie"]])
        db.journaliser(u["id"], "recherche_externe", f"analyse {analyse_id}")
    return _rapport(analyse_id, u)


@router.get("/analyses")
def historique(u: dict = Depends(utilisateur_courant)):
    tout = u["role"] in ("administrateur", "responsable")
    return db.lister_analyses(None if tout else u["id"])


@router.get("/analyses/{analyse_id}")
def lire_analyse(analyse_id: int, u: dict = Depends(utilisateur_courant)):
    return _rapport(analyse_id, u)


@router.get("/analyses/{analyse_id}/externe")
def etat_externe(analyse_id: int, u: dict = Depends(utilisateur_courant)):
    _acces(analyse_id, u)
    return db.externe_lire(analyse_id) or {"etat": "absente"}


@router.post("/analyses/{analyse_id}/alertes/{numero}", dependencies=[Depends(exiger_entete)])
def valider_alerte(analyse_id: int, numero: int, statut: str = Form(...), annotation: str = Form(""),
                   u: dict = Depends(utilisateur_courant)):
    r = _rapport(analyse_id, u)
    if not r["modifiable"]:
        raise HTTPException(403, "Droits insuffisants")
    if statut not in db.STATUTS or not any(a["numero"] == numero for a in r["alertes"]):
        raise HTTPException(422, "Alerte ou statut invalide")
    if len(annotation) > 500:
        raise HTTPException(422, "Annotation trop longue (500 caracteres maximum)")
    db.poser_statut(analyse_id, numero, statut, annotation.strip(), u["id"])
    db.journaliser(u["id"], "validation_alerte", f"analyse {analyse_id}, alerte {numero} : {statut}")
    return _rapport(analyse_id, u)


@router.get("/analyses/{analyse_id}/alertes/{numero}/source/{doc_id}")
def voir_source(analyse_id: int, numero: int, doc_id: int, u: dict = Depends(utilisateur_courant)):
    """Texte du document de reference avec le passage copie surligne.
    Reserve aux sources effectivement citees par cette alerte."""
    r = _rapport(analyse_id, u)
    alerte = next((a for a in r["alertes"] if a["numero"] == numero), None)
    if not alerte or not any(s["id"] == doc_id for s in alerte["sources"]):
        raise HTTPException(404, "Source introuvable")
    doc = db.lire_reference(doc_id)
    if not doc:
        raise HTTPException(404, "Source introuvable")
    vue = comparer(doc["texte"], {"passage": alerte["texte"]})
    return {"nom": doc["nom"], "segments": vue["segments"]}


@router.get("/analyses/{analyse_id}/pdf")
def exporter(analyse_id: int, u: dict = Depends(utilisateur_courant)):
    r = _rapport(analyse_id, u)
    auteur = next((x["auteur"] for x in db.lister_analyses() if x["id"] == analyse_id), "")
    nom = re.sub(r"[^\w\-]", "_", Path(r["nom_fichier"]).stem)[:60] or "rapport"
    db.journaliser(u["id"], "export_pdf", f"analyse {analyse_id}")
    return Response(rapport.exporter_pdf(r, auteur), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="rapport_{nom}.pdf"'})


# ---------- tableau de bord ----------
JOURS_AFFICHES = 14


@router.get("/statistiques")
def statistiques(u: dict = Depends(utilisateur_courant)):
    """Administrateur et responsable : toutes les analyses. Enseignant : les siennes."""
    global_ = u["role"] in ("administrateur", "responsable")
    lignes = db.analyses_detaillees(None if global_ else u["id"])
    statuts = db.statuts_pour([l["id"] for l in lignes])

    rapports = [rapport.construire(l, statuts.get(l["id"], {}), False) for l in lignes]
    repartition = {"vert": 0, "orange": 0, "rouge": 0}
    alertes = {"a_verifier": 0, "faux_positif": 0, "confirme": 0}
    risques = []
    par_jour: dict = {}
    for l, r in zip(lignes, rapports):
        repartition[r["niveau"]] += 1
        par_jour[l["cree_le"][:10]] = par_jour.get(l["cree_le"][:10], 0) + 1
        a_verifier = 0
        for a in r["alertes"]:
            alertes[a["statut"]] += 1
            a_verifier += a["statut"] == "a_verifier"
        if r["niveau"] == "rouge":
            risques.append({"id": l["id"], "nom_fichier": l["nom_fichier"], "auteur": l["auteur"],
                            "taux": r["taux"], "cree_le": l["cree_le"], "a_verifier": a_verifier})
    risques.sort(key=lambda x: x["taux"], reverse=True)

    aujourdhui = db.maintenant().date()
    jours = [{"jour": str(j), "nb": par_jour.get(str(j), 0)}
             for j in (aujourdhui - timedelta(days=k) for k in range(JOURS_AFFICHES - 1, -1, -1))]
    return {
        "perimetre": "toutes les analyses" if global_ else "vos analyses",
        "nb_analyses": len(lignes),
        "taux_moyen": round(sum(r["taux"] for r in rapports) / len(rapports), 1) if rapports else 0.0,
        "nb_documents_reference": len(db.lister_references()),
        "nb_comptes": len(db.lister_utilisateurs()) if u["role"] == "administrateur" else None,
        "repartition": repartition, "alertes": alertes, "jours": jours,
        "documents_a_risque": risques[:10],
        "seuils": {"orange": rapport.SEUIL_ORANGE, "rouge": rapport.SEUIL_ROUGE},
    }
