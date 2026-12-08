"""
engine/signature.py
Signature Ed25519 des donnees d'un diplome, transportee dans le QR code.
"""
import base64
import json
from pathlib import Path

import cv2
import numpy as np
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

KEY_PATH = Path(__file__).parent.parent / "cle_privee.pem"
PREFIXE = "VERIDOC1"


def _cle_privee() -> Ed25519PrivateKey:
    """Charge la cle de l'emetteur, ou la cree au premier lancement."""
    if not KEY_PATH.exists():
        pem = Ed25519PrivateKey.generate().private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        KEY_PATH.write_bytes(pem)
        KEY_PATH.chmod(0o600)
    return serialization.load_pem_private_key(KEY_PATH.read_bytes(), password=None)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode()


def signer(donnees: dict) -> str:
    message = json.dumps(donnees, ensure_ascii=False, separators=(",", ":")).encode()
    return f"{PREFIXE}.{_b64(message)}.{_b64(_cle_privee().sign(message))}"


def verifier(contenu: str) -> dict | None:
    """Retourne les donnees signees, ou None si la signature est invalide."""
    try:
        prefixe, message_b64, signature_b64 = contenu.split(".")
        if prefixe != PREFIXE:
            return None
        message = base64.urlsafe_b64decode(message_b64)
        _cle_privee().public_key().verify(base64.urlsafe_b64decode(signature_b64), message)
        return json.loads(message)
    except (ValueError, InvalidSignature):
        return None


def lire_qr(image) -> str | None:
    """Decode le QR code d'une image PIL. None si aucun QR lisible."""
    pixels = np.array(image.convert("L"))
    for echelle in (1, 2):
        agrandi = cv2.resize(pixels, None, fx=echelle, fy=echelle, interpolation=cv2.INTER_CUBIC)
        try:
            texte, _, _ = cv2.QRCodeDetector().detectAndDecode(agrandi)
        except cv2.error:
            texte = ""
        if texte:
            return texte
    return None
