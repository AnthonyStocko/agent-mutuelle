"""Lecture d'un relevé mensuel Ameli (Assurance Maladie), en local et sans modèle, avec les règles de lecture.py : colonnes
reconnues à leurs intitulés, chaque ligne vérifiée par le calcul (montant versé = base x taux, moins une retenue
éventuelle), rien de deviné. Aucune connexion à ameli.fr : le PDF est déposé par la personne.

Résultat : comme lecture.lire (la part versée est « secu »), plus "retenues" (total des participations forfaitaires et
franchises, en centimes) et "periode" ([début, fin] des paiements couverts, ou None). Dans un acte, "retenue" est ce qui
a été retenu sur lui, "deduite" la part de cette retenue déjà enlevée du montant versé (une retenue écrite sur sa propre
ligne ne l'est pas) et "virement" le paiement de la CPAM qui le contient.
"""
import calendar
import datetime as dt
import re

from agent_mutuelle import lecture
from agent_mutuelle.lecture import TIERS, TOTAL, cellules, decrire, normaliser
from agent_mutuelle.montants import MOIS, dates, euros, montants

COLONNES = tuple((nom, re.compile(motif)) for nom, motif in (
    ("tiers_payant", r"tiers.?payant"),
    ("taux", r"\btaux\b|%"),
    ("retenue", r"participation|franchise|\breten"),
    ("date_virement", r"date.*(virement|paiement|reglement|rembours)|(vire|paye|regle|verse) le"),
    ("destinataire", r"destinataire|(regle|paye|verse) a\b"),
    ("base", r"\bbase\b|\bbrs?s?\b|tarif"),
    ("mutuelle", r"mutuelle|complementaire"),
    ("secu", r"verse|rembours|secu|assurance maladie|\bregle"),
    ("depense", r"depense|frais|honoraires|facture|\bpaye|montant.*(soins|acte)"),
    ("date", r"\bdates?\b"),
    ("beneficiaire", r"beneficiaire|assure|prenom|patient"),
    ("acte", r"nature|\bactes?\b|libelle|prestation|designation|soins?\b"),
))
NUMERIQUES = ("depense", "base", "taux", "secu", "retenue")


def _juste(ligne):
    v = {n: m[0] for n, m in ligne.items()}
    return v["secu"] <= v["depense"] and v["secu"] <= v.get("base", v["secu"])


TABLEAU = lecture.Tableau(COLONNES, frozenset({"depense", "secu"}), NUMERIQUES, _juste)

RETENUE = re.compile(r"participations? forfaitaires?|\bfranchises?\b|\bretenues?\b")
# Rappel d'un cumul ou d'une règle : ce n'est pas une retenue faite sur ce relevé
RECAPITULATIF = re.compile(r"cumul|plafond|depuis|annee|annuel|restant|maximum")
PAIEMENT = re.compile(r"\bpaiements?\b|\bvirements?\b|\breglements?\b|\bversements?\b|\bvire[es]?\b|\bverse[es]?\b|\bpaye[es]?\b")
A_UN_TIERS = re.compile(r"(paiement|paye|verse|regle|rembours|somme).*(\btiers\b|professionnels? de sante|etablissement)|"
                        r"^\W*tiers.?payant\W*$")
A_L_ASSURE = re.compile(r"(paiement|paye|verse|regle|rembours|somme).*(\bassuree?\b|vous.?meme|votre compte|"
                        r"\b(a|sur) vous\b)")
BENEFICIAIRE = re.compile(r"^\s*(?:beneficiaire|patient)(?:\(e\)|e)?(?: des soins)?\s*:\s*(\S.*)$")
AUCUN = re.compile(r"aucun (paiement|remboursement|versement)")
DATE_EN_CLAIR = re.compile(r"\b(\d{1,2})(?:er)? (" + "|".join(normaliser(m) for m in MOIS) + r") (20\d{2})\b")
MOIS_EN_CLAIR = re.compile(r"\b(" + "|".join(normaliser(m) for m in MOIS) + r") (20\d{2})\b")
PERIODE = re.compile(r"\breleve|\bperiode|\bmensuel|\brembours|\bpaiements? (effectue|du mois|de)")
_RETENUE_MAX = 5000     # plafond annuel d'une participation ou d'une franchise : 50 €


