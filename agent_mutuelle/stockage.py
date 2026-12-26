"""Données de l'agent mutuelle : le seul endroit où sont gardés les PDF et le détail des soins, toujours chiffrés.

Dossier <DATA_DIR>/mutuelle (0700) : `donnees.enc` (décomptes lus, rappels envoyés) et `pdf/<identifiant>.enc`.
AES-256-GCM, chaque fichier lié à son nom ; les noms de fichiers ne disent rien du contenu. Rien n'est écrit en clair,
même de façon temporaire.
"""
import json
import os
import secrets

from agent_mutuelle import config
from agent_mutuelle.erreurs import ErreurMutuelle

PREFIXE = b"AM1"     # version du format chiffré
DONNEES = "donnees.enc"


def _chemin(nom):
    return os.path.join(config.dossier(), *nom.split("/"))


def _nom_pdf(identifiant):
    return f"pdf/{identifiant}.enc"


def _cle_ecriture():
    cle = config.cle()
    if cle is None:
        if os.path.exists(_chemin(DONNEES)):
            raise ErreurMutuelle("Des décomptes chiffrés existent, mais leur clé (MUTUELLE_CLE) manque : "
                                 "remets-la dans la configuration de l'agent mutuelle.")
        cle = config.creer_cle()
    return cle


def _ecrire(nom, octets):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    nonce = secrets.token_bytes(12)
    chiffre = PREFIXE + nonce + AESGCM(_cle_ecriture()).encrypt(nonce, octets, f"agent-mutuelle|{nom}".encode())
    chemin = _chemin(nom)
    provisoire = chemin + ".tmp"
    try:
        os.makedirs(config.dossier(), mode=0o700, exist_ok=True)
        os.makedirs(os.path.dirname(chemin), mode=0o700, exist_ok=True)
        with os.fdopen(os.open(provisoire, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
            f.write(chiffre)
            f.flush()
            os.fsync(f.fileno())
        os.replace(provisoire, chemin)      # jamais de fichier à moitié écrit
    except OSError:
        raise ErreurMutuelle("Écriture impossible dans le dossier de l'agent mutuelle : rien n'est enregistré.") from None


def _lire(nom):
    """Contenu déchiffré, ou None si le fichier n'existe pas."""
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    try:
        with open(_chemin(nom), "rb") as f:
            brut = f.read()
    except FileNotFoundError:
        return None
    except OSError:
        raise ErreurMutuelle("Données de l'agent mutuelle inaccessibles sur le serveur.") from None
    cle = config.cle()
    if cle is None:
        raise ErreurMutuelle("Des décomptes chiffrés existent, mais leur clé (MUTUELLE_CLE) manque : "
                             "remets-la dans la configuration de l'agent mutuelle.")
    try:
        if not brut.startswith(PREFIXE):
            raise ValueError
        return AESGCM(cle).decrypt(brut[3:15], brut[15:], f"agent-mutuelle|{nom}".encode())
    except (InvalidTag, ValueError):
        raise ErreurMutuelle("Les décomptes ne se déchiffrent pas : la clé MUTUELLE_CLE a changé ou un fichier est "
                             "abîmé.") from None


def lire():
    """{"decomptes": [...], "rappels": {mois: [dates]}}, dans l'ordre des dépôts."""
    with config.verrou:
        brut = _lire(DONNEES)
    return json.loads(brut) if brut else {"version": 1, "decomptes": [], "rappels": {}}


def ecrire(donnees):
    with config.verrou:
        _ecrire(DONNEES, json.dumps(donnees, ensure_ascii=False).encode("utf-8"))


def ajouter_decompte(decompte, pdf):
    with config.verrou:
        donnees = lire()
        _ecrire(_nom_pdf(decompte["id"]), pdf)
        donnees["decomptes"].append(decompte)
        try:
            ecrire(donnees)
        except ErreurMutuelle:
            _effacer_pdf(decompte["id"])
            raise


def lire_pdf(identifiant):
    return _lire(_nom_pdf(identifiant))


def supprimer_decompte(identifiant):
    with config.verrou:
        donnees = lire()
        donnees["decomptes"] = [d for d in donnees["decomptes"] if d["id"] != identifiant]
        ecrire(donnees)
        _effacer_pdf(identifiant)


def _effacer_pdf(identifiant):
    try:
        os.remove(_chemin(_nom_pdf(identifiant)))
    except FileNotFoundError:
        pass
    except OSError:
        raise ErreurMutuelle("Le PDF chiffré n'a pas pu être effacé du serveur : réessaie.") from None
