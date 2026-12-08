"""Verifie que le modele se charge et affiche des scores de reference."""
from plagiat.reformulation import encoder

BASE = "Le pare-feu filtre le trafic entrant et sortant du reseau."
for libelle, phrase in [
    ("reformulation", "Les flux qui entrent et sortent du reseau sont controles par le firewall."),
    ("meme domaine", "Le routeur choisit le meilleur chemin pour acheminer les paquets."),
    ("sans rapport", "La recette demande trois oeufs et un peu de farine."),
]:
    v = encoder([BASE, phrase])
    print(f"{libelle:15} {float(v[0] @ v[1]):.2f}")
