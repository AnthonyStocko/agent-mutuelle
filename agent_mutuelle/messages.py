"""Points à vérifier du bilan, et messages prêts à envoyer à WTW ou à la CPAM.

Aucun message n'est envoyé d'ici : la personne le relit, complète les passages entre crochets et l'envoie elle-même. Il
ne contient que des dates et des montants : le nom, le numéro et le bénéficiaire sont laissés à compléter, car ils ne
sortent jamais de l'agent mutuelle.
"""
from agent_mutuelle.croisement import STATUTS
from agent_mutuelle.montants import date_fr, euros

WTW, CPAM = "WTW", "CPAM"
CANAUX = {WTW: "WTW", CPAM: "la CPAM (messagerie de ton compte ameli)"}
_NUMERO = {WTW: "Numéro d'adhérent", CPAM: "Numéro de sécurité sociale"}


def point(statut, date, montant, organisme, texte, demande="", mois=""):
    """demande : phrase adressée à l'organisme, ou « » s'il n'y a personne à contacter."""
    return {"statut": STATUTS[statut], "date": date, "montant": montant, "organisme": organisme, "texte": texte,
            "message": rediger(organisme, [demande]) if demande else "", "mois": mois, "_demande": demande}


def rediger(organisme, demandes):
    if len(demandes) == 1:
        corps = [demandes[0]]
    else:
        corps = ["Pouvez-vous vérifier les points suivants ?", *[f"{n}. {d}" for n, d in enumerate(demandes, 1)]]
    return "\n".join(["Bonjour,", "", *corps, "", f"{_NUMERO[organisme]} : [à compléter]",
                      "Bénéficiaire des soins : [à compléter]", "", "Merci d'avance pour votre réponse,", "[Prénom Nom]"])


def groupes(points):
    """[(organisme, message)] : un seul message par organisme, qui reprend tous ses points."""
    sortie = []
    for organisme in (WTW, CPAM):
        demandes = [p["_demande"] for p in points if p["organisme"] == organisme and p["_demande"]]
        if demandes:
            sortie.append((organisme, rediger(organisme, demandes)))
    return sortie


def soin(date, montant):
    return f"Soin du {date_fr(date)}, dépense de {euros(montant)}"


def ligne(p):
    """Un point, tel qu'il est affiché."""
    contact = f" À contacter : {p['organisme']}." if p["organisme"] else ""
    return f"- **{p['statut']}** · {p['texte']}{contact}"
