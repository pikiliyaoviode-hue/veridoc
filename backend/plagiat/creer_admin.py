"""
Cree le premier compte administrateur (a lancer depuis le dossier backend) :
    python -m plagiat.creer_admin
"""
import getpass
import sys

from plagiat import db, securite


def main():
    db.init()
    email = input("E-mail de l'administrateur : ").strip()
    nom = input("Nom complet : ").strip()
    if "@" not in email or not nom:
        sys.exit("E-mail ou nom invalide")
    mot_de_passe = getpass.getpass("Mot de passe : ")
    erreur = securite.verifier_robustesse(mot_de_passe)
    if erreur:
        sys.exit(erreur)
    if mot_de_passe != getpass.getpass("Confirmez le mot de passe : "):
        sys.exit("Les mots de passe different")
    try:
        db.creer_utilisateur(email, nom, "administrateur", securite.hacher(mot_de_passe))
    except Exception:
        sys.exit("Cet e-mail existe deja")
    print("Administrateur cree.")


if __name__ == "__main__":
    main()
