"""Dépôt et suppression des décomptes WTW et des relevés Ameli, en deux temps : préparer (rien n'est écrit ni envoyé) puis exécuter.

Entre les deux, le PDF reste dans la mémoire de ce module, 15 minutes au plus : l'agent chef n'a pas à en garder de
copie. Le nom du fichier, qui peut contenir un nom de personne, n'est ni gardé ni répété.
"""
import hashlib
import secrets
import threading
import time

from agent_mutuelle import ameli, config, documents, lecture, masquage, modele, pdf, stockage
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
        raise ErreurMutuelle(f"Dépose de 1 à {FICHIERS_MAX} PDF à la fois.")
    return liste


def _purger():
    for k in [k for k, v in _attente.items() if time.monotonic() - v["at"] > DELAI]:
        del _attente[k]


def _titre(type_document, n):
    return f"Relevé Ameli {n}" if type_document == documents.AMELI else f"Décompte {n}"


def _lire(texte, type_document):
    """Lecture locale, ou None si la présentation n'est pas reconnue (rien d'exploitable, ou aucun acte)."""
    if type_document == documents.WTW:
        lu = lecture.lire(texte)
    else:
        lu = ameli.lire(texte)
        if lu["vide"] and lu["periode"]:
            return lu                   # un mois sans remboursement : le relevé compte quand même
    return None if all(acte["depense"] is None for acte in lu["actes"]) else lu


def _il_manque(decomptes, mois):
    attendus = documents.manquants(decomptes, mois)
    return attendus, f"Pour {mois_fr(mois)}, il manque encore {documents.enumerer(attendus)}." if attendus else ""


def _bilan_lecture(lu):
    if lu.get("vide"):
        return "aucun remboursement ce mois-là"
    ecarts = any(t["ecarts"] for t in lu["totaux"])
    totaux = "totaux différents de ceux du PDF" if ecarts else (
        "totaux conformes au PDF" if lu["totaux"] else
        "paiements conformes aux actes" if "periode" in lu and lu["virements"] and not lu["doutes"] else
        "pas de total lisible à comparer")
    doutes = f", {len(lu['doutes'])} point(s) à contrôler" if lu["doutes"] else ""
    return f"{len(lu['actes'])} acte(s), {len(lu['virements'])} virement(s), {totaux}{doutes}"


def preparer_depot(fichiers, mois=None):
    """Lit un ou plusieurs PDF (octets, ou {"data": octets}) et dit ce qui sera enregistré. AUCUN effet."""
    mois, liste = mois_valide(mois), _liste(fichiers)
    decomptes = stockage.lire()["decomptes"]
    connus = {d["empreinte"] for d in decomptes}
    prets, lignes, au_modele = [], [], False
    for n, fichier in enumerate(liste, 1):
        octets = _octets(fichier)
        titre = f"- Document {n} : "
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
        type_document = documents.reconnaitre(texte)
        if not type_document:
            lignes.append(titre + "ni décompte WTW ni relevé Ameli reconnu, rien ne sera enregistré.")
            continue
        titre = f"- {_titre(type_document, n)} : "
        lu = _lire(texte, type_document)
        if lu is None:
            if not modele.disponible():
                lignes.append(titre + "présentation non reconnue, rien ne sera enregistré.")
                continue
            au_modele = True
            lignes.append(titre + "présentation non reconnue, à lire avec l'aide du modèle.")
        else:
            lignes.append(titre + _bilan_lecture(lu) + ".")
        prets.append({"n": n, "pdf": bytes(octets), "empreinte": empreinte, "type": type_document, "texte": texte,
                      "lu": lu})
    if not prets:
        return {"resume": "Rien à enregistrer :\n" + "\n".join(lignes), "depot": None, "mois": mois, "a_confirmer": False,
                "manquants": documents.manquants(decomptes, mois)}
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
    attendus, manque = _il_manque([*decomptes, *({"mois": mois, "type": f["type"]} for f in prets)], mois)
    if manque:
        lignes.append(manque)
    return {"resume": f"Dépôt pour {mois_fr(mois)} :\n" + "\n".join(lignes)
                      + f"\n{len(prets)} PDF à ranger, chiffré(s), chez l'agent mutuelle. Rien n'est encore enregistré.",
            "depot": identifiant, "mois": mois, "a_confirmer": True, "manquants": attendus}


def deposer(depot):
    """Enregistre, chiffré, le dépôt préparé. À appeler après confirmation."""
    with config.verrou:
        _purger()
        attente = _attente.pop(depot, None)
    if not attente:
        raise ErreurMutuelle("Ce dépôt a expiré ou a déjà été enregistré : redépose le PDF si besoin.")
    lignes, faits = [], 0
    for f in attente["fichiers"]:
        titre, methode = _titre(f["type"], f["n"]), "locale"      # même numéro que dans la demande de confirmation
        try:
            if f["lu"] is None:
                lecteur = modele.lire if f["type"] == documents.WTW else modele.lire_ameli
                f["lu"], methode = lecteur(f["texte"]), "modele"
        except ErreurMutuelle as e:
            lignes.append(f"- {titre} non enregistré : {e}")
            continue
        try:
            stockage.ajouter_decompte({"id": secrets.token_hex(4), "mois": attente["mois"], "type": f["type"],
                                       "depose_le": maintenant().date().isoformat(), "empreinte": f["empreinte"],
                                       "methode": methode, **f["lu"]}, f["pdf"])
        except ErreurMutuelle as e:
            deja = f" {faits} PDF déjà enregistré(s)." if faits else ""
            raise ErreurMutuelle(f"{e}{deja} Redépose les autres.") from None
        faits += 1
        lignes.append(f"- {titre} enregistré : {_bilan_lecture(f['lu'])}.")
    attendus, manque = _il_manque(stockage.lire()["decomptes"], attente["mois"])
    if faits and manque:
        lignes.append(manque)
    return {"resume": "\n".join(lignes), "enregistres": faits, "mois": attente["mois"], "manquants": attendus}


def _decompte(identifiant):
    for d in stockage.lire()["decomptes"]:
        if d["id"] == identifiant:
            return d
    raise ErreurMutuelle("Décompte introuvable : son identifiant est donné par l'état de l'agent mutuelle.")


def preparer_suppression(decompte):
    """Dit quel décompte sera effacé (déposé par erreur, par exemple). AUCUN effet."""
    d = _decompte(decompte)
    return {"resume": f"Le {documents.NOMS[documents.type_de(d)]} de {mois_fr(d['mois'])} déposé le {date_fr(d['depose_le'])} "
                      f"({len(d['actes'])} acte(s)) sera effacé du serveur, PDF compris. C'est définitif.",
            "decompte": d["id"]}


def supprimer(decompte):
    """Efface le décompte et son PDF. À appeler après confirmation."""
    d = _decompte(decompte)
    stockage.supprimer_decompte(d["id"])
    return {"resume": f"Le {documents.NOMS[documents.type_de(d)]} de {mois_fr(d['mois'])} est effacé, PDF compris.", "decompte": d["id"]}


def diagnostic(fichier):
    """Squelette d'un PDF mal lu, à transmettre à qui corrigera la lecture : intitulés de colonnes seulement, montants
    et dates remplacés par des zéros. Rien n'est enregistré ni envoyé."""
    return {"resume": masquage.masquer(pdf.lignes(_octets(fichier)), chiffres=False)}
