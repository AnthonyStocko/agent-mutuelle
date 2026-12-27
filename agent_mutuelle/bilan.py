"""Bilan d'un mois, pour l'agent chef : dates, montants, statuts et actions. Jamais la nature d'un soin ni un nom.

« Mois » : celui de la campagne pendant laquelle le document a été déposé (du 5 au 4 du mois suivant). Un acte connu
d'Ameli et de WTW est rangé dans le mois du décompte WTW.
"""
import datetime as dt

from agent_mutuelle import croisement, documents, messages, stockage
from agent_mutuelle.ameli import retenue_possible
from agent_mutuelle.analyse import consolider
from agent_mutuelle.croisement import (A_CONTROLER, A_RECLAMER, A_VERIFIER_SECU, DELAI_REMBOURSEMENT, EN_ATTENTE, INCERTAIN,
                                       MONTANTS, NON_VERIFIE, OK, STATUTS, VIREMENT_MANQUANT, somme)
from agent_mutuelle.lecture import NOMS, PARTS, decrire
from agent_mutuelle.messages import CPAM, WTW, point, soin
from agent_mutuelle.montants import (JOUR_CAMPAGNE, date_fr, euros, jour_valide, mois_courant, mois_fr, mois_valide)
from agent_mutuelle.rapprochement import depenses_sante, rapprocher

DELAI_VIREMENT = 10          # jours laissés à un virement annoncé pour apparaître sur le compte
DELAI_PAIEMENT = 7           # jours laissés à un paiement par carte pour y être inscrit
SUIVI = 183                  # jours pendant lesquels un point non réglé d'un mois précédent est rappelé
LIGNES_MAX = 6               # doutes de lecture détaillés dans le texte ; le reste est compté
POINTS_MAX = 20              # points à vérifier détaillés ; au-delà, ils sont comptés


def _age(iso, jour):
    return (jour - dt.date.fromisoformat(iso)).days if iso else None


def _liste(points):
    lignes = [f"- {p}" for p in points[:LIGNES_MAX]]
    if len(points) > LIGNES_MAX:
        lignes.append(f"- et {len(points) - LIGNES_MAX} autre(s)")
    return lignes


# ---------- virements ----------
def _statut_virement(v, jour):
    if v["compte"] == "trouve":
        return "recu"
    if v["compte"] == "absent":
        return "en_attente" if _age(v["date"], jour) <= DELAI_VIREMENT else "absent"
    if v["compte"] == "montant_different" and v["organisme"] == CPAM and v["compte_montant"] is not None \
            and retenue_possible(v["montant"] - v["compte_montant"]):
        return "recu"            # participations ou franchises retenues sur ce remboursement : normal
    return v["compte"]


def _point_virement(v):
    texte = f"Virement de {euros(v['montant'])} du {date_fr(v['date'])}"
    annonce = f"Vous avez annoncé un virement de {euros(v['montant'])} le {date_fr(v['date'])}"
    if v["statut"] == "absent":
        return point(VIREMENT_MANQUANT, v["date"], v["montant"], v["organisme"], f"{texte} : absent de tes comptes.",
                     f"{annonce}, mais je ne le trouve pas sur mon compte. Pouvez-vous me confirmer sa date et le compte "
                     "crédité ?", v["mois"])
    if v["statut"] == "montant_different":
        recu = v["compte_montant"]
        return point(A_CONTROLER, v["date"], v["montant"], v["organisme"],
                     f"{texte} : montant différent sur ton compte{f' ({euros(recu)} reçus)' if recu is not None else ''}.",
                     f"{annonce}, mais j'ai reçu {euros(recu) if recu is not None else 'un autre montant'}. Pouvez-vous "
                     "m'expliquer cette différence ?", v["mois"])
    return None


# ---------- actes ----------
def _virements_de(d, par_cle):
    """Statuts des virements attendus pour ce dossier ; « non_verifie » si un remboursement n'est rattaché à aucun."""
    sortie = []
    for actes, organisme, part in ((d["ameli"], CPAM, "secu"), (d["wtw"], WTW, "mutuelle")):
        for a in actes:
            if not a["tiers_payant"] and (a[part] or 0) > 0:
                v = a["virement"]
                sortie.append(par_cle.get((organisme, v["date"], v["montant"]), "non_verifie") if v else "non_verifie")
    return sortie


