"""Les deux documents du mois : le décompte WTW et le relevé mensuel Ameli. Reconnaissance du type et pièces manquantes."""
import re

from agent_mutuelle import ameli, lecture

WTW, AMELI = "wtw", "ameli"
TYPES = (WTW, AMELI)
NOMS = {WTW: "décompte WTW", AMELI: "relevé mensuel Ameli"}
OU_TROUVER = {WTW: "", AMELI: " (site ameli : Mes paiements > Mes relevés mensuels)"}

_HAUT = 15              # lignes de tête où un document dit qui l'a émis
# Chaque document cite l'autre organisme (« transmis à votre mutuelle », « Sécurité sociale ») : le nom de l'émetteur
# ne compte seul que s'il est en tête, hors du tableau.
_EMETTEUR = {WTW: re.compile(r"\bwtw\b|gras savoye|willis towers"),
             AMELI: re.compile(r"\bameli\b|assurance maladie|caisse primaire|\bcpam\b")}
_INDICES = {WTW: re.compile(_EMETTEUR[WTW].pattern + r"|mutuelle|complementaire|\badherent"), AMELI: _EMETTEUR[AMELI]}


def _seul(motifs, lignes):
    """Le type dont le motif est le seul présent dans ces lignes, sinon None."""
    vus = [t for t in TYPES if any(motifs[t].search(ligne) for ligne in lignes)]
    return vus[0] if len(vus) == 1 else None


def reconnaitre(lignes):
    """« wtw », « ameli », ou None si rien ne permet de le dire : le type n'est jamais supposé."""
    plates = [lecture.normaliser(ligne) for ligne in lignes]
    emetteur = _seul(_EMETTEUR, [p for p in plates[:_HAUT] if len(lecture.cellules(p)) <= 2])
    if any(lecture.en_tete(lignes, i)[0] for i in range(len(lignes))):
        return WTW                      # une colonne Sécu et une colonne mutuelle : un relevé Ameli n'a pas la seconde
    if emetteur:
        return emetteur
    if any(ameli.en_tete(lignes, i)[0] for i in range(len(lignes))) and any(_EMETTEUR[AMELI].search(p) for p in plates):
        return AMELI
    return _seul(_INDICES, plates)


def type_de(decompte):
    return decompte.get("type") or WTW          # déposé avant l'arrivée des relevés Ameli


def manquants(decomptes, mois):
    """Types encore attendus pour ce mois."""
    recus = {type_de(d) for d in decomptes if d["mois"] == mois}
    return [t for t in TYPES if t not in recus]


def enumerer(types, article="ton"):
    """« ton décompte WTW et ton relevé mensuel Ameli (site ameli : …) »."""
    return " et ".join(f"{article} {NOMS[t]}{OU_TROUVER[t]}".strip() for t in types)
