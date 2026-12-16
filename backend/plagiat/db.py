"""
plagiat/db.py
Base SQLite du module plagiat : comptes, sessions, corpus, analyses, alertes.
"""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

DB_PATH = Path(__file__).parent.parent / "plagiat.db"
ROLES = ("administrateur", "enseignant", "responsable")
DUREE_SESSION = timedelta(hours=8)
MAX_ECHECS = 5
DUREE_BLOCAGE = timedelta(minutes=15)


def maintenant() -> datetime:
    return datetime.now(timezone.utc)


@contextmanager
def conn():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    try:
        yield c
        c.commit()
    finally:
        c.close()


def init():
    with conn() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS utilisateurs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT UNIQUE NOT NULL,
            nom TEXT NOT NULL,
            role TEXT NOT NULL,
            mot_de_passe TEXT NOT NULL,
            actif INTEGER NOT NULL DEFAULT 1,
            echecs INTEGER NOT NULL DEFAULT 0,
            bloque_jusqua TEXT,
            cree_le TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS sessions (
            empreinte TEXT PRIMARY KEY,
            utilisateur_id INTEGER NOT NULL REFERENCES utilisateurs(id) ON DELETE CASCADE,
            expire_le TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS documents_reference (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nom TEXT NOT NULL,
            texte TEXT NOT NULL,
            ajoute_par INTEGER NOT NULL REFERENCES utilisateurs(id),
            ajoute_le TEXT NOT NULL,
            archive INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS analyses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            utilisateur_id INTEGER NOT NULL REFERENCES utilisateurs(id),
            nom_fichier TEXT NOT NULL,
            taux REAL NOT NULL,
            nb_sources INTEGER NOT NULL,
            resultat TEXT NOT NULL,
            cree_le TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS alertes (
            analyse_id INTEGER NOT NULL REFERENCES analyses(id) ON DELETE CASCADE,
            numero INTEGER NOT NULL,
            statut TEXT NOT NULL,
            annotation TEXT NOT NULL DEFAULT '',
            utilisateur_id INTEGER NOT NULL REFERENCES utilisateurs(id),
            date TEXT NOT NULL,
            PRIMARY KEY (analyse_id, numero)
        );
        CREATE TABLE IF NOT EXISTS cache_externe (
            cle TEXT PRIMARY KEY,
            valeur TEXT NOT NULL,
            date TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS recherches_externes (
            analyse_id INTEGER PRIMARY KEY REFERENCES analyses(id) ON DELETE CASCADE,
            etat TEXT NOT NULL,
            fait INTEGER NOT NULL DEFAULT 0,
            total INTEGER NOT NULL DEFAULT 0,
            resultat TEXT,
            message TEXT,
            maj TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS journal (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            utilisateur_id INTEGER,
            action TEXT NOT NULL,
            detail TEXT,
            date TEXT NOT NULL
        );
        """)
    _reprise()


def _reprise():
    """Une recherche en cours au moment d'un arret du serveur ne reprendra pas."""
    with conn() as c:
        c.execute("UPDATE recherches_externes SET etat='interrompu' WHERE etat='en_cours'")


def journaliser(utilisateur_id, action, detail=None):
    with conn() as c:
        c.execute("INSERT INTO journal (utilisateur_id, action, detail, date) VALUES (?,?,?,?)",
                  (utilisateur_id, action, detail, maintenant().isoformat()))


# ---------- utilisateurs ----------
def creer_utilisateur(email, nom, role, mot_de_passe_hache) -> int:
    with conn() as c:
        cur = c.execute(
            "INSERT INTO utilisateurs (email, nom, role, mot_de_passe, cree_le) VALUES (?,?,?,?,?)",
            (email.lower().strip(), nom.strip(), role, mot_de_passe_hache, maintenant().isoformat()))
        return cur.lastrowid


def utilisateur_par_email(email):
    with conn() as c:
        r = c.execute("SELECT * FROM utilisateurs WHERE email = ?", (email.lower().strip(),)).fetchone()
        return dict(r) if r else None


def lister_utilisateurs():
    with conn() as c:
        return [dict(r) for r in c.execute(
            "SELECT id, email, nom, role, actif FROM utilisateurs ORDER BY id")]


def nb_administrateurs_actifs() -> int:
    with conn() as c:
        return c.execute(
            "SELECT COUNT(*) FROM utilisateurs WHERE role='administrateur' AND actif=1").fetchone()[0]


def changer_actif(utilisateur_id, actif: bool):
    with conn() as c:
        c.execute("UPDATE utilisateurs SET actif=? WHERE id=?", (int(actif), utilisateur_id))
        if not actif:
            c.execute("DELETE FROM sessions WHERE utilisateur_id=?", (utilisateur_id,))


def noter_echec(utilisateur_id):
    with conn() as c:
        echecs = c.execute("SELECT echecs FROM utilisateurs WHERE id=?", (utilisateur_id,)).fetchone()[0] + 1
        bloque = (maintenant() + DUREE_BLOCAGE).isoformat() if echecs >= MAX_ECHECS else None
        c.execute("UPDATE utilisateurs SET echecs=?, bloque_jusqua=? WHERE id=?",
                  (0 if bloque else echecs, bloque, utilisateur_id))


def noter_succes(utilisateur_id):
    with conn() as c:
        c.execute("UPDATE utilisateurs SET echecs=0, bloque_jusqua=NULL WHERE id=?", (utilisateur_id,))


# ---------- sessions ----------
def creer_session(empreinte, utilisateur_id):
    with conn() as c:
        c.execute("DELETE FROM sessions WHERE expire_le < ?", (maintenant().isoformat(),))
        c.execute("INSERT INTO sessions VALUES (?,?,?)",
                  (empreinte, utilisateur_id, (maintenant() + DUREE_SESSION).isoformat()))


def utilisateur_de_session(empreinte):
    with conn() as c:
        r = c.execute("""
            SELECT u.id, u.email, u.nom, u.role FROM sessions s
            JOIN utilisateurs u ON u.id = s.utilisateur_id
            WHERE s.empreinte = ? AND s.expire_le > ? AND u.actif = 1
        """, (empreinte, maintenant().isoformat())).fetchone()
        return dict(r) if r else None


def supprimer_session(empreinte):
    with conn() as c:
        c.execute("DELETE FROM sessions WHERE empreinte=?", (empreinte,))


# ---------- corpus ----------
def ajouter_reference(nom, texte, utilisateur_id) -> int:
    with conn() as c:
        cur = c.execute(
            "INSERT INTO documents_reference (nom, texte, ajoute_par, ajoute_le) VALUES (?,?,?,?)",
            (nom, texte, utilisateur_id, maintenant().isoformat()))
        return cur.lastrowid


def lister_references(avec_archives=False):
    with conn() as c:
        sql = ("SELECT d.id, d.nom, d.ajoute_le, d.archive, u.nom AS auteur FROM documents_reference d "
               "JOIN utilisateurs u ON u.id = d.ajoute_par")
        if not avec_archives:
            sql += " WHERE d.archive = 0"
        return [dict(r) for r in c.execute(sql + " ORDER BY d.id")]


def textes_references() -> dict:
    """{ 'nom (n)': texte } des documents non archives."""
    with conn() as c:
        return {f"{r['nom']} (n{r['id']})": r["texte"] for r in c.execute(
            "SELECT id, nom, texte FROM documents_reference WHERE archive = 0 ORDER BY id")}


def archiver_reference(doc_id, archive: bool) -> bool:
    with conn() as c:
        return c.execute("UPDATE documents_reference SET archive=? WHERE id=?",
                         (int(archive), doc_id)).rowcount > 0


# ---------- analyses ----------
def enregistrer_analyse(utilisateur_id, nom_fichier, resultat: dict) -> int:
    with conn() as c:
        cur = c.execute(
            "INSERT INTO analyses (utilisateur_id, nom_fichier, taux, nb_sources, resultat, cree_le) "
            "VALUES (?,?,?,?,?,?)",
            (utilisateur_id, nom_fichier, resultat["pourcentage_total"], resultat["nb_sources"],
             json.dumps(resultat, ensure_ascii=False), maintenant().isoformat()))
        return cur.lastrowid


def lister_analyses(utilisateur_id=None):
    with conn() as c:
        sql = ("SELECT a.id, a.nom_fichier, a.taux, a.nb_sources, a.cree_le, u.nom AS auteur "
               "FROM analyses a JOIN utilisateurs u ON u.id = a.utilisateur_id")
        args = ()
        if utilisateur_id is not None:
            sql += " WHERE a.utilisateur_id = ?"
            args = (utilisateur_id,)
        return [dict(r) for r in c.execute(sql + " ORDER BY a.id DESC LIMIT 200", args)]


def lire_analyse(analyse_id):
    with conn() as c:
        r = c.execute("SELECT * FROM analyses WHERE id=?", (analyse_id,)).fetchone()
        if not r:
            return None
        d = dict(r)
        d["resultat"] = json.loads(d["resultat"])
        return d


def lire_reference(doc_id):
    with conn() as c:
        r = c.execute("SELECT id, nom, texte FROM documents_reference WHERE id=?", (doc_id,)).fetchone()
        return dict(r) if r else None


# ---------- alertes ----------
STATUTS = ("a_verifier", "faux_positif", "confirme")


def statuts_alertes(analyse_id) -> dict:
    with conn() as c:
        return {r["numero"]: dict(r) for r in c.execute("""
            SELECT a.numero, a.statut, a.annotation, a.date, u.nom AS par FROM alertes a
            JOIN utilisateurs u ON u.id = a.utilisateur_id WHERE a.analyse_id = ?""", (analyse_id,))}


def poser_statut(analyse_id, numero, statut, annotation, utilisateur_id):
    with conn() as c:
        c.execute("""
            INSERT INTO alertes (analyse_id, numero, statut, annotation, utilisateur_id, date)
            VALUES (?,?,?,?,?,?)
            ON CONFLICT(analyse_id, numero) DO UPDATE SET statut=excluded.statut,
              annotation=excluded.annotation, utilisateur_id=excluded.utilisateur_id, date=excluded.date
        """, (analyse_id, numero, statut, annotation, utilisateur_id, maintenant().isoformat()))


# ---------- statistiques ----------
def analyses_detaillees(utilisateur_id=None, limite=500):
    """Dernieres analyses avec leur resultat complet (pour le tableau de bord)."""
    with conn() as c:
        sql = ("SELECT a.id, a.nom_fichier, a.cree_le, a.resultat, u.nom AS auteur FROM analyses a "
               "JOIN utilisateurs u ON u.id = a.utilisateur_id")
        args = ()
        if utilisateur_id is not None:
            sql += " WHERE a.utilisateur_id = ?"
            args = (utilisateur_id,)
        lignes = []
        for r in c.execute(sql + " ORDER BY a.id DESC LIMIT ?", args + (limite,)):
            d = dict(r)
            d["resultat"] = json.loads(d["resultat"])
            lignes.append(d)
        return lignes


def statuts_pour(ids: list) -> dict:
    """{analyse_id: {numero: {'statut': ...}}}"""
    if not ids:
        return {}
    with conn() as c:
        marques = ",".join("?" * len(ids))
        resultat: dict = {}
        for r in c.execute(f"SELECT analyse_id, numero, statut, annotation FROM alertes "
                           f"WHERE analyse_id IN ({marques})", ids):
            resultat.setdefault(r["analyse_id"], {})[r["numero"]] = dict(r)
        return resultat


# ---------- recherche externe ----------
def cache_lire(cle, ttl_jours=7):
    with conn() as c:
        r = c.execute("SELECT valeur, date FROM cache_externe WHERE cle=?", (cle,)).fetchone()
    if r and r["date"] > (maintenant() - timedelta(days=ttl_jours)).isoformat():
        return r["valeur"]
    return None


def cache_ecrire(cle, valeur):
    with conn() as c:
        c.execute("INSERT OR REPLACE INTO cache_externe VALUES (?,?,?)", (cle, valeur, maintenant().isoformat()))


def externe_creer(analyse_id):
    with conn() as c:
        c.execute("INSERT OR REPLACE INTO recherches_externes (analyse_id, etat, maj) VALUES (?, 'en_cours', ?)",
                  (analyse_id, maintenant().isoformat()))


def externe_progres(analyse_id, fait, total):
    with conn() as c:
        c.execute("UPDATE recherches_externes SET fait=?, total=?, maj=? WHERE analyse_id=?",
                  (fait, total, maintenant().isoformat(), analyse_id))


def externe_terminer(analyse_id, etat, resultat, message):
    with conn() as c:
        c.execute("UPDATE recherches_externes SET etat=?, resultat=?, message=?, maj=? WHERE analyse_id=?",
                  (etat, json.dumps(resultat, ensure_ascii=False) if resultat is not None else None,
                   message, maintenant().isoformat(), analyse_id))


def externe_lire(analyse_id):
    with conn() as c:
        r = c.execute("SELECT * FROM recherches_externes WHERE analyse_id=?", (analyse_id,)).fetchone()
    if not r:
        return None
    d = dict(r)
    d["resultat"] = json.loads(d["resultat"]) if d["resultat"] else None
    return d