def _point_dossier(d, raison):
    date, montant, mois = d["date"], d["montant"], d["mois"]
    texte = f"Dépense du {date_fr(date)} ({euros(montant)})"
    chiffres = [(somme(x, "depense"), somme(x, "secu")) for x in (d["wtw"], d["ameli"])]
    if d["statut"] == A_RECLAMER:
        verse = somme(d["ameli"], "secu")
        paye = (d["ameli"][0]["virement"] or {}).get("date")
        le = f" le {date_fr(paye)}" if paye else ""
        return point(A_RECLAMER, date, montant, WTW, f"{texte} : {euros(verse)} payés par la Sécu{le}, rien chez WTW après "
                     f"{DELAI_REMBOURSEMENT} jours.",
                     f"{soin(date, montant)} : la Sécurité sociale m'a remboursé {euros(verse)}{le}, mais je ne trouve pas "
                     "votre remboursement. Pouvez-vous me dire où il en est, ou s'il vous manque un justificatif ?", mois)
    if d["statut"] == A_VERIFIER_SECU:
        return _point_secu(date, montant, mois)
    if raison in (MONTANTS, INCERTAIN):
        (dep_w, secu_w), (dep_a, secu_a) = chiffres
        detail = (f"WTW indique {euros(dep_w)} dont {euros(secu_w)} de Sécu, Ameli {euros(dep_a)} dont {euros(secu_a)}")
        jour_a = d["ameli"][0]["date"]
        question = "Pouvez-vous vérifier votre calcul ?"
        if raison == INCERTAIN:
            ecart = "date différente" if jour_a != date else ("bénéficiaire différent" if chiffres[0] == chiffres[1]
                                                              else "plusieurs actes possibles")
            detail = f"correspondance incertaine avec Ameli ({ecart}) ; {detail}"
            question = "S'agit-il bien du même soin ?"
        return point(A_CONTROLER, date, montant, WTW, f"{texte} : {detail}.",
                     f"{soin(date, montant)} : votre décompte indique {euros(secu_w)} de part Sécurité sociale, alors que mon "
                     f"relevé Ameli indique, pour un soin du {date_fr(jour_a)}, une dépense de {euros(dep_a)} et "
                     f"{euros(secu_a)} versés. {question}", mois)
    if raison == "absent_ameli":
        verse = somme(d["wtw"], "secu")
        return point(A_CONTROLER, date, montant, CPAM, f"{texte} : WTW annonce {euros(verse)} payés par la Sécu, absents de "
                     "tes relevés Ameli.", f"{soin(date, montant)} : ma complémentaire indique que vous avez versé "
                     f"{euros(verse)}, mais je ne retrouve pas ce remboursement dans mes relevés. Pouvez-vous vérifier ?", mois)
    if raison == "sans_remboursement":
        return point(A_CONTROLER, date, montant, WTW, f"{texte} : aucun remboursement après {DELAI_REMBOURSEMENT} jours, à "
                     "vérifier.", f"{soin(date, montant)} : je ne trouve aucun remboursement. Avez-vous reçu tous les "
                     "justificatifs ?", mois)
    return None


def _point_secu(date, montant, mois):
    return point(A_VERIFIER_SECU, date, montant, CPAM, f"Dépense de santé du {date_fr(date)} ({euros(montant)}) : absente "
                 f"d'Ameli après {DELAI_REMBOURSEMENT} jours, à vérifier.",
                 f"Soin payé {euros(montant)} le {date_fr(date)} : je ne le trouve pas dans mes relevés de remboursement. "
                 "Avez-vous reçu la feuille de soins ?", mois)


def _points_paiement(d):
    """Écarts entre la dépense et ce qui est passé sur le compte ; personne à contacter."""
    sortie = []
    for a in d["wtw"]:
        if a.get("compte") in ("absent", "montant_different"):
            paye = f" ({euros(a['compte_montant'])})" if a["compte_montant"] is not None else ""
            suite = ("introuvable dans tes comptes (espèces, autre compte ?)." if a["compte"] == "absent"
                     else f"montant différent sur ton compte{paye}.")
            sortie.append(point(A_CONTROLER, a["date"], a["depense"], "", f"{decrire(a)} : {suite}", mois=d["mois"]))
    return sortie


