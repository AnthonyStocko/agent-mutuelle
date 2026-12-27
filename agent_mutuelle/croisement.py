"""Croisement des actes du relevé Ameli et du décompte WTW, et statut de chaque acte.

Un acte est relié par bénéficiaire, date de soin et montant. Un « dossier » réunit les lignes d'un même soin : souvent une
de chaque côté, parfois plusieurs (une pharmacie détaillée par Ameli, regroupée par WTW). Une correspondance qui n'est pas
sûre est dite telle : elle n'est jamais forcée. Rien n'est écrit, tout est recalculé à chaque demande.
"""
import datetime as dt
import itertools
import re

from agent_mutuelle.ameli import retenue_possible
from agent_mutuelle.lecture import normaliser

OK, EN_ATTENTE, A_RECLAMER = "ok", "en_attente", "a_reclamer"
A_VERIFIER_SECU, VIREMENT_MANQUANT, A_CONTROLER = "a_verifier_secu", "virement_manquant", "a_controler"
NON_VERIFIE = "non_verifie"        # payé des deux côtés, mais virements ou relevé pas encore consultables
STATUTS = {OK: "OK", EN_ATTENTE: "EN ATTENTE", A_RECLAMER: "À RÉCLAMER À WTW", A_VERIFIER_SECU: "À VÉRIFIER CÔTÉ SÉCU",
           VIREMENT_MANQUANT: "VIREMENT MANQUANT", A_CONTROLER: "À CONTRÔLER", NON_VERIFIE: "NON VÉRIFIÉ"}

DELAI_REMBOURSEMENT = 30     # jours : au-delà, une dépense sans remboursement est « à vérifier » (pas « refusée »)
SUR, MONTANTS, INCERTAIN = "sur", "montants", "incertain"
_JOURS_PROCHES = 3           # date de soin décalée d'un organisme à l'autre : correspondance possible, mais incertaine
_GROUPE_MAX = 8              # lignes d'un même jour essayées ensemble
# Mots d'une colonne « bénéficiaire » qui ne désignent personne
_CIVILITES = frozenset("m mr mme mlle monsieur madame assure assuree principal principale conjoint enfant adherent adherente "
                       "beneficiaire ayant droit nom prenom".split())


def _personne(acte):
    propre = re.split(r"\bnee?\b|\bn[°o]|\d", normaliser(acte["beneficiaire"]))[0]
    return {m for m in re.findall(r"[^\W\d_]+", propre) if m not in _CIVILITES}


def _meme_personne(a, b):
    """Un des deux noms est contenu dans l'autre (« ALEX » et « ALEX MARTIN », ou « A. MARTIN ») ; vrai si l'un des
    documents ne nomme personne."""
    petit, grand = sorted((_personne(a), _personne(b)), key=len)
    return all(any(m == g or (len(m) == 1 or len(g) == 1) and m[0] == g[0] for g in grand) for m in petit)


def somme(actes, nom):
    return sum(a[nom] or 0 for a in actes)


def _secu_proche(wtw, ameli):
    """Même part Sécu, aux participations forfaitaires près : WTW la donne avant ou après leur retenue."""
    ecart = abs(somme(wtw, "secu") - somme(ameli, "secu"))
    return ecart <= 1 or (ecart <= 800 and retenue_possible(ecart))


def _jours(a, b):
    return abs((dt.date.fromisoformat(a["date"]) - dt.date.fromisoformat(b["date"])).days)


