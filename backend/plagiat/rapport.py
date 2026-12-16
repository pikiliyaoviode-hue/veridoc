"""
plagiat/rapport.py
Assemble le rapport d'une analyse (alertes, statuts, taux ajuste) et l'exporte en PDF.
"""
import io
import re
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

SEUIL_ORANGE, SEUIL_ROUGE = 15, 30   # vert < 15 %, orange 15 a 30 %, rouge > 30 %
LIBELLES = {"a_verifier": "A verifier", "faux_positif": "Faux positif", "confirme": "Confirme"}


def _mots(texte: str) -> int:
    return len(re.findall(r"\w+", texte))


def niveau(taux: float) -> str:
    return "vert" if taux < SEUIL_ORANGE else "orange" if taux <= SEUIL_ROUGE else "rouge"


def construire(analyse: dict, statuts: dict, modifiable: bool) -> dict:
    """analyse : ligne de la table analyses (resultat deja decode)."""
    res = analyse["resultat"]
    sources_par_alerte = res.get("alertes_sources", [])
    segments, alertes = [], []
    total = actifs = 0
    for s in res["segments"]:
        n_mots = _mots(s["texte"])
        total += n_mots
        if not s["copie"]:
            segments.append({**s, "alerte": None})
            continue
        numero = len(alertes) + 1
        st = statuts.get(numero, {})
        statut = st.get("statut", "a_verifier")
        if statut != "faux_positif":
            actifs += n_mots
        alertes.append({
            "numero": numero, "texte": s["texte"], "mots": n_mots, "statut": statut,
            "annotation": st.get("annotation", ""), "par": st.get("par"), "date": st.get("date"),
            "sources": sources_par_alerte[numero - 1] if numero <= len(sources_par_alerte) else [],
        })
        segments.append({**s, "alerte": numero, "statut": statut})
    taux_ajuste = round(100 * actifs / total, 1) if total else 0.0
    return {
        "id": analyse["id"], "nom_fichier": analyse["nom_fichier"], "cree_le": analyse["cree_le"],
        "taux_initial": res["pourcentage_total"], "taux": taux_ajuste, "niveau": niveau(taux_ajuste),
        "nb_sources": res["nb_sources"], "sources": res["sources"],
        "reformulations": res.get("reformulations"),
        "segments": segments, "alertes": alertes, "modifiable": modifiable,
    }


# ---------- export PDF ----------
def _t(texte) -> str:
    """Les polices PDF de base ne gerent que le Latin-1/cp1252."""
    return str(texte).encode("cp1252", errors="replace").decode("cp1252")


def exporter_pdf(rapport: dict, auteur: str) -> bytes:
    styles = getSampleStyleSheet()
    normal = ParagraphStyle("n", parent=styles["BodyText"], fontSize=9.5, leading=14)
    petit = ParagraphStyle("p", parent=normal, fontSize=8, textColor=colors.HexColor("#64748B"))
    score = ParagraphStyle("score", parent=normal, fontSize=26, leading=34, spaceAfter=6)
    h2 = ParagraphStyle("h2", parent=styles["Heading2"], fontSize=12, spaceBefore=12, spaceAfter=4)
    couleur = {"vert": "#059669", "orange": "#D97706", "rouge": "#DC2626"}[rapport["niveau"]]

    contenu = [
        Paragraph("Rapport de similarite", styles["Title"]),
        Paragraph(_t(f"Document : <b>{escape(rapport['nom_fichier'])}</b>"), normal),
        Paragraph(_t(f"Analyse n{rapport['id']} du {rapport['cree_le'][:10]}, par {escape(auteur)}"), petit),
        Spacer(1, 8),
        Paragraph(f'<font color="{couleur}"><b>{rapport["taux"]} %</b></font>', score),
        Paragraph(_t(f"Taux apres validation des alertes (taux initial : {rapport['taux_initial']} %). "
                     f"Compare a {rapport['nb_sources']} document(s) de reference."), normal),
        Paragraph(_t("Un taux de similarite n'est pas une preuve de plagiat : "
                     "l'analyse par l'enseignant reste indispensable."), petit),
    ]

    contenu.append(Paragraph("Sources", h2))
    if rapport["sources"]:
        lignes = [["Source", "Part du document"]] + [
            [Paragraph(_t(escape(s["source"])), normal), f"{s['pourcentage']} %"] for s in rapport["sources"]]
        t = Table(lignes, colWidths=[12 * cm, 4 * cm])
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F1F5F9")),
                               ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                               ("FONTSIZE", (0, 0), (-1, -1), 9), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        contenu.append(t)
    else:
        contenu.append(Paragraph("Aucune source commune.", normal))

    contenu.append(Paragraph("Alertes", h2))
    if not rapport["alertes"]:
        contenu.append(Paragraph("Aucun passage copie.", normal))
    for a in rapport["alertes"]:
        extrait = a["texte"] if len(a["texte"]) <= 400 else a["texte"][:400] + "..."
        origine = ", ".join(f"{s['nom']} ({s['pourcentage']} %)" for s in a["sources"]) or "source inconnue"
        contenu.append(Paragraph(_t(f"<b>Alerte {a['numero']}</b> : {LIBELLES[a['statut']]}"
                                    f" - {escape(origine)}"), normal))
        contenu.append(Paragraph(_t(f"« {escape(extrait)} »"), petit))
        if a["annotation"]:
            contenu.append(Paragraph(_t(f"Annotation ({escape(a['par'] or '')}) : {escape(a['annotation'])}"), normal))
        contenu.append(Spacer(1, 4))

    contenu.append(Paragraph("Texte analyse", h2))
    morceaux = []
    for s in rapport["segments"]:
        texte = escape(_t(s["texte"]))
        if s["alerte"] and s["statut"] != "faux_positif":
            morceaux.append(f'<span backColor="#FDE68A">{texte}</span><super>{s["alerte"]}</super>')
        else:
            morceaux.append(texte)
    contenu.append(Paragraph("".join(morceaux), normal))

    tampon = io.BytesIO()
    SimpleDocTemplate(tampon, pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=2 * cm,
                      bottomMargin=2 * cm, title="Rapport de similarite").build(contenu)
    return tampon.getvalue()
