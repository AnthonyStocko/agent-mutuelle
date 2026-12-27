"""Configuration de l'agent mutuelle : fournie par l'agent chef, jamais par un fichier .env.

L'agent chef garde ces réglages chiffrés dans son coffre et les donne par `configurer(...)` : ils restent dans la
mémoire de ce module, hors de os.environ. À défaut, ils sont lus dans l'environnement du processus de l'agent chef.

La clé de chiffrement (MUTUELLE_CLE) est la seule valeur que l'agent écrit lui-même : créée au premier besoin, elle est
remise à l'agent chef par `enregistrer(nom, valeur)`, qui la range dans son coffre. Elle n'est jamais remplacée si des
données chiffrées existent déjà : elles seraient perdues.
"""
import base64
import os
import secrets
import threading

from agent_mutuelle.erreurs import ErreurMutuelle

# Réglages attendus, sans valeur : l'agent chef en tire son formulaire (carte « Configuration » > Agent mutuelle)
SCHEMA_CONFIGURATION = {
    "agent": "mutuelle",
    "description": "Réglages de l'agent mutuelle (décomptes WTW, relevés Ameli, bibliothèque exécutée dans l'agent chef). "
                   "Rien à saisir : la clé est créée au premier dépôt.",
    "champs": {
        "MUTUELLE_CLE": {
            "libelle": "Clé de chiffrement des décomptes (créée par l'agent)", "secret": True, "obligatoire": False,
            "aide": "Rien à saisir. L'effacer ou la changer rend les décomptes déjà déposés illisibles."},
        "MUTUELLE_DIR": {
            "libelle": "Dossier des données chiffrées", "secret": False, "obligatoire": False,
            "aide": "Par défaut : DATA_DIR/mutuelle, sur le serveur."},
    },
}

verrou = threading.RLock()     # partagé avec stockage.py : une seule écriture à la fois
_memoire = {"valeurs": {}, "enregistrer": None, "analyser": None, "rapprocher": None, "depenses_sante": None,
            "cle_creee": ""}


def configurer(valeurs=None, enregistrer=None, analyser=None, rapprocher=None, depenses_sante=None):
    """Remplace la configuration en mémoire.

    valeurs : {NOM: valeur} tirées du coffre ; enregistrer(nom, valeur) y range la clé créée par l'agent ;
    analyser(consigne) -> JSON : modèle de langage, facultatif, qui ne reçoit qu'un texte masqué ;
    rapprocher(demandes) -> réponses : recherche de l'agent comptable (voir rapprochement.py), facultatif ;
    depenses_sante(debut, fin) -> dépenses de santé vues sur les comptes, facultatif."""
    propres = {n: v for n, v in (valeurs or {}).items() if n in SCHEMA_CONFIGURATION["champs"] and isinstance(v, str)}
    with verrou:
        _memoire["valeurs"] = propres
        for nom, fonction in (("enregistrer", enregistrer), ("analyser", analyser), ("rapprocher", rapprocher),
                              ("depenses_sante", depenses_sante)):
            _memoire[nom] = fonction if callable(fonction) else None
    return {"resume": f"Configuration de l'agent mutuelle chargée : {len(propres)} réglage(s).",
            "reglages": sorted(propres)}


def lire(nom):
    return (_memoire["valeurs"].get(nom) or os.environ.get(nom) or "").strip()


def branchement(nom):
    """Fonction fournie par l'agent chef (« analyser », « rapprocher », « depenses_sante »), ou None."""
    return _memoire[nom]


def dossier():
    return lire("MUTUELLE_DIR") or os.path.join(os.environ.get("DATA_DIR") or "donnees", "mutuelle")


def cle():
    """Clé AES de 32 octets, ou None si elle n'existe pas encore."""
    # cle_creee : une configuration relue du coffre juste avant la création ne doit pas faire oublier la clé
    brute = lire("MUTUELLE_CLE") or _memoire["cle_creee"]
    if not brute:
        return None
    try:
        octets = base64.urlsafe_b64decode(brute + "=" * (-len(brute) % 4))
    except ValueError:
        octets = b""
    if len(octets) != 32:
        raise ErreurMutuelle("MUTUELLE_CLE invalide : 32 octets encodés en base64 attendus.")
    return octets


def peut_creer_cle():
    return _memoire["enregistrer"] is not None


def creer_cle():
    """Crée la clé et la confie au coffre de l'agent chef. Appelée par stockage.py, sans donnée existante."""
    if not peut_creer_cle():
        raise ErreurMutuelle("Clé de chiffrement absente (MUTUELLE_CLE) : rien n'est enregistré sans chiffrement.")
    brute = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode().rstrip("=")
    try:
        _memoire["enregistrer"]("MUTUELLE_CLE", brute)
    except Exception:
        raise ErreurMutuelle("La clé de chiffrement n'a pas pu être rangée dans le coffre de l'agent chef : "
                             "rien n'est enregistré.") from None
    _memoire["cle_creee"] = brute
    return cle()
