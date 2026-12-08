"""
plagiat/similarite.py
Detection de copie mot a mot par sequences de N mots consecutifs.
La casse, les accents et la ponctuation sont ignores.
"""
import re
import unicodedata

N = 5  # nombre de mots consecutifs identiques pour signaler une copie


def _mots(texte: str) -> list[tuple[str, int, int]]:
    """Liste de (mot normalise, debut, fin) dans le texte d'origine."""
    resultat = []
    for m in re.finditer(r"\w+", unicodedata.normalize("NFC", texte)):
        decompose = unicodedata.normalize("NFKD", m.group().lower())
        mot = "".join(c for c in decompose if not unicodedata.combining(c))
        resultat.append((mot, m.start(), m.end()))
    return resultat


def _sequences(mots) -> list[tuple]:
    return [tuple(m[0] for m in mots[i:i + N]) for i in range(len(mots) - N + 1)]


def comparer(texte: str, sources: dict[str, str]) -> dict:
    """Compare un texte a des sources {nom: texte}."""
    texte = unicodedata.normalize("NFC", texte)
    mots = _mots(texte)
    sequences = _sequences(mots)
    couverts_total = set()
    details = []

    for nom, contenu in sources.items():
        connues = set(_sequences(_mots(contenu)))
        couverts = {i + k for i, s in enumerate(sequences) if s in connues for k in range(N)}
        if not couverts:
            continue
        couverts_total |= couverts

        passages, debut = [], None
        for i in range(len(mots) + 1):
            if i in couverts and debut is None:
                debut = i
            elif i not in couverts and debut is not None:
                passages.append(texte[mots[debut][1]:mots[i - 1][2]])
                debut = None

        details.append({
            "source": nom,
            "pourcentage": round(100 * len(couverts) / len(mots), 1),
            "passages": passages,
        })

    # Decoupe le texte en segments copies / non copies, pour le surlignage
    segments, fin = [], 0
    i = 0
    while i < len(mots):
        if i not in couverts_total:
            i += 1
            continue
        j = i
        while j + 1 < len(mots) and j + 1 in couverts_total:
            j += 1
        debut, nouvelle_fin = mots[i][1], mots[j][2]
        if debut > fin:
            segments.append({"texte": texte[fin:debut], "copie": False})
        segments.append({"texte": texte[debut:nouvelle_fin], "copie": True})
        fin, i = nouvelle_fin, j + 1
    if fin < len(texte):
        segments.append({"texte": texte[fin:], "copie": False})

    return {
        "segments": segments,
        "pourcentage_total": round(100 * len(couverts_total) / len(mots), 1) if mots else 0.0,
        "sources": sorted(details, key=lambda d: d["pourcentage"], reverse=True),
    }