def retenue_possible(ecart):
    """Un écart en moins qui s'explique par des participations forfaitaires ou des franchises (toujours multiples de
    50 centimes, plafonnées à 50 € par an), parfois retenues sur un remboursement suivant."""
    return 0 < ecart <= _RETENUE_MAX and ecart % 50 == 0


def en_tete(lignes, i):
    cols, suite = lecture.en_tete(lignes, i, TABLEAU)
    if cols and any(c[0] == "mutuelle" for c in cols):
        return None, i                  # tableau d'une complémentaire, pas d'Ameli
    return cols, suite


def dates_en_chiffres(ligne):
    """« 12 novembre 2026 » -> « 12/11/2026 », sans déplacer la suite de la ligne."""
    noms = [normaliser(m) for m in MOIS]
    for m in reversed(list(DATE_EN_CLAIR.finditer(normaliser(ligne)))):
        jour = f"{int(m.group(1)):02d}/{noms.index(m.group(2)) + 1:02d}/{m.group(3)}"
        ligne = ligne[:m.start()] + jour.ljust(m.end() - m.start()) + ligne[m.end():]
    return ligne


def _periode(lignes):
    """[début, fin] annoncés par le relevé, ou None."""
    for ligne in lignes:
        plate = normaliser(ligne)
        if not PERIODE.search(plate) or montants(ligne):
            continue
        jours = [d[0] for d in dates(ligne)]
        if len(jours) == 2 and jours[0] <= jours[1] and re.search(r"\bdu\b.*\bau\b", plate):
            if (dt.date.fromisoformat(jours[1]) - dt.date.fromisoformat(jours[0])).days <= 366:
                return jours
        mois = {(int(m.group(2)), [normaliser(x) for x in MOIS].index(m.group(1)) + 1)
                for m in MOIS_EN_CLAIR.finditer(plate)}
        if len(mois) == 1 and not jours:
            return _mois_entier(*mois.pop())
    return None


def _mois_entier(annee, mois):
    return [f"{annee}-{mois:02d}-01", f"{annee}-{mois:02d}-{calendar.monthrange(annee, mois)[1]:02d}"]


def contexte(lignes):
    """Pour chaque ligne : (bénéficiaire du groupe, vrai si elle est dans une partie « versé à un tiers »)."""
    sortie, beneficiaire, tiers = [], "", False
    for ligne in lignes:
        plate = normaliser(ligne)
        groupe = BENEFICIAIRE.match(plate)
        # Un titre, pas une phrase d'explication (« En cas de tiers payant, le montant est versé au professionnel. »)
        titre = len(plate.strip()) <= 90 and not plate.rstrip().endswith(".") and len(cellules(plate)) <= 2
        if groupe and not montants(ligne):
            beneficiaire = cellules(ligne[groupe.start(1):])[0][0]
        elif titre and A_UN_TIERS.search(plate):
            tiers = True
        elif titre and (A_L_ASSURE.search(plate) or (PAIEMENT.search(plate) and dates(ligne))):
            tiers = False
        sortie.append((beneficiaire, tiers))
    return sortie


def nouvel_acte(valeurs, date, type_acte="", beneficiaire="", tiers_payant=False, taux=None):
    """Acte contrôlé par le calcul. valeurs : montants lus (depense, base, secu, retenue)."""
    depense, secu, retenue = valeurs.get("depense"), valeurs.get("secu"), abs(valeurs.get("retenue") or 0)
    acte = {"date": date, "beneficiaire": beneficiaire, "type": type_acte, "tiers_payant": tiers_payant, "virement": None,
            "doutes": [], "depense": depense, "secu": secu, "mutuelle": 0, "autre": 0, "reste": None, "retenue": retenue,
            "deduite": retenue}
    doutes = acte["doutes"]
    if not date:
        doutes.append("date illisible")
    if depense is None or secu is None:
        doutes.append("dépense illisible" if depense is None else "part Sécu illisible")
        return acte
    acte["reste"] = depense - secu
    if secu > max(depense, 0):
        doutes.append("le remboursement dépasse la dépense")
    elif valeurs.get("base") is not None and taux is not None:
        ecart = int(valeurs["base"] * taux / 100 + 0.5) - secu
        acte["deduite"] = ecart if retenue_possible(ecart) else 0
        if acte["deduite"]:
            acte["retenue"] = max(retenue, ecart)
        elif abs(ecart) > 1:
            doutes.append("montant versé différent de la base et du taux annoncés")
    return acte