def croiser(wtw, ameli):
    """[{"wtw": [actes], "ameli": [actes], "lien"}] : tous les actes, chacun dans un seul dossier. lien : sur, montants
    (même soin, montants différents), incertain, ou None quand un seul organisme le connaît."""
    dossiers = []
    restes_w = [a for a in wtw if a["date"] and a["depense"] is not None]
    restes_a = [a for a in ameli if a["date"] and a["depense"] is not None]
    illisibles = [("wtw", a) for a in wtw if not (a["date"] and a["depense"] is not None)]
    illisibles += [("ameli", a) for a in ameli if not (a["date"] and a["depense"] is not None)]

    def relier(ws, ams, lien):
        dossiers.append({"wtw": ws, "ameli": ams, "lien": lien})
        restes_w[:] = [x for x in restes_w if not any(x is w for w in ws)]
        restes_a[:] = [x for x in restes_a if not any(x is a for a in ams)]

    def meme_jour(w, a):
        return w["date"] == a["date"] and _meme_personne(w, a)

    # 1. même personne, même jour, même dépense ; la même part Sécu départage deux actes de même prix
    for critere in (lambda w, a: _secu_proche([w], [a]), lambda w, a: True):
        for w in list(restes_w):
            a = next((a for a in restes_a if meme_jour(w, a) and w["depense"] == a["depense"] and critere(w, a)), None)
            if a:
                relier([w], [a], SUR)
    # 2. une ligne d'un côté, plusieurs de l'autre, dont la somme est exacte
    for un, autres, sens in ((restes_w, restes_a, 1), (restes_a, restes_w, -1)):
        for x in list(un):
            proches = [y for y in autres if meme_jour(*(x, y)[::sens])][:_GROUPE_MAX]
            for taille in range(2, len(proches) + 1):
                groupe = next((list(g) for g in itertools.combinations(proches, taille)
                               if somme(g, "depense") == x["depense"] and _secu_proche(*([x], g)[::sens])), None)
                if groupe:
                    relier(*([x], groupe)[::sens], SUR)
                    break
    # 3. même personne et même jour, mais des montants différents. Un acte que la Sécu n'a pas payé n'est pas celui d'Ameli
    for w in list(restes_w):
        proches = [a for a in restes_a if meme_jour(w, a) and w["secu"] and a["secu"]]
        if proches:
            seul = len(proches) == 1 and sum(meme_jour(x, proches[0]) for x in restes_w) == 1
            relier([w], [min(proches, key=lambda a: abs(a["depense"] - w["depense"]))], MONTANTS if seul else INCERTAIN)
    # 4. mêmes montants, mais date décalée ou nom différent
    for possible in (lambda w, a: w["date"] == a["date"],
                     lambda w, a: _meme_personne(w, a) and _jours(w, a) <= _JOURS_PROCHES):
        for w in list(restes_w):
            a = next((a for a in restes_a if w["depense"] == a["depense"] and w["secu"] and _secu_proche([w], [a])
                      and possible(w, a)), None)
            if a:
                relier([w], [a], INCERTAIN)
    dossiers += [{"wtw": [w], "ameli": [], "lien": None} for w in restes_w]
    dossiers += [{"wtw": [], "ameli": [a], "lien": None} for a in restes_a]
    dossiers += [{"wtw": [], "ameli": [], "lien": None, cote: [a]} for cote, a in illisibles]
    for d in dossiers:
        premier = (d["wtw"] or d["ameli"])[0]
        d["date"], d["montant"] = premier["date"], somme(d["wtw"] or d["ameli"], "depense")
        if any(a["depense"] is None for a in d["wtw"] or d["ameli"]):
            d["montant"] = None
        d["mois"] = max(a["mois"] for a in d["wtw"] or d["ameli"])
    return sorted(dossiers, key=lambda d: d["date"] or "")


# ---------- périodes couvertes par les relevés Ameli ----------
def couvert(periodes, debut, fin):
    """Les relevés déposés couvrent-ils chaque jour de debut à fin (dates ISO) ? Sinon, une absence ne prouve rien."""
    jour = dt.date.fromisoformat(debut)
    for d, f in sorted(p for p in periodes if p):
        if dt.date.fromisoformat(d) <= jour <= dt.date.fromisoformat(f):
            jour = dt.date.fromisoformat(f) + dt.timedelta(days=1)
    return jour > dt.date.fromisoformat(fin)


def plus_tard(iso, jours=DELAI_REMBOURSEMENT):
    return (dt.date.fromisoformat(iso) + dt.timedelta(days=jours)).isoformat()


def ameli_muet(periodes, date):
    """Un soin de cette date, absent d'Ameli, aurait-il dû y figurer dans les 30 jours ?"""
    return bool(date) and couvert(periodes, date, plus_tard(date))


