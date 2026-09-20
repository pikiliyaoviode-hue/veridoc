"""
main.py
API FastAPI de VeriDoc — verification d'authenticite de documents officiels.
"""
from fastapi import FastAPI, UploadFile, File, Form
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pathlib import Path

import database
from engine import document_generator, risk_engine

app = FastAPI(title="VeriDoc API", description="Verification d'authenticite de documents officiels")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

FRONTEND_DIR = Path(__file__).parent.parent / "frontend"


@app.post("/api/emettre")
def emettre_document(titulaire: str = Form(...), institution: str = Form(...),
                     filiere: str = Form(...), annee: str = Form(...)):
    """Cote administration : emet un nouveau document officiel et l'enregistre dans le registre."""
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


@app.get("/api/document/{numero}")
def telecharger_document(numero: str):
    doc = database.get_document_by_numero(numero)
    if not doc:
        return {"error": "Document introuvable"}
    return FileResponse(doc["chemin_fichier"], media_type="image/png", filename=f"{numero}.png")


@app.post("/api/verifier")
async def verifier_document(fichier: UploadFile = File(...), numero_document: str = Form(None)):
    """Cote verification : soumet une image et obtient un score d'authenticite explique."""
    image_bytes = await fichier.read()
    result = risk_engine.verify_document(image_bytes, numero_document)
    return result


@app.get("/api/registre")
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
    database.init_db()
    print("VeriDoc disponible sur http://localhost:8600")
    uvicorn.run(app, host="0.0.0.0", port=8600, log_level="warning")