def lire(lignes):
    """Lit les lignes d'un relevé (voir pdf.lignes)."""
    lignes = [dates_en_chiffres(ligne) for ligne in lignes]
    elements, paiements, totaux, en_suspens = [], [], [], []
    cols, i, autour = None, 0, contexte(lignes)
    while i < len(lignes):
        nouvelles, suite = en_tete(lignes, i)
        if nouvelles:
            cols, i = nouvelles, suite
            continue
        ligne, n = lignes[i], i
        i += 1
        plate, trouves, jours = normaliser(ligne), montants(ligne), dates(ligne)
        beneficiaire, tiers = autour[n]
        if RETENUE.search(plate):
            if trouves and not RECAPITULATIF.search(plate) and not TOTAL.search(plate):
                elements.append({"n": n, "retenue": abs(trouves[-1][0])})
            continue
        if TOTAL.search(plate):
            if trouves:
                totaux.append({"n": n, "montants": [m[0] for m in trouves]})
            continue
        if len(trouves) <= 1 and PAIEMENT.search(plate) and len(jours) == 1:
            paiements.append({"n": n, "date": jours[0][0], "montant": trouves[0][0] if trouves else None,
                              "tiers": bool(TIERS.search(plate)) or tiers})
            continue
        if not cols or not trouves or (len(trouves) == 1 and not jours):
            continue
        jour, vire_le = _dates_de_ligne(jours, cols)
        cases = lecture.textes(ligne, cols)
        taux = re.search(r"(?<![\d.,])(\d{1,3}(?:[.,]\d+)?)\s?%", ligne)
        element = {"n": n, "tiers_section": tiers, "vire_le": vire_le}
        elements.append(element)
        en_suspens.append((element, trouves, cols, "%" in ligne, {
            "date": jour, "type_acte": cases.get("acte", ""), "beneficiaire": cases.get("beneficiaire", "") or beneficiaire,
            "tiers_payant": lecture.est_tiers_payant(ligne, cases),
            "taux": float(taux.group(1).replace(",", ".")) if taux else None}))
    for (element, _, _, _, infos), valeurs in zip(en_suspens, lecture.repartir_tableaux(en_suspens, TABLEAU)):
        if infos["taux"] is None and valeurs.get("taux") is not None:
            infos["taux"] = valeurs["taux"] / 100          # « 70,00 » sans « % »
        element["acte"] = nouvel_acte(valeurs, **infos)
    return assembler(lignes, elements, paiements, totaux)


def _dates_de_ligne(jours, cols):
    """(date du soin, date du paiement) d'une ligne ; pour « du … au … », la première."""
    cible = {c[0]: c for c in cols if c[0] in ("date", "date_virement")}
    if "date_virement" not in cible:
        return (jours[0][0] if jours else None), None
    trouvees = {}
    for jour, debut, fin in jours:
        nom = min(cible, key=lambda c: abs((debut + fin) - (cible[c][1] + cible[c][2])))
        trouvees.setdefault(nom, jour)
    return trouvees.get("date"), trouvees.get("date_virement")


