"""
plagiat/reformulation.py
Repere les phrases au sens proche de phrases du corpus (paraphrase),
a l'aide d'embeddings multilingues calcules localement.
"""
import re
from functools import lru_cache

import numpy as np

from plagiat.similarite import comparer

MODELE = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
SEUIL = 0.80       # similarite minimale ; a ajuster sur de vrais documents
MIN_MOTS = 7       # les phrases trop courtes donnent des faux positifs


@lru_cache(maxsize=1)
def _modele():
    from fastembed import TextEmbedding  # import tardif : lourd a charger
    return TextEmbedding(MODELE)


def encoder(phrases: list[str]) -> np.ndarray:
    v = np.array(list(_modele().embed(phrases)), dtype=float)
    return v / np.linalg.norm(v, axis=1, keepdims=True)


@lru_cache(maxsize=256)
def _encoder_source(phrases: tuple) -> np.ndarray:
    """Evite de recalculer le corpus a chaque analyse."""
    return encoder(list(phrases))


def decouper(texte: str) -> list[str]:
    phrases = re.split(r"(?<=[.!?;])\s+", texte)
    return [p.strip() for p in phrases if len(p.split()) >= MIN_MOTS]


def detecter(texte: str, sources: dict[str, str], seuil: float = SEUIL) -> list[dict]:
    # Les phrases deja copiees mot a mot sont signalees ailleurs
    phrases = [p for p in decouper(texte) if comparer(p, sources)["pourcentage_total"] < 60]
    if not phrases:
        return []
    vecteurs = encoder(phrases)
    meilleurs = [None] * len(phrases)

    for nom, contenu in sources.items():
        phrases_source = decouper(contenu)
        if not phrases_source:
            continue
        scores = vecteurs @ _encoder_source(tuple(phrases_source)).T
        for i, ligne in enumerate(scores):
            j = int(ligne.argmax())
            if ligne[j] >= seuil and (not meilleurs[i] or ligne[j] > meilleurs[i]["similarite"]):
                meilleurs[i] = {"phrase": phrases[i], "source": nom,
                                "phrase_source": phrases_source[j],
                                "similarite": round(float(ligne[j]), 2)}

    return sorted((m for m in meilleurs if m), key=lambda m: m["similarite"], reverse=True)
