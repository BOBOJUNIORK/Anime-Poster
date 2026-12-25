"""
services/errors.py
Base commune des erreurs de job. Tout ce qui hérite de JobError porte un
message déjà lisible, que les plugins peuvent afficher tel quel à l'utilisateur
(recherche, téléchargement, encodage, envoi). Les autres exceptions sont des
bugs : elles sont journalisées et l'utilisateur reçoit un message générique.
"""
from __future__ import annotations


class JobError(RuntimeError):
    """Erreur attendue d'un job, avec un message pour l'utilisateur."""
