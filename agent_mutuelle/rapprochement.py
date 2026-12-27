"""Rapprochement avec les comptes, par l'agent comptable. L'agent chef fait le lien : `configurer(rapprocher=...)`.

Demande envoyée (rien d'autre : ni soin, ni personne, ni organisme) :
    [{"ref": "v0", "sens": "credit", "date": "2026-11-12", "centimes": 4560},      # virement reçu
     {"ref": "d0", "sens": "debit", "date": "2026-11-03", "centimes": 2500}]       # dépense payée
Réponse attendue :
    [{"ref": "v0", "statut": "trouve"}, {"ref": "d0", "statut": "montant_different", "centimes": 2600}]
Statuts : trouve, absent, montant_different, et non_verifie quand les comptes lus ne couvrent pas cette date. Sans
réponse exploitable, le statut est « non_verifie » : jamais « absent » par défaut.

Second branchement, facultatif : `configurer(depenses_sante=...)`. Appelé avec deux dates (« AAAA-MM-JJ », début et fin),
il renvoie les dépenses de santé vues sur les comptes, sans libellé : [{"date": "2026-11-03", "centimes": 2500}], ou None
si les comptes n'ont pas été lus jusqu'à la fin.
"""
import datetime as dt

from agent_mutuelle import config

STATUTS = ("trouve", "absent", "montant_different", "non_verifie")


def _demander(demandes):
    fonction = config.branchement("rapprocher")
    if not fonction or not demandes:
        return {}
    try:
        reponses = fonction([dict(d) for d in demandes])
    except Exception:       # son message pourrait citer une opération : il n'est pas repris
        return {}
    sortie = {}
    for r in reponses if isinstance(reponses, list) else []:
        if isinstance(r, dict) and r.get("statut") in STATUTS:
            montant = r.get("centimes")
            sortie[r.get("ref")] = (r["statut"], abs(montant) if type(montant) is int else None)
    return sortie


def depenses_sante(debut, fin):
    """[{"date", "centimes"}] des dépenses de santé vues sur les comptes, ou None si l'agent comptable n'a pas répondu."""
    fonction = config.branchement("depenses_sante")
    if not fonction:
        return None
    try:
        reponses = fonction(debut, fin)
    except Exception:       # son message pourrait citer une opération : il n'est pas repris
        return None
    if not isinstance(reponses, list):
        return None
    sortie = []
    for r in reponses:
        try:
            jour = dt.date.fromisoformat(r["date"]).isoformat()
            centimes = r["centimes"]
        except (TypeError, KeyError, ValueError):
            return None         # une réponse mal formée ne dit rien de sûr
        if type(centimes) is int and centimes and debut <= jour <= fin:
            sortie.append({"date": jour, "centimes": abs(centimes)})
    return sortie


def rapprocher(actes, virements):
    """Ajoute « compte » (statut) et « compte_montant » à chaque virement et à chaque dépense à chercher.

    Une dépense en tiers payant n'est pas cherchée : elle n'a pas été avancée. « avance » remplace la dépense quand seule
    une partie a été payée (part Sécu en tiers payant). Plusieurs actes du même jour ont pu être payés en une fois : leur
    somme est cherchée aussi."""
    demandes, jours = [], {}
    for i, v in enumerate(virements):
        if v["montant"] > 0:                # une reprise (montant négatif) n'est pas un crédit à chercher
            demandes.append({"ref": f"v{i}", "sens": "credit", "date": v["date"], "centimes": v["montant"]})
    payes = [a.get("avance", a["depense"]) or 0 for a in actes]
    for i, a in enumerate(actes):
        if not a["tiers_payant"] and a["date"] and payes[i] > 0:
            demandes.append({"ref": f"d{i}", "sens": "debit", "date": a["date"], "centimes": payes[i]})
            jours.setdefault(a["date"], []).append(i)
    groupes = [(jour, rangs) for jour, rangs in jours.items() if len(rangs) > 1]
    for g, (jour, rangs) in enumerate(groupes):
        demandes.append({"ref": f"g{g}", "sens": "debit", "date": jour,
                         "centimes": sum(payes[i] for i in rangs)})
    reponses = _demander(demandes)
    inconnu = ("non_verifie", None)
    for i, v in enumerate(virements):
        v["compte"], v["compte_montant"] = reponses.get(f"v{i}", inconnu)
    for rangs in jours.values():
        for i in rangs:
            actes[i]["compte"], actes[i]["compte_montant"] = reponses.get(f"d{i}", inconnu)
    for g, (_, rangs) in enumerate(groupes):
        if reponses.get(f"g{g}", inconnu)[0] == "trouve":
            for i in rangs:
                actes[i]["compte"], actes[i]["compte_montant"] = "trouve", None
    return bool(reponses)
