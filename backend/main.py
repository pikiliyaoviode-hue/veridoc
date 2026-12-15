"""
main.py
API FastAPI de VeriDoc — verification d'authenticite de documents officiels.
"""
from fastapi import FastAPI, UploadFile, File, Form, Header, HTTPException, Depends
from fastapi.responses import FileResponse
from pathlib import Path
from contextlib import asynccontextmanager
from PIL import Image
import hmac
import io
import os

import database
from engine import document_generator, risk_engine
from plagiat import db as plagiat_db
from plagiat.api import router as routes_plagiat

MAX_OCTETS = 10 * 1024 * 1024


@asynccontextmanager
async def lifespan(app):
    database.init_db()
    plagiat_db.init()
    yield


app = FastAPI(title="VeriDoc API", description="Verification d'authenticite de documents officiels",
              lifespan=lifespan)


def exiger_admin(x_admin_key: str = Header("")):
    attendue = os.environ.get("VERIDOC_ADMIN_KEY", "")
    if not attendue:
        raise HTTPException(503, "VERIDOC_ADMIN_KEY non definie sur le serveur")
    if not hmac.compare_digest(x_admin_key.encode(), attendue.encode()):
        raise HTTPException(401, "Cle administrateur incorrecte")

FRONTEND_DIR = Path(__file__).parent.parent / "frontend"


app.include_router(routes_plagiat)


@app.get("/plagiat")
def page_plagiat():
    return FileResponse(str(FRONTEND_DIR / "plagiat.html"))


@app.post("/api/emettre", dependencies=[Depends(exiger_admin)])
def emettre_document(titulaire: str = Form(...), institution: str = Form(...),
                     filiere: str = Form(...), annee: str = Form(...)):
    """Cote administration : emet un nouveau document officiel et l'enregistre dans le registre."""
    if any(not v.strip() or len(v) > 80 for v in (titulaire, institution, filiere, annee)):
        raise HTTPException(422, "Chaque champ doit contenir de 1 a 80 caracteres")
    if sum(len(v.encode()) for v in (titulaire, institution, filiere, annee)) > 180:
        raise HTTPException(422, "Texte trop long : le QR code deviendrait illisible")
    numero = document_generator.generate_numero_document()
    result = document_generator.generate_diploma(titulaire, institution, filiere, annee, numero)

    database.enregistrer_document(
        numero=result["numero_document"], type_doc="diplome",
        titulaire=titulaire, institution=institution,
        hash_fichier=result["hash_fichier"], chemin_fichier=result["chemin_fichier"],
    )

    return {
        "numero_document": result["numero_document"],
        "hash_fichier": result["hash_fichier"],
        "url_telechargement": f"/api/document/{result['numero_document']}",
    }


@app.get("/api/document/{numero}", dependencies=[Depends(exiger_admin)])
def telecharger_document(numero: str):
    doc = database.get_document_by_numero(numero)
    if not doc:
        raise HTTPException(404, "Document introuvable")
    return FileResponse(doc["chemin_fichier"], media_type="image/png", filename=f"{numero}.png")


@app.post("/api/verifier")
async def verifier_document(fichier: UploadFile = File(...), numero_document: str = Form(None)):
    """Cote verification : soumet une image et obtient un score d'authenticite explique."""
    image_bytes = await fichier.read(MAX_OCTETS + 1)
    if len(image_bytes) > MAX_OCTETS:
        raise HTTPException(413, "Fichier trop volumineux (10 Mo maximum)")
    try:
        with Image.open(io.BytesIO(image_bytes)) as img:
            img.load()
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        raise HTTPException(400, "Le fichier n'est pas une image valide (PNG ou JPEG)")
    result = risk_engine.verify_document(image_bytes, numero_document)
    return result


@app.get("/api/registre", dependencies=[Depends(exiger_admin)])
def lister_registre():
    with database.get_conn() as conn:
        rows = conn.execute("""
            SELECT numero_document, type_document, titulaire, institution, date_emission
            FROM documents_emis ORDER BY date_emission DESC LIMIT 50
        """).fetchall()
        return [dict(r) for r in rows]


@app.get("/api/stats")
def stats():
    return database.get_stats()


@app.get("/")
def index():
    return FileResponse(str(FRONTEND_DIR / "index.html"))


if __name__ == "__main__":
    import uvicorn
    print("VeriDoc disponible sur http://localhost:8600")
    uvicorn.run(app, host="127.0.0.1", port=8600, log_level="warning")
