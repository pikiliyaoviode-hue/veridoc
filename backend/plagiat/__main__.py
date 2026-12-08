"""
Utilisation (depuis le dossier backend) :
    python -m plagiat document.docx corpus
"""
import sys
from pathlib import Path

from plagiat.extraction import FORMATS, extraire_texte
from plagiat.similarite import comparer


def main():
    sys.stdout.reconfigure(errors="replace")
    if len(sys.argv) != 3:
        sys.exit("Usage : python -m plagiat <document> <dossier_corpus>")
    document, corpus = Path(sys.argv[1]), Path(sys.argv[2])
    if not document.is_file() or not corpus.is_dir():
        sys.exit("Document ou dossier corpus introuvable")

    try:
        texte = extraire_texte(document)
    except Exception as e:
        sys.exit(f"Lecture impossible de {document.name} : {e}")

    sources = {}
    for f in sorted(corpus.iterdir()):
        if f.suffix.lower() in FORMATS and f.resolve() != document.resolve():
            try:
                sources[f.name] = extraire_texte(f)
            except Exception as e:
                print(f"Ignore {f.name} : {e}")
    if not sources:
        sys.exit("Aucun fichier PDF, DOCX ou TXT lisible dans le corpus")

    resultat = comparer(texte, sources)
    print(f"\n{len(sources)} source(s) comparee(s)")
    print(f"Texte retrouve dans le corpus : {resultat['pourcentage_total']} %")
    for s in resultat["sources"]:
        print(f"\n[{s['pourcentage']} %] {s['source']}")
        for p in s["passages"][:5]:
            print(f'   - "{p[:200]}"')


if __name__ == "__main__":
    main()
