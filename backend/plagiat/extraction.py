"""
plagiat/extraction.py
Extrait le texte brut d'un fichier PDF, DOCX ou TXT.
"""
import re
from pathlib import Path

from docx import Document
from pypdf import PdfReader

FORMATS = {".pdf", ".docx", ".txt"}


def _lire_pdf(chemin: Path) -> str:
    return "\n".join(page.extract_text() or "" for page in PdfReader(chemin).pages)


def _lire_docx(chemin: Path) -> str:
    doc = Document(str(chemin))
    blocs = [p.text for p in doc.paragraphs]
    blocs += [c.text for t in doc.tables for ligne in t.rows for c in ligne.cells]
    return "\n".join(blocs)


def _lire_txt(chemin: Path) -> str:
    donnees = chemin.read_bytes()
    try:
        return donnees.decode("utf-8-sig")
    except UnicodeDecodeError:
        return donnees.decode("cp1252", errors="replace")  # fichiers Windows


def extraire_texte(chemin) -> str:
    chemin = Path(chemin)
    lecteurs = {".pdf": _lire_pdf, ".docx": _lire_docx, ".txt": _lire_txt}
    lecteur = lecteurs.get(chemin.suffix.lower())
    if not lecteur:
        raise ValueError(f"Format non pris en charge : {chemin.suffix}")
    texte = lecteur(chemin)
    texte = re.sub(r"(\w)-\n(\w)", r"\1\2", texte)  # mots coupes en fin de ligne
    texte = re.sub(r"\s+", " ", texte).strip()
    if not texte:
        raise ValueError("Aucun texte trouve (PDF scanne ? l'OCR n'est pas encore gere)")
    return texte