# ---------- contrôles, communs à la lecture locale et à celle du modèle ----------
def assembler(lignes, elements, paiements, totaux, doutes=()):
    """elements, dans l'ordre du relevé : {"n", "acte", "tiers_section", "vire_le"} ou {"n", "retenue"} ; paiements :
    {"n", "date", "montant" ou None, "tiers"} ; totaux : {"n", "montants"}."""
    doutes = list(doutes)
    actes = [e["acte"] for e in elements if "acte" in e]
    vires = _relier(elements, paiements, doutes)
    for precedent, e in zip([None, *elements], elements):      # la retenue suit l'acte qu'elle concerne
        if "retenue" in e and precedent and "acte" in precedent and not precedent["acte"]["retenue"]:
            precedent["acte"]["retenue"] = e["retenue"]
    for acte in actes:
        if acte["doutes"]:
            doutes.append(f"{decrire(acte)} : {', '.join(acte['doutes'])}.")
    resultats = [_verifier_total(elements, vires, totaux, k) for k in range(len(totaux))]
    periode = _periode(lignes)
    if not periode and vires:
        jours = sorted(v["date"] for v in vires)
        periode = [jours[0][:8] + "01", _mois_entier(int(jours[-1][:4]), int(jours[-1][5:7]))[1]]
    if not periode:
        doutes.append("Période du relevé Ameli illisible : une dépense absente de ce relevé ne sera pas signalée.")
    retenues = sum(e["retenue"] for e in elements if "retenue" in e) or sum(a["retenue"] for a in actes)
    # Un montant quelque part : le tableau n'a pas été reconnu, ce n'est pas un mois sans remboursement
    vide = not any(m[0] for ligne in lignes for m in montants(ligne)) and any(AUCUN.search(normaliser(x)) for x in lignes)
    return {"actes": actes, "virements": [{"date": v["date"], "montant": v["montant"]} for v in vires], "totaux": resultats,
            "doutes": doutes, "retenues": retenues, "periode": periode, "vide": vide}


def _somme(groupe, retenues):
    return sum((e["acte"]["secu"] or 0) if "acte" in e else (-e["retenue"] if retenues else 0) for e in groupe)


def _groupes(elements, paiements, avant, au_tiers):
    """Éléments de chaque paiement : ceux qui le suivent (avant=True, il sert de titre) ou ceux qui le précèdent.
    None si un remboursement qui n'est pas en tiers payant n'a pas de paiement : ce n'est pas cette disposition."""
    groupes = [[] for _ in paiements]
    for e in elements:
        rangs = [k for k, p in enumerate(paiements) if (p["n"] < e["n"] if avant else p["n"] > e["n"])]
        if rangs:
            groupes[rangs[-1] if avant else rangs[0]].append(e)
        elif "acte" in e and e["acte"]["secu"] and not au_tiers(e):
            return None
    return groupes


def _relier(elements, paiements, doutes):
    """Rattache chaque acte au paiement qui le contient, si le calcul tombe juste. Renvoie les virements vers le compte.
    Le tiers payant n'en attend aucun ; un paiement plus faible de quelques participations ou franchises est normal."""
    actes = [e["acte"] for e in elements if "acte" in e]
    if any(e.get("vire_le") for e in elements):                # le tableau a une colonne « date de paiement »
        _confirmer_tiers(elements)
        par_date, retenues, jour, sans_date = {}, {}, None, 0
        for e in elements:
            if "retenue" in e:                                 # suit l'acte du paiement sur lequel elle est retenue
                if jour:
                    retenues[jour] = retenues.get(jour, 0) + e["retenue"]
                continue
            jour, attendu = None, e["acte"]["secu"] and not e["acte"]["tiers_payant"]
            if attendu and e.get("vire_le"):
                par_date.setdefault(e["vire_le"], []).append(e["acte"])
                jour = None if e["acte"]["deduite"] else e["vire_le"]
            sans_date += bool(attendu and not e.get("vire_le"))
        if sans_date:
            doutes.append(f"{sans_date} remboursement(s) sans date de paiement dans le relevé Ameli.")
        vires = []
        for jour, groupe in sorted(par_date.items()):
            annonces = [p["montant"] for p in paiements if p["date"] == jour and p["montant"] and not p["tiers"]]
            net = sum(a["secu"] for a in groupe) - retenues.get(jour, 0)
            if len(annonces) == 1 and (net == annonces[0] or retenue_possible(net - annonces[0])):
                net = annonces[0]
            vires.append({"date": jour, "montant": net})
            for a in groupe:
                a["virement"] = dict(vires[-1])
        return [v for v in vires if v["montant"] > 0]
    exactes = (lambda ecart: ecart == 0), (lambda ecart: ecart == 0 or retenue_possible(ecart))
    for admis in exactes:
        for avec_tiers in (True, False):
            for avant in (True, False):
                for retenues in (True, False):
                    vires = _essayer(elements, paiements, admis, avec_tiers, avant, retenues)
                    if vires is not None:
                        return vires
    _confirmer_tiers(elements)
    attendu = sum(a["secu"] or 0 for a in actes if not a["tiers_payant"])
    vires = [{"date": p["date"], "montant": p["montant"]} for p in paiements if p["montant"] and not p["tiers"]]
    if not vires and attendu:
        doutes.append(f"Le relevé Ameli n'indique aucun paiement pour {euros(attendu)} de remboursements hors tiers payant.")
    elif vires:
        doutes.append(f"Paiements du relevé Ameli : {euros(sum(v['montant'] for v in vires))}, pour {euros(attendu)} de "
                      "remboursements hors tiers payant.")
    return vires


