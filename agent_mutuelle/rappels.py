"""Rappel mensuel : dépose ton décompte WTW et ton relevé Ameli. Le 5, puis tous les 3 jours, 3 relances au plus, arrêt
dès que les deux sont reçus. S'il n'en manque qu'un, seul celui-là est demandé.

L'agent mutuelle ne notifie pas lui-même : il dit à l'agent chef s'il faut envoyer un rappel aujourd'hui, et retient
celui qui est parti. Un seul passage par jour suffit ; plusieurs ne créent pas de doublon.
"""
import datetime as dt

from agent_mutuelle import config, stockage
from agent_mutuelle.documents import NOMS, TYPES, enumerer, manquants
from agent_mutuelle.montants import JOUR_CAMPAGNE, jour_valide, mois_courant, mois_fr

INTERVALLE = 3
RELANCES_MAX = 3
DERNIER_JOUR = 14      # après une panne ou une installation tardive, plus de premier rappel au-delà de ce jour
TITRE = "Agent mutuelle"


def rappel(aujourd_hui=None):
    """Faut-il envoyer un rappel aujourd'hui ? Lecture seule : appeler `noter_rappel` une fois la notification partie."""
    jour = jour_valide(aujourd_hui)
    mois = mois_courant(jour)
    donnees = stockage.lire()
    envoyes = donnees["rappels"].get(mois, [])
    attendus = manquants(donnees["decomptes"], mois)
    demande = f"Dépose {enumerer(attendus)}" if attendus else ""
    recus = "".join(f" Déjà reçu : {NOMS[t]}." for t in TYPES if t not in attendus)

    def reponse(texte, envoyer=False):
        return {"resume": texte if envoyer else texte + (recus if attendus else ""), "a_envoyer": envoyer, "mois": mois,
                "envoyes": len(envoyes), "manquants": attendus, "titre": TITRE if envoyer else "",
                "texte": demande if envoyer else ""}

    if not attendus:
        return reponse(f"Décompte WTW et relevé Ameli de {mois_fr(mois)} reçus : aucun rappel.")
    if not envoyes:
        if JOUR_CAMPAGNE <= jour.day <= DERNIER_JOUR:
            return reponse(demande, True)
        return reponse("Aucun rappel aujourd'hui.")
    if len(envoyes) > RELANCES_MAX:
        return reponse(f"Toujours attendu pour {mois_fr(mois)} : {' et '.join(NOMS[t] for t in attendus)}. "
                       "Plus de relance prévue.")
    if (jour - dt.date.fromisoformat(envoyes[-1])).days < INTERVALLE:
        return reponse("Aucun rappel aujourd'hui.")
    return reponse(demande, True)


def noter_rappel(aujourd_hui=None):
    """Retient, dans les données de l'agent, que le rappel du jour est parti."""
    jour = jour_valide(aujourd_hui)
    mois = mois_courant(jour)
    with config.verrou:
        donnees = stockage.lire()
        envoyes = donnees["rappels"].setdefault(mois, [])
        if jour.isoformat() not in envoyes:
            envoyes.append(jour.isoformat())
            stockage.ecrire(donnees)
    return {"resume": f"Rappel {len(envoyes)} de {mois_fr(mois)} noté.", "mois": mois, "envoyes": len(envoyes)}
