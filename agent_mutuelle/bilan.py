"""Bilan d'un mois, pour l'agent chef : dates, montants, statuts et actions. Jamais la nature d'un soin ni un nom.

« Mois » : celui de la campagne pendant laquelle le décompte a été déposé (du 5 au 4 du mois suivant).
"""
import datetime as dt

from agent_mutuelle import stockage
from agent_mutuelle.analyse import consolider, rembourse
from agent_mutuelle.lecture import NOMS, PARTS, decrire
from agent_mutuelle.montants import date_fr, euros, jour_valide, mois_courant, mois_fr, mois_valide
from agent_mutuelle.rapprochement import rapprocher

DELAI_REMBOURSEMENT = 30     # jours : au-delà, une dépense sans remboursement est « à vérifier » (pas « refusée »)
DELAI_VIREMENT = 7           # jours laissés à un virement pour apparaître sur le compte
SUIVI = 183                  # jours pendant lesquels un point non réglé d'un mois précédent est rappelé
LIGNES_MAX = 6               # points détaillés par liste dans le texte ; le reste est compté


def _age(iso, jour):
    return (jour - dt.date.fromisoformat(iso)).days if iso else None


def _statut_virement(v, jour):
    if v["compte"] == "trouve":
        return "recu"
    if v["compte"] == "absent":
        return "en_attente" if _age(v["date"], jour) < DELAI_VIREMENT else "absent"
    return v["compte"]


def _statut_acte(a, jour):
    if a["tiers_payant"]:
        return "tiers_payant"
    if rembourse(a) or (a["depense"] or 0) <= 0:
        return "rembourse"
    age = _age(a["date"], jour)
    return "a_verifier" if age is None or age > DELAI_REMBOURSEMENT else "en_attente"


def _liste(points):
    lignes = [f"- {p}" for p in points[:LIGNES_MAX]]
    if len(points) > LIGNES_MAX:
        lignes.append(f"- et {len(points) - LIGNES_MAX} autre(s)")
    return lignes


def _points(actes, virements):
    """(anomalies, actions) tirées des statuts."""
    anomalies, actions = [], []
    for v in virements:
        ligne = f"Virement de {euros(v['montant'])} du {date_fr(v['date'])}"
        if v["statut"] == "absent":
            anomalies.append(f"{ligne} : absent de tes comptes.")
        elif v["statut"] == "montant_different":
            recu = f" ({euros(v['compte_montant'])} reçus)" if v["compte_montant"] is not None else ""
            anomalies.append(f"{ligne} : montant différent sur ton compte{recu}.")
    if anomalies:
        actions.append("Demander à WTW ce que sont devenus les virements absents ou différents.")
    a_verifier = [a for a in actes if a["statut"] == "a_verifier"]
    anomalies += [f"{decrire(a)} : aucun remboursement après {DELAI_REMBOURSEMENT} jours, à vérifier."
                  for a in a_verifier]
    if a_verifier:
        actions.append("Vérifier que WTW a bien reçu les justificatifs des dépenses sans remboursement.")
    comptes = [a for a in actes if a.get("compte") in ("absent", "montant_different")]
    for a in comptes:
        paye = f" ({euros(a['compte_montant'])})" if a["compte_montant"] is not None else ""
        anomalies.append(f"{decrire(a)} : " + ("introuvable dans tes comptes." if a["compte"] == "absent"
                                               else f"montant différent sur ton compte{paye}."))
    if comptes:
        actions.append("Vérifier comment ces dépenses ont été payées (espèces, autre compte ?).")
    return anomalies, actions


def _doutes(decomptes):
    """Doutes de lecture et écarts avec les totaux du PDF."""
    sortie = []
    for d in decomptes:
        for total in d["totaux"]:
            for nom, (pdf, calcule) in total["ecarts"].items():
                sortie.append(f"Total {NOMS[nom]} : {euros(pdf)} dans le PDF, {euros(calcule)} calculés.")
        sortie += d["doutes"]
    return sortie


