"""
engine/risk_engine.py
Orchestre la verification complete d'un document : croisement avec
le registre officiel puis, si necessaire, analyse forensique de
l'image, fusionnes en un score d'authenticite final explique.
"""
import hashlib
import json
import base64
import io

from PIL import Image

import database
from engine import forensics, signature


def _image_to_base64(image) -> str:
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


def _public(doc: dict | None) -> dict | None:
    """Retire le chemin du fichier sur le serveur avant de repondre."""
    return {k: v for k, v in doc.items() if k != "chemin_fichier"} if doc else None


def verify_document(image_bytes: bytes, numero_document: str = None) -> dict:
    hash_soumis = hashlib.sha256(image_bytes).hexdigest()
    signals = []

    doc_by_hash = database.get_document_by_hash(hash_soumis)
    if doc_by_hash:
        score = 100
        statut = "authentique"
        signals.append({
            "type": "correspondance_registre",
            "detail": f"Empreinte du fichier identique a celle enregistree pour le document "
                     f"{doc_by_hash['numero_document']} ({doc_by_hash['titulaire']}, {doc_by_hash['institution']})",
            "poids": 100,
        })
        database.log_verification(doc_by_hash["numero_document"], hash_soumis, score, statut, json.dumps(signals))
        return {
            "score_authenticite": score, "statut": statut, "signaux": signals,
            "document_registre": _public(doc_by_hash), "donnees_signees": None, "analyse_forensique": None,
        }

    contenu_qr = signature.lire_qr(Image.open(io.BytesIO(image_bytes)))
    donnees = signature.verifier(contenu_qr) if contenu_qr else None
    numero_saisi = numero_document
    if donnees and not numero_document:
        numero_document = donnees["numero"]
    doc_by_numero = database.get_document_by_numero(numero_document) if numero_document else None

    forensic = forensics.run_forensic_analysis(image_bytes)
    signals.extend(forensic["signals"])

    def ajouter(type_signal, detail):
        signals.insert(0, {"type": type_signal, "detail": detail, "poids": 40})

    # score = None : le systeme ne peut pas conclure seul
    if contenu_qr and not donnees:
        score, statut = 0, "signature_invalide"
        ajouter("signature_invalide", "Le QR code n'a pas ete signe par cet emetteur")
    elif donnees and numero_saisi and numero_saisi != donnees["numero"]:
        score, statut = 0, "suspect_falsifie"
        ajouter("numero_incoherent", "Le numero saisi differe du numero signe dans le QR code")
    elif donnees:
        score, statut = None, "signature_valide"
        ajouter("signature_valide", "QR code signe par l'emetteur. Comparez les donnees signees "
                "ci-dessous avec le texte du document : toute difference indique une falsification")
    elif doc_by_numero:
        score, statut = None, "a_verifier"
        ajouter("numero_connu_fichier_different", "Le numero existe dans le registre mais le fichier "
                "differe de l'original (scan, photo ou modification) et le QR code est illisible")
    else:
        score = None
        statut = "non_verifiable" if forensic["forensic_score"] < 35 else "suspect_falsifie"
        ajouter("absence_registre", "Aucun QR code lisible ni document correspondant dans le registre")

    database.log_verification(numero_document, hash_soumis, score, statut, json.dumps(signals))

    return {
        "score_authenticite": score,
        "statut": statut,
        "signaux": signals,
        "document_registre": _public(doc_by_numero), "donnees_signees": donnees,
        "analyse_forensique": {
            "score_suspicion": forensic["forensic_score"],
            "ela_suspicion": forensic["ela_suspicion"],
            "similarite_sceau": forensic["seal_similarity"],
            "similarite_entete": forensic["header_similarity"],
            "carte_chaleur_base64": _image_to_base64(forensic["ela_heatmap"]),
        },
    }
