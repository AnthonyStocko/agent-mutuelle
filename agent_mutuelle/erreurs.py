"""Exception unique de l'agent mutuelle, levée vers l'agent chef.

Son message est prêt à afficher : jamais de nom, de nature de soin, de numéro, de clé ni d'extrait du PDF.
"""


class ErreurMutuelle(Exception):
    """Demande refusée ou impossible (PDF illisible, clé absente, dépôt expiré…)."""
