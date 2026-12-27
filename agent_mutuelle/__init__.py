"""Agent mutuelle : suivi des remboursements santé à partir des décomptes WTW et des relevés mensuels Ameli en PDF.

Bibliothèque appelée par l'agent chef dans son propre processus (pas de serveur). Chaque fonction renvoie un
dictionnaire avec une clé « resume », texte prêt à afficher. Il n'en sort que des dates, des montants, des statuts et des
actions : jamais la nature d'un soin ni un nom. En cas de refus ou d'impossibilité, ErreurMutuelle est levée, avec un
message prêt à afficher.

    import agent_mutuelle

    # Avant chaque demande, avec les valeurs du coffre de l'agent chef :
    agent_mutuelle.configurer(
        configuration.valeurs("mutuelle"),
        enregistrer=lambda nom, valeur: configuration.ecrire("mutuelle", nom, valeur),  # clé créée au premier besoin
        analyser=llm.ask_json,                                   # facultatif : ne reçoit qu'un texte masqué
        rapprocher=agent_comptable.rechercher_mouvements,        # facultatif : dates et montants seulement
        depenses_sante=agent_comptable.depenses_sante,           # facultatif : pour trouver ce qu'Ameli ne connaît pas
    )

    # Rappel du 5 du mois et relances, une fois par jour :
    r = agent_mutuelle.rappel()                                  # lecture seule
    if r["a_envoyer"]:                                           # r["texte"] ne demande que ce qui manque encore
        notifications.envoyer(r["titre"], r["texte"])
        agent_mutuelle.noter_rappel()

    # Dépôt d'un ou plusieurs PDF (octets), sans copie chez l'agent chef ; WTW ou Ameli : le type est reconnu
    demande = agent_mutuelle.preparer_depot([pdf_1, pdf_2])      # AUCUN effet : à montrer
    print(demande["resume"])
    if demande["a_confirmer"]:                                   # puis attendre un « oui »
        print(agent_mutuelle.deposer(demande["depot"])["resume"])

    b = agent_mutuelle.bilan("2026-12")                          # sans mois : la campagne en cours (du 5 au 4)
    print(b["resume"])                                           # « Tout est OK » ou « X points à vérifier », puis le détail
    for p in b["points"]:                                        # statut, date, montant, organisme et message à relire :
        print(p["statut"], p["organisme"], p["message"])         # rien n'est envoyé d'ici
    notifications.envoyer("Agent mutuelle", b["notification"])   # sans montant ni donnée de santé

    print(agent_mutuelle.etat()["resume"])                       # décomptes reçus, avec leur identifiant
    agent_mutuelle.preparer_suppression("1a2b3c4d")              # AUCUN effet : à montrer, puis attendre un « oui »
    agent_mutuelle.supprimer("1a2b3c4d")
    print(agent_mutuelle.diagnostic(pdf_1)["resume"])            # PDF mal lu : sa structure, sans aucune donnée
"""
from agent_mutuelle.bilan import bilan, etat
from agent_mutuelle.config import SCHEMA_CONFIGURATION, configurer
from agent_mutuelle.depot import deposer, diagnostic, preparer_depot, preparer_suppression, supprimer
from agent_mutuelle.erreurs import ErreurMutuelle
from agent_mutuelle.rappels import noter_rappel, rappel


def texte(resultat):
    """Texte prêt à afficher d'un résultat (sa clé « resume »)."""
    return str((resultat or {}).get("resume") or "") if isinstance(resultat, dict) else str(resultat or "")


__all__ = ["ErreurMutuelle", "SCHEMA_CONFIGURATION", "bilan", "configurer", "deposer", "diagnostic", "etat",
           "noter_rappel", "preparer_depot", "preparer_suppression", "rappel", "supprimer", "texte"]