def _evaluer(dossiers, jour, periodes, fin_wtw, par_cle):
    """Donne son statut à chaque dossier et renvoie les points qui le concernent."""
    points = []
    for d in dossiers:
        d["statut"], d["raison"] = croisement.statut(d, jour, periodes, fin_wtw)
        p = _point_dossier(d, d["raison"])
        paiements = _points_paiement(d)
        points += [p] if p else []
        points += paiements
        if d["statut"] not in (OK, NON_VERIFIE):
            continue
        attendus = _virements_de(d, par_cle)
        if "absent" in attendus:
            d["statut"] = VIREMENT_MANQUANT
        elif "montant_different" in attendus or paiements or any(a["doutes"] for a in (*d["wtw"], *d["ameli"])):
            d["statut"] = A_CONTROLER
        elif "en_attente" in attendus:
            d["statut"], d["raison"] = EN_ATTENTE, "virement"
        elif "non_verifie" in attendus:
            d["statut"] = NON_VERIFIE
    return points


def _depenses_sans_acte(tous_dossiers, periodes, releves, limite):
    """(points, vrai si l'agent comptable a répondu) : dépenses de santé des comptes, absentes d'Ameli après 30 jours."""
    if not periodes:
        return [], None
    fin = (dt.date.fromisoformat(max(p[1] for p in periodes)) - dt.timedelta(days=DELAI_REMBOURSEMENT)).isoformat()
    debut = max(limite, min(p[0] for p in periodes))
    if fin < debut:
        return [], None
    depenses = depenses_sante(debut, fin)
    if depenses is None:
        return [], False
    points = []
    for dep in croisement.absentes(depenses, tous_dossiers, periodes):
        # Rangée dans le mois du relevé qui permet de conclure
        limite_ameli = croisement.plus_tard(dep["date"])
        mois = min(d["mois"] for d in releves if d["periode"] and d["periode"][1] >= limite_ameli)
        points.append(_point_secu(dep["date"], dep["centimes"], mois))
    return points, True


def _doutes(decomptes):
    """Doutes de lecture et écarts avec les totaux du PDF."""
    sortie = []
    for d in decomptes:
        for total in d["totaux"]:
            for nom, (pdf, calcule) in total["ecarts"].items():
                sortie.append(f"Total {NOMS[nom]} : {euros(pdf)} dans le PDF, {euros(calcule)} calculés.")
        sortie += d["doutes"]
    return sortie


