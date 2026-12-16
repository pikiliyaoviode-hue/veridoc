"""
plagiat/externe.py
Recherche de sources externes (Wikipedia, arXiv) pour un document analyse.

Regles respectees (documentation officielle de ces services) :
  - arXiv : au plus une requete toutes les 3 secondes, une seule connexion a la fois
  - Wikimedia : requetes en serie, User-Agent descriptif avec un contact, parametre maxlag
  - seuls de courts extraits (12 mots maximum) quittent le serveur, jamais le document
  - les reponses sont gardees en cache 7 jours pour economiser les quotas

Test en direct depuis votre PC :
    python -m plagiat.externe "une phrase exacte copiee depuis Wikipedia"
"""
import json
import logging
import os
import re
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zlib

from plagiat import db
from plagiat.similarite import comparer

CONTACT = os.environ.get("VERIDOC_CONTACT", "projet universitaire")
USER_AGENT = f"VeriDoc/1.0 ({CONTACT}) python-urllib"

NB_PASSAGES = 30          # passages interroges par analyse (cahier des charges, 7.3)
PASSAGES_ARXIV = 6        # arXiv limite a 1 requete / 3 s : on n'y envoie que les premiers
MOTS_PAR_PASSAGE = 12
RESULTATS = 3             # resultats lus pour chaque requete
MAX_DOCUMENTS = 40        # documents externes compares au maximum
MAX_REPONSE = 3_000_000   # octets
MAX_TEXTE = 400_000       # caracteres gardes par page

HOTES = {"fr.wikipedia.org", "en.wikipedia.org", "export.arxiv.org"}
INTERVALLES = {"wikimedia": 0.3, "export.arxiv.org": 3.2}

_verrous = {g: threading.Lock() for g in INTERVALLES}
_dernier: dict = {}
_places = threading.Semaphore(2)   # recherches externes simultanees au maximum


class ErreurExterne(Exception):
    def __init__(self, message, bloquant=False):
        super().__init__(message)
        self.bloquant = bloquant   # vrai : on arrete d'interroger cette source pour cette analyse


