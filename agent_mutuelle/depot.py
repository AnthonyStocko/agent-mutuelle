"""Dépôt et suppression des décomptes, en deux temps : préparer (rien n'est écrit ni envoyé) puis exécuter.

Entre les deux, le PDF reste dans la mémoire de ce module, 15 minutes au plus : l'agent chef n'a pas à en garder de
copie. Le nom du fichier, qui peut contenir un nom de personne, n'est ni gardé ni répété.
"""
import hashlib
import secrets
import threading
import time

from agent_mutuelle import config, lecture, masquage, modele, pdf, stockage
from agent_mutuelle.erreurs import ErreurMutuelle
from agent_mutuelle.montants import date_fr, maintenant, mois_fr, mois_valide

DELAI = 15 * 60
FICHIERS_MAX = 10
_attente = {}      # identifiant du dépôt -> {"at", "mois", "fichiers"} ; en mémoire seulement


def _octets(fichier):
    return fichier.get("data") if isinstance(fichier, dict) else fichier


def _liste(fichiers):
    liste = list(fichiers) if isinstance(fichiers, (list, tuple)) else [fichiers]
    if not liste or len(liste) > FICHIERS_MAX:
        raise ErreurMutuelle(f"Dépose de 1 à {FICHIERS_MAX} décomptes à la fois.")
    return liste


def _purger():
    for k in [k for k, v in _attente.items() if time.monotonic() - v["at"] > DELAI]:
        del _attente[k]


def _bilan_lecture(lu):
    ecarts = any(t["ecarts"] for t in lu["totaux"])
    totaux = "totaux différents de ceux du PDF" if ecarts else (
        "totaux conformes au PDF" if lu["totaux"] else "pas de total lisible à comparer")
    doutes = f", {len(lu['doutes'])} point(s) à contrôler" if lu["doutes"] else ""
    return f"{len(lu['actes'])} acte(s), {len(lu['virements'])} virement(s), {totaux}{doutes}"


def preparer_depot(fichiers, mois=None):
    """Lit un ou plusieurs PDF (octets, ou {"data": octets}) et dit ce qui sera enregistré. AUCUN effet."""
    mois, liste = mois_valide(mois), _liste(fichiers)
    connus = {d["empreinte"] for d in stockage.lire()["decomptes"]}
    prets, lignes, au_modele = [], [], False
    for n, fichier in enumerate(liste, 1):
        octets = _octets(fichier)
        titre = f"- Décompte {n} : "
        try:
            texte = pdf.lignes(octets)
        except ErreurMutuelle as e:
            lignes.append(titre + str(e))
            continue
        empreinte = hashlib.sha256(octets).hexdigest()
        if empreinte in connus:
            lignes.append(titre + "déjà déposé, il ne sera pas enregistré deux fois.")
            continue
        connus.add(empreinte)
        lu = lecture.lire(texte)
        if all(acte["depense"] is None for acte in lu["actes"]):      # rien d'exploitable, ou aucun acte
            if not modele.disponible():
                lignes.append(titre + "présentation non reconnue, rien ne sera enregistré.")
                continue
            lu, au_modele = None, True
            lignes.append(titre + "présentation non reconnue, à lire avec l'aide du modèle.")
        else:
            lignes.append(titre + _bilan_lecture(lu) + ".")
        prets.append({"n": n, "pdf": bytes(octets), "empreinte": empreinte, "texte": texte, "lu": lu})
    if not prets:
        return {"resume": "Rien à enregistrer :\n" + "\n".join(lignes), "depot": None, "mois": mois, "a_confirmer": False}
    identifiant = secrets.token_urlsafe(12)
    with config.verrou:
        _purger()
        _attente.clear()      # un seul dépôt en attente : le dernier
        _attente[identifiant] = {"at": time.monotonic(), "mois": mois, "fichiers": prets}
    minuterie = threading.Timer(DELAI, _attente.pop, (identifiant, None))    # sans attendre une autre demande
    minuterie.daemon = True
    minuterie.start()
    if au_modele:
        lignes.append("Le modèle ne recevra que les dates, les montants et les intitulés de colonnes : ni nom, ni "
                      "numéro, ni nature des soins.")
    return {"resume": f"Décompte(s) pour {mois_fr(mois)} :\n" + "\n".join(lignes)
                      + f"\n{len(prets)} PDF à ranger, chiffré(s), chez l'agent mutuelle. Rien n'est encore enregistré.",
            "depot": identifiant, "mois": mois, "a_confirmer": True}


def deposer(depot):
    """Enregistre, chiffré, le dépôt préparé. À appeler après confirmation."""
    with config.verrou:
        _purger()
        attente = _attente.pop(depot, None)
    if not attente:
        raise ErreurMutuelle("Ce dépôt a expiré ou a déjà été enregistré : redépose le PDF si besoin.")
    lignes, faits = [], 0
    for f in attente["fichiers"]:
        n, methode = f["n"], "locale"      # même numéro que dans la demande de confirmation
        try:
            if f["lu"] is None:
                f["lu"], methode = modele.lire(f["texte"]), "modele"
        except ErreurMutuelle as e:
            lignes.append(f"- Décompte {n} non enregistré : {e}")
            continue
        try:
            stockage.ajouter_decompte({"id": secrets.token_hex(4), "mois": attente["mois"],
                                       "depose_le": maintenant().date().isoformat(), "empreinte": f["empreinte"],
                                       "methode": methode, **f["lu"]}, f["pdf"])
        except ErreurMutuelle as e:
            deja = f" {faits} PDF déjà enregistré(s)." if faits else ""
            raise ErreurMutuelle(f"{e}{deja} Redépose les autres.") from None
        faits += 1
        lignes.append(f"- Décompte {n} enregistré : {_bilan_lecture(f['lu'])}.")
    return {"resume": "\n".join(lignes), "enregistres": faits, "mois": attente["mois"]}


def _decompte(identifiant):
    for d in stockage.lire()["decomptes"]:
        if d["id"] == identifiant:
            return d
    raise ErreurMutuelle("Décompte introuvable : son identifiant est donné par l'état de l'agent mutuelle.")


def preparer_suppression(decompte):
    """Dit quel décompte sera effacé (déposé par erreur, par exemple). AUCUN effet."""
    d = _decompte(decompte)
    return {"resume": f"Le décompte de {mois_fr(d['mois'])} déposé le {date_fr(d['depose_le'])} "
                      f"({len(d['actes'])} acte(s)) sera effacé du serveur, PDF compris. C'est définitif.",
            "decompte": d["id"]}


def supprimer(decompte):
    """Efface le décompte et son PDF. À appeler après confirmation."""
    d = _decompte(decompte)
    stockage.supprimer_decompte(d["id"])
    return {"resume": f"Décompte de {mois_fr(d['mois'])} effacé, PDF compris.", "decompte": d["id"]}


def diagnostic(fichier):
    """Squelette d'un PDF mal lu, à transmettre à qui corrigera la lecture : intitulés de colonnes seulement, montants
    et dates remplacés par des zéros. Rien n'est enregistré ni envoyé."""
    return {"resume": masquage.masquer(pdf.lignes(_octets(fichier)), chiffres=False)}
