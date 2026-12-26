"""Vue d'ensemble de tous les décomptes déposés : chaque acte et chaque virement n'y figure qu'une fois.

Rien n'est modifié dans les données gardées : la vue est recalculée à chaque demande, dans l'ordre des dépôts.
Deux lignes identiques d'un même décompte sont deux actes ; la même ligne dans deux décomptes n'en est qu'un.
"""
import re

from agent_mutuelle.lecture import PARTS, decrire, normaliser


def rembourse(acte):
    return sum(acte[n] or 0 for n in PARTS)


def _cle(acte):
    # Mots triés : le même acte garde sa clé si le bénéficiaire est lu dans une autre colonne
    mots = sorted(set(re.findall(r"\w+", normaliser(f"{acte['beneficiaire']} {acte['type']}"))))
    return acte["date"], acte["depense"], " ".join(mots)


def consolider(decomptes):
    """{"actes", "virements", "doublons": {mois: n}, "doutes": {mois: [textes]}} ; chaque acte et virement a son
    « mois » (celui du décompte retenu)."""
    actes, virements, doublons, doutes = {}, {}, {}, {}
    for d in decomptes:
        mois, rangs = d["mois"], {}
        for lu in d["actes"]:
            cle = _cle(lu)
            rangs[cle] = rangs.get(cle, 0) + 1
            cle = (*cle, rangs[cle])
            acte, connu = {**lu, "mois": mois}, actes.get(cle)
            if connu is None:
                actes[cle] = acte
                continue
            doublons[mois] = doublons.get(mois, 0) + 1
            if all(connu[n] == lu[n] for n in PARTS) or not rembourse(lu):
                connu["virement"] = connu["virement"] or lu["virement"]
            else:
                if rembourse(connu):       # deux remboursements différents : signalé, le plus récent est retenu
                    doutes.setdefault(mois, []).append(
                        f"{decrire(lu)} : remboursement différent dans deux décomptes, le dernier déposé est retenu.")
                actes[cle] = acte
        rangs = {}
        for v in d["virements"]:
            cle = (v["date"], v["montant"])
            rangs[cle] = rangs.get(cle, 0) + 1
            virements.setdefault((*cle, rangs[cle]), {**v, "mois": mois})
    return {"actes": list(actes.values()), "virements": list(virements.values()), "doublons": doublons,
            "doutes": doutes}