def _confirmer_tiers(elements):
    for e in elements:
        if e.get("tiers_section"):
            e["acte"]["tiers_payant"] = True


def _essayer(elements, paiements, admis, avec_tiers, avant, retenues):
    """Une façon de lire le relevé ; None si un paiement ne correspond pas à la somme de ses actes."""
    def au_tiers(e, paiement=None):
        return "acte" in e and bool(e["acte"]["tiers_payant"] or (avec_tiers and e.get("tiers_section"))
                                    or (paiement and paiement["tiers"]))

    groupes = _groupes(elements, paiements, avant, au_tiers)
    if groupes is None:
        return None
    servis = {(p["date"], p["montant"]) for p, g in zip(paiements, groupes) if g}
    vires, liens, tiers = [], [], []
    for p, groupe in zip(paiements, groupes):
        if not groupe and (p["date"], p["montant"]) in servis:
            continue                        # le même paiement, déjà annoncé dans un récapitulatif
        tiers += [e["acte"] for e in groupe if au_tiers(e, p)]
        if p["tiers"]:
            continue
        verses = [e for e in groupe if not au_tiers(e, p)]
        somme = _somme(verses, retenues)
        montant = somme if p["montant"] is None else p["montant"]
        if (p["montant"] is None and not avant) or not admis(somme - montant):
            return None
        if montant > 0:
            vires.append({"date": p["date"], "montant": montant})
            liens += [(e["acte"], vires[-1]) for e in verses if "acte" in e and e["acte"]["secu"]]
    if avec_tiers:
        _confirmer_tiers(elements)
    for a in tiers:
        a["tiers_payant"] = True
    for a, v in liens:
        a["virement"] = dict(v)
    return vires


def _verifier_total(elements, vires, totaux, k):
    """Écart d'un total avec ce qui a été lu : tout le relevé, ce qui précède, ou la partie depuis le total précédent."""
    n, lus = totaux[k]["n"], totaux[k]["montants"]
    precedent = max((t["n"] for t in totaux[:k]), default=-1)
    essais = [elements, [e for e in elements if e["n"] < n], [e for e in elements if precedent < e["n"] < n]]
    sommes = {sum(v["montant"] for v in vires)}
    for groupe in essais:
        for tiers in (None, True, False):
            partie = [e for e in groupe if "acte" not in e or tiers is None or e["acte"]["tiers_payant"] == tiers]
            sommes |= {_somme(partie, True), _somme(partie, False)}
    ecarts = {}
    if lus[-1] not in sommes and -lus[-1] not in {sum(e.get("retenue", 0) for e in g) for g in essais}:
        ecarts["secu"] = [lus[-1], _somme(elements, True)]
    if len(lus) > 1 and lus[0] not in {sum(e["acte"]["depense"] or 0 for e in g if "acte" in e) for g in essais}:
        ecarts["depense"] = [lus[0], sum(e["acte"]["depense"] or 0 for e in elements if "acte" in e)]
    return {"ecarts": ecarts}
