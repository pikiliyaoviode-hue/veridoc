"""
database.py
Registre officiel des documents emis (empreintes cryptographiques) et
journal des verifications effectuees.
"""
import sqlite3
from pathlib import Path
from datetime import datetime
from contextlib import contextmanager

DB_PATH = Path(__file__).parent / "veridoc.db"


@contextmanager
def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def init_db():
    with get_conn() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS documents_emis (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                numero_document TEXT UNIQUE NOT NULL,
                type_document TEXT NOT NULL,
                titulaire TEXT NOT NULL,
                institution TEXT NOT NULL,
                hash_fichier TEXT NOT NULL,
                chemin_fichier TEXT NOT NULL,
                date_emission TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS verifications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                numero_document TEXT,
                hash_soumis TEXT,
                score_authenticite REAL,
                statut TEXT,
                signaux TEXT,
                timestamp TEXT NOT NULL
            )
        """)
        conn.commit()
    print("Base de donnees initialisee :", DB_PATH)


def enregistrer_document(numero, type_doc, titulaire, institution, hash_fichier, chemin_fichier):
    with get_conn() as conn:
        conn.execute("""
            INSERT INTO documents_emis
              (numero_document, type_document, titulaire, institution, hash_fichier, chemin_fichier, date_emission)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (numero, type_doc, titulaire, institution, hash_fichier, chemin_fichier, datetime.utcnow().isoformat()))
        conn.commit()


def get_document_by_numero(numero: str) -> dict | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM documents_emis WHERE numero_document = ?", (numero,)).fetchone()
        return dict(row) if row else None


def get_document_by_hash(hash_fichier: str) -> dict | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM documents_emis WHERE hash_fichier = ?", (hash_fichier,)).fetchone()
        return dict(row) if row else None


def log_verification(numero, hash_soumis, score, statut, signaux_json):
    with get_conn() as conn:
        conn.execute("""
            INSERT INTO verifications (numero_document, hash_soumis, score_authenticite, statut, signaux, timestamp)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (numero, hash_soumis, score, statut, signaux_json, datetime.utcnow().isoformat()))
        conn.commit()


def get_stats() -> dict:
    with get_conn() as conn:
        total_emis = conn.execute("SELECT COUNT(*) c FROM documents_emis").fetchone()["c"]
        total_verif = conn.execute("SELECT COUNT(*) c FROM verifications").fetchone()["c"]
        suspects = conn.execute(
            "SELECT COUNT(*) c FROM verifications WHERE statut IN ('suspect_falsifie', 'signature_invalide')").fetchone()["c"]
        return {"total_emis": total_emis, "total_verifications": total_verif, "suspects": suspects}


if __name__ == "__main__":
    init_db()