def _fin_wtw(decomptes):
    """Date jusqu'à laquelle les décomptes WTW renseignent : leur dépôt, ou la fin du mois où ils ont été rangés."""
    fins = [""]
    for d in decomptes:
        annee, mois = map(int, d["mois"].split("-"))
        fin = dt.date(annee + mois // 12, mois % 12 + 1, JOUR_CAMPAGNE - 1).isoformat()
        fins.append(min(d["depose_le"], fin))
    return max(fins)


def _actions(points, doutes):
    actions = []
    if any(p["statut"] == STATUTS[VIREMENT_MANQUANT] or p["texte"].startswith("Virement") for p in points):
        actions.append("Demander à l'organisme ce que sont devenus les virements absents ou différents.")
    if any(p["statut"] == STATUTS[A_RECLAMER] for p in points):
        actions.append("Réclamer à WTW les remboursements qui n'arrivent pas.")
    if any(p["statut"] == STATUTS[A_VERIFIER_SECU] for p in points):
        actions.append("Vérifier auprès de la CPAM que les feuilles de soins sont arrivées.")
    if any("aucun remboursement" in p["texte"] for p in points):
        actions.append("Vérifier que WTW a bien reçu les justificatifs des dépenses sans remboursement.")
    if any(not p["organisme"] for p in points):
        actions.append("Vérifier comment ces dépenses ont été payées (espèces, autre compte ?).")
    if any(" Ameli" in p["texte"] and p["statut"] == STATUTS[A_CONTROLER] for p in points):
        actions.append("Comparer les actes à contrôler sur le décompte WTW et le relevé Ameli.")
    if doutes:
        actions.append("Comparer les lignes signalées avec tes PDF.")
    return actions


def _lignes_statuts(dossiers):
    """Le statut de chaque acte, un statut par ligne."""
    lignes = []
    for code, nom in STATUTS.items():
        actes = [f"{date_fr(d['date'])} ({euros(d['montant'])})" for d in dossiers if d["statut"] == code]
        if actes:
            suite = f" et {len(actes) - POINTS_MAX} autre(s)" if len(actes) > POINTS_MAX else ""
            lignes.append(f"- {nom} ({len(actes)}) : {', '.join(actes[:POINTS_MAX])}{suite}")
    return lignes


def bilan(mois=None, aujourd_hui=None):
    """Bilan court du mois. Lecture seule : les comptes sont interrogés par l'agent comptable, rien n'est écrit."""
    mois, jour = mois_valide(mois), jour_valide(aujourd_hui)
    decomptes = stockage.lire()["decomptes"]
    du_mois = [d for d in decomptes if d["mois"] == mois]
    attendus = documents.manquants(decomptes, mois)
    if not du_mois:
        autres = sorted({d["mois"] for d in decomptes})
        dernier = f" Dernier bilan disponible : {mois_fr(autres[-1])}." if autres else ""
        return {"resume": f"Aucun décompte reçu pour {mois_fr(mois)}. Dépose {documents.enumerer(attendus)} en PDF.{dernier}",
                "mois": mois, "decomptes": 0, "totaux": None, "retenues": 0, "virements": [], "virements_cpam": [],
                "actes": [], "points": [], "messages": [], "anomalies": [], "doutes": [],
                "actions": [f"Déposer {documents.enumerer([t], 'le')}." for t in attendus], "manquants": attendus,
                "precedents": 0, "notification": ""}
    limite = (jour - dt.timedelta(days=SUIVI)).isoformat()
    par_type = {t: [d for d in decomptes if documents.type_de(d) == t] for t in documents.TYPES}
    vues = {t: consolider(liste) for t, liste in par_type.items()}
    actes = {t: vues[t]["actes"] for t in documents.TYPES}
    # Points encore ouverts des mois précédents : revérifiés, sans les compter dans les totaux du mois
    tous_dossiers = croisement.croiser(actes[documents.WTW], actes[documents.AMELI])
    dossiers = [d for d in tous_dossiers
                if d["mois"] == mois or (d["mois"] < mois and (d["date"] or "") >= limite)]
    virements = [{**v, "organisme": o} for t, o in ((documents.WTW, WTW), (documents.AMELI, CPAM))
                 for v in vues[t]["virements"] if v["mois"] == mois or v["date"] >= limite]
    for d in dossiers:
        # Part Sécu en tiers payant et le reste réglé sur place : seul ce reste est passé sur le compte
        if d["ameli"] and len(d["wtw"]) == 1 and all(a["tiers_payant"] for a in d["ameli"]):
            d["wtw"][0]["avance"] = croisement.avance(d)
    a_chercher = [a for d in dossiers for a in d["wtw"]]
    comptes_lus = rapprocher(a_chercher, virements)
    for a in a_chercher:
        if a.get("compte") == "absent" and _age(a["date"], jour) < DELAI_PAIEMENT:
            a["compte"] = "en_attente"         # paiement par carte pas encore inscrit sur le compte
    for v in virements:
        v["statut"] = _statut_virement(v, jour)
    par_cle = {(v["organisme"], v["date"], v["montant"]): v["statut"]
               for v in sorted(virements, key=lambda v: v["statut"] == "absent")}

    # Un relevé téléchargé avant la fin de sa période ne dit rien des jours qui suivent son dépôt
    releves = [{**d, "periode": [d["periode"][0], min(d["periode"][1], d["depose_le"])] if d["periode"] else None}
               for d in par_type[documents.AMELI]]
    periodes = [d["periode"] for d in releves if d["periode"]]
    tous = [p for p in map(_point_virement, virements) if p]
    tous += _evaluer(dossiers, jour, periodes, _fin_wtw(par_type[documents.WTW]), par_cle)
    sans_acte, sante_lue = _depenses_sans_acte(tous_dossiers, periodes, releves, limite)
    tous += sans_acte
    points = [p for p in tous if p["mois"] == mois]
    ouverts = [p for p in tous if p["mois"] < mois]
    doutes = _doutes(du_mois) + [x for t in documents.TYPES for x in vues[t]["doutes"].get(mois, [])]
    dossiers = [d for d in dossiers if d["mois"] == mois]
    du_mois_vires = {o: [v for v in virements if v["mois"] == mois and v["organisme"] == o] for o in (CPAM, WTW)}

    actions = _actions([*points, *ouverts], doutes)
    a_voir = len(points) + len(ouverts) + len(doutes)
    retenues = sum(d["retenues"] for d in releves if d["mois"] == mois)
    totaux = _totaux(dossiers)
    reserves = [f"{documents.NOMS[t]} manquant" for t in attendus]
    tous_vires = [*du_mois_vires[CPAM], *du_mois_vires[WTW]]
    non_verifies = [x for x in (*[a for d in dossiers for a in d["wtw"]], *tous_vires) if x.get("compte") == "non_verifie"]
    if non_verifies:
        reserves.append("comptes bancaires non consultés" if not comptes_lus else "comptes bancaires lus en partie")
    elif sante_lue is False:
        reserves.append("dépenses de santé des comptes non recherchées")
    sans_verdict = sum(d["statut"] == NON_VERIFIE for d in dossiers)
    if sans_verdict and not reserves:
        reserves.append(f"{sans_verdict} acte(s) non vérifié(s)")
    titre = "Tout est OK" if not a_voir else f"{a_voir} point{'s' if a_voir > 1 else ''} à vérifier"
    lignes = [f"**{titre}**" + (f" (contrôle partiel : {', '.join(reserves)})" if reserves else ""), "",
              f"**Bilan mutuelle — {mois_fr(mois)}**", *_chiffres(totaux, retenues)]
    if tous_vires and comptes_lus:
        lignes.append(_ligne_virements(du_mois_vires))
        reduits = [v for v in du_mois_vires[CPAM] if v["statut"] == "recu" and v["compte"] == "montant_different"]
        if reduits:
            ecart = sum(v["montant"] - v["compte_montant"] for v in reduits)
            lignes.append(f"- Virement(s) de la CPAM reçu(s) avec {euros(ecart)} de moins que l'annonce : sans doute des "
                          "participations ou franchises")
    lignes += _attentes(dossiers)
    doublons = sum(vues[t]["doublons"].get(mois, 0) for t in documents.TYPES)
    if doublons:
        lignes.append(f"- {doublons} acte(s) déjà présent(s) dans un autre décompte, compté(s) une seule fois")
    if not comptes_lus and non_verifies:
        lignes.append("- Comptes bancaires non consultés : virements et dépenses n'y ont pas été cherchés")
    elif non_verifies:
        lignes.append(f"- {len(non_verifies)} mouvement(s) non vérifiable(s) : comptes pas encore lus à cette date")
    if sante_lue is False:
        lignes.append("- Dépenses de santé absentes d'Ameli : non recherchées, l'agent comptable ne les a pas données")
    if dossiers:
        lignes += ["", "**Statut des actes**", *_lignes_statuts(dossiers)]
    for nom, liste in (("À vérifier", points), ("Toujours ouverts des mois précédents", ouverts)):
        if liste:
            lignes += ["", f"**{nom} ({len(liste)})**", *map(messages.ligne, liste[:POINTS_MAX])]
            if len(liste) > POINTS_MAX:
                lignes.append(f"- et {len(liste) - POINTS_MAX} autre(s)")
    if doutes:
        lignes += ["", f"**Lecture à contrôler ({len(doutes)})**", *_liste(doutes)]
    if actions:
        lignes += ["", "**À faire**", *[f"- {a}" for a in actions]]
    else:
        lignes += ["", "Aucune anomalie, rien à faire" + (" sur ce qui a pu être contrôlé." if reserves else ".")]
    if attendus:
        lignes += ["", f"Pour un contrôle complet, dépose {documents.enumerer(attendus)}."]
    prets = messages.groupes([*points, *ouverts])
    for organisme, message in prets:
        lignes += ["", f"**Message prêt pour {messages.CANAUX[organisme]}** (à relire, compléter et envoyer toi-même)", "",
                   message]
    publics = [{n: v for n, v in p.items() if n != "_demande"} for p in (*points, *ouverts)]
    return {"resume": "\n".join(lignes), "mois": mois, "decomptes": len(du_mois), "totaux": totaux, "retenues": retenues,
            **{nom: [{n: v[n] for n in ("date", "montant", "statut")} for v in du_mois_vires[o]]
               for nom, o in (("virements", WTW), ("virements_cpam", CPAM))},
            "actes": [{"date": d["date"], "montant": d["montant"], "statut": STATUTS[d["statut"]]} for d in dossiers],
            "points": publics,
            "messages": [{"organisme": o, "texte": m} for o, m in prets],
            "anomalies": [p["texte"] for p in points], "doutes": doutes, "actions": actions, "manquants": attendus,
            "precedents": len(ouverts),
            "notification": "Ton bilan mutuelle est prêt : "
                            + (f"{a_voir} point(s) à vérifier." if a_voir else "rien à signaler.")}


def _totaux(dossiers):
    """Sommes du mois. Un acte connu des deux compte pour les chiffres de WTW, qui donne seul la part mutuelle."""
    retenus = [a for d in dossiers for a in (d["wtw"] or d["ameli"])]
    totaux = {n: somme(retenus, n) for n in ("depense", *PARTS, "reste")}
    totaux["rembourse"] = sum(totaux[n] for n in PARTS)
    return totaux


def _chiffres(totaux, retenues):
    detail = f"Sécu {euros(totaux['secu'])}, mutuelle {euros(totaux['mutuelle'])}"
    if totaux["autre"]:
        detail += f", autre {euros(totaux['autre'])}"
    lignes = [f"- Dépensé : {euros(totaux['depense'])}", f"- Remboursé : {euros(totaux['rembourse'])} ({detail})",
              f"- Reste à charge : {euros(totaux['reste'])}"]
    if retenues:
        lignes.append(f"- Participations forfaitaires et franchises retenues : {euros(retenues)} (normal, non remboursées)")
    return lignes


def _ligne_virements(par_organisme):
    tous = [v for liste in par_organisme.values() for v in liste]
    recus = sum(v["statut"] == "recu" for v in tous)
    attente = sum(v["statut"] == "en_attente" for v in tous)
    detail = ""
    if all(par_organisme.values()):
        detail = " (" + ", ".join(f"{o} {sum(v['statut'] == 'recu' for v in liste)} sur {len(liste)}"
                                  for o, liste in par_organisme.items()) + ")"
    return (f"- Virements retrouvés sur ton compte : {recus} sur {len(tous)}{detail}"
            + (f" ({attente} trop récent(s) pour conclure)" if attente else ""))


def _attentes(dossiers):
    lignes = []
    for raison, texte in (("remboursement", f"En attente de remboursement (moins de {DELAI_REMBOURSEMENT} jours)"),
                          ("decompte", "En attente d'un décompte WTW plus récent pour conclure")):
        liste = [d for d in dossiers if d["statut"] == EN_ATTENTE and d["raison"] == raison]
        if liste:
            lignes.append(f"- {texte} : {len(liste)} dépense(s), {euros(sum(d['montant'] or 0 for d in liste))}")
    return lignes


def etat():
    """Documents reçus (sans leur contenu) et branchements : lecture seule. « recu » : le décompte WTW du mois."""
    from agent_mutuelle import config
    decomptes = stockage.lire()["decomptes"]
    mois = mois_courant()
    attendus = documents.manquants(decomptes, mois)
    recus = [documents.NOMS[t] for t in documents.TYPES if t not in attendus]
    manque = [texte for nom, texte in (("rapprocher", "agent comptable non branché"),
                                       ("depenses_sante", "dépenses de santé des comptes non branchées"),
                                       ("analyser", "aide du modèle non branchée")) if not config.branchement(nom)]
    pret = config.cle() is not None or config.peut_creer_cle()
    if not pret:
        manque.append("clé de chiffrement absente")
    return {"resume": f"{len(decomptes)} document(s) gardé(s), chiffrés. {mois_fr(mois).capitalize()} : "
                      + ", ".join(f"{nom} {'reçu' if nom in recus else 'attendu'}" for nom in documents.NOMS.values()) + "."
                      + (f" À noter : {', '.join(manque)}." if manque else ""),
            "configure": pret, "mois": mois, "recu": documents.WTW not in attendus, "manquants": attendus,
            "decomptes": [{"id": d["id"], "type": documents.type_de(d), "mois": d["mois"],
                           "depose_le": d["depose_le"], "actes": len(d["actes"]), "doutes": len(_doutes([d]))} for d in decomptes]}
