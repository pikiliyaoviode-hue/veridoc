"""
engine/document_generator.py
Genere un document officiel (diplome) avec une mise en page fixe et
reproductible : c'est ce gabarit fixe qui permet ensuite a l'analyse
forensique de comparer une zone precise (sceau, en-tete) entre un
document soumis et le gabarit officiel connu.
"""
import hashlib
import random
import string
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
import qrcode

from engine import signature

GENERATED_DIR = Path(__file__).parent.parent / "generated"
GENERATED_DIR.mkdir(exist_ok=True)

DOC_WIDTH, DOC_HEIGHT = 900, 650
HEADER_ZONE = (40, 30, 860, 120)
SEAL_ZONE = (700, 420, 850, 570)
SIGNATURE_ZONE = (60, 540, 350, 600)


def _load_font(size, bold=False):
    try:
        path = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold \
            else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
        return ImageFont.truetype(path, size)
    except Exception:
        return ImageFont.load_default(size)


def _draw_seal(draw: ImageDraw.ImageDraw, box):
    x0, y0, x1, y1 = box
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    r = (x1 - x0) / 2
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(150, 20, 20), width=4)
    draw.ellipse([cx - r + 10, cy - r + 10, cx + r - 10, cy + r - 10], outline=(150, 20, 20), width=2)
    font = _load_font(11, bold=True)
    draw.text((cx, cy - 20), "REPUBLIQUE", fill=(150, 20, 20), font=font, anchor="mm")
    draw.text((cx, cy), "TOGOLAISE", fill=(150, 20, 20), font=font, anchor="mm")
    draw.text((cx, cy + 20), "OFFICIEL", fill=(150, 20, 20), font=font, anchor="mm")


def generate_numero_document() -> str:
    return "DIP-" + "".join(random.choices(string.digits, k=4)) + "-" + \
           "".join(random.choices(string.ascii_uppercase, k=2))


def generate_diploma(titulaire: str, institution: str, filiere: str,
                     annee: str, numero_document: str) -> dict:
    img = Image.new("RGB", (DOC_WIDTH, DOC_HEIGHT), (250, 248, 240))
    draw = ImageDraw.Draw(img)

    draw.rectangle([15, 15, DOC_WIDTH - 15, DOC_HEIGHT - 15], outline=(30, 60, 120), width=3)
    draw.rectangle([22, 22, DOC_WIDTH - 22, DOC_HEIGHT - 22], outline=(30, 60, 120), width=1)

    font_title = _load_font(26, bold=True)
    font_sub = _load_font(14)
    draw.text((DOC_WIDTH / 2, 55), institution.upper(), fill=(30, 60, 120), font=font_title, anchor="mm")
    draw.text((DOC_WIDTH / 2, 90), "Ministere de l'Enseignement Superieur", fill=(80, 80, 80), font=font_sub, anchor="mm")
    draw.line([60, 120, DOC_WIDTH - 60, 120], fill=(30, 60, 120), width=2)

    font_body = _load_font(18)
    font_name = _load_font(28, bold=True)
    draw.text((DOC_WIDTH / 2, 180), "DIPLOME", fill=(20, 20, 20), font=_load_font(34, bold=True), anchor="mm")
    draw.text((DOC_WIDTH / 2, 230), "Il est certifie que", fill=(60, 60, 60), font=font_body, anchor="mm")
    draw.text((DOC_WIDTH / 2, 275), titulaire, fill=(20, 20, 20), font=font_name, anchor="mm")
    draw.text((DOC_WIDTH / 2, 320), "a obtenu le diplome de", fill=(60, 60, 60), font=font_body, anchor="mm")
    draw.text((DOC_WIDTH / 2, 360), filiere, fill=(20, 20, 20), font=_load_font(22, bold=True), anchor="mm")
    draw.text((DOC_WIDTH / 2, 400), f"Annee academique {annee}", fill=(60, 60, 60), font=font_body, anchor="mm")

    draw.line([60, 575, 350, 575], fill=(60, 60, 60), width=1)
    draw.text((60, 585), "Le Recteur", fill=(60, 60, 60), font=_load_font(12))
    draw.text((60, 460), f"N. {numero_document}", fill=(90, 90, 90), font=_load_font(13))

    _draw_seal(draw, SEAL_ZONE)

    contenu = signature.signer({
        "numero": numero_document, "titulaire": titulaire, "institution": institution,
        "filiere": filiere, "annee": annee,
    })
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=2)
    qr.add_data(contenu)
    qr.make()
    # Taille entiere par module (pas de redimensionnement qui deformerait le QR)
    qr.box_size = max(2, 190 // (qr.modules_count + 4))
    qr_img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
    img.paste(qr_img, (450 - qr_img.width // 2, 612 - qr_img.height))
    draw.text((450, 619), "Scanner pour verifier", fill=(90, 90, 90), font=_load_font(10), anchor="mm")

    filename = f"{numero_document}.png"
    filepath = GENERATED_DIR / filename
    img.save(filepath, "PNG")

    with open(filepath, "rb") as f:
        file_hash = hashlib.sha256(f.read()).hexdigest()

    return {"numero_document": numero_document, "chemin_fichier": str(filepath), "hash_fichier": file_hash}


def get_reference_template() -> Image.Image:
    """
    Genere un gabarit de reference vierge (memes zones fixes, sans nom
    personnalise) utilise par le module forensics pour comparer les
    zones structurelles (en-tete, sceau) d'un document soumis.
    """
    img = Image.new("RGB", (DOC_WIDTH, DOC_HEIGHT), (250, 248, 240))
    draw = ImageDraw.Draw(img)
    draw.rectangle([15, 15, DOC_WIDTH - 15, DOC_HEIGHT - 15], outline=(30, 60, 120), width=3)
    draw.rectangle([22, 22, DOC_WIDTH - 22, DOC_HEIGHT - 22], outline=(30, 60, 120), width=1)
    font_title = _load_font(26, bold=True)
    font_sub = _load_font(14)
    draw.text((DOC_WIDTH / 2, 55), "UNIVERSITE DE LOME", fill=(30, 60, 120), font=font_title, anchor="mm")
    draw.text((DOC_WIDTH / 2, 90), "Ministere de l'Enseignement Superieur", fill=(80, 80, 80), font=font_sub, anchor="mm")
    draw.line([60, 120, DOC_WIDTH - 60, 120], fill=(30, 60, 120), width=2)
    _draw_seal(draw, SEAL_ZONE)
    return img
