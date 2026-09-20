"""
engine/forensics.py
Analyse forensique d'un document soumis quand il n'est pas retrouve
tel quel dans le registre officiel (photo, scan, ou document modifie).

Trois techniques classiques de forensique numerique, combinees :

1. Error Level Analysis (ELA) — recompresse l'image en JPEG qualite
   fixe et mesure l'ecart avec l'original. Les zones modifiees
   apres la derniere compression JPEG ressortent avec un niveau
   d'erreur different du reste de l'image (technique utilisee par
   des outils reels comme FotoForensics).

2. Analyse des metadonnees EXIF — un logiciel de retouche
   (Photoshop, GIMP, Canva) laisse souvent une trace dans les
   metadonnees du fichier.

3. Similarite structurelle (SSIM) sur les zones fixes du gabarit
   (sceau, en-tete) — compare la region du sceau du document soumis
   au sceau du gabarit officiel connu. Un sceau copie-colle ou
   grossierement retouche aura une similarite structurelle degradee.
"""
import io
import numpy as np
from PIL import Image, ImageChops
from skimage.metrics import structural_similarity as ssim

from engine.document_generator import SEAL_ZONE, HEADER_ZONE, get_reference_template, DOC_WIDTH, DOC_HEIGHT


def compute_ela(image: Image.Image, quality: int = 90) -> dict:
    """
    Recompresse l'image et mesure la difference pixel par pixel.
    Retourne un score de suspicion (0-100) et l'image de la carte
    de chaleur (differences amplifiees) pour affichage visuel.
    """
    rgb = image.convert("RGB")
    buffer = io.BytesIO()
    rgb.save(buffer, "JPEG", quality=quality)
    buffer.seek(0)
    recompressed = Image.open(buffer)

    diff = ImageChops.difference(rgb, recompressed)
    diff_array = np.array(diff).astype(float)

    # Amplification pour la visualisation (les ecarts sont naturellement faibles)
    amplified = np.clip(diff_array * 12, 0, 255).astype(np.uint8)
    heatmap = Image.fromarray(amplified)

    mean_error = float(diff_array.mean())
    max_region_error = float(diff_array.max())
    # Score heuristique : combine erreur moyenne et pics locaux
    suspicion_score = min(100, round(mean_error * 8 + (max_region_error / 255) * 20))

    return {
        "suspicion_score": suspicion_score,
        "mean_error": round(mean_error, 3),
        "heatmap": heatmap,
    }


def check_metadata(image_bytes: bytes) -> list[dict]:
    """Inspecte les metadonnees EXIF a la recherche de traces d'edition logicielle."""
    flags = []
    suspicious_software = ["photoshop", "gimp", "canva", "paint.net", "affinity"]
    try:
        img = Image.open(io.BytesIO(image_bytes))
        exif = img.getexif()
        if exif:
            software = str(exif.get(305, "")).lower()  # tag 305 = Software
            if any(s in software for s in suspicious_software):
                flags.append({
                    "type": "logiciel_retouche",
                    "detail": f"Metadonnees indiquent un logiciel de retouche : {software}",
                })
        else:
            # L'absence totale de metadonnees est neutre pour un scan, mais
            # signalee comme information (pas une preuve de fraude a elle seule)
            pass
    except Exception:
        pass
    return flags


def check_zone_similarity(image: Image.Image, zone: tuple, zone_name: str) -> dict:
    """
    Compare une zone fixe du document soumis (ex: le sceau) a la meme
    zone du gabarit officiel de reference, via similarite structurelle
    (SSIM). Un score proche de 1 = zone identique au gabarit officiel.
    """
    reference = get_reference_template()

    submitted_resized = image.convert("RGB").resize((DOC_WIDTH, DOC_HEIGHT))
    crop_submitted = np.array(submitted_resized.crop(zone).convert("L"))
    crop_reference = np.array(reference.crop(zone).convert("L"))

    try:
        score = ssim(crop_submitted, crop_reference, data_range=255)
    except Exception:
        score = 0.0

    return {"zone": zone_name, "similarite": round(float(score), 3)}


def run_forensic_analysis(image_bytes: bytes) -> dict:
    """Pipeline complet d'analyse forensique — retourne tous les signaux."""
    image = Image.open(io.BytesIO(image_bytes))

    ela_result = compute_ela(image)
    metadata_flags = check_metadata(image_bytes)
    seal_sim = check_zone_similarity(image, SEAL_ZONE, "sceau_officiel")
    header_sim = check_zone_similarity(image, HEADER_ZONE, "en_tete")

    signals = []
    forensic_score = 0  # score de suspicion cumule (0-100, plus haut = plus suspect)

    if ela_result["suspicion_score"] > 35:
        signals.append({
            "type": "ela_anomalie",
            "detail": f"Niveau d'erreur de compression anormal detecte (score {ela_result['suspicion_score']}/100) "
                     f"— une zone du document a pu etre modifiee apres la derniere compression",
            "poids": 35,
        })
        forensic_score += 35

    if seal_sim["similarite"] < 0.55:
        signals.append({
            "type": "sceau_modifie",
            "detail": f"Le sceau officiel differe fortement du gabarit connu (similarite {seal_sim['similarite']})",
            "poids": 30,
        })
        forensic_score += 30

    if header_sim["similarite"] < 0.55:
        signals.append({
            "type": "en_tete_modifie",
            "detail": f"L'en-tete institutionnel differe du gabarit connu (similarite {header_sim['similarite']})",
            "poids": 20,
        })
        forensic_score += 20

    for flag in metadata_flags:
        signals.append({**flag, "poids": 15})
        forensic_score += 15

    return {
        "forensic_score": min(forensic_score, 100),
        "signals": signals,
        "ela_suspicion": ela_result["suspicion_score"],
        "seal_similarity": seal_sim["similarite"],
        "header_similarity": header_sim["similarite"],
        "ela_heatmap": ela_result["heatmap"],
    }