# ---------- statut ----------
def statut(d, jour, periodes, fin_wtw):
    """(statut, raison) d'un dossier d'après les deux documents, sans les comptes. fin_wtw : date jusqu'à laquelle les
    décomptes WTW déposés renseignent, ou « »."""
    w, a = d["wtw"], d["ameli"]
    if d["lien"] in (MONTANTS, INCERTAIN):
        return A_CONTROLER, d["lien"]
    if w and a:
        # Payé 0 des deux côtés : non pris en charge, chacun l'a traité ; ce n'est pas une anomalie
        return (OK, "") if _secu_proche(w, a) or any(x["secu"] is None for x in (*w, *a)) else (A_CONTROLER, MONTANTS)
    x = (w or a)[0]
    if a:
        du = (x["depense"] or 0) - (x["secu"] or 0) - x["deduite"]
        if x["depense"] is None or not x["secu"] or x["secu"] < 0 or x["tiers_payant"] or du <= 0:
            return OK, ""                # rien à attendre de WTW : non pris en charge, tiers payant ou payé en entier
        reference = (x["virement"] or {}).get("date") or x["date"]
        if not reference or (jour - dt.date.fromisoformat(reference)).days <= DELAI_REMBOURSEMENT:
            return EN_ATTENTE, "remboursement"
        # Sans décompte WTW assez récent, on ne peut pas dire que WTW n'a rien payé
        return (A_RECLAMER, "") if fin_wtw > plus_tard(reference) else (EN_ATTENTE, "decompte")
    if x["tiers_payant"]:
        return OK, ""
    if sum(x[n] or 0 for n in ("secu", "mutuelle", "autre")) or (x["depense"] or 0) <= 0:
        if (x["secu"] or 0) > 0:
            return (A_CONTROLER, "absent_ameli") if ameli_muet(periodes, x["date"]) else (NON_VERIFIE, "releve")
        return OK, ""
    if x["date"] and (jour - dt.date.fromisoformat(x["date"])).days <= DELAI_REMBOURSEMENT:
        return EN_ATTENTE, "remboursement"
    return (A_VERIFIER_SECU, "") if ameli_muet(periodes, x["date"]) else (A_CONTROLER, "sans_remboursement")


# ---------- dépenses de santé vues sur les comptes ----------
def avance(d):
    """Ce qui a été payé sur place quand la part Sécu est en tiers payant. Le professionnel reçoit cette part entière : la
    participation forfaitaire, que WTW peut déjà avoir retirée de son chiffre, est retenue plus tard."""
    return (d["montant"] or 0) - somme(d["ameli"] or d["wtw"], "secu") - sum(a["deduite"] for a in d["ameli"])


def _prix(d):
    """Montants qui ont pu passer sur le compte pour ce dossier : la dépense ou, en tiers payant, ce qu'il en reste."""
    if not _tiers(d):
        return {d["montant"]}
    return {d["montant"], avance(d), *(a["reste"] for a in (*d["wtw"], *d["ameli"]))}


def _tiers(d):
    return any(a["tiers_payant"] for a in (*d["wtw"], *d["ameli"]))


def absentes(depenses, dossiers, periodes):
    """Dépenses de santé des comptes que ni Ameli ni WTW ne connaissent 30 jours après. Une dépense est rapprochée d'un
    acte fait de 10 jours avant à 2 jours après, pour son prix, ou pour la somme de plusieurs actes d'un même jour."""
    libres, restantes, sortie = [d for d in dossiers if d["date"]], [], []

    def proches(dep):
        return [d for d in libres if -2 <= (dt.date.fromisoformat(dep["date"]) - dt.date.fromisoformat(d["date"])).days <= 10]

    for dep in sorted(depenses, key=lambda x: x["date"]):
        exact = next((d for d in proches(dep) if dep["centimes"] in _prix(d)), None)
        if exact:
            libres = [d for d in libres if d is not exact]      # un acte ne justifie qu'une dépense
        elif ameli_muet(periodes, dep["date"]):
            restantes.append(dep)
    for dep in restantes:
        voisins, par_jour = proches(dep), {}
        # Tiers payant : le reste à payer, avec un produit non remboursé du même achat, est passé sur le compte
        if any(_tiers(d) and plus_tard(dep["date"], -3) <= d["date"] <= dep["date"] for d in voisins):
            continue
        for d in voisins:
            par_jour.setdefault(d["date"], []).append(d["montant"] or 0)
        if not any(sum(g) == dep["centimes"] for prix in par_jour.values()
                   for t in range(2, min(len(prix), _GROUPE_MAX) + 1) for g in itertools.combinations(prix[:_GROUPE_MAX], t)):
            sortie.append(dep)
    return sortie