def bilan(mois=None, aujourd_hui=None):
    """Bilan court du mois. Lecture seule : les comptes sont interrogés par l'agent comptable, rien n'est écrit."""
    mois, jour = mois_valide(mois), jour_valide(aujourd_hui)
    decomptes = stockage.lire()["decomptes"]
    du_mois = [d for d in decomptes if d["mois"] == mois]
    if not du_mois:
        autres = sorted({d["mois"] for d in decomptes})
        dernier = f" Dernier bilan disponible : {mois_fr(autres[-1])}." if autres else ""
        return {"resume": f"Aucun décompte reçu pour {mois_fr(mois)}. Dépose ton décompte WTW en PDF.{dernier}",
                "mois": mois, "decomptes": 0, "totaux": None, "virements": [], "anomalies": [], "doutes": [],
                "actions": ["Déposer le décompte WTW."], "precedents": 0, "notification": ""}
    vue = consolider(decomptes)
    # Points encore ouverts des mois précédents : revérifiés, sans les compter dans les totaux du mois
    limite = (jour - dt.timedelta(days=SUIVI)).isoformat()
    garde = [[x for x in vue[n] if x["mois"] == mois or (x["mois"] < mois and (x["date"] or "") >= limite)]
             for n in ("actes", "virements")]
    comptes_lus = rapprocher(*garde)
    for a in garde[0]:
        a["statut"] = _statut_acte(a, jour)
        if a.get("compte") == "absent" and _age(a["date"], jour) < DELAI_VIREMENT:
            a["compte"] = "en_attente"         # paiement par carte pas encore inscrit sur le compte
    for v in garde[1]:
        v["statut"] = _statut_virement(v, jour)
    actes, virements = ([x for x in liste if x["mois"] == mois] for liste in garde)
    anomalies, actions = _points(actes, virements)
    precedents = len(_points(*([x for x in liste if x["mois"] < mois] for liste in garde))[0])
    doutes = _doutes(du_mois) + vue["doutes"].get(mois, [])
    if doutes:
        actions.append("Comparer les lignes signalées avec ton décompte PDF.")

    totaux = {n: sum(a[n] or 0 for a in actes) for n in ("depense", *PARTS, "reste")}
    totaux["rembourse"] = sum(totaux[n] for n in PARTS)
    recus = sum(v["statut"] == "recu" for v in virements)
    attente = sum(v["statut"] == "en_attente" for v in virements)
    detail = f"Sécu {euros(totaux['secu'])}, mutuelle {euros(totaux['mutuelle'])}"
    if totaux["autre"]:
        detail += f", autre {euros(totaux['autre'])}"
    lignes = [f"**Bilan mutuelle — {mois_fr(mois)}**",
              f"- Dépensé : {euros(totaux['depense'])}",
              f"- Remboursé : {euros(totaux['rembourse'])} ({detail})",
              f"- Reste à charge : {euros(totaux['reste'])}"]
    if virements and comptes_lus:
        lignes.append(f"- Virements retrouvés sur ton compte : {recus} sur {len(virements)}"
                      + (f" ({attente} trop récent(s) pour conclure)" if attente else ""))
    en_attente = [a for a in actes if a["statut"] == "en_attente"]
    if en_attente:
        lignes.append(f"- En attente de remboursement (moins de {DELAI_REMBOURSEMENT} jours) : {len(en_attente)} "
                      f"dépense(s), {euros(sum(a['depense'] or 0 for a in en_attente))}")
    if vue["doublons"].get(mois):
        lignes.append(f"- {vue['doublons'][mois]} acte(s) déjà présent(s) dans un autre décompte, compté(s) une seule fois")
    non_verifies = [x for x in (*actes, *virements) if x.get("compte") == "non_verifie"]
    if not comptes_lus and non_verifies:
        lignes.append("- Comptes bancaires non consultés : virements et dépenses n'y ont pas été cherchés")
    elif non_verifies:
        lignes.append(f"- {len(non_verifies)} mouvement(s) non vérifiable(s) : comptes pas encore lus à cette date")
    if anomalies:
        lignes += ["", f"**Anomalies ({len(anomalies)})**", *_liste(anomalies)]
    if doutes:
        lignes += ["", f"**Lecture à contrôler ({len(doutes)})**", *_liste(doutes)]
    if precedents:
        lignes += ["", f"{precedents} point(s) des mois précédents toujours ouvert(s)."]
        actions.append("Relire le bilan des mois précédents.")
    lignes += ["", "**À faire**", *[f"- {a}" for a in actions]] if actions else ["", "Aucune anomalie, rien à faire."]
    a_voir = len(anomalies) + len(doutes) + precedents
    return {"resume": "\n".join(lignes), "mois": mois, "decomptes": len(du_mois), "totaux": totaux,
            "virements": [{n: v[n] for n in ("date", "montant", "statut")} for v in virements],
            "anomalies": anomalies, "doutes": doutes, "actions": actions, "precedents": precedents,
            "notification": f"Ton bilan mutuelle est prêt : "
                            + (f"{a_voir} point(s) à vérifier." if a_voir else "rien à signaler.")}


def etat():
    """Décomptes reçus (sans leur contenu) et branchements : lecture seule."""
    from agent_mutuelle import config
    decomptes = stockage.lire()["decomptes"]
    mois = mois_courant()
    recu = any(d["mois"] == mois for d in decomptes)
    manque = [texte for nom, texte in (("rapprocher", "agent comptable non branché"),
                                       ("analyser", "aide du modèle non branchée")) if not config.branchement(nom)]
    pret = config.cle() is not None or config.peut_creer_cle()
    if not pret:
        manque.append("clé de chiffrement absente")
    return {"resume": f"{len(decomptes)} décompte(s) gardé(s), chiffrés. {mois_fr(mois).capitalize()} : "
                      + ("décompte reçu." if recu else "décompte attendu.")
                      + (f" À noter : {', '.join(manque)}." if manque else ""),
            "configure": pret, "mois": mois, "recu": recu,
            "decomptes": [{"id": d["id"], "mois": d["mois"], "depose_le": d["depose_le"], "actes": len(d["actes"]),
                           "doutes": len(_doutes([d]))} for d in decomptes]}
