"""
plagiat/securite.py
Mots de passe (scrypt) et jetons de session.
"""
import hashlib
import hmac
import secrets

N, R, P = 2 ** 14, 8, 1
MIN_LONGUEUR = 10


def verifier_robustesse(mot_de_passe: str) -> str | None:
    """Retourne un message d'erreur, ou None si le mot de passe convient."""
    if len(mot_de_passe) < MIN_LONGUEUR:
        return f"Le mot de passe doit contenir au moins {MIN_LONGUEUR} caracteres"
    if mot_de_passe.isalpha() or mot_de_passe.isdigit():
        return "Le mot de passe doit melanger lettres et chiffres ou symboles"
    return None


def hacher(mot_de_passe: str) -> str:
    sel = secrets.token_bytes(16)
    h = hashlib.scrypt(mot_de_passe.encode(), salt=sel, n=N, r=R, p=P)
    return f"scrypt${sel.hex()}${h.hex()}"


def verifier(mot_de_passe: str, enregistre: str) -> bool:
    try:
        _, sel, h = enregistre.split("$")
        calcule = hashlib.scrypt(mot_de_passe.encode(), salt=bytes.fromhex(sel), n=N, r=R, p=P)
        return hmac.compare_digest(calcule, bytes.fromhex(h))
    except ValueError:
        return False


def nouveau_jeton() -> str:
    return secrets.token_urlsafe(32)


def empreinte_jeton(jeton: str) -> str:
    """Seule l'empreinte est stockee : une base volee ne donne pas de session valide."""
    return hashlib.sha256(jeton.encode()).hexdigest()