# ---------- acces reseau ----------
class _SansRedirection(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None   # une redirection vers un autre site serait refusee


_opener = urllib.request.build_opener(_SansRedirection)


def _groupe(hote: str) -> str:
    return "wikimedia" if hote.endswith(".wikipedia.org") else hote


def http_get(url: str, params: dict, timeout: float = 10) -> bytes:
    adresse = url + "?" + urllib.parse.urlencode(params)
    p = urllib.parse.urlparse(adresse)
    if p.scheme != "https" or p.hostname not in HOTES:
        raise ErreurExterne("Hote non autorise")
    groupe = _groupe(p.hostname)
    with _verrous[groupe]:   # une seule requete a la fois par service, espacees
        attente = INTERVALLES[groupe] - (time.monotonic() - _dernier.get(groupe, 0))
        if attente > 0:
            time.sleep(attente)
        try:
            requete = urllib.request.Request(
                adresse, headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"})
            with _opener.open(requete, timeout=timeout) as r:
                donnees = r.read(MAX_REPONSE + 1)
                compresse = r.headers.get("Content-Encoding") == "gzip"
        except urllib.error.HTTPError as e:
            raise ErreurExterne(f"HTTP {e.code}", bloquant=e.code in (403, 429, 503)) from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise ErreurExterne(f"requete echouee ({e})") from e
        finally:
            _dernier[groupe] = time.monotonic()
    if compresse:
        donnees = zlib.decompressobj(16 + zlib.MAX_WBITS).decompress(donnees, MAX_REPONSE + 1)
    if len(donnees) > MAX_REPONSE:
        raise ErreurExterne("reponse trop volumineuse")
    return donnees


def _en_cache(cle: str, obtenir):
    valeur = db.cache_lire(cle)
    if valeur is not None:
        return json.loads(valeur)
    resultat = obtenir()
    db.cache_ecrire(cle, json.dumps(resultat, ensure_ascii=False))
    return resultat


# ---------- sources ----------
def _nettoyer(phrase: str) -> str:
    """Garde les mots seuls : rien dans la phrase ne peut etre pris pour une syntaxe de recherche."""
    return " ".join(re.findall(r"\w+", phrase))


def _json(donnees: bytes) -> dict:
    try:
        d = json.loads(donnees)
    except ValueError as e:
        raise ErreurExterne("reponse illisible") from e
    if "error" in d:
        code = d["error"].get("code", "inconnue") if isinstance(d["error"], dict) else "inconnue"
        raise ErreurExterne(f"erreur de l'API ({code})", bloquant=code == "maxlag")
    return d


def chercher_wikipedia(langue: str, phrase: str) -> list:
    d = _json(http_get(f"https://{langue}.wikipedia.org/w/api.php", {
        "action": "query", "list": "search", "srsearch": f'"{_nettoyer(phrase)}"',
        "srlimit": RESULTATS, "srnamespace": 0, "srwhat": "text",
        "format": "json", "formatversion": 2, "maxlag": 5}))
    return [{"titre": r["title"]} for r in d.get("query", {}).get("search", []) if r.get("title")]


def texte_wikipedia(langue: str, titre: str) -> str:
    d = _json(http_get(f"https://{langue}.wikipedia.org/w/api.php", {
        "action": "query", "prop": "extracts", "explaintext": 1, "exlimit": 1, "titles": titre,
        "redirects": 1, "format": "json", "formatversion": 2, "maxlag": 5}))
    pages = d.get("query", {}).get("pages", [])
    return (pages[0].get("extract") or "")[:MAX_TEXTE] if pages else ""


def url_wikipedia(langue: str, titre: str) -> str:
    return f"https://{langue}.wikipedia.org/wiki/" + urllib.parse.quote(titre.replace(" ", "_"))


def chercher_arxiv(phrase: str) -> list:
    """arXiv ne donne que le titre et le resume : la comparaison porte sur ce texte."""
    donnees = http_get("https://export.arxiv.org/api/query", {
        "search_query": f'all:"{_nettoyer(phrase)}"', "start": 0, "max_results": RESULTATS})
    if re.search(rb"<!(DOCTYPE|ENTITY)", donnees, re.I):   # protege contre les entites XML piegees
        raise ErreurExterne("reponse XML refusee")
    try:
        racine = ET.fromstring(donnees)
    except ET.ParseError as e:
        raise ErreurExterne("reponse illisible") from e
    ns = {"a": "http://www.w3.org/2005/Atom"}
    trouves = []
    for e in racine.findall("a:entry", ns):
        url = e.findtext("a:id", "", ns).strip().replace("http://", "https://", 1)
        if not url.startswith("https://arxiv.org/"):
            continue
        titre = " ".join(e.findtext("a:title", "", ns).split())
        resume = " ".join(e.findtext("a:summary", "", ns).split())
        trouves.append({"titre": titre, "url": url, "texte": f"{titre}. {resume}"})
    return trouves


# ---------- choix des passages ----------
def _norm(texte: str) -> str:
    d = unicodedata.normalize("NFKD", texte.lower())
    return " ".join(re.findall(r"\w+", "".join(c for c in d if not unicodedata.combining(c))))


def choisir_passages(texte: str, deja_copies=(), n=NB_PASSAGES, mots=MOTS_PAR_PASSAGE) -> list:
    """Une trentaine de passages repartis sur tout le document : les `mots` premiers mots
    de phrases assez longues. Les passages deja retrouves dans le corpus interne sont ecartes."""
    copies = [_norm(c) for c in deja_copies]
    candidats, vus = [], set()
    for phrase in re.split(r"(?<=[.!?;])\s+", texte):
        extrait = phrase.split()[:mots]
        if len(extrait) < mots:
            continue
        passage = " ".join(extrait)
        cle = _norm(passage)
        if cle in vus or any(cle in c for c in copies):
            continue
        vus.add(cle)
        candidats.append(passage)
    if len(candidats) <= n:
        return candidats
    pas = len(candidats) / n   # echantillon regulier, sur tout le document
    return [candidats[int(i * pas)] for i in range(n)]


def langue_dominante(texte: str) -> str:
    mots = re.findall(r"[a-zA-ZÀ-ÿ]+", texte.lower())
    fr = sum(m in {"le", "la", "les", "des", "du", "de", "et", "un", "une", "est", "que", "pour", "dans"} for m in mots)
    en = sum(m in {"the", "of", "and", "to", "is", "that", "for", "with", "in", "are", "this"} for m in mots)
    return "en" if en > fr else "fr"


# ---------- recherche ----------
def rechercher(texte: str, deja_copies=(), progression=lambda fait, total: None) -> dict:
    passages = choisir_passages(texte, deja_copies)
    langue = langue_dominante(texte)
    candidats: dict = {}
    requetes = erreurs = 0
    bloquees: set = set()

    for i, passage in enumerate(passages):
        etapes = [("wikipedia", lambda p=passage: chercher_wikipedia(langue, p))]
        if i < PASSAGES_ARXIV:
            etapes.append(("arxiv", lambda p=passage: chercher_arxiv(p)))
        for source, chercher in etapes:
            if source in bloquees:
                continue
            requetes += 1
            try:
                for t in _en_cache(f"{source}:{langue}:{_norm(passage)}", chercher)[:RESULTATS]:
                    if source == "wikipedia":
                        url = url_wikipedia(langue, t["titre"])
                        if url in candidats or len(candidats) >= MAX_DOCUMENTS:
                            continue
                        contenu = _en_cache(f"page:{langue}:{t['titre']}",
                                            lambda t=t: texte_wikipedia(langue, t["titre"]))
                        etiquette = f"Wikipedia ({langue}) : {t['titre']}"
                    else:
                        url, contenu = t["url"], t["texte"]
                        etiquette = f"arXiv : {t['titre']} (titre et resume)"
                        if url in candidats or len(candidats) >= MAX_DOCUMENTS:
                            continue
                    candidats[url] = {"etiquette": etiquette, "texte": contenu}
            except ErreurExterne as e:
                erreurs += 1
                logging.warning("Recherche %s : %s", source, e)
                if e.bloquant:
                    bloquees.add(source)
        progression(i + 1, len(passages))

    sources = {u: c["texte"] for u, c in candidats.items() if c["texte"]}
    trouvees = comparer(texte, sources)["sources"] if sources else []
    return {
        "sources": [{"source": candidats[s["source"]]["etiquette"], "url": s["source"],
                     "pourcentage": s["pourcentage"], "passages": s["passages"][:3]} for s in trouvees],
        "passages_testes": len(passages), "requetes": requetes, "erreurs": erreurs,
        "documents_compares": len(sources), "services_bloques": sorted(bloquees),
    }


def lancer(analyse_id: int, texte: str, deja_copies=()):
    """Demarre la recherche en arriere-plan ; l'etat se lit dans la base."""
    db.externe_creer(analyse_id)

    def tache():
        with _places:
            try:
                resultat = rechercher(texte, deja_copies,
                                      lambda fait, total: db.externe_progres(analyse_id, fait, total))
                db.externe_terminer(analyse_id, "termine", resultat, None)
            except Exception:
                logging.exception("Recherche externe interrompue")
                db.externe_terminer(analyse_id, "erreur", None, "La recherche externe a echoue")

    threading.Thread(target=tache, daemon=True).start()


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    if len(sys.argv) != 2:
        sys.exit('Usage : python -m plagiat.externe "une phrase de 8 mots ou plus"')
    phrase = sys.argv[1]
    print(f"User-Agent : {USER_AGENT}\n")
    for nom, appel in [("Wikipedia fr", lambda: chercher_wikipedia("fr", phrase)),
                       ("Wikipedia en", lambda: chercher_wikipedia("en", phrase)),
                       ("arXiv", lambda: chercher_arxiv(phrase))]:
        try:
            trouves = appel()
            print(f"{nom} : {len(trouves)} resultat(s)")
            for t in trouves:
                print("   -", t["titre"][:90])
        except ErreurExterne as e:
            print(f"{nom} : ERREUR {e}")
