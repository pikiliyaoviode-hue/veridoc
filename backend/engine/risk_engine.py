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

import database
from engine import forensics


def _image_to_base64(image) -> str:
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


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
            "document_registre": doc_by_hash, "analyse_forensique": None,
        }

    doc_by_numero = database.get_document_by_numero(numero_document) if numero_document else None

    forensic = forensics.run_forensic_analysis(image_bytes)
    signals.extend(forensic["signals"])

    if doc_by_numero:
        score = max(0, 25 - forensic["forensic_score"])
        statut = "suspect_modifie"
        signals.insert(0, {
            "type": "numero_connu_fichier_different",
            "detail": f"Le numero {numero_document} existe dans le registre mais le fichier soumis "
                     f"ne correspond pas a l'original enregistre — le document a probablement ete modifie",
            "poids": 40,
        })
    else:
        base_score = max(10, 55 - forensic["forensic_score"])
        score = min(base_score, 55)
        statut = "non_verifiable" if forensic["forensic_score"] < 35 else "suspect_falsifie"
        signals.insert(0, {
            "type": "absence_registre",
            "detail": "Aucun document correspondant trouve dans le registre officiel"
                     + (f" pour le numero {numero_document}" if numero_document else " (aucun numero fourni)"),
            "poids": 20,
        })

    database.log_verification(numero_document, hash_soumis, score, statut, json.dumps(signals))

    return {
        "score_authenticite": round(score),
        "statut": statut,
        "signaux": signals,
        "document_registre": doc_by_numero,
        "analyse_forensique": {
            "score_suspicion": forensic["forensic_score"],
            "ela_suspicion": forensic["ela_suspicion"],
            "similarite_sceau": forensic["seal_similarity"],
            "similarite_entete": forensic["header_similarity"],
            "carte_chaleur_base64": _image_to_base64(forensic["ela_heatmap"]),
        },
    }
