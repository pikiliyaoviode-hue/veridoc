"""
plagiat/api.py
Routes web du module plagiat. Reservees a l'enseignant (cle administrateur).
"""
import logging
import re
import tempfile
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, UploadFile

from plagiat.extraction import FORMATS, extraire_texte
from plagiat.reformulation import detecter
from plagiat.similarite import comparer

CORPUS = Path(__file__).parent.parent / "corpus"
MAX_OCTETS = 10 * 1024 * 1024

router = APIRouter(prefix="/api/plagiat")


def _lire(fichier: UploadFile) -> tuple[str, bytes, str]:
    """Valide un fichier recu et retourne (nom sur, contenu, texte)."""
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
            texte = extraire_texte(chemin)
        except Exception:
            raise HTTPException(400, "Impossible de lire du texte dans ce fichier (abime ou scanne ?)")
    return nom, contenu, texte


def _fichiers_corpus() -> list[Path]:
    CORPUS.mkdir(exist_ok=True)
    return sorted(f for f in CORPUS.iterdir() if f.suffix.lower() in FORMATS)


@router.get("/corpus")
def lister_corpus():
    return [f.name for f in _fichiers_corpus()]


@router.post("/corpus")
def ajouter_au_corpus(fichier: UploadFile = File(...)):
    nom, contenu, _ = _lire(fichier)
    CORPUS.mkdir(exist_ok=True)
    try:
        with open(CORPUS / nom, "xb") as sortie:
            sortie.write(contenu)
    except FileExistsError:
        raise HTTPException(409, f"{nom} est deja dans le corpus")
    return {"nom": nom}


@router.post("/analyser")
def analyser(fichier: UploadFile = File(...)):
    _, _, texte = _lire(fichier)
    sources, ignores = {}, []
    for f in _fichiers_corpus():
        try:
            sources[f.name] = extraire_texte(f)
        except Exception:
            ignores.append(f.name)
    if not sources:
        raise HTTPException(400, "Le corpus est vide : ajoutez d'abord des documents de reference")
    # Si le modele est indisponible, la copie mot a mot reste affichee
    try:
        reformulations = detecter(texte, sources)
    except Exception:
        logging.exception("Detection de reformulation impossible")
        reformulations = None
    return {**comparer(texte, sources), "reformulations": reformulations,
            "nb_sources": len(sources), "ignores": ignores}
